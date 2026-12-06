"""
Try Bhidu with no robot: language to goal, the task executive and the virtual home.

    ros2 launch bhidu_executive virtual_home.launch.py
    ros2 run bhidu_executive say_to_bhidu "plates le jao"
    ros2 topic echo /virtual_home/state

The virtual home (fake_skills_node) serves BotCore's skill actions and moves things in
its own copy of the home, BotCore's DEMO living room unless world_file says otherwise.
Bhidu's questions while it works ("Is the paper ball trash?") are answered with
say_to_bhidu too.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    default_world = os.path.join(get_package_share_directory('bhidu_executive'), 'config',
                                 'worlds', 'living_room.yaml')
    world = LaunchConfiguration('world_file')
    return LaunchDescription([
        DeclareLaunchArgument('world_file', default_value=default_world,
                              description='world snapshot for all three nodes'),
        Node(package='bhidu_executive', executable='fake_skills_node', output='screen',
             parameters=[{'world_file': world}]),
        Node(package='bhidu_executive', executable='task_node', output='screen',
             parameters=[{'world_file': world}]),
        Node(package='bhidu_executive', executable='language_node', output='screen',
             parameters=[{'world_file': world}]),
    ])
