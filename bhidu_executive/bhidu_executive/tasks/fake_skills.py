"""
A virtual home that plays out skill calls, for tests and for trying tasks with no robot.

FakeSkills keeps its own truth of the home, started from a world snapshot, and answers
each call the way BotCore's skills would: a pick finds nothing unless the base is
parked where the thing is, the tray takes only so many things and so much weight, a
switch is pressed only from where its board is reached, and a wipe needs the cloth in
the hand. Failures can be queued for any call, to test what the executive does then.

Its rules are the contract, not the physics: bb_sim (BotCore) checks the arm can reach.
"""
import copy

from bhidu_executive.tasks import skills as S
from bhidu_executive.tasks.skills import SkillResult

PERSON = 'person'


class FakeSkills:

    def __init__(self, lexicon, world, robot_place='start', answers=None, failures=None,
                 coverage=None, people_place=None):
        """Make a virtual home.

        answers: object id -> the choice the person makes when asked about it (default -1,
            no answer). failures: 'skill' or 'skill:first argument' -> SkillCode names to
            answer with, in order, before the call works. coverage: covered fractions for
            the next wipes.
        """
        self.lex = lexicon
        self.body = lexicon.body
        self.places = dict(world.locations)
        self.held = world.held()
        self.tray = [o for o in world.tray() if o != 'on_tray']
        self.switches = copy.deepcopy(world.switches)
        self.spills = copy.deepcopy(world.spills)
        self.robot = robot_place
        self.person_place = people_place or world.speaker_place()
        self.answers = dict(answers or {})
        self.failures = {k: list(v) for k, v in (failures or {}).items()}
        self.coverage = list(coverage or [])
        self.calls = []
        self.said = []

    # ----- the skill interface -----

    def call(self, skill_call):
        self.calls.append(skill_call)
        args = skill_call.args
        first = next(iter(args.values()), '')
        for key in (f'{skill_call.skill}:{first}', skill_call.skill):
            queue = self.failures.get(key)
            if queue:
                return SkillResult(queue.pop(0), 'injected')
        # 'object' is a Python builtin, so the methods call it oid.
        return getattr(self, f'_{skill_call.skill}')(
            **{('oid' if k == 'object' else k): v for k, v in args.items()})

    def skills_called(self, skill=None):
        return [str(c) for c in self.calls if skill is None or c.skill == skill]

    # ----- helpers -----

    def nav(self, place):
        return self.lex.place(place).get('nav', place)

    def at(self, place):
        return self.robot == self.nav(place)

    @staticmethod
    def no(code, detail):
        return SkillResult(code, detail)

    # ----- skills -----

    def _go_to(self, place):
        if place in self.lex.people:   # where the person was last seen
            if self.person_place is None:
                return self.no(S.NOT_FOUND, f'{place} not seen')
            place = self.nav(self.person_place)
        navs = {e.get('nav', p) for p, e in self.lex.places.items()} | set(self.lex.places)
        if place not in navs and place != 'charger':
            return self.no(S.NOT_FOUND, f'no saved place {place}')
        self.robot = place
        return SkillResult()

    def _pick(self, oid, place=None):
        if self.held:
            return self.no(S.BLOCKED, f'holding {self.held}')
        where = self.places.get(oid)
        if where is None or not self.at(where):
            return self.no(S.NOT_FOUND, f'{oid} not in view')
        if not self.lex.pickable(oid):
            return self.no(S.UNREACHABLE, f'no grasp for {oid}')
        del self.places[oid]
        self.held = oid
        return SkillResult()

    def _place(self, place, oid=''):
        if not self.held:
            return self.no(S.NOT_FOUND, 'nothing held')
        if not self.at(place) and place not in (self.robot,):
            return self.no(S.UNREACHABLE, f'{place} is not here')
        self.places[self.held] = place
        self.held = None
        return SkillResult()

    def _to_tray(self, oid):
        if self.held != oid:
            return self.no(S.NOT_FOUND, f'not holding {oid}')
        most = int(self.body.get('tray_items', 1))
        most_kg = float(self.body.get('tray_kg', 1.0))
        kg = sum(float(self.lex.obj(o).get('kg', 0.1)) for o in self.tray + [oid])
        if len(self.tray) >= most or kg > most_kg:
            return self.no(S.BLOCKED, 'tray full')
        self.tray.append(oid)
        self.held = None
        return SkillResult()

    def _from_tray(self, oid):
        if oid not in self.tray:
            return self.no(S.NOT_FOUND, f'{oid} not on the tray')
        if self.held:
            return self.no(S.BLOCKED, f'holding {self.held}')
        self.tray.remove(oid)
        self.held = oid
        return SkillResult()

    def _give(self, oid=''):
        if not self.held:
            return self.no(S.NOT_FOUND, 'nothing held')
        if self.person_place is None or not self.at(self.person_place):
            return self.no(S.TIMEOUT, 'nobody took it')
        self.places[self.held] = PERSON
        self.held = None
        return SkillResult()

    def _press(self, switch):
        entry = self.switches.get(switch)
        if entry is None:
            return self.no(S.NOT_FOUND, f'no switch {switch}')
        if self.held:
            return self.no(S.BLOCKED, f'holding {self.held}')
        if not self.at(entry['board']):
            return self.no(S.UNREACHABLE, f'{switch} is not in reach')
        entry['state'] = {'on': 'off', 'off': 'on'}.get(entry.get('state'), 'on')
        return SkillResult()

    def _operate(self, fixture, motion):
        if not self.body.get('doors'):
            return self.no(S.UNSUPPORTED, 'no door skill')
        return SkillResult()

    def _wipe(self, place, surface, spill=''):
        if not self.lex.obj(self.held).get('cloth'):
            return self.no(S.BLOCKED, 'no cloth in the hand')
        if not spill:   # the spill at the place the base is parked by
            spill = next((sid for sid, e in self.spills.items()
                          if self.at(e['place']) and e.get('surface') == surface), '')
        if spill and spill in self.spills and not self.at(self.spills[spill]['place']):
            return self.no(S.UNREACHABLE, f'{spill} is not here')
        covered = self.coverage.pop(0) if self.coverage else 1.0
        if covered >= 0.95:
            self.spills.pop(spill, None)
        return SkillResult(data={'covered': covered})

    def _perform(self, routine):
        if routine not in list(self.body.get('routines', [])) + ['show']:
            return self.no(S.UNSUPPORTED, f'no routine {routine}')
        if self.held and routine != 'show':
            return self.no(S.BLOCKED, f'holding {self.held}')
        return SkillResult()

    def _arm(self, preset):
        return SkillResult()

    def _find(self, oid, place=''):
        if oid:
            where = self.places.get(oid)
            if where is None or where == PERSON:
                return self.no(S.NOT_FOUND, f'{oid} not seen')
            return SkillResult(data={'found': {oid: where}})
        found = {o: p for o, p in self.places.items()
                 if (p == place if place else p != PERSON and self.at(p))}
        return SkillResult(data={'found': found})

    def state(self):
        """Return the virtual home as it is now, for logs and tests."""
        return {'robot': self.robot, 'held': self.held, 'tray': list(self.tray),
                'objects': dict(self.places), 'switches': copy.deepcopy(self.switches),
                'spills': copy.deepcopy(self.spills)}

    def _ask(self, question, choices, about='', lang='en'):
        self.said.append(question)
        return SkillResult(data={'choice': self.answers.get(about, -1)})

    def _say(self, text, lang='en'):
        self.said.append(text)
        return SkillResult()
