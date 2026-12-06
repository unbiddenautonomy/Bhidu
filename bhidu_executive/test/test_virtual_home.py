"""
Bhidu end to end in the virtual home: words in, things moved.

Language to goal, the task executive and the virtual home (fake_skills_node, serving
BotCore's skill actions) run as ROS nodes on BotCore's DEMO living room. The test says
commands on /hmi/heard, answers Bhidu's questions the same way, and checks the virtual
home on /virtual_home/state.
"""
import json
import os
import time
import unittest

from ament_index_python.packages import get_package_share_directory
from bb_interfaces.msg import Heard
from launch import LaunchDescription
from launch_ros.actions import Node
import launch_testing.actions
import pytest
import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

WORLD = os.path.join(get_package_share_directory('bhidu_executive'), 'config', 'worlds',
                     'living_room.yaml')


@pytest.mark.launch_test
def generate_test_description():
    nodes = [Node(package='bhidu_executive', executable=name, output='screen',
                  parameters=[{'world_file': WORLD}])
             for name in ('fake_skills_node', 'task_node', 'language_node')]
    return LaunchDescription(nodes + [launch_testing.actions.ReadyToTest()])


class TestVirtualHome(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        rclpy.init()
        cls.node = rclpy.create_node('test_virtual_home')
        cls.said, cls.results, cls.state = [], [], {}
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        cls.node.create_subscription(String, '/hmi/say', lambda m: cls.said.append(m.data), 10)
        cls.node.create_subscription(
            String, '/plan/language_result', lambda m: cls.results.append(json.loads(m.data)),
            10)
        cls.node.create_subscription(
            String, '/virtual_home/state', lambda m: cls.state.update(json.loads(m.data)),
            latched)
        cls.heard = cls.node.create_publisher(Heard, '/hmi/heard', 10)
        end = time.monotonic() + 30.0
        while (cls.heard.get_subscription_count() == 0 or not cls.state) \
                and time.monotonic() < end:
            rclpy.spin_once(cls.node, timeout_sec=0.1)
        assert cls.heard.get_subscription_count() > 0, 'the language node did not start'
        assert cls.state, 'the virtual home did not start'

    @classmethod
    def tearDownClass(cls):
        cls.node.destroy_node()
        rclpy.shutdown()

    def say(self, text):
        self.heard.publish(Heard(text=text, confidence=1.0, source='text', engine='test'))

    def wait(self, until, seconds=30.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(self.node, timeout_sec=0.05)
            if until():
                return True
        return False

    def test_1_switch_on_the_tv(self):
        self.said.clear()
        self.say('tv chalu karo')
        self.assertTrue(self.wait(lambda: self.state['switches']['tv_socket']['state'] == 'on'),
                        f'the TV socket is still off; said {self.said}')
        self.assertTrue(self.wait(lambda: 'हो गया.' in self.said), f'said {self.said}')
        self.wait(lambda: False, seconds=1.5)   # the result reaches language to goal

    def test_2_sort_the_coffee_table_by_asking(self):
        self.said.clear()
        self.say('pick each item on the coffee table and ask me if it is trash')
        for question, answer in (('Is the TV remote trash?', 'no'),
                                 ('Is the paper ball trash?', 'yes'),
                                 ('Is the juice box trash?', 'haan')):
            self.assertTrue(self.wait(lambda: question in self.said), f'said {self.said}')
            self.say(answer)
        objects = lambda: self.state['objects']  # noqa: E731
        self.assertTrue(self.wait(lambda: objects().get('juice_box') == 'dustbin'
                                  and objects().get('paper_ball') == 'dustbin'),
                        f'virtual home {self.state}; said {self.said}')
        self.assertEqual(objects()['tv_remote'], 'coffee_table')
        self.assertTrue(self.wait(lambda: 'Done.' in self.said), f'said {self.said}')
        self.wait(lambda: False, seconds=1.5)

    def test_3_language_knows_what_moved(self):
        self.results.clear()
        self.say('throw the trash in the dustbin')
        self.assertTrue(self.wait(lambda: self.results), 'no language result')
        self.assertEqual(self.results[0]['kind'], 'answer', self.results[0])
        self.assertEqual(self.results[0]['reason'], 'nothing_to_tidy')
