"""
Virtual trials: every order, from words to a changed virtual home, under things going wrong.

An order is what a person says (and how they answer Bhidu), in a home. Each trial runs it
through the whole mapping, language to goal, then the task executive's planners, then
the skill calls, against FakeSkills, and checks the home afterwards. Every order runs
once as said (nominal), then once for each thing that can go wrong on the way:

  slip_once      the first grasp of a thing slips              must still succeed
  slip_always    a thing will not come into the hand           skipped and said, the rest done
  moved          a thing is not where world memory had it      looked for and still done
  gone           a thing is nowhere                            said, the rest done
  blocked_once   the first drive is blocked once               must still succeed
  blocked_dest   the way to where things go stays blocked      said, nothing left aboard
  nobody_takes   nobody takes a thing from the hand            put down where the person was
  wipe_partial   the first wipes miss a corner                 wiped again, done or said
  tray_one       the tray takes one thing                      more trips, still done
  door_stuck     a door will not open or close                said, nothing left aboard
  arm_model      picks answer as the real arm model (bb_sim) says  skipped and said, the rest done
  safety_stop    a safety stop part way                        nothing moves after it
  cancel         the person cancels part way                   nothing moves after it

and checks, for every trial:

  violation   a skill call the virtual home refused as a mapping bug (fake_skills.py)
  outcome     the goal's end state (things where they go, switches, spills, doors)
  code        the task's result code, for perturbations that must still succeed
  silent      a task that did not finish without Bhidu saying why
  aboard      things left in the hand or on the tray when the task ended
  belief      the executive's belief disagrees with the home about the hand, tray or base
  after_stop  a motion after a safety stop or a cancel
  runaway     more skill calls than any order needs

Orders come from config/trials/orders.yaml and, when it is there, the command corpus
(test/commands.yaml): every entry there whose last line gives a goal is an order too.

    python3 -m bhidu_executive.trials                     # every order, every perturbation
    python3 -m bhidu_executive.trials --only nominal      # each order as said
    python3 -m bhidu_executive.trials --order 'plates le jao' --trace
    python3 -m bhidu_executive.trials --markdown report.md --json report.json
"""
import argparse
import copy
from dataclasses import dataclass, field
import json
import os
import sys

from bhidu_executive.language import results as R
from bhidu_executive.language.dialogue import LanguageToGoal
from bhidu_executive.language.lexicon import config_dir, Lexicon, load_yaml
from bhidu_executive.language.world import StaticWorld
from bhidu_executive.tasks import skills as S
from bhidu_executive.tasks.belief import Belief, PERSON
from bhidu_executive.tasks.executor import Executor, STOP
from bhidu_executive.tasks.fake_skills import FakeSkills

MAX_CALLS = 200
PERTURBATIONS = ('nominal', 'slip_once', 'slip_always', 'moved', 'gone', 'blocked_once',
                 'blocked_dest', 'nobody_takes', 'wipe_partial', 'tray_one', 'door_stuck',
                 'arm_model', 'safety_stop', 'cancel')
MUST_SUCCEED = ('nominal', 'slip_once', 'moved', 'blocked_once',
                'wipe_partial', 'tray_one')
CARRY_INTENTS = ('fetch', 'move', 'give', 'place_here')
TEST_CORPUS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           'test', 'commands.yaml')


# ----- orders -----

@dataclass
class Order:
    say: list
    home: str = 'bedroom_suite'
    world: dict = field(default_factory=dict)   # changes to the world snapshot
    body: dict = field(default_factory=dict)    # changes to language.yaml's body
    answers: str = 'no'          # how the person answers questions asked while working
    people_place: str = None     # where the person is, when the snapshot doesn't say
    expect: dict = field(default_factory=dict)  # extra end state: objects, switches, doors
    source: str = 'orders'

    @property
    def name(self):
        return ' / '.join(self.say)

    def key(self):
        return (self.name, self.home, json.dumps(self.world, sort_keys=True),
                json.dumps(self.body, sort_keys=True))


def load_orders(path=None, corpus=TEST_CORPUS):
    path = path or os.path.join(config_dir(), 'trials', 'orders.yaml')
    orders, seen = [], set()

    def add(order):
        if order.key() not in seen:
            seen.add(order.key())
            orders.append(order)

    for entry in load_yaml(path) or []:
        say = entry['say'] if isinstance(entry['say'], list) else [entry['say']]
        add(Order(say=say, home=entry.get('home', 'bedroom_suite'),
                  world=entry.get('world') or {}, body=entry.get('body') or {},
                  answers=entry.get('answers', 'no'), people_place=entry.get('people_place'),
                  expect=entry.get('expect') or {}))
    if corpus and os.path.isfile(corpus):
        for entry in load_yaml(corpus) or []:
            if 'goal' not in (entry.get('expect') or {}):
                continue
            say = entry['say'] if isinstance(entry['say'], list) else [entry['say']]
            # The bedroom suite snapshot has no speaker place; the person is by the bed.
            home = entry.get('home', 'bedroom_suite')
            world = entry.get('world') or {}
            speaker = world.get('speaker_place') or load_yaml(os.path.join(
                config_dir(), 'worlds', f'{home}.yaml')).get('speaker_place')
            add(Order(say=say, home=home, world=world,
                      people_place=None if speaker else 'bed_side', source='commands'))
    return orders


def world_data(order):
    data = copy.deepcopy(load_yaml(os.path.join(config_dir(), 'worlds', f'{order.home}.yaml')))
    for key, value in (order.world or {}).items():
        if isinstance(value, dict):
            data.setdefault(key, {}).update(value)
            data[key] = {k: v for k, v in data[key].items() if v is not None}
        else:
            data[key] = value
    return data


def reach_for(home):
    path = os.path.join(config_dir(), 'worlds', f'{home}_reach.yaml')
    return load_yaml(path) or {} if os.path.isfile(path) else {}


def lexicon_for(order, cache={}):
    key = json.dumps(order.body, sort_keys=True)
    if key not in cache:
        base = Lexicon.load()
        body = dict(base.body)
        body.update(order.body or {})
        cache[key] = Lexicon.load(body=body)
    return cache[key]


# ----- one trial -----

@dataclass
class Finding:
    order: str
    home: str
    perturbation: str
    check: str
    detail: str


@dataclass
class Trial:
    order: Order
    perturbation: str
    target: str = ''
    goal: dict = None
    report: object = None
    fake: object = None
    belief: object = None
    findings: list = field(default_factory=list)
    skipped: str = ''

    def find(self, check, detail):
        label = f'{self.perturbation}:{self.target}' if self.target else self.perturbation
        self.findings.append(Finding(self.order.name, self.order.home, label, check, detail))


def goal_of(order, lex):
    talk = LanguageToGoal(lex, StaticWorld.from_dict(world_data(order)))
    result = None
    for line in order.say:
        result = talk.handle(line)
    return result


def goal_objects(goal):
    out = []
    for step in goal['steps']:
        for oid in step.get('objects') or []:
            if oid not in out:
                out.append(oid)
    return out


def destination(goal):
    """Return the place carried things go to, if the goal carries things."""
    for step in reversed(goal['steps']):
        if step['intent'] in CARRY_INTENTS:
            return (step.get('to') or {}).get('place')
    return None


def other_place(lex, data, oid):
    """Return a place, reached from another saved place, where a moved thing could be."""
    here = lex.place((data.get('objects') or {}).get(oid, '')).get('nav')
    for place in dict.fromkeys((data.get('objects') or {}).values()):
        entry = lex.place(place)
        if entry.get('nav', place) != here and not entry.get('behind') \
                and not entry.get('container'):
            return place
    return None


def plan_trials(order, lex, perturbations=PERTURBATIONS):
    """Return the trials of one order: nominal, and each perturbation that applies."""
    result = goal_of(order, lex)
    if result is None or result.kind != R.GOAL:
        trial = Trial(order, 'nominal')
        trial.find('no_goal', f'{result.kind if result else "nothing"}: {result and result.say}')
        return [trial]
    goal = result.goal
    intents = {s['intent'] for s in goal['steps']}
    objects = goal_objects(goal)
    data = world_data(order)
    trials = []

    def add(name, target=''):
        if name in perturbations:
            trials.append(Trial(order, name, target, goal))
    add('nominal')
    for oid in objects:
        add('slip_once', oid)
        add('slip_always', oid)
        if (data.get('objects') or {}).get(oid) and other_place(lex, data, oid):
            add('moved', oid)
        add('gone', oid)
    add('blocked_once')
    if intents & set(CARRY_INTENTS) and destination(goal):
        add('blocked_dest', destination(goal))
    if intents & {'fetch', 'give'} and objects:
        add('nobody_takes')
    if 'wipe' in intents:
        add('wipe_partial')
    if intents & set(CARRY_INTENTS) and len(objects) > 1:
        add('tray_one')
    if 'door_stuck' in perturbations and lex.body.get('doors'):
        nominal = run_trial(Trial(order, 'nominal', '', goal), lex)
        doors = sorted({c.args['fixture'] for c in nominal.fake.calls if c.skill == 'operate'})
        for door in doors:
            add('door_stuck', door)
    reach = reach_for(order.home)
    if any(o in reach for o in objects):
        add('arm_model', ','.join(o for o in objects if o in reach))
    add('safety_stop')
    add('cancel')
    return trials


def run_trial(trial, lex):
    """Run one trial and check it; return it with its findings."""
    order, kind, target, goal = trial.order, trial.perturbation, trial.target, trial.goal
    data = world_data(order)
    if kind == 'moved':
        data['objects'][target] = other_place(lex, data, target)
    if kind == 'gone':
        data['objects'].pop(target, None)
    truth = StaticWorld.from_dict(data)
    believed = StaticWorld.from_dict(world_data(order))
    if kind == 'tray_one':
        lex = Lexicon(*_parts(lex, tray_items=1))
    failures, coverage = {}, []
    if kind == 'slip_once':
        failures[f'pick:{target}'] = [S.GRASP_FAILED]
    elif kind == 'slip_always':
        failures[f'pick:{target}'] = [S.GRASP_FAILED] * 6
    elif kind == 'blocked_once':
        failures['go_to'] = [S.BLOCKED]
    elif kind == 'blocked_dest':
        failures[f'go_to:{lex.place(target).get("nav", target)}'] = [S.BLOCKED] * 20
    elif kind == 'door_stuck':
        failures[f'operate:{target}'] = [S.BLOCKED] * 20
    elif kind == 'wipe_partial':
        coverage = [0.6, 0.7]
    people = order.people_place or truth.speaker_place()
    if kind == 'nobody_takes':
        people = None
    answers = _Answers(order.answers)
    reach = reach_for(order.home) if kind == 'arm_model' else {}
    fake = FakeSkills(lex, truth, failures=failures, coverage=coverage, people_place=people,
                      reach=reach)
    fake.answers = answers
    if kind == 'nobody_takes':
        fake.person_place = None
    belief = Belief.from_world(believed, 'start')
    stop_at = None
    if kind in ('safety_stop', 'cancel'):
        nominal = run_trial(Trial(order, 'nominal', '', goal), lex)
        motions = [n for n, c in enumerate(nominal.fake.calls) if c.skill in S.MOTIONS]
        if not motions:
            trial.skipped = 'no motion to stop'
            return trial
        stop_at = motions[len(motions) // 2] + 1   # stop on the middle motion
    _Stopper.install(fake, kind, stop_at)
    calls_seen = []

    def cancelled():
        return kind == 'cancel' and stop_at is not None and len(fake.calls) >= stop_at

    executor = Executor(_Counted(fake, calls_seen), lex, belief, cancelled=cancelled)
    try:
        report = executor.run(copy.deepcopy(goal))
    except _Runaway:
        trial.find('runaway', f'more than {MAX_CALLS} skill calls')
        report = executor.report
        report.code = S.FAULT
    trial.report, trial.fake, trial.belief = report, fake, belief
    _check(trial, lex, data, stop_at)
    return trial


def _parts(lex, **body):
    merged = dict(lex.body)
    merged.update(body)
    settings = dict(lex.settings)
    settings['body'] = merged
    lexicon = {'objects': lex.objects, 'classes': lex.classes, 'places': lex.places,
               'fixtures': lex.fixtures, 'appliances': lex.appliances, 'people': lex.people}
    devanagari = {'english': lex.devanagari}
    return lexicon, lex.grammar, lex.phrases, settings, devanagari


class _Answers(dict):
    """The person's answers to questions while Bhidu works: yes, no, or per thing."""

    def __init__(self, how):
        super().__init__(how if isinstance(how, dict) else {})
        self.default = {'yes': 0, 'no': 1}.get(how if isinstance(how, str) else 'no', 1)

    def get(self, key, default=None):
        value = super().get(key, self.default)
        return {'yes': 0, 'no': 1}.get(value, value)


class _Runaway(Exception):
    pass


class _Counted:
    """Count calls, so a planner that loops is caught."""

    def __init__(self, fake, seen):
        self.fake, self.seen = fake, seen

    def call(self, skill_call):
        self.seen.append(skill_call)
        if len(self.seen) > MAX_CALLS:
            raise _Runaway()
        return self.fake.call(skill_call)


class _Stopper:
    """Make the nth call of the home answer SAFETY_STOP, or PREEMPTED for a cancel.

    A cancel of the task cancels the running skill, as RosSkills does.
    """

    @staticmethod
    def install(fake, kind, stop_at):
        if kind not in ('safety_stop', 'cancel') or stop_at is None:
            return
        real = fake.call
        code = S.SAFETY_STOP if kind == 'safety_stop' else S.PREEMPTED

        def call(skill_call):
            if len(fake.calls) + 1 == stop_at:
                fake.calls.append(skill_call)
                return S.SkillResult(code, 'injected')
            return real(skill_call)
        fake.call = call


# ----- checks -----

def _said(trial):
    return ' '.join(trial.report.said).lower()


def _named(trial, lex, oid):
    lang = 'hi' if trial.goal.get('lang') in ('hi', 'hinglish') else 'en'
    names = {lex.objects_text([oid], lang).lower(), lex.objects_text([oid], 'en').lower(),
             lex.objects_text([oid], 'hi').lower()}
    cls = lex.obj(oid).get('class')
    if cls:
        names |= {str(lex.classes.get(cls, {}).get(k, '')).lower() for k in ('en', 'hi')}
    said = _said(trial)
    return any(n and n in said for n in names)


def expected_state(goal, lex, order, data):
    """Return what the home must look like after the goal: object -> place, and the rest."""
    objects, switches, doors, spills_gone, robot = {}, {}, {}, [], None
    people = order.people_place or data.get('speaker_place')
    for n, step in enumerate(goal['steps']):
        intent = step['intent']
        to = step.get('to') or {}
        if intent in ('fetch', 'give') and (to.get('person') or not to.get('place')) \
                or intent == 'fetch' and 'person' in to:
            for oid in step['objects']:
                objects[oid] = PERSON
        elif intent in ('fetch', 'move') and to.get('place'):
            for oid in step['objects']:
                objects[oid] = to['place']
        elif intent == 'place_here':
            for oid in step['objects']:
                objects[oid] = people or 'start'
        elif intent == 'switch':
            for sid in step['switches']:
                switches[sid] = step['state']
        elif intent == 'operate':
            doors[step['fixture']] = 'open' if step['motion'] == 'open' else 'closed'
        elif intent == 'wipe':
            spill = step.get('spill') or next(
                (sid for sid, e in (data.get('spills') or {}).items()
                 if lex.place(e['place']).get('nav', e['place']) ==
                 lex.place(step['at']['place']).get('nav', step['at']['place'])
                 and e.get('surface') == step['surface']), None)
            if spill:
                spills_gone.append(spill)
        elif intent == 'sort':
            yes = order.answers == 'yes'
            place = step['at']['place']
            for oid in step.get('objects') or [o for o, p in (data.get('objects') or {}).items()
                                               if p == place and lex.pickable(o)]:
                objects[oid] = _dustbin(lex) if yes else place
        elif intent in ('go_to', 'come_here'):
            robot = lex.place(to.get('place') or people or '').get('nav', to.get('place'))
        elif intent == 'dock':
            robot = 'charger'
    for oid, place in (order.expect.get('objects') or {}).items():
        objects[oid] = place
    switches.update(order.expect.get('switches') or {})
    doors.update(order.expect.get('doors') or {})
    return objects, switches, doors, spills_gone, robot


def _dustbin(lex):
    return next((p for p, e in lex.places.items() if e.get('bin')), 'dustbin')


def _same_place(lex, a, b):
    if a == b:
        return True
    pa, pb = lex.place(a or ''), lex.place(b or '')
    return bool(pa.get('surface') and pa.get('surface') == pb.get('surface'))


def _check(trial, lex, data, stop_at):
    report, fake, belief, kind = trial.report, trial.fake, trial.belief, trial.perturbation
    for n, text, why in fake.violations:
        trial.find('violation', f'call {n} {text}: {why}')
    stopped = report.code in STOP
    if kind == 'safety_stop' and report.code != S.SAFETY_STOP:
        trial.find('code', f'{report.code} after a safety stop')
    if kind == 'cancel' and report.code != S.PREEMPTED:
        trial.find('code', f'{report.code} after a cancel')
    if stop_at is not None:
        later = [str(c) for c in fake.calls[stop_at:] if c.skill in S.MOTIONS]
        if later:
            trial.find('after_stop', ', '.join(later))
    unknown = [o for o in goal_objects(trial.goal)
               if o != 'on_tray' and o not in (data.get('objects') or {})
               and o != data.get('held') and o not in (data.get('tray') or [])]
    if kind in MUST_SUCCEED and report.code != S.SUCCESS and not unknown:
        trial.find('code', f'{report.code}: {report.detail}; said {report.said}')
    if report.code != S.SUCCESS and not stopped and not report.said:
        trial.find('silent', f'{report.code} with nothing said')
    # Things aboard: the hand and tray end as they started, unless a stop ended the task.
    start_aboard = {data.get('held')} | {'on_tray' if o == 'unknown' else o
                                         for o in data.get('tray') or []}
    start_aboard.discard(None)
    if not stopped:
        aboard = ({fake.held} | set(fake.tray)) - {None} - start_aboard
        if aboard:
            unsaid = [o for o in aboard if not _named(trial, lex, o)]
            trial.find('aboard', f'{sorted(aboard)} left aboard'
                       + (f', never said: {unsaid}' if unsaid else ''))
    # Belief: the executive must know what it holds, what is on the tray and where it is.
    if belief.held != fake.held:
        trial.find('belief', f'believes hand {belief.held}, holds {fake.held}')
    if sorted(belief.tray) != sorted(fake.tray):
        trial.find('belief', f'believes tray {belief.tray}, tray has {fake.tray}')
    base = belief.robot_place
    if base in lex.people:   # driven to a person: wherever they were
        base = fake.person_place or base
    if base not in (fake.robot, None) and lex.place(base).get('nav', base) != fake.robot:
        trial.find('belief', f'believes base at {belief.robot_place}, is at {fake.robot}')
    for oid, place in fake.places.items():
        thinks = belief.places.get(oid)
        if thinks is not None and thinks != place and oid in goal_objects(trial.goal):
            trial.find('belief', f'believes {oid} at {thinks}, is at {place}')
    if stopped:
        return
    # The end state the goal asked for.
    objects, switches, doors, spills_gone, robot = expected_state(trial.goal, lex, trial.order,
                                                                  data)
    excused = set(trial.target.split(',')) if kind in ('slip_always', 'gone', 'arm_model') \
        else set()
    if kind == 'blocked_dest':
        excused = set(objects)
    for oid, want in objects.items():
        if not lex.pickable(oid):
            continue
        have = fake.places.get(oid, 'hand' if fake.held == oid else
                               'tray' if oid in fake.tray else None)
        ok = _same_place(lex, have, want)
        if kind == 'nobody_takes' and want == PERSON:
            # Put down where the person was, or back, and said: either is right.
            ok = have not in (None, 'hand', 'tray', PERSON) and _named(trial, lex, oid)
        if not ok:
            if oid in excused or report.code != S.SUCCESS:
                if not _named(trial, lex, oid) and oid in excused:
                    trial.find('silent', f'{oid} not delivered and never named')
                continue
            trial.find('outcome', f'{oid} is at {have}, should be at {want}')
    for sid, want in switches.items():
        have = (fake.switches.get(sid) or {}).get('state')
        if have != want and report.code == S.SUCCESS:
            trial.find('outcome', f'switch {sid} is {have}, should be {want}')
    for door, want in doors.items():
        have = fake.doors.get(door, 'closed')
        if have != want and report.code == S.SUCCESS:
            trial.find('outcome', f'{door} is {have}, should be {want}')
    if report.code == S.SUCCESS:
        for spill in spills_gone:
            if spill in fake.spills and not (kind == 'wipe_partial' and _said(trial)):
                trial.find('outcome', f'spill {spill} still there')
        if robot and fake.robot != robot:
            trial.find('outcome', f'base at {fake.robot}, should be at {robot}')
    # Doors opened on the way are closed again, unless the order was to open one.
    for door, state in fake.doors.items():
        if kind == 'door_stuck' and door == trial.target:
            continue
        if state == 'open' and door not in doors and \
                (data.get('doors') or {}).get(door, 'closed') != 'open':
            trial.find('outcome', f'{door} left open')


# ----- running them all -----

def run_all(orders, perturbations=PERTURBATIONS):
    trials = []
    for order in orders:
        lex = lexicon_for(order)
        for trial in plan_trials(order, lex, perturbations):
            if trial.goal is not None:
                run_trial(trial, lex)
            trials.append(trial)
    return trials


def summary(trials):
    findings = [f for t in trials for f in t.findings]
    by_check, by_perturbation = {}, {}
    for f in findings:
        by_check[f.check] = by_check.get(f.check, 0) + 1
        by_perturbation[f.perturbation.split(':')[0]] = \
            by_perturbation.get(f.perturbation.split(':')[0], 0) + 1
    ran = [t for t in trials if not t.skipped]
    failed = [t for t in ran if t.findings]
    return {'orders': len({t.order.key() for t in trials}),
            'trials': len(ran), 'failed': len(failed), 'findings': len(findings),
            'by_check': by_check, 'by_perturbation': by_perturbation}


def markdown(trials):
    s = summary(trials)
    lines = ['# Virtual trials', '',
             f'{s["orders"]} orders, {s["trials"]} trials, {s["failed"]} failed, '
             f'{s["findings"]} findings.', '']
    if s['by_check']:
        lines += ['| Check | Findings |', '|---|---|']
        lines += [f'| {k} | {v} |' for k, v in sorted(s['by_check'].items())]
        lines += ['']
    lines += ['| Order | Home | Perturbation | Check | Detail |', '|---|---|---|---|---|']
    for t in trials:
        for f in t.findings:
            detail = f.detail.replace('|', '/')
            lines.append(f'| {f.order} | {f.home} | {f.perturbation} | {f.check} | {detail} |')
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--orders', help='an orders file (default config/trials/orders.yaml)')
    parser.add_argument('--no-corpus', action='store_true', help='leave out test/commands.yaml')
    parser.add_argument('--only', nargs='*', choices=PERTURBATIONS, help='these perturbations')
    parser.add_argument('--order', help='only orders whose words contain this')
    parser.add_argument('--trace', action='store_true', help='print the skill calls of each trial')
    parser.add_argument('--markdown', help='write the findings as a Markdown table here')
    parser.add_argument('--json', help='write every trial and finding as JSON here')
    args = parser.parse_args(argv)
    orders = load_orders(args.orders, corpus=None if args.no_corpus else TEST_CORPUS)
    if args.order:
        orders = [o for o in orders if args.order in o.name]
    trials = run_all(orders, tuple(args.only) if args.only else PERTURBATIONS)
    for t in trials:
        if args.trace and t.report is not None:
            print(f'== {t.order.name} [{t.order.home}] {t.perturbation} {t.target}')
            for c, r in t.report.trace:
                print(f'   {c}' + ('' if r.ok else f'  -> {r.code} {r.detail}'))
            print(f'   {t.report.code}: {t.report.detail}')
        for f in t.findings:
            print(f'FAIL {f.order} [{f.home}] {f.perturbation}: {f.check}: {f.detail}')
    s = summary(trials)
    print(json.dumps(s, indent=1))
    if args.markdown:
        with open(args.markdown, 'w') as out:
            out.write(markdown(trials))
    if args.json:
        with open(args.json, 'w') as out:
            json.dump({'summary': s, 'findings': [f.__dict__ for t in trials for f in t.findings],
                       'trials': [{'order': t.order.name, 'home': t.order.home,
                                   'perturbation': t.perturbation, 'target': t.target,
                                   'code': t.report.code if t.report else None,
                                   'skipped': t.skipped,
                                   'calls': [str(c) for c, _ in t.report.trace]
                                   if t.report else []} for t in trials]},
                      out, indent=1, ensure_ascii=False)
    return 1 if s['failed'] else 0


if __name__ == '__main__':
    sys.exit(main())
