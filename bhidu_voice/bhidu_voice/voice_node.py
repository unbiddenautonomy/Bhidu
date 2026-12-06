"""The voice node: microphone or wav files in, transcripts out on /hmi/heard; /hmi/say spoken.

Engines and devices come from parameters, so the same node runs in CI (wav files in, wav
files out, scripted or real engines), on a laptop microphone, and on the ReSpeaker.

Topics
  out /hmi/heard      bb_interfaces/Heard  every transcript, spoken or typed
                      (std_msgs/String JSON on /hmi/heard_text until BotCore has Heard)
  out /hmi/stop_word  std_msgs/String      the stop word heard; never reaches /hmi/heard
  in  /hmi/say        std_msgs/String      text to speak; Devanagari goes to the Hindi voice
  in  /hmi/type       std_msgs/String      typed text, published on /hmi/heard as source "text"
"""

import json
import queue
import threading
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

from .devices import AlsaSink, AlsaSource, WavDirSink, WavFileSource
from .engines import make_stt, make_tts
from .pipeline import VoicePipeline
from .spotter import KeywordSpotter
from .translit import has_devanagari
from .vad import Endpointer, make_gate

try:
    from bb_interfaces.msg import Heard
except ImportError:  # BotCore before the Heard message
    Heard = None


class NullSink:

    def play(self, audio):
        return None

    def stop(self):
        pass


class VoiceNode(Node):

    def __init__(self):
        super().__init__('voice')
        p = self.declare_parameter
        stt = p('stt_engine', 'vosk').value
        stt_opts = json.loads(p('stt_options', '{}').value or '{}')
        tts = p('tts_engine', 'piper').value
        tts_opts = json.loads(p('tts_options', '{}').value or '{}')
        self.input = p('input', 'mic').value  # mic | files | none
        files = list(p('input_files', ['']).value)
        self.input_delay = p('input_start_delay', 0.0).value  # s, lets tests subscribe first
        mic_device = p('mic_device', '').value
        speaker = p('speaker', 'alsa').value  # alsa | wav_dir | none
        speaker_device = p('speaker_device', '').value
        wav_dir = p('wav_dir', '/tmp/bhidu_voice_say').value
        vad = p('vad', 'auto').value  # auto | silero | energy
        stop_words = p('stop_words', True).value
        min_conf = p('min_confidence', 0.3).value

        sink = {'alsa': lambda: AlsaSink(speaker_device), 'wav_dir': lambda: WavDirSink(wav_dir),
                'none': NullSink}[speaker]()
        spotters = []
        if stop_words and self.input != 'none':
            spotters = self._make_stop_spotters()
        self.pipeline = VoicePipeline(
            make_stt(stt, stt_opts), make_tts(tts, tts_opts), sink,
            Endpointer(make_gate(vad)), spotters, self._publish_heard, self._publish_stop,
            min_confidence=min_conf)
        self.get_logger().info('speech to text: %s, text to speech: %s, input: %s, speaker: %s'
                               % (stt, tts, self.input, speaker))

        if Heard is not None:
            self.heard_pub = self.create_publisher(Heard, '/hmi/heard', 10)
        else:
            self.get_logger().warn('bb_interfaces has no Heard yet: publishing JSON on '
                                   '/hmi/heard_text')
            self.heard_pub = self.create_publisher(String, '/hmi/heard_text', 10)
        self.stop_pub = self.create_publisher(String, '/hmi/stop_word', 10)
        self.create_subscription(String, '/hmi/say', self._on_say, 10)
        self.create_subscription(String, '/hmi/type', self._on_type, 10)

        self.say_queue = queue.Queue()
        threading.Thread(target=self._speaker_loop, daemon=True).start()
        if self.input == 'mic':
            self.source = AlsaSource(mic_device)
        elif self.input == 'files':
            self.source = WavFileSource([f for f in files if f])
        else:
            self.source = None
        if self.source is not None:
            threading.Thread(target=self._listen_loop, daemon=True).start()

    def _make_stop_spotters(self):
        try:
            from . import models
            return [KeywordSpotter(['stop'], models.VOSK_MODELS['en']),
                    KeywordSpotter(['ruko', 'bas'], models.VOSK_MODELS['hi'],
                                   spellings={'ruko': ['रुको'], 'bas': ['बस']})]
        except Exception as e:  # no Vosk or no model: run without, and say so
            self.get_logger().warn('no stop-word spotter: %s' % e)
            return []

    def _listen_loop(self):
        time.sleep(self.input_delay)
        for frame in self.source.frames():
            if not rclpy.ok():
                return
            self.pipeline.feed(frame)
        self.get_logger().info('input finished')

    def _speaker_loop(self):
        while True:
            text = self.say_queue.get()
            try:
                self.pipeline.say(text, 'hi' if has_devanagari(text) else 'en')
            except Exception as e:
                self.get_logger().error('could not speak %r: %s' % (text, e))

    def _on_say(self, msg):
        self.say_queue.put(msg.data)

    def _on_type(self, msg):
        self.pipeline.hear_text(msg.data, source='text')

    def _publish_heard(self, t):
        source = t.extra.get('source', 'mic')
        self.get_logger().info('heard %r (%s, %.2f, %s)' % (t.text, t.lang, t.confidence,
                                                            t.engine))
        if Heard is not None:
            m = Heard()
            m.stamp = self.get_clock().now().to_msg()
            m.text, m.confidence, m.lang = t.text, float(t.confidence), t.lang
            m.source, m.engine = source, t.engine
        else:
            m = String(data=json.dumps({
                'text': t.text, 'confidence': t.confidence, 'lang': t.lang,
                'source': source, 'engine': t.engine}, ensure_ascii=False))
        self.heard_pub.publish(m)

    def _publish_stop(self, word):
        self.stop_pub.publish(String(data=word))


def main(args=None):
    rclpy.init(args=args)
    node = VoiceNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
