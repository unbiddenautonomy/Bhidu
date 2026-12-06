r"""Start the voice node with config/voice.yaml.

To change one setting without editing the file, run the node directly instead:

    ros2 run bhidu_voice voice_node --ros-args \\
        --params-file $(ros2 pkg prefix bhidu_voice)/share/bhidu_voice/config/voice.yaml \\
        -p stt_engine:=whisper -p stt_options:='{"model": "small"}'
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    config = os.path.join(get_package_share_directory('bhidu_voice'), 'config', 'voice.yaml')
    return LaunchDescription([Node(
        package='bhidu_voice', executable='voice_node', name='voice', output='screen',
        parameters=[config])])
