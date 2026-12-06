"""
Language to goal on the robot.

It reads what people say or type on /hmi/heard (bb_interfaces/Heard), answers on
/hmi/say (Hindi in Devanagari, for the Hindi voice), and sends each task as one goal
on /plan/run_task. "Ruko" and the other
pause words switch the supervisor to manual, which stops all motion; "chalo" switches
back to autonomous, and "rehne do" cancels the running task. While Bhidu waits for
an answer to a question, the next thing heard is read as the answer, until
question_timeout runs out.

Every result is also published on /plan/language_result as JSON, for logs, the phone
page and tests. The household knowledge is in config/; world_file is a snapshot of
where things are until world memory publishes on /perceive/objects, and the task
executive's /plan/belief keeps it up to date as things are moved.

It also serves /hmi/ask_user for the task executive, which asks while it works ("Is
the paper ball trash?"): the question is spoken and the next thing heard that matches
a choice ("haan", "no", "the second") is the answer. Anything else is a new command.
"""
import json
import os
import threading
import time

from bb_interfaces.action import AskUser, RunTask
from bb_interfaces.msg import Heard, Mode, SkillCode, TrayState
from bb_interfaces.srv import SetControlMode
from bhidu_executive.language import results as R
from bhidu_executive.language.dialogue import LanguageToGoal
from bhidu_executive.language.lexicon import config_dir, Lexicon
from bhidu_executive.language.text import fold_phrase, tokens
from bhidu_executive.language.world import StaticWorld
import rclpy
from rclpy.action import ActionClient, ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import BatteryState
from std_msgs.msg import String

TRAY_EMPTY_KG = 0.02   # tray load below this reads as empty
LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
CODE_NAMES = {getattr(SkillCode, n): n for n in dir(SkillCode) if n.isupper()}


class LanguageNode(Node):

    def __init__(self):
        super().__init__('language_to_goal')
        folder = self.declare_parameter('config_dir', '').value or config_dir()
        world_file = self.declare_parameter('world_file', '').value or os.path.join(
            folder, 'worlds', 'bedroom_suite.yaml')
        confirm = self.declare_parameter('confirm', '').value
        self.question_timeout = self.declare_parameter('question_timeout', 10.0).value
        self.task_question_timeout = self.declare_parameter('task_question_timeout', 30.0).value
        settings = {'confirm': confirm} if confirm else {}
        self.world = StaticWorld.load(world_file)
        self.talk = LanguageToGoal(Lexicon.load(folder, **settings), self.world)
        self._lock = threading.Lock()
        self._asked_at = None
        self._task = None          # the running RunTask goal handle
        self._task_question = None  # the task executive's open question

        self.say_pub = self.create_publisher(String, '/hmi/say', 10)
        self.result_pub = self.create_publisher(String, '/plan/language_result', 10)
        self.create_subscription(Heard, '/hmi/heard', self._on_heard, 10)
        self.create_subscription(BatteryState, '/sense/battery', self._on_battery, 10)
        self.create_subscription(TrayState, '/sense/tray', self._on_tray, 10)
        self.create_subscription(String, '/plan/belief', self._on_belief, LATCHED)
        self.ask_server = ActionServer(
            self, AskUser, '/hmi/ask_user', execute_callback=self._ask,
            cancel_callback=lambda handle: CancelResponse.ACCEPT,
            callback_group=ReentrantCallbackGroup())
        self.run_task = ActionClient(self, RunTask, '/plan/run_task')
        self.set_mode = self.create_client(SetControlMode, '/plan/set_control_mode')
        self.create_timer(0.5, self._check_timeout)
        self.get_logger().info(f'language to goal ready; world snapshot {world_file}')

    # ----- inputs -----

    def _on_heard(self, msg):
        text = msg.text.strip()
        if not text:
            return
        if self._answer_task_question(text):
            return
        try:
            with self._lock:
                result = self.talk.handle(text, msg.confidence or 1.0, msg.lang)
        except Exception as error:  # a bug in one command must not stop the node
            self.get_logger().error(f'could not handle "{text}": {error!r}')
            lang = 'hi' if msg.lang in ('hi', 'hinglish') else 'en'
            self._say_phrase('say_another_way', lang)
            return
        self.get_logger().info(f'heard "{text}" ({msg.source}): {result.kind}')
        self._act(result, text)

    def _on_battery(self, msg):
        if msg.percentage == msg.percentage:  # not NaN
            self.world.battery_percent = float(msg.percentage) * 100.0

    def _on_tray(self, msg):
        if not msg.valid:
            return
        loaded = msg.mass_kg > TRAY_EMPTY_KG
        if not loaded:
            self.world.tray_objects = []
        elif not self.world.tray_objects:
            self.world.tray_objects = ['unknown']

    def _on_belief(self, msg):
        """Take what the task executive believes about the home after a task."""
        try:
            belief = json.loads(msg.data)
        except ValueError:
            return
        places = self.talk.lex.places
        with self._lock:
            self.world.locations = {o: p for o, p in (belief.get('objects') or {}).items()
                                    if p in places}
            self.world.held_object = belief.get('held')
            self.world.tray_objects = list(belief.get('tray') or [])
            self.world.switches = dict(belief.get('switches') or {})
            self.world.spills = dict(belief.get('spills') or {})

    # ----- the task executive's questions -----

    def _ask(self, handle):
        request = handle.request
        pending = {'choices': list(request.choices), 'choice': -1, 'event': threading.Event()}
        self._task_question = pending
        self._say(request.question)
        end = time.monotonic() + (request.timeout_s or self.task_question_timeout)
        while not pending['event'].wait(0.1):
            if handle.is_cancel_requested or time.monotonic() > end:
                break
        if self._task_question is pending:
            self._task_question = None
        result = AskUser.Result(choice=pending['choice'])
        if handle.is_cancel_requested:
            result.code = SkillCode.PREEMPTED
            handle.canceled()
            return result
        result.code = SkillCode.SUCCESS if pending['choice'] >= 0 else SkillCode.TIMEOUT
        result.detail = 'answered' if pending['choice'] >= 0 else 'no answer'
        handle.succeed()
        return result

    def _answer_task_question(self, text):
        """Answer the executive's open question when the words match a choice."""
        pending = self._task_question
        if pending is None:
            return False
        choice = self.choice_for(self.talk.lex, text, pending['choices'])
        if choice is None:
            return False
        self.get_logger().info(f'heard "{text}": answer {choice} to the task question')
        pending['choice'] = choice
        self._task_question = None
        pending['event'].set()
        return True

    @staticmethod
    def choice_for(lex, text, choices):
        """Return the index of the choice the words pick, or None."""
        words = tokens(text)
        meanings = lex.answer_meanings(words)
        for kind, value in meanings:
            if kind == 'ordinal' and value < len(choices):
                return value
            for i, label in enumerate(choices):
                if kind in {k for k, _ in lex.answer_meanings(tokens(label))}:
                    return i
        said = ' '.join(fold_phrase(text))
        for i, label in enumerate(choices):
            if label and ' '.join(fold_phrase(label)) in said:
                return i
        return None

    def _check_timeout(self):
        if self._asked_at is None or time.monotonic() - self._asked_at < self.question_timeout:
            return
        self._asked_at = None
        with self._lock:
            result = self.talk.timeout()
        if result is not None:
            self._act(result, '')

    # ----- outputs -----

    def _act(self, result, text):
        self._say(result.speak or result.say)
        report = result.to_dict()
        report['heard'] = text
        self.result_pub.publish(String(data=json.dumps(report, ensure_ascii=False)))
        self._asked_at = time.monotonic() if result.kind == R.QUESTION else None
        if result.kind == R.GOAL:
            self._send(result)
        elif result.kind == R.CONTROL:
            self._control(result.control)

    def _say(self, text):
        if text:
            self.say_pub.publish(String(data=text))

    def _say_phrase(self, key, lang):
        lex = self.talk.lex
        self._say(lex.speakable(lex.phrase(key, lang), lang))

    def _send(self, result):
        if result.replace:
            self._cancel()
        if not self.run_task.wait_for_server(timeout_sec=2.0):
            self.get_logger().error('/plan/run_task has no server')
            self._say_phrase('cant_perform', result.lang)
            return
        goal = RunTask.Goal(goal_json=json.dumps(result.goal, ensure_ascii=False))
        self.world.busy_with = result.say
        future = self.run_task.send_goal_async(goal)
        future.add_done_callback(lambda f: self._accepted(f, result.lang))

    def _accepted(self, future, lang):
        handle = future.result()
        if not handle.accepted:
            self.world.busy_with = None
            self.get_logger().warning('the task executive refused the goal')
            return
        self._task = handle
        handle.get_result_async().add_done_callback(lambda f: self._finished(f, handle, lang))

    def _finished(self, future, handle, lang):
        if self._task is handle:
            self._task = None
            self.world.busy_with = None
        result = future.result().result
        name = CODE_NAMES.get(result.code, str(result.code))
        if result.code == SkillCode.SUCCESS:
            self.get_logger().info(f'task done: {result.detail}')
        elif result.code != SkillCode.PREEMPTED:
            self.get_logger().warning(f'task ended {name}: {result.detail}')
            if result.detail.startswith('stub:'):   # no executive yet; it speaks for itself
                self._say_phrase('cant_perform', lang)

    def _control(self, action):
        if action == 'cancel':
            self._cancel()
            return
        control = Mode.CONTROL_MANUAL if action == 'pause' else Mode.CONTROL_AUTO
        if not self.set_mode.service_is_ready():
            self.get_logger().error('/plan/set_control_mode is not available')
            return
        self.set_mode.call_async(SetControlMode.Request(control=control, source='voice'))

    def _cancel(self):
        if self._task is not None:
            self._task.cancel_goal_async()
            self._task = None
            self.world.busy_with = None


def main():
    rclpy.init()
    node = LanguageNode()
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
