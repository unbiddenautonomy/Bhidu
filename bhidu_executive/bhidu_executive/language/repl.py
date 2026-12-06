"""
Type commands and see what Bhidu would do, with no robot and no ROS.

    python3 -m bhidu_executive.language.repl
    python3 -m bhidu_executive.language.repl "remote laao" "TV wala"

Each line is one thing said. Bhidu's reply is printed, then the task goal, if any.
"""
import argparse
import json
import sys

from bhidu_executive.language.dialogue import LanguageToGoal


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('lines', nargs='*', help='commands; none means read them from stdin')
    parser.add_argument('--world', help='a world snapshot file (default: the bedroom suite)')
    parser.add_argument('--confirm', choices=['risky', 'always'], help='override language.yaml')
    args = parser.parse_args(argv)
    settings = {'confirm': args.confirm} if args.confirm else {}
    talk = LanguageToGoal.from_config(world_file=args.world, **settings)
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
    return 0


if __name__ == '__main__':
    sys.exit(main())
