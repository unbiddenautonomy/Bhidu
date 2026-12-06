"""Start language to goal: /hmi/heard in, /plan/run_task goals and /hmi/say out."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('world_file', default_value='',
                              description='world snapshot; empty means the bedroom suite'),
        DeclareLaunchArgument('confirm', default_value='',
                              description='risky or always; empty means language.yaml'),
        Node(
            package='bhidu_executive',
            executable='language_node',
            parameters=[{'world_file': LaunchConfiguration('world_file'),
                         'confirm': LaunchConfiguration('confirm')}],
            output='screen',
        ),
    ])
