"""
Launch the mock robot in autonomous mode.

This is BotCore's mock robot with the supervisor started in autonomous mode.
The autonomy nodes of this repository are added here as they are written.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource


def generate_launch_description():
    mock_robot = os.path.join(
        get_package_share_directory('bb_bringup'), 'launch', 'mock_robot.launch.py')
    return LaunchDescription([
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(mock_robot),
            launch_arguments={'control': 'auto'}.items()),
    ])
