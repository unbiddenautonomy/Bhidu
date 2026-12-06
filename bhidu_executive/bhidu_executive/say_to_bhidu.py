"""
Type a command to the running robot, as if it were said.

    ros2 run bhidu_executive say_to_bhidu "remote laao"

It publishes the text once on /hmi/heard (source: text, confidence 1.0), prints what
Bhidu says back on /hmi/say for a few seconds, and exits.
"""
import argparse
import sys
import time

from bb_interfaces.msg import Heard
import rclpy
from rclpy.node import Node
from std_msgs.msg import String


def main(argv=None):
    parser = argparse.ArgumentParser(description='Type a command to Bhidu.')
    parser.add_argument('text', nargs='+', help='what to say')
    parser.add_argument('--listen', type=float, default=3.0, help='seconds to print replies')
    args = parser.parse_args(rclpy.utilities.remove_ros_args(argv or sys.argv)[1:])
    rclpy.init()
    node = Node('say_to_bhidu')
    node.create_subscription(String, '/hmi/say', lambda msg: print(f'Bhidu: {msg.data}'), 10)
    pub = node.create_publisher(Heard, '/hmi/heard', 10)
    end = time.monotonic() + 3.0
    while pub.get_subscription_count() == 0 and time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.1)
    msg = Heard(text=' '.join(args.text), confidence=1.0, source='text', engine='keyboard')
    msg.stamp = node.get_clock().now().to_msg()
    pub.publish(msg)
    end = time.monotonic() + args.listen
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.1)
    node.destroy_node()
    rclpy.try_shutdown()
    return 0
