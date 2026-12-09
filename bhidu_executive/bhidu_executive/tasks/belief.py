"""
What the task executive believes about the home while it works.

It starts from the same world snapshot language to goal used (language/world.py) and
is updated after every skill that succeeds, so the planners know what is held, what is
on the tray, where each thing went and which switches are on. On the robot, world
memory corrects it when the camera sees otherwise.
"""
from dataclasses import dataclass, field

PERSON = 'person'   # an object given to someone is "with the person"


@dataclass
class Belief:
    robot_place: str = None                     # the nav place the base is at
    held: str = None
    tray: list = field(default_factory=list)
    places: dict = field(default_factory=dict)  # object id -> lexicon place, or PERSON
    switches: dict = field(default_factory=dict)
    spills: dict = field(default_factory=dict)
    doors: dict = field(default_factory=dict)  # fixture id -> open or closed
    speaker_place: str = None

    @classmethod
    def from_world(cls, world, robot_place=None):
        return cls(robot_place=robot_place, held=world.held(),
                   tray=list(world.tray()),   # on_tray: a thing whose name isn't known
                   places=dict(world.locations),
                   switches={k: dict(v) for k, v in world.switches.items()},
                   spills={k: dict(v) for k, v in world.spills.items()},
                   doors=dict(getattr(world, 'doors', {}) or {}),
                   speaker_place=world.speaker_place())

    def to_dict(self):
        return {'robot_place': self.robot_place, 'held': self.held, 'tray': list(self.tray),
                'objects': dict(self.places), 'switches': self.switches, 'spills': self.spills,
                'doors': self.doors}

    def where(self, oid):
        if oid == self.held:
            return 'hand'
        if oid in self.tray:
            return 'tray'
        return self.places.get(oid)

    def apply(self, skill_call, result):
        """Update the belief after a skill succeeded."""
        if not result.ok:
            return
        skill, args = skill_call.skill, skill_call.args
        if skill == 'go_to':
            self.robot_place = args['place']
        elif skill == 'pick':
            self.held = args['object']
            self.places.pop(args['object'], None)
        elif skill == 'to_tray' and self.held:
            self.tray.append(self.held)
            self.held = None
        elif skill == 'from_tray':
            self.tray.remove(args['object'])
            self.held = args['object']
        elif skill == 'place' and self.held:
            self.places[self.held] = args['place']
            self.held = None
        elif skill == 'give' and self.held:
            self.places[self.held] = PERSON
            self.held = None
        elif skill == 'press':
            switch = self.switches.setdefault(args['switch'], {'state': 'unknown'})
            switch['state'] = {'on': 'off', 'off': 'on'}.get(switch.get('state'), 'unknown')
        elif skill == 'operate':
            self.doors[args['fixture']] = 'open' if args['motion'] == 'open' else 'closed'
        elif skill == 'wipe' and args.get('spill'):
            if result.data.get('covered', 1.0) >= 0.95:
                self.spills.pop(args['spill'], None)
        elif skill == 'find':
            for oid, place in result.data.get('found', {}).items():
                self.places[oid] = place
