"""
One planner per task intent: a step of a task goal in, skill calls out.

A planner is a generator. It yields a SkillCall, gets the SkillResult back from the
executor, and decides what to do next, so a failed pick can skip that thing and a
wipe that missed a corner can go over it again. It returns an Outcome when the step
is over. The executor has already tried a failed motion once more by then, and stops
the whole task on a safety stop or a cancel, so planners deal only with what is left.

Planners read the home from the lexicon (names, homes, where to drive for a place,
which place is the dustbin, which object is the cloth) and the belief (what is where
right now). Nothing here is about one home: a new home is a new lexicon and world.
"""
from dataclasses import dataclass, field

from bhidu_executive.tasks import skills as S
from bhidu_executive.tasks.belief import PERSON
from bhidu_executive.tasks.skills import call

WIPED_ENOUGH = 0.95      # covered fraction of a spill that counts as wiped
KG_UNKNOWN = 0.1         # tray load for a thing with no kg in the lexicon


@dataclass
class Outcome:
    ok: bool = True
    code: str = S.SUCCESS
    reason: str = ''            # a phrases.yaml key to say when the step failed
    fields: dict = field(default_factory=dict)


@dataclass
class TaskContext:
    """What one step is planned against."""

    lex: object
    belief: object
    lang: str = 'en'
    next_step: dict = None

    @property
    def body(self):
        return self.lex.body

    def phrase(self, key, **fields):
        return self.lex.phrase(key, self.lang, **fields)

    def name(self, oid):
        return self.lex.objects_text([oid], self.lang)

    def names(self, oids):
        return self.lex.objects_text(oids, self.lang)

    def at(self, place):
        return self.lex.at(place, self.lang)

    def nav(self, place):
        """Return the saved place the base drives to for a lexicon place, or a person."""
        return self.lex.place(place).get('nav', place)

    def place_name(self, place):
        if place in self.lex.people:
            return self.lex.name('person', place, self.lang)
        return self.lex.name('place', place, self.lang)

    def kg(self, oid):
        return float(self.lex.obj(oid).get('kg', KG_UNKNOWN))

    def dustbin(self):
        return next((p for p, e in self.lex.places.items() if e.get('bin')), 'dustbin')


def cap(text):
    return text[:1].upper() + text[1:] if text else text


# ----- small moves shared by the planners -----

def say(ctx, key, **fields):
    yield call('say', text=cap(ctx.phrase(key, **fields)), lang=ctx.lang)


def go(ctx, place, fetching=None):
    """Drive to where a lexicon place is reached from, unless already there.

    fetching: the things it was going for, named when the way is blocked.
    """
    target = ctx.nav(place)
    if ctx.belief.robot_place == target:
        return True
    result = yield call('go_to', place=target)
    if not result.ok and fetching:
        yield from say(ctx, 'ex_cant_reach_for', place=ctx.place_name(place),
                       object=ctx.names(fetching))
    elif not result.ok:
        yield from say(ctx, 'ex_cant_reach', place=ctx.place_name(place))
    return result.ok


def free_hand(ctx):
    """Put whatever is held on the tray, so the hand can press or pick."""
    held = ctx.belief.held
    if held is None:
        return True
    result = yield call('to_tray', object=held)
    return result.ok


def door_in_way(ctx, place):
    """Return the door in front of a place that the belief has closed, or None."""
    door = ctx.lex.place(place or '').get('behind')
    if door and ctx.belief.doors.get(door, 'closed') != 'open':
        return door
    return None


def work_door(ctx, door, motion):
    """Open or close a door from where it is worked, with the hand free. Say why if not."""
    if not (yield from free_hand(ctx)):
        return False
    stand = (ctx.lex.fixtures.get(door) or {}).get('nav')
    if stand and ctx.belief.robot_place != stand:
        result = yield call('go_to', place=stand)
        if not result.ok:
            yield from say(ctx, 'ex_cant_reach', place=ctx.lex.name('fixture', door, ctx.lang))
            return False
    result = yield call('operate', fixture=door, motion=motion)
    if not result.ok:
        yield from say(ctx, 'ex_cant_open' if motion == 'open' else 'ex_left_open',
                       fixture=ctx.lex.name('fixture', door, ctx.lang))
    return result.ok


def open_way(ctx, place):
    """Open the door in front of a place if it is closed.

    Return the door opened, '' when none had to be, or None when it would not open.
    """
    door = door_in_way(ctx, place)
    if door is None:
        return ''
    return door if (yield from work_door(ctx, door, 'open')) else None


def close_behind(ctx, door):
    """Close a door this step opened; what is in the hand rides on the tray meanwhile."""
    if door:
        yield from work_door(ctx, door, 'close')


def pick_up(ctx, oid, hint=None):
    """Get one thing into the hand, from wherever it is; say why when it can't."""
    where = ctx.belief.where(oid)
    if where == 'hand':
        return True
    if where == 'tray':
        result = yield call('from_tray', object=oid)
        return result.ok
    if where is None or where == PERSON:
        found = yield call('find', object=oid, place=hint or '')
        where = ctx.belief.where(oid) if found.ok else None
        if where is None:
            yield from say(ctx, 'ex_not_found', object=ctx.name(oid))
            return False
    if not (yield from go(ctx, where, fetching=[oid])):
        return False
    opened = yield from open_way(ctx, where)
    if opened is None:
        return False
    result = yield call('pick', object=oid, place=where)
    if opened:
        if result.ok and not (yield from free_hand(ctx)):
            pass   # no room on the tray: the door stays open, and close_behind says so
        yield from close_behind(ctx, opened)
        if result.ok and ctx.belief.where(oid) == 'tray' and ctx.belief.held is None:
            taken = yield call('from_tray', object=oid)
            if not taken.ok:
                return False
    if result.code == S.NOT_FOUND:
        # Not where it was: ask the camera, and try once more where it is now.
        ctx.belief.places.pop(oid, None)
        found = yield call('find', object=oid, place='')
        moved = ctx.belief.where(oid) if found.ok else None
        if moved not in (None, PERSON, where) and (yield from go(ctx, moved, fetching=[oid])):
            result = yield call('pick', object=oid, place=moved)
        if result.code == S.NOT_FOUND:
            ctx.belief.places.pop(oid, None)
            yield from say(ctx, 'ex_not_found', object=ctx.name(oid))
    if not result.ok and result.code != S.NOT_FOUND:
        yield from say(ctx, 'ex_cant_pick', object=ctx.name(oid))
    return result.ok


def loads(ctx, oids):
    """Split things into tray loads by count and weight; one thing goes in the hand."""
    most = max(1, int(ctx.body.get('tray_items', 1)))
    most_kg = float(ctx.body.get('tray_kg', 1.0))
    out, load, kg = [], [], 0.0
    for oid in oids:
        if load and (len(load) >= most or kg + ctx.kg(oid) > most_kg):
            out.append(load)
            load, kg = [], 0.0
        load.append(oid)
        kg += ctx.kg(oid)
    if load:
        out.append(load)
    return out


def carry(ctx, oids, place=None, person=None):
    """Take things to a place, or hand them to a person at a place, a tray load a trip.

    Returns the things delivered. Things already in the hand or on the tray are not
    picked again. What can't be delivered (the way is blocked, nobody takes it) is put
    back where it came from, and Bhidu says so, so nothing rides around on the tray.
    """
    delivered = [o for o in oids if place and person is None and ctx.belief.where(o) == place]
    on_board = [o for o in oids if ctx.belief.where(o) in ('hand', 'tray')]
    if ctx.belief.held and ctx.belief.held not in oids:
        yield from free_hand(ctx)
    to_pick = [o for o in oids if o not in on_board and o not in delivered]
    if not to_pick and not on_board:
        return delivered
    origin = {}
    for load in loads(ctx, to_pick) or [[]]:
        picked = list(on_board)
        on_board = []
        for oid in load:
            if ctx.belief.held is not None and not (yield from free_hand(ctx)):
                break
            came_from = ctx.belief.where(oid)
            if (yield from pick_up(ctx, oid)):
                picked.append(oid)
                origin[oid] = came_from
        if not picked:
            continue
        # The last thing picked rides in the hand and goes first; the rest are on the tray.
        picked.sort(key=lambda o: ctx.belief.where(o) != 'hand')
        # A person whose place isn't known: their id is the place (where they were last seen).
        target = place or ctx.belief.speaker_place or person
        if not (yield from go(ctx, target)):
            yield from put_back(ctx, picked, origin)
            return delivered
        opened = (yield from open_way(ctx, target)) if person is None else ''
        if opened is None:
            yield from put_back(ctx, picked, origin)
            return delivered
        if opened and ctx.belief.held is None:
            first = next((o for o in picked if ctx.belief.where(o) == 'tray'), None)
            if first is not None:
                yield call('from_tray', object=first)
        for oid in picked:
            if ctx.belief.where(oid) == 'tray':
                if ctx.belief.held is not None:
                    break
                taken = yield call('from_tray', object=oid)
                if not taken.ok:
                    continue
            if person is not None:
                result = yield call('give', object=oid)
                if not result.ok and target not in ctx.lex.people:
                    result = yield call('place', place=target, object=oid)
                    if result.ok:
                        yield from say(ctx, 'ex_left_here', object=ctx.name(oid),
                                       at=ctx.at(target))
                        delivered.append(oid)
                    continue
            else:
                result = yield call('place', place=target, object=oid)
            if result.ok:
                delivered.append(oid)
            elif person is None:
                yield from say(ctx, 'ex_cant_put', object=ctx.name(oid), at=ctx.at(target))
        yield from close_behind(ctx, opened)
        yield from put_back(ctx, [o for o in picked if o not in delivered], origin)
    return delivered


def put_back(ctx, oids, origin):
    """Put things that could not be delivered back where they came from, and say so.

    A thing with no known origin goes to its home in the lexicon; one with neither stays
    on the tray, and Bhidu says it is there.
    """
    aboard = [o for o in oids if ctx.belief.where(o) in ('hand', 'tray')]
    by_place = {}
    for oid in aboard:
        back = origin.get(oid)
        if back in (None, 'hand', 'tray', PERSON):
            back = ctx.lex.obj(oid).get('home')
        by_place.setdefault(back, []).append(oid)
    for back, things in by_place.items():
        if back is None or not (yield from go(ctx, back)):
            yield from say(ctx, 'ex_still_aboard', objects=ctx.names(things))
            continue
        opened = yield from open_way(ctx, back)
        if opened is None:
            yield from say(ctx, 'ex_still_aboard', objects=ctx.names(things))
            continue
        returned, kept = [], []
        for oid in things:
            if ctx.belief.where(oid) == 'tray':
                if ctx.belief.held is not None and not (yield from free_hand(ctx)):
                    kept.append(oid)
                    continue
                taken = yield call('from_tray', object=oid)
                if not taken.ok:
                    kept.append(oid)
                    continue
            result = yield call('place', place=back, object=oid)
            (returned if result.ok else kept).append(oid)
        if ctx.belief.held is not None:
            yield from free_hand(ctx)
        yield from close_behind(ctx, opened)
        if returned:
            yield from say(ctx, 'ex_put_back', objects=ctx.names(returned), at=ctx.at(back))
        if kept:
            yield from say(ctx, 'ex_still_aboard', objects=ctx.names(kept))


def failed(reason, code=S.NOT_FOUND, **fields):
    return Outcome(False, code, reason, fields)


# ----- the planners, one per intent of task_schema.json -----

def plan_fetch(step, ctx):
    to = step.get('to') or {}
    objects = step['objects']
    if to.get('place') and 'person' not in to:
        done = yield from carry(ctx, objects, place=to['place'])
    else:
        if to.get('place'):
            ctx.belief.speaker_place = to['place']
        done = yield from carry(ctx, objects, person=to.get('person', 'person'))
    return Outcome() if done else failed('ex_failed')


def plan_move(step, ctx):
    done = yield from carry(ctx, step['objects'], place=step['to']['place'])
    return Outcome() if done else failed('ex_failed')


def plan_give(step, ctx):
    done = yield from carry(ctx, step['objects'], person=(step.get('to') or {}).get('person'))
    return Outcome() if done else failed('ex_failed')


def plan_place_here(step, ctx):
    here = ctx.belief.speaker_place or ctx.belief.robot_place
    done = yield from carry(ctx, step['objects'], place=here)
    return Outcome() if done else failed('ex_failed')


def plan_go_to(step, ctx):
    ok = yield from go(ctx, step['to']['place'])
    return Outcome() if ok else failed('', S.UNREACHABLE)


def plan_come_here(step, ctx):
    place = step['to'].get('place') or ctx.belief.speaker_place
    if place is None:
        return failed('where_you', S.NOT_FOUND)
    ok = yield from go(ctx, place)
    return Outcome() if ok else failed('', S.UNREACHABLE)


def plan_dock(step, ctx):
    result = yield call('go_to', place='charger')
    return Outcome() if result.ok else failed('', result.code)


def plan_find(step, ctx):
    missing = []
    for oid in step['objects']:
        result = yield call('find', object=oid, place='')
        where = ctx.belief.where(oid) if result.ok else None
        if where and where != PERSON:
            is_word = ctx.phrase('is_many' if ctx.lex.plural([oid]) else 'is_one')
            yield from say(ctx, 'it_is_at', Object=cap(ctx.name(oid)), at=ctx.at(where),
                           **{'is': is_word})
        else:
            missing.append(oid)
            yield from say(ctx, 'ex_not_found', object=ctx.name(oid))
    return Outcome() if len(missing) < len(step['objects']) else failed('')


def plan_operate(step, ctx):
    """Open or close a door or drawer, standing where it is worked, with the hand free."""
    ok = yield from work_door(ctx, step['fixture'], step['motion'])
    return Outcome() if ok else failed('', S.UNREACHABLE)


def plan_arm(step, ctx):
    result = yield call('arm', preset=step['preset'])
    return Outcome() if result.ok else failed('cant_perform', result.code)


def plan_perform(step, ctx):
    if ctx.belief.held:
        yield from free_hand(ctx)
    result = yield call('perform', routine=step['routine'])
    return Outcome() if result.ok else failed('cant_perform', result.code)


def plan_teach_place(step, ctx):
    return failed('cant_teach', S.UNSUPPORTED)
    yield  # a generator, like the others


def plan_wipe(step, ctx):
    """Fetch the cloth, wipe, go over it once more if a part was missed, put the cloth away.

    The cloth stays in the hand when the next step wipes too.
    """
    belief = ctx.belief
    cloth = belief.held if ctx.lex.obj(belief.held).get('cloth') else next(
        (o for o in ctx.lex.cloths() if belief.where(o) not in (None, PERSON)), None)
    if cloth is None:
        return failed('no_cloth')
    if belief.held != cloth:
        if not (yield from free_hand(ctx)) or not (yield from pick_up(ctx, cloth)):
            return failed('no_cloth')
    place = step['at']['place']
    if not (yield from go(ctx, place)):
        return failed('', S.UNREACHABLE)
    wipe = call('wipe', place=ctx.nav(place), surface=step['surface'],
                spill=step.get('spill', ''))
    result = yield wipe
    if result.ok and result.data.get('covered', 1.0) < WIPED_ENOUGH:
        result = yield wipe
    if not result.ok:
        return failed('ex_cant_wipe', result.code, at=ctx.at(place))
    if result.data.get('covered', 1.0) < WIPED_ENOUGH:
        yield from say(ctx, 'ex_wipe_partial', at=ctx.at(place))
    if (ctx.next_step or {}).get('intent') != 'wipe':
        after = ctx.lex.obj(cloth).get('after_use') or ctx.lex.obj(cloth).get('home')
        if after and (yield from go(ctx, after)):
            yield call('place', place=after, object=cloth)
    return Outcome()


def plan_sort(step, ctx):
    """Pick each thing at a place, show it, ask if it is trash; bin it or put it back."""
    belief = ctx.belief
    place = step['at']['place']
    objects = list(step.get('objects') or [])
    if not objects:
        found = yield call('find', object='', place=place)
        objects = sorted(found.data.get('found', {})) if found.ok else []
    objects = [o for o in objects if ctx.lex.pickable(o)]
    if not objects:
        yield from say(ctx, 'ex_nothing_to_sort', at=ctx.at(place))
        return Outcome()
    yield from free_hand(ctx)
    yes, no = ctx.phrase('yes_word'), ctx.phrase('no_word')
    thrown, kept = [], []
    room = int(ctx.body.get('tray_items', 1))
    for oid in objects:
        if len(belief.tray) >= room:
            yield from empty_tray_into_bin(ctx, thrown)
        if not (yield from pick_up(ctx, oid)):
            continue
        yield call('perform', routine='show')
        answer = yield call('ask', question=cap(ctx.phrase('ex_is_trash', object=ctx.name(oid))),
                            choices=[yes, no], about=oid, lang=ctx.lang)
        choice = answer.data.get('choice', -1) if answer.ok else -1
        if choice == 0:
            stowed = yield call('to_tray', object=oid)
            if not stowed.ok:   # no room: straight to the bin, then carry on
                yield from carry(ctx, [oid], place=ctx.dustbin())
                if belief.where(oid) == ctx.dustbin():
                    thrown.append(oid)
                yield from go(ctx, place)
            continue
        if not (yield from go(ctx, place)):
            break
        back = yield call('place', place=place, object=oid)
        if back.ok:
            kept.append(oid)
    yield from empty_tray_into_bin(ctx, thrown)
    if thrown:
        yield from say(ctx, 'ex_thrown', objects=ctx.names(thrown))
    if kept:
        yield from say(ctx, 'ex_kept', objects=ctx.names(kept), at=ctx.at(place))
    return Outcome()


def empty_tray_into_bin(ctx, thrown):
    """Drop everything on the tray into the dustbin."""
    on_tray = list(ctx.belief.tray)
    if not on_tray:
        return
    bin_place = ctx.dustbin()
    done = yield from carry(ctx, on_tray, place=bin_place)
    thrown.extend(done)


def plan_switch(step, ctx):
    """Press each wall switch from where its board is reached; a rocker only toggles."""
    belief = ctx.belief
    if not (yield from free_hand(ctx)):
        return failed('cant_perform', S.BLOCKED)
    pressed = []
    for sid in step['switches']:
        state = (belief.switches.get(sid) or {}).get('state')
        if state == step['state']:
            continue
        board = (belief.switches.get(sid) or {}).get('board')
        if board and not (yield from go(ctx, board)):
            return failed('', S.UNREACHABLE)
        result = yield call('press', switch=sid)
        if result.ok:
            pressed.append(sid)
        else:
            yield from say(ctx, 'ex_cant_press',
                           appliance=ctx.lex.name('appliance', step['appliance'], ctx.lang))
    if not pressed and any((belief.switches.get(s) or {}).get('state') != step['state']
                           for s in step['switches']):
        return failed('', S.UNREACHABLE)
    remote = (ctx.lex.appliances.get(step['appliance']) or {}).get('remote')
    if step['state'] == 'on' and remote and belief.where(remote) not in (None, PERSON):
        yield from say(ctx, 'ex_standby', appliance=ctx.lex.name(
            'appliance', step['appliance'], ctx.lang), at=ctx.at(belief.where(remote)))
    return Outcome()


PLANNERS = {
    'fetch': plan_fetch, 'move': plan_move, 'give': plan_give, 'place_here': plan_place_here,
    'go_to': plan_go_to, 'come_here': plan_come_here, 'dock': plan_dock, 'find': plan_find,
    'operate': plan_operate, 'arm': plan_arm, 'perform': plan_perform,
    'teach_place': plan_teach_place, 'wipe': plan_wipe, 'sort': plan_sort,
    'switch': plan_switch,
}
