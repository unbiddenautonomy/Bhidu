"""
What language to goal needs to know about the world right now.

StaticWorld reads a snapshot file, such as config/worlds/bedroom_suite.yaml, for tests
and for the simulator. On the robot the ROS node keeps a StaticWorld up to date from
world memory, the tray load and the battery, so this interface is all the language
code ever sees.
"""
from dataclasses import dataclass, field

from bhidu_executive.language.lexicon import load_yaml


@dataclass
class StaticWorld:
    locations: dict = field(default_factory=dict)  # object id -> lexicon place id
    held_object: str = None
    tray_objects: list = field(default_factory=list)  # 'unknown' for an unnamed thing
    battery_percent: float = None
    speaker: str = None             # lexicon place of the person speaking
    busy_with: str = None           # what the running task is doing, in words
    spills: dict = field(default_factory=dict)    # spill id -> {place, surface}
    switches: dict = field(default_factory=dict)  # switch id -> {board, state: on/off/unknown}
    doors: dict = field(default_factory=dict)     # fixture id -> open or closed (default closed)

    @classmethod
    def load(cls, path, **changes):
        data = load_yaml(path)
        data.update(changes)
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data):
        return cls(locations=dict(data.get('objects') or {}),
                   held_object=data.get('held'),
                   tray_objects=list(data.get('tray') or []),
                   battery_percent=data.get('battery'),
                   speaker=data.get('speaker_place'),
                   busy_with=data.get('busy'),
                   spills={k: dict(v) for k, v in (data.get('spills') or {}).items()},
                   switches={k: dict(v) for k, v in (data.get('switches') or {}).items()},
                   doors=dict(data.get('doors') or {}))

    def where(self, oid):
        return self.locations.get(oid)

    def known(self, oid):
        return oid in self.locations or oid == self.held_object or oid in self.tray_objects

    def held(self):
        return self.held_object

    def tray(self):
        return [('on_tray' if o == 'unknown' else o) for o in self.tray_objects]

    def battery(self):
        return self.battery_percent

    def speaker_place(self):
        return self.speaker

    def busy(self):
        return self.busy_with

    def spills_at(self, place=None):
        """Spill ids, at a place (or on its surface) when one is given."""
        return [sid for sid, spill in self.spills.items()
                if place is None or place in (spill.get('place'), spill.get('surface'))]

    def switch(self, sid):
        return self.switches.get(sid)
