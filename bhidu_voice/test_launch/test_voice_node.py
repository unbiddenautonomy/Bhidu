"""
The voice node must publish what it hears and speak what it is told.

Runs with the scripted recogniser and the tone voice, so it needs no model: a wav file
goes in, a transcript comes out on /hmi/heard, and /hmi/say writes a reply wav.
"""
import json
import os
import tempfile
import time
import unittest

from launch import LaunchDescription
import launch_ros.actions
import launch_testing
import launch_testing.actions
import numpy as np
import pytest
import rclpy
from std_msgs.msg import String

try:
    from bb_interfaces.msg import Heard
except ImportError:
    Heard = None

TMP = tempfile.mkdtemp(prefix='bhidu_voice_test_')
WAV = os.path.join(TMP, 'command.wav')
SAY_DIR = os.path.join(TMP, 'say')


def write_tone(path, seconds=0.8, rate=16000):
    import wave
    t = np.arange(int(seconds * rate)) / float(rate)
    pcm = (0.3 * np.sin(2 * np.pi * 300 * t) * 32767).astype('<i2').tobytes()
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


@pytest.mark.launch_test
def generate_test_description():
    write_tone(WAV)
    node = launch_ros.actions.Node(
        package='bhidu_voice', executable='voice_node', name='voice', output='screen',
        parameters=[{
            'stt_engine': 'scripted',
            'stt_options': json.dumps({'text': 'remote laao', 'lang': 'hinglish'}),
            'tts_engine': 'tone', 'input': 'files', 'input_files': [WAV],
            'input_start_delay': 3.0, 'speaker': 'wav_dir', 'wav_dir': SAY_DIR,
            'vad': 'energy', 'stop_words': False}])
    return LaunchDescription([node, launch_testing.actions.ReadyToTest()])


class TestVoiceNode(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        rclpy.init()
        cls.node = rclpy.create_node('test_voice_node')
        cls.heard = []
        if Heard is not None:
            cls.node.create_subscription(
                Heard, '/hmi/heard',
                lambda m: cls.heard.append({'text': m.text, 'lang': m.lang, 'source': m.source,
                                            'confidence': m.confidence}), 10)
        else:
            cls.node.create_subscription(
                String, '/hmi/heard_text', lambda m: cls.heard.append(json.loads(m.data)), 10)
        cls.say = cls.node.create_publisher(String, '/hmi/say', 10)
        cls.type = cls.node.create_publisher(String, '/hmi/type', 10)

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

    def test_1_publishes_what_it_hears_in_a_wav_file(self):
        self.assertTrue(self.spin_until(lambda: self.heard, 30.0), 'nothing heard')
        h = self.heard[0]
        self.assertEqual((h['text'], h['lang'], h['source']), ('remote laao', 'hinglish', 'mic'))

    def test_2_speaks_what_arrives_on_say(self):
        path = os.path.join(SAY_DIR, 'say_001.wav')
        ok = self.spin_until(lambda: (self.say.publish(String(data='Bringing the TV remote.'))
                                      or os.path.exists(path)), 15.0)
        self.assertTrue(ok, 'no reply was spoken')

    def test_3_typed_text_joins_with_full_confidence(self):
        n = len(self.heard)
        ok = self.spin_until(lambda: (self.type.publish(String(data='idhar aao'))
                                      or len(self.heard) > n), 10.0)
        self.assertTrue(ok, 'typed text was not published')
        h = self.heard[n]
        self.assertEqual((h['text'], h['source'], h['confidence']), ('idhar aao', 'text', 1.0))


@launch_testing.post_shutdown_test()
class TestVoiceNodeShutdown(unittest.TestCase):

    def test_exit_code(self, proc_info):
        launch_testing.asserts.assertExitCodes(proc_info, allowable_exit_codes=[0, -2, -15])
