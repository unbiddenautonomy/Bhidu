"""
Skill calls as BotCore actions, for the task executive on the robot.

Each call becomes one action goal (the table in skills.py) and waits for its result.
It is called from the RunTask server's own thread, so the node must spin in a
MultiThreadedExecutor with the clients in a reentrant callback group. A cancel of the
task cancels the skill that is running.

When parts arrive, the servers behind these names change (stub, simulator, robot);
this file does not.
"""
import threading

from bb_interfaces.action import (AskUser, FindObjects, Give, GoToPlace, OperateFixture,
                                  Perform, Pick, Place, SetHeight, Stow, TrayTransfer, Wipe)
from bb_interfaces.msg import SkillCode
from bhidu_executive.tasks import skills as S
from bhidu_executive.tasks.skills import SkillResult
from rclpy.action import ActionClient
from std_msgs.msg import String

CODE_NAMES = {getattr(SkillCode, n): n for n in dir(SkillCode) if n.isupper()}
SERVER_WAIT = 2.0          # seconds to wait for a server before calling it missing
TIMEOUTS = {'go_to': 300.0, 'wipe': 300.0, 'ask': 60.0, 'perform': 120.0}
DEFAULT_TIMEOUT = 120.0

ACTIONS = {
    'go_to': (GoToPlace, '/act/go_to_place'),
    'pick': (Pick, '/act/pick'),
    'place': (Place, '/act/place'),
    'to_tray': (TrayTransfer, '/act/tray_transfer'),
    'from_tray': (TrayTransfer, '/act/tray_transfer'),
    'give': (Give, '/act/give'),
    'press': (OperateFixture, '/act/operate_fixture'),
    'operate': (OperateFixture, '/act/operate_fixture'),
    'wipe': (Wipe, '/act/wipe'),
    'perform': (Perform, '/act/perform'),
    'stow': (Stow, '/act/stow'),
    'set_height': (SetHeight, '/act/set_height'),
    'find': (FindObjects, '/perceive/find_objects'),
    'ask': (AskUser, '/hmi/ask_user'),
}


def goal_for(skill_call, speakable=None):
    """Return (client key, goal message) for a skill call."""
    a = skill_call.args
    skill = skill_call.skill
    if skill == 'go_to':
        return 'go_to', GoToPlace.Goal(place=a['place'])
    if skill == 'pick':
        return 'pick', Pick.Goal(object_name=a['object'])
    if skill == 'place':
        return 'place', Place.Goal(place=a['place'])
    if skill in ('to_tray', 'from_tray'):
        direction = TrayTransfer.Goal.TO_TRAY if skill == 'to_tray' \
            else TrayTransfer.Goal.FROM_TRAY
        # on_tray: a thing whose name isn't known; an empty name takes what is there.
        name = '' if a['object'] == 'on_tray' else a['object']
        return skill, TrayTransfer.Goal(direction=direction, object_name=name)
    if skill == 'give':
        return 'give', Give.Goal(object_name=a.get('object', ''))
    if skill == 'press':
        return 'press', OperateFixture.Goal(fixture_id=a['switch'],
                                            motion=OperateFixture.Goal.MOTION_PRESS)
    if skill == 'operate':
        motion = OperateFixture.Goal.MOTION_OPEN if a['motion'] == 'open' \
            else OperateFixture.Goal.MOTION_CLOSE
        return 'operate', OperateFixture.Goal(fixture_id=a['fixture'], motion=motion)
    if skill == 'wipe':
        goal = Wipe.Goal(place=a['place'], surface=a['surface'])
        return 'wipe', goal   # empty area: the server wipes the place's spill
    if skill == 'perform':
        return 'perform', Perform.Goal(routine=a['routine'])
    if skill == 'arm':
        if a['preset'] == 'stow':
            return 'stow', Stow.Goal()
        return 'set_height', SetHeight.Goal(preset=a['preset'])
    if skill == 'find':
        return 'find', FindObjects.Goal(query=a.get('object', ''),
                                        camera=FindObjects.Goal.CAMERA_HEAD)
    if skill == 'ask':
        question = speakable(a['question']) if speakable else a['question']
        return 'ask', AskUser.Goal(question=question, choices=list(a['choices']))
    raise ValueError(f'no action for skill {skill}')


class RosSkills:

    def __init__(self, node, lexicon, callback_group=None, say_topic='/hmi/say',
                 robot_place=None):
        self.node = node
        self.lex = lexicon
        self.robot_place = robot_place or (lambda: None)
        self.clients = {key: ActionClient(node, action, name, callback_group=callback_group)
                        for key, (action, name) in ACTIONS.items()}
        self.say_pub = node.create_publisher(String, say_topic, 10)
        self.cancelled = threading.Event()

    def call(self, skill_call):
        if skill_call.skill == 'say':
            text = self.lex.speakable(skill_call.args['text'], skill_call.args.get('lang', 'en'))
            self.say_pub.publish(String(data=text))
            return SkillResult()
        lang = skill_call.args.get('lang', 'en')
        key, goal = goal_for(skill_call, lambda t: self.lex.speakable(t, lang))
        result = self._run(key, goal, TIMEOUTS.get(skill_call.skill, DEFAULT_TIMEOUT))
        if result.ok and skill_call.skill == 'wipe':
            result.data['covered'] = float(self._last.covered)
        elif result.ok and skill_call.skill == 'ask':
            result.data['choice'] = int(self._last.choice)
        elif result.ok and skill_call.skill == 'find':
            # Detections in view are at the place the base is parked by.
            where = skill_call.args.get('place') or self.robot_place()
            names = [h.hypothesis.class_id for d in self._last.detections.detections
                     for h in d.results[:1]]
            wanted = skill_call.args.get('object')
            result.data['found'] = {n: where for n in names if where and (
                not wanted or n == wanted)}
            if wanted and wanted not in result.data['found']:
                result.code = S.NOT_FOUND
        return result

    def _run(self, key, goal, timeout):
        self._last = None
        client = self.clients[key]
        if not client.wait_for_server(timeout_sec=SERVER_WAIT):
            return SkillResult(S.UNSUPPORTED, f'{key}: no server')
        done = threading.Event()
        box = {}

        def on_result(future):
            box['result'] = future.result()
            done.set()

        def on_goal(future):
            handle = future.result()
            box['handle'] = handle
            if not handle.accepted:
                done.set()
                return
            handle.get_result_async().add_done_callback(on_result)

        client.send_goal_async(goal).add_done_callback(on_goal)
        waited = 0.0
        while not done.wait(0.1):
            waited += 0.1
            if self.cancelled.is_set() or waited > timeout:
                handle = box.get('handle')
                if handle is not None and handle.accepted:
                    handle.cancel_goal_async()
                return SkillResult(S.PREEMPTED if self.cancelled.is_set() else S.TIMEOUT,
                                   f'{key}: stopped waiting')
        if 'result' not in box:
            return SkillResult(S.BLOCKED, f'{key}: goal refused')
        self._last = box['result'].result
        code = CODE_NAMES.get(self._last.code, S.FAULT)
        return SkillResult(code, self._last.detail)
