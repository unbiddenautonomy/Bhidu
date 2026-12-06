"""
Launch the mock robot in autonomous mode.

This is BotCore's mock robot with the supervisor started in autonomous mode, plus
the autonomy nodes of this repository: language to goal, which turns what is heard
on /hmi/heard into /plan/run_task goals and /hmi/say replies, and the task executive,
which runs each goal as BotCore skill calls. The mock robot's skills are stubs that
answer UNSUPPORTED, so Bhidu says what it could not do; for tasks that run end to end
with no robot, use bhidu_executive's virtual_home.launch.py.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource


def generate_launch_description():
    mock_robot = os.path.join(
        get_package_share_directory('bb_bringup'), 'launch', 'mock_robot.launch.py')
    executive = os.path.join(get_package_share_directory('bhidu_executive'), 'launch')
    return LaunchDescription([
        # The stubs stand in for every BotCore server except the two Bhidu serves.
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(mock_robot),
            launch_arguments={'control': 'auto',
                              'real_servers': '/hmi/ask_user,/plan/run_task'}.items()),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(executive, 'language.launch.py'))),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(executive, 'task.launch.py'))),
    ])
