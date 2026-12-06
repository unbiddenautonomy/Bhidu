"""
The virtual home as ROS servers: BotCore's skill actions, played out by FakeSkills.

With this node, the task executive and language to goal run end to end with no robot
and no simulator: say "plates le jao" and the thalis end up in the virtual sink. It
serves the same action names as BotCore's skills, so the executive cannot tell the
difference; on the robot this node is simply not started.

The state of the virtual home is published on /virtual_home/state (JSON) after every
call. /hmi/ask_user is not served here: language to goal asks the person.
"""
import json
import os

from bb_interfaces.action import (FindObjects, Give, GoToPlace, OperateFixture, Perform, Pick,
                                  Place, SetHeight, Stow, TrayTransfer, Wipe)
from bb_interfaces.msg import SkillCode
from bhidu_executive.language.lexicon import config_dir, Lexicon
from bhidu_executive.language.world import StaticWorld
from bhidu_executive.tasks.fake_skills import FakeSkills
from bhidu_executive.tasks.skills import call
import rclpy
from rclpy.action import ActionServer
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String
from vision_msgs.msg import Detection3D, ObjectHypothesisWithPose

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)


def skill_call(kind, goal, fake):
    """Turn an action goal into the skill call FakeSkills plays out."""
    if kind is GoToPlace:
        return call('go_to', place=goal.place)
    if kind is Pick:
        return call('pick', object=goal.object_name)
    if kind is Place:
        return call('place', place=goal.place)
    if kind is TrayTransfer:
        if goal.direction == TrayTransfer.Goal.TO_TRAY:
            return call('to_tray', object=goal.object_name or fake.held or '')
        return call('from_tray', object=goal.object_name)
    if kind is Give:
        return call('give', object=goal.object_name)
    if kind is OperateFixture:
        if goal.motion == OperateFixture.Goal.MOTION_PRESS:
            return call('press', switch=goal.fixture_id)
        motion = 'open' if goal.motion == OperateFixture.Goal.MOTION_OPEN else 'close'
        return call('operate', fixture=goal.fixture_id, motion=motion)
    if kind is Wipe:
        return call('wipe', place=goal.place, surface=goal.surface, spill='')
    if kind is Perform:
        return call('perform', routine=goal.routine)
    if kind is Stow:
        return call('arm', preset='stow')
    if kind is SetHeight:
        return call('arm', preset=goal.preset or 'table')
    if kind is FindObjects:
        return call('find', object=goal.query, place='')
    raise ValueError(kind)


SERVERS = (
    (GoToPlace, '/act/go_to_place'), (Pick, '/act/pick'), (Place, '/act/place'),
    (TrayTransfer, '/act/tray_transfer'), (Give, '/act/give'),
    (OperateFixture, '/act/operate_fixture'), (Wipe, '/act/wipe'), (Perform, '/act/perform'),
    (Stow, '/act/stow'), (SetHeight, '/act/set_height'), (FindObjects, '/perceive/find_objects'),
)


class FakeSkillsNode(Node):

    def __init__(self):
        super().__init__('virtual_home')
        folder = self.declare_parameter('config_dir', '').value or config_dir()
        world_file = self.declare_parameter('world_file', '').value or os.path.join(
            folder, 'worlds', 'living_room.yaml')
        start = self.declare_parameter('start_place', 'start').value
        lexicon = Lexicon.load(folder)
        self.fake = FakeSkills(lexicon, StaticWorld.load(world_file), robot_place=start)
        self.state_pub = self.create_publisher(String, '/virtual_home/state', LATCHED)
        self._servers = [ActionServer(self, kind, name, self._executor_for(kind))
                         for kind, name in SERVERS]
        self._publish()
        self.get_logger().info(f'virtual home ready: {world_file}')

    def _executor_for(self, kind):
        def execute(handle):
            outcome = self.fake.call(skill_call(kind, handle.request, self.fake))
            self.get_logger().info(f'{kind.__name__}: {outcome.code} {outcome.detail}')
            result = kind.Result()
            result.code = getattr(SkillCode, outcome.code)
            result.detail = outcome.detail
            if kind is Wipe:
                result.covered = float(outcome.data.get('covered', 0.0))
            if kind is FindObjects:
                for name in sorted(outcome.data.get('found', {})):
                    detection = Detection3D()
                    hypothesis = ObjectHypothesisWithPose()
                    hypothesis.hypothesis.class_id = name
                    hypothesis.hypothesis.score = 1.0
                    detection.results.append(hypothesis)
                    result.detections.detections.append(detection)
            handle.succeed()
            self._publish()
            return result
        return execute

    def _publish(self):
        self.state_pub.publish(String(data=json.dumps(self.fake.state())))


def main():
    rclpy.init()
    node = FakeSkillsNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
