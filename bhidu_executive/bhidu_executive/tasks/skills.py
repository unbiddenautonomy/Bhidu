"""
What the task executive asks of the robot: one skill call at a time.

A SkillCall names a skill and its arguments in the executive's own words; RosSkills
turns each into a BotCore action goal (docs/contracts.md in BotCore) and FakeSkills
plays it out in a virtual home for tests. The codes are BotCore's SkillCode names.

  skill      args                          BotCore server
  go_to      place                         /act/go_to_place
  pick       object, place (a hint)        /act/pick
  place      place, object                 /act/place (a container drops it in)
  to_tray    object                        /act/tray_transfer TO_TRAY
  from_tray  object                        /act/tray_transfer FROM_TRAY
  give       object                        /act/give
  press      switch                        /act/operate_fixture MOTION_PRESS
  operate    fixture, motion (open/close)  /act/operate_fixture
  wipe       place, surface, spill         /act/wipe (empty area: the place's spill)
  perform    routine                       /act/perform
  arm        preset (stow, floor, table)   /act/stow or /act/set_height
  find       object, place                 /perceive/find_objects
  ask        question, choices, lang       /hmi/ask_user (choice: index, -1 no answer)
  say        text, lang                    /hmi/say (no result to wait for)

Hindi questions and replies are composed in Roman script and spoken in Devanagari.
"""
from dataclasses import dataclass, field

SUCCESS = 'SUCCESS'
NOT_FOUND = 'NOT_FOUND'
UNREACHABLE = 'UNREACHABLE'
GRASP_FAILED = 'GRASP_FAILED'
BLOCKED = 'BLOCKED'
TIMEOUT = 'TIMEOUT'
PREEMPTED = 'PREEMPTED'
SAFETY_STOP = 'SAFETY_STOP'
UNSUPPORTED = 'UNSUPPORTED'
FAULT = 'FAULT'
CODES = (SUCCESS, NOT_FOUND, UNREACHABLE, GRASP_FAILED, BLOCKED, TIMEOUT, PREEMPTED,
         SAFETY_STOP, UNSUPPORTED, FAULT)

# Skills that move the robot. Only these are tried again after a failure.
MOTIONS = ('go_to', 'pick', 'place', 'to_tray', 'from_tray', 'give', 'press', 'operate',
           'wipe', 'perform', 'arm')


@dataclass
class SkillCall:
    skill: str
    args: dict = field(default_factory=dict)

    def __str__(self):
        return f'{self.skill}({", ".join(f"{k}={v}" for k, v in self.args.items())})'


@dataclass
class SkillResult:
    code: str = SUCCESS
    detail: str = ''
    data: dict = field(default_factory=dict)   # choice (ask), covered (wipe), found (find)

    @property
    def ok(self):
        return self.code == SUCCESS


def call(skill, **args):
    return SkillCall(skill, args)
