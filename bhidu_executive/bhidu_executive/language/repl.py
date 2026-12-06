"""
Type commands and see what Bhidu would do, with no robot and no ROS.

    python3 -m bhidu_executive.language.repl
    python3 -m bhidu_executive.language.repl "remote laao" "TV wala"
    python3 -m bhidu_executive.language.repl --home living_room --run "plates le jao"

Each line is one thing said. Bhidu's reply is printed, then the task goal, if any.
With --run, each goal is carried out in a virtual home (tasks/fake_skills.py) and the
skill calls are printed; the home keeps what moved for the next line. A question Bhidu
asks while it works ("Is the paper ball trash?") is answered with --answer yes or no.
"""
import argparse
import json
import os
import sys

from bhidu_executive.language.dialogue import LanguageToGoal
from bhidu_executive.language.lexicon import config_dir


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('lines', nargs='*', help='commands; none means read them from stdin')
    parser.add_argument('--world', help='a world snapshot file (default: the bedroom suite)')
    parser.add_argument('--home', help='a snapshot in config/worlds, such as living_room')
    parser.add_argument('--confirm', choices=['risky', 'always'], help='override language.yaml')
    parser.add_argument('--run', action='store_true', help='carry out goals in a virtual home')
    parser.add_argument('--answer', choices=['yes', 'no'], default='no',
                        help='the answer to every question asked while working')
    args = parser.parse_args(argv)
    settings = {'confirm': args.confirm} if args.confirm else {}
    world_file = args.world or (os.path.join(config_dir(), 'worlds', f'{args.home}.yaml')
                                if args.home else None)
    talk = LanguageToGoal.from_config(world_file=world_file, **settings)
    home = VirtualHome(talk, args.answer) if args.run else None
    lines = args.lines or (line.strip() for line in sys.stdin)
    interactive = not args.lines and sys.stdin.isatty()
    if interactive:
        print('Type a command, or Ctrl-D to stop.')
    for line in lines:
        if not line:
            continue
        if not interactive:
            print(f'> {line}')
        result = talk.handle(line)
        print(f'Bhidu ({result.kind}): {result.say}')
        if result.question is not None and result.question.choices:
            print(f'  choices: {result.question.choices}')
        if result.goal is not None:
            print('  goal: ' + json.dumps(result.goal['steps'], ensure_ascii=False))
            if home is not None:
                home.run(result.goal)
    return 0


class VirtualHome:
    """Carry out goals with FakeSkills, and tell language to goal what moved."""

    def __init__(self, talk, answer):
        from bhidu_executive.tasks.belief import Belief
        from bhidu_executive.tasks.fake_skills import FakeSkills
        self.talk = talk
        self.fake = FakeSkills(talk.lex, talk.world)
        self.fake.answers = _Always(0 if answer == 'yes' else 1)
        self.belief = Belief.from_world(talk.world)

    def run(self, goal):
        from bhidu_executive.tasks.executor import Executor
        report = Executor(self.fake, self.talk.lex, self.belief).run(goal)
        for skill_call, result in report.trace:
            if skill_call.skill == 'say':
                print(f'  Bhidu says: {skill_call.args["text"]}')
            else:
                print(f'  {skill_call}' + ('' if result.ok else f'  -> {result.code}'))
        print(f'  {report.code}: {report.detail}')
        world = self.talk.world
        world.locations = {o: p for o, p in self.belief.places.items()
                           if p in self.talk.lex.places}
        world.held_object, world.tray_objects = self.belief.held, list(self.belief.tray)
        world.switches, world.spills = self.belief.switches, self.belief.spills


class _Always(dict):
    """Answer every question about any thing the same way."""

    def __init__(self, choice):
        super().__init__()
        self.choice = choice

    def get(self, key, default=None):
        return self.choice


if __name__ == '__main__':
    sys.exit(main())
