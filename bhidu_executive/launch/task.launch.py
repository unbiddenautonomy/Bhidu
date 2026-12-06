"""Start the task executive: /plan/run_task goals in, BotCore skill actions out."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('world_file', default_value='',
                              description='world snapshot; empty means the bedroom suite'),
        Node(
            package='bhidu_executive',
            executable='task_node',
            parameters=[{'world_file': LaunchConfiguration('world_file')}],
            output='screen',
        ),
    ])
