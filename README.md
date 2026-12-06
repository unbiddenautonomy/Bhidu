# Bhidu

Autonomous mode for the Bhidu home robot, on top of [BotCore](https://github.com/unbiddenautonomy/botcore). BotCore drives the robot by glove; this repository adds voice, the task executive, learned skills and GPU perception.

It builds in the same ROS 2 Jazzy workspace as BotCore. `botcore.repos` names the BotCore revision it builds against: `main` during a stage, a tag at each stage gate.

## Layout

| Package | Holds | State |
|---|---|---|
| `bhidu_bringup` | Launch files that add autonomous mode | Mock robot in autonomous mode |
| `bhidu_executive` | Language to goal, task executive | Language to goal for typed and spoken commands; the executive is still a stub |
| `bhidu_voice` | Voice pipeline: speech to text, text to speech, stop words | Speech baseline |
| `bhidu_learned_skills` | Learned skill server and its monitor | Empty |
| `bhidu_perception_gpu` | GPU perception plugins | Empty |

Each empty package has a README with the contract it must meet. Every name and type is in BotCore's [docs/contracts.md](https://github.com/unbiddenautonomy/botcore/blob/main/docs/contracts.md).

## Build and test

```bash
mkdir -p ~/bhidu_ws/src && cd ~/bhidu_ws
git clone https://github.com/unbiddenautonomy/bhidu src/bhidu
vcs import src < src/bhidu/botcore.repos
rosdep install --from-paths src --ignore-src -y
colcon build --symlink-install
source install/setup.bash
colcon test --executor sequential --packages-select-regex 'bhidu_.*' && colcon test-result --verbose
```

## Run the mock robot in autonomous mode

```bash
ros2 launch bhidu_bringup mock_robot_auto.launch.py
ros2 run bhidu_executive say_to_bhidu "fridge se thanda paani laao"   # in a second terminal
```

## CI

One workflow, on Ubuntu runners only, builds this repository with BotCore and launches the mock robot in autonomous mode on each pull request.
