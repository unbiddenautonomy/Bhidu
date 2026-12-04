"""
The mock robot must come up in autonomous mode with the task seam answering.

Motion is enabled without a held pinch, a person can still take over, and
/plan/run_task has a server that returns a typed result code.
"""
import os
import time
import unittest

from ament_index_python.packages import get_package_share_directory
from bb_interfaces.action import RunTask
from bb_interfaces.msg import Mode, SkillCode
from bb_interfaces.srv import SetControlMode
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
import launch_testing
import launch_testing.actions
import pytest
import rclpy
from rclpy.action import ActionClient
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool

START_TIMEOUT = 60.0
CODES = [
    getattr(SkillCode, name) for name in (
        'SUCCESS', 'NOT_FOUND', 'UNREACHABLE', 'GRASP_FAILED', 'BLOCKED', 'TIMEOUT',
        'PREEMPTED', 'SAFETY_STOP', 'UNSUPPORTED', 'FAULT')]


@pytest.mark.launch_test
def generate_test_description():
    launch_file = os.path.join(
        get_package_share_directory('bhidu_bringup'), 'launch', 'mock_robot_auto.launch.py')
    return LaunchDescription([
        IncludeLaunchDescription(PythonLaunchDescriptionSource(launch_file)),
        launch_testing.actions.ReadyToTest(),
    ])


class TestMockRobotAuto(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        rclpy.init()
        cls.node = rclpy.create_node('test_mock_robot_auto')
        cls.last = {}
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        cls.node.create_subscription(
            Mode, '/plan/mode', lambda msg: cls.last.__setitem__('mode', msg), latched)
        cls.node.create_subscription(
            Bool, '/safety/motion_enable', lambda msg: cls.last.__setitem__('enable', msg), 10)

    @classmethod
    def tearDownClass(cls):
        cls.node.destroy_node()
        rclpy.shutdown()

    def spin_until(self, condition, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            rclpy.spin_once(self.node, timeout_sec=0.05)
            if condition():
                return True
        return False

    def test_1_starts_in_autonomous_mode_with_motion_enabled(self):
        self.assertTrue(self.spin_until(
            lambda: 'mode' in self.last and 'enable' in self.last, START_TIMEOUT))
        self.assertEqual(self.last['mode'].control, Mode.CONTROL_AUTO)
        self.assertTrue(self.spin_until(lambda: self.last['enable'].data, 2.0))

    def test_2_run_task_answers_with_a_skill_code(self):
        client = ActionClient(self.node, RunTask, '/plan/run_task')
        self.assertTrue(client.wait_for_server(timeout_sec=START_TIMEOUT))
        goal_future = client.send_goal_async(RunTask.Goal(goal_json='{}'))
        rclpy.spin_until_future_complete(self.node, goal_future, timeout_sec=10.0)
        self.assertTrue(goal_future.done())
        result_future = goal_future.result().get_result_async()
        rclpy.spin_until_future_complete(self.node, result_future, timeout_sec=10.0)
        self.assertTrue(result_future.done())
        result = result_future.result().result
        self.assertIn(result.code, CODES)
        self.assertNotEqual(result.detail, '')

    def test_3_a_person_can_take_over(self):
        client = self.node.create_client(SetControlMode, '/plan/set_control_mode')
        self.assertTrue(client.wait_for_service(timeout_sec=START_TIMEOUT))
        future = client.call_async(
            SetControlMode.Request(control=Mode.CONTROL_MANUAL, source='test'))
        rclpy.spin_until_future_complete(self.node, future, timeout_sec=10.0)
        self.assertTrue(future.result().accepted)
        # In manual mode with no pinch held, motion enable must drop.
        self.assertTrue(self.spin_until(
            lambda: self.last['mode'].control == Mode.CONTROL_MANUAL
            and not self.last['enable'].data, 5.0))
