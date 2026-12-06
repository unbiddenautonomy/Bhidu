"""
The task executive on the robot: /plan/run_task goals in, skill actions out.

Each goal is a task goal (config/task_schema.json) from language to goal. It is
checked against the lexicon, then run step by step by the executor, with BotCore's
skills behind RosSkills. One task runs at a time; a new goal waits for the running one
to finish or be cancelled (language to goal cancels first when it replaces a task).

What the executive believes about the home is published on /plan/belief (JSON) after
every task, so language to goal knows what moved. world_file is the snapshot it starts
from until world memory publishes.
"""
import json
import os
import threading

from bb_interfaces.action import RunTask
from bb_interfaces.msg import SkillCode
from bhidu_executive.language.goal import GoalChecker
from bhidu_executive.language.lexicon import config_dir, Lexicon
from bhidu_executive.language.world import StaticWorld
from bhidu_executive.tasks import skills as S
from bhidu_executive.tasks.belief import Belief
from bhidu_executive.tasks.executor import Executor
from bhidu_executive.tasks.ros_skills import RosSkills
import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)


class TaskNode(Node):

    def __init__(self):
        super().__init__('task_executive')
        folder = self.declare_parameter('config_dir', '').value or config_dir()
        world_file = self.declare_parameter('world_file', '').value or os.path.join(
            folder, 'worlds', 'bedroom_suite.yaml')
        start = self.declare_parameter('start_place', '').value or None
        self.lex = Lexicon.load(folder)
        self.checker = GoalChecker(self.lex)
        self.belief = Belief.from_world(StaticWorld.load(world_file), start)
        self._one_at_a_time = threading.Lock()
        group = ReentrantCallbackGroup()
        self.skills = RosSkills(self, self.lex, group,
                                robot_place=lambda: self.belief.robot_place)
        self.belief_pub = self.create_publisher(String, '/plan/belief', LATCHED)
        self.server = ActionServer(
            self, RunTask, '/plan/run_task', execute_callback=self._execute,
            goal_callback=lambda goal: GoalResponse.ACCEPT,
            cancel_callback=lambda handle: CancelResponse.ACCEPT, callback_group=group)
        self._publish_belief()
        self.get_logger().info(f'task executive ready; world snapshot {world_file}')

    def _execute(self, handle):
        result = RunTask.Result()
        try:
            goal = json.loads(handle.request.goal_json)
            problems = self.checker.problems(goal)
        except (ValueError, TypeError) as error:
            problems = [f'not JSON: {error}']
        if problems:
            self.get_logger().error(f'refused task goal: {problems}')
            result.code, result.detail = SkillCode.UNSUPPORTED, '; '.join(problems)
            handle.abort()
            return result
        with self._one_at_a_time:
            self.skills.cancelled.clear()

            def cancelled():
                if handle.is_cancel_requested:
                    self.skills.cancelled.set()
                return handle.is_cancel_requested

            def feedback(phase, progress):
                handle.publish_feedback(RunTask.Feedback(phase=phase, progress=progress))

            self.get_logger().info(f'task: {goal.get("utterance", "")} {goal["steps"]}')
            report = Executor(self.skills, self.lex, self.belief, cancelled, feedback).run(goal)
            self._publish_belief()
        result.code = getattr(SkillCode, report.code, SkillCode.FAULT)
        result.detail, result.steps_done = report.detail, report.steps_done
        self.get_logger().info(f'task ended {report.code}: {report.detail}')
        if report.code == S.SUCCESS:
            handle.succeed()
        elif report.code == S.PREEMPTED and handle.is_cancel_requested:
            handle.canceled()
        else:
            handle.abort()
        return result

    def _publish_belief(self):
        self.belief_pub.publish(String(data=json.dumps(self.belief.to_dict())))


def main():
    rclpy.init()
    node = TaskNode()
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
