"""
The language node end to end: Heard in, a RunTask goal and spoken replies out.

BotCore's stub servers stand in for the task executive, so every goal comes back
UNSUPPORTED and Bhidu says it can't do that yet. The test checks what is published,
the question and answer, and that an unanswered question times out.
"""
import json
import time
import unittest

from bb_interfaces.msg import Heard
from launch import LaunchDescription
from launch_ros.actions import Node
import launch_testing.actions
import pytest
import rclpy
from std_msgs.msg import String


@pytest.mark.launch_test
def generate_test_description():
    return LaunchDescription([
        Node(package='bb_testing', executable='stub_servers', output='screen',
             parameters=[{'skip': ['/hmi/ask_user']}]),
        Node(package='bhidu_executive', executable='language_node', output='screen',
             parameters=[{'question_timeout': 2.0}]),
        launch_testing.actions.ReadyToTest(),
    ])


class TestLanguageNode(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        rclpy.init()
        cls.node = rclpy.create_node('test_language_node')
        cls.said, cls.results = [], []
        cls.node.create_subscription(String, '/hmi/say', lambda m: cls.said.append(m.data), 10)
        cls.node.create_subscription(
            String, '/plan/language_result', lambda m: cls.results.append(json.loads(m.data)),
            10)
        cls.heard = cls.node.create_publisher(Heard, '/hmi/heard', 10)
        end = time.monotonic() + 30.0
        while cls.heard.get_subscription_count() == 0 and time.monotonic() < end:
            rclpy.spin_once(cls.node, timeout_sec=0.1)
        assert cls.heard.get_subscription_count() > 0, 'the language node did not start'

    @classmethod
    def tearDownClass(cls):
        cls.node.destroy_node()
        rclpy.shutdown()

    def setUp(self):
        self.said.clear()
        self.results.clear()

    def say(self, text):
        self.heard.publish(Heard(text=text, confidence=1.0, source='text', engine='test'))

    def wait(self, until, seconds=10.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(self.node, timeout_sec=0.05)
            if until():
                return True
        return False

    def test_1_a_command_becomes_a_goal_and_a_reply(self):
        self.say('charge pe jao')
        self.assertTrue(self.wait(lambda: self.results), 'no language result')
        result = self.results[0]
        self.assertEqual(result['kind'], 'goal')
        self.assertEqual(result['goal']['steps'], [{'intent': 'dock'}])
        self.assertEqual(result['heard'], 'charge pe jao')
        self.assertTrue(self.wait(lambda: len(self.said) >= 2), f'said only {self.said}')
        self.assertEqual(result['say'], 'Theek hai, charge hone jaata hoon.')
        # Hindi is spoken in Devanagari, for the Hindi voice.
        self.assertEqual(self.said[0], 'ठीक है, चार्ज होने जाता हूँ.')
        # The stub executive answers UNSUPPORTED, and Bhidu says so.
        self.assertEqual(self.said[1], 'मैं अभी ये नहीं कर सकता.')

    def test_2_a_question_and_its_answer(self):
        self.say('bring me the remote')
        self.assertTrue(self.wait(lambda: self.results))
        self.assertEqual(self.results[0]['kind'], 'question')
        self.assertEqual(self.results[0]['choices'], ['the TV remote', 'the AC remote'])
        self.say('the TV one')
        self.assertTrue(self.wait(lambda: len(self.results) >= 2))
        self.assertEqual(self.results[1]['goal']['steps'], [
            {'intent': 'fetch', 'objects': ['tv_remote'], 'to': {'person': 'nachi'}}])

    def test_3_refusals_and_pause_are_spoken(self):
        self.say('chaku laao')
        self.assertTrue(self.wait(lambda: self.results))
        self.assertEqual(self.results[0]['kind'], 'refusal')
        self.assertIn('chaaku', self.results[0]['say'])
        self.assertIn('चाकू', self.said[0])
        self.say('ruko')
        self.assertTrue(self.wait(lambda: len(self.results) >= 2))
        self.assertEqual(self.results[1]['control'], 'pause')

    def test_4_an_unanswered_question_times_out(self):
        self.say('remote laao')
        self.assertTrue(self.wait(lambda: self.results))
        self.assertTrue(self.wait(lambda: len(self.results) >= 2, seconds=6.0),
                        'the question did not time out')
        self.assertEqual(self.results[1]['reason'], 'timeout')
