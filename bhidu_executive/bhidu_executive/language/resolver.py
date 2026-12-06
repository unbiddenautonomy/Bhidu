"""
Turn frames into a result: a task goal, a question, a refusal or a spoken answer.

Every mention is looked up in the home and the safety rules are applied.

The resolver never guesses. Several matching things, a missing place, a word matched
only by likeness, a pooja thing or a low recogniser confidence all become a question.
A question's answer patches the frame it came from and resolves the whole command
again, so a command with three steps can ask about the second and still run all three.
"""
from dataclasses import dataclass, field
import re

from bhidu_executive.language import results as R
from bhidu_executive.language.goal import SCHEMA_ID
from bhidu_executive.language.grammar import Frame, Mention
from bhidu_executive.language.results import Question, Result
from bhidu_executive.language.text import fold_phrase


class Stop(Exception):
    """Ends resolution early with a result, such as a question or a refusal."""

    def __init__(self, result):
        super().__init__(result.say)
        self.result = result


@dataclass
class State:
    confirmed: bool = False     # the person said yes to "Shall I ...?"
    replace_ok: bool = False    # the person said yes to stopping the running task


@dataclass
class Context:
    """What one command is resolved against."""

    lexicon: object
    world: object
    checker: object
    lang: str = 'en'            # phrase language: en or hi
    goal_lang: str = 'en'       # en, hi or hinglish, for the goal's log field
    utterance: str = ''
    confidence: float = 1.0
    backend: str = 'grammar'
    last_objects: list = field(default_factory=list)


class Resolver:

    def __init__(self, ctx):
        self.ctx = ctx
        self.lex = ctx.lexicon
        self.world = ctx.world
        self.lang = ctx.lang
        self.settings = self.lex.settings
        self.body = self.lex.body
        self.person = self.lex.default_person

    # ----- the whole command -----

    def resolve(self, frames, state=None):
        state = state or State()
        self._frames, self._state = frames, state
        control = next((f for f in frames if f.intent == 'control'), None)
        if control is not None:
            return Result(R.CONTROL, self.say(control.control), self.lang,
                          control=control.control)
        if len(frames) > int(self.settings.get('max_steps', 3)):
            return self.refusal('too_many_steps')
        steps, answers, risky = [], [], []
        try:
            for frame in frames:
                handler = getattr(self, f'_do_{frame.intent}', self._do_unknown)
                step_list, answer_list, risk = handler(frame)
                steps += step_list
                answers += answer_list
                risky += risk
        except Stop as stop:
            return stop.result
        if not steps:
            return Result(R.ANSWER, ' '.join(answers), self.lang)
        if self.ctx.confidence < float(self.settings.get('min_confidence', 0.6)):
            risky.append('confidence')
        goal = self.ctx.checker.check({
            'schema': SCHEMA_ID, 'utterance': self.ctx.utterance, 'lang': self.ctx.goal_lang,
            'backend': self.ctx.backend, 'confirmed': state.confirmed, 'steps': steps})
        plan = self.plan(steps)
        if not state.confirmed and (risky or self.settings.get('confirm') == 'always'):
            def yes():
                return self.resolve(frames, State(True, state.replace_ok))
            return self.ask_yes_no(self.say('confirm', plan=plan), yes, answers)
        if self.world.busy() and not state.replace_ok:
            def replace():
                return self.resolve(frames, State(state.confirmed, True))
            return self.ask_yes_no(self.say('replace_task', plan=plan), replace, answers)
        say = ' '.join(answers + [self.say('ack', plan=plan)])
        return Result(R.GOAL, say, self.lang, goal=goal, replace=state.replace_ok)

    def plan(self, steps):
        return self.say('then').join(self.summary(s) for s in steps)

    def summary(self, step):
        intent, lang = step['intent'], self.lang
        objects = self.lex.objects_text(step.get('objects', []), lang)
        place = (step.get('to') or {}).get('place')
        if intent == 'fetch':
            if place and 'person' not in step['to']:
                return self.say('do_fetch_to', objects=objects, at=self.lex.at(place, lang))
            return self.say('do_fetch', objects=objects)
        if intent == 'move':
            return self.say('do_move', objects=objects, at=self.lex.at(place, lang))
        if intent in ('give', 'place_here', 'find', 'come_here', 'dock'):
            return self.say(f'do_{intent}', objects=objects)
        if intent == 'go_to':
            return self.say('do_go_to', place=self.lex.name('place', place, lang))
        if intent == 'operate':
            return self.say(f'do_operate_{step["motion"]}',
                            fixture=self.lex.name('fixture', step['fixture'], lang))
        if intent == 'arm':
            return self.say(f'do_arm_{step["preset"]}')
        if intent == 'perform':
            return self.say(f'do_perform_{step["routine"]}')
        if intent == 'teach_place':
            return self.say('do_teach_place', name=step['name'].replace('_', ' '))
        raise ValueError(f'no summary for {intent}')

    # ----- speaking -----

    def say(self, key, **fields):
        return self.lex.phrase(key, self.lang, **fields)

    def refusal(self, key, extra='', **fields):
        text = self.say(key, **fields)
        return Result(R.REFUSAL, f'{text} {extra}'.strip(), self.lang, reason=key)

    def obj_name(self, oid):
        return self.lex.objects_text([oid], self.lang)

    def is_word(self, oids):
        return self.say('is_many' if self.lex.plural(oids) else 'is_one')

    def where_text(self, oids):
        """Say where things are, as 'The TV remote and the AC remote are on the TV bench.'."""
        by_place = {}
        for oid in oids:
            by_place.setdefault(self.world.where(oid), []).append(oid)
        out = []
        for place, group in by_place.items():
            if place is None:
                continue
            out.append(self.say('it_is_at', Object=cap(self.lex.objects_text(group, self.lang)),
                                at=self.lex.at(place, self.lang), **{'is': self.is_word(group)}))
        return ' '.join(out)

    # ----- questions -----

    def ask(self, text, choices, answer, kind, before=()):
        text = cap(text)
        say = ' '.join(list(before) + [text])
        return Result(R.QUESTION, say, self.lang,
                      question=Question(text, choices, answer, kind))

    def ask_yes_no(self, text, on_yes, before=()):
        def answer(words):
            meanings = {k for k, _ in self.lex.answer_meanings(words)}
            if 'yes' in meanings:
                return on_yes()
            if 'no' in meanings:
                return Result(R.ANSWER, self.say('cancel'), self.lang, reason='declined')
            return None
        return self.ask(text, ['yes', 'no'], answer, 'yesno', before)

    def ask_which(self, frame, frames, state, oids):
        names = [self.obj_name(o) for o in oids]
        text = self.say('which', choices=self.say('or').join(cap_first(names)))

        def answer(words):
            chosen = self._match_choice(words, oids)
            if chosen is None:
                meanings = {k for k, _ in self.lex.answer_meanings(words)}
                if 'no' in meanings:
                    return Result(R.ANSWER, self.say('cancel'), self.lang, reason='declined')
                return None
            frame.chosen = chosen
            return self.resolve(frames, state)
        raise Stop(self.ask(text, names, answer, 'choice'))

    def _match_choice(self, words, oids):
        for kind, value in self.lex.answer_meanings(words):
            if kind == 'ordinal' and value < len(oids):
                return [oids[value]]
        spans = self.lex.scan(words, fuzzy=False)
        if any(s.has('all') for s in spans):
            return list(oids)
        named = [v for s in spans for v in s.values('object') if v in oids]
        if named:
            return sorted(set(named), key=oids.index)
        # "TV wala": the choice whose names share the most words with the answer
        said = {w for s in spans if s.kinds() - {'filler'} for w in s.words.split()}
        scores = []
        for oid in oids:
            alias_words = {w for alias in self.lex.obj(oid).get('say', []) for w in alias.split()}
            alias_words -= {'ka', 'ki', 'ke', 'wala', 'the', 'remote'}
            scores.append(len(said & alias_words))
        best = max(scores) if scores else 0
        if best and scores.count(best) == 1:
            return [oids[scores.index(best)]]
        return None

    def ask_place(self, frame, frames, state, key, **fields):
        def answer(words):
            for span in self.lex.scan(words):
                if span.has('here'):
                    frame.chosen_place = 'here'
                    return self.resolve(frames, state)
                places = span.values('place')
                if places:
                    frame.chosen_place = places[0]
                    return self.resolve(frames, state)
            return None
        raise Stop(self.ask(self.say(key, **fields), [], answer, 'place'))

    def ask_thing(self, frame, frames, state):
        def answer(words):
            spans = self.lex.scan(words)
            mentions = [Mention(kind, value, s.words, s.fuzzy) for s in spans
                        for kind in ('object', 'class') for value in s.values(kind)]
            if not mentions:
                return None
            frame.objects = mentions
            return self.resolve(frames, state)
        raise Stop(self.ask(self.say('which_thing'), [], answer, 'object'))

    def check_fuzzy(self, frame, frames, state, mention, kind):
        if not mention.fuzzy or frame.confirmed_words:
            return

        def yes():
            frame.confirmed_words = True
            return self.resolve(frames, state)
        thing = (self.obj_name(mention.value) if kind == 'object' else
                 self.lex.name('place', mention.value, self.lang))
        raise Stop(self.ask_yes_no(self.say('did_you_mean', thing=thing), yes))

    # ----- intents -----
    # Each returns (steps, spoken answers, reasons to confirm first) or raises Stop.

    def _frames_state(self, frame):
        return self._frames, self._state

    run = resolve

    def _do_unknown(self, frame):
        raise Stop(Result(R.NOT_UNDERSTOOD, self.say('not_understood'), self.lang))

    def _do_refuse(self, frame):
        if frame.refusal == 'unknown_word':
            raise Stop(self.refusal('unknown_word', word=' '.join(frame.unknown)))
        raise Stop(self.refusal(frame.refusal))

    def _do_status(self, frame):
        if frame.status == 'battery':
            percent = self.world.battery()
            if percent is None:
                return [], [self.say('battery_unknown')], []
            return [], [self.say('battery', percent=int(round(percent)))], []
        busy = self.world.busy()
        return [], [self.say('doing', task=busy) if busy else self.say('doing_nothing')], []

    def _do_perform(self, frame):
        if frame.routine not in self.body.get('routines', []):
            raise Stop(self.refusal('cant_perform'))
        if self.world.held():
            raise Stop(self.refusal('cant_perform_holding'))
        return [{'intent': 'perform', 'routine': frame.routine}], [], []

    def _do_dock(self, frame):
        return [{'intent': 'dock'}], [], []

    def _do_arm(self, frame):
        if frame.preset not in self.body.get('arm_presets', []):
            raise Stop(self.refusal('cant_perform'))
        return [{'intent': 'arm', 'preset': frame.preset}], [], []

    def _do_operate(self, frame):
        if not self.body.get('doors'):
            raise Stop(self.refusal(
                'cant_open' if frame.motion == 'open' else 'cant_close',
                fixture=self.lex.name('fixture', frame.fixture, self.lang)))
        return [{'intent': 'operate', 'fixture': frame.fixture, 'motion': frame.motion}], [], []

    def _do_appliance(self, frame):
        entry = self.lex.appliances.get(frame.appliance) or {}
        refusal = self.say(f'cant_switch_{frame.motion}',
                           appliance=self.lex.name('appliance', frame.appliance, self.lang))
        remote = entry.get('remote')
        if remote and self.world.known(remote) and self.world.held() != remote:
            def yes():
                fetch = Frame('fetch', objects=[Mention('object', remote, remote)])
                return Resolver(self.ctx).run([fetch], State(True))
            raise Stop(self.ask_yes_no(
                self.say('offer_remote', objects=self.obj_name(remote)), yes, [refusal]))
        raise Stop(Result(R.REFUSAL, refusal, self.lang, reason=f'cant_switch_{frame.motion}'))

    def _do_teach_place(self, frame):
        if not self.body.get('teach_places'):
            raise Stop(self.refusal('cant_teach'))
        name = re.sub(r'[^a-z0-9]+', '_', (frame.name or '').lower()).strip('_')
        if not name or not name[0].isalpha():
            raise Stop(Result(R.NOT_UNDERSTOOD, self.say('not_understood'), self.lang))
        return [{'intent': 'teach_place', 'name': name}], [], []

    def _do_go_to(self, frame):
        frames, state = self._frames_state(frame)
        place = frame.chosen_place
        if place is None and frame.dest is not None:
            if frame.dest.kind in ('here', 'person'):
                return self._do_come_here(frame)
            self.check_fuzzy(frame, frames, state, frame.dest, 'place')
            place = frame.dest.value
        if place is None:
            self.ask_place(frame, frames, state, 'where_go')
        if place == 'here':
            return self._do_come_here(frame)
        if place == 'charger':
            return self._do_dock(frame)
        self._reachable_place(place)
        return [{'intent': 'go_to', 'to': {'place': place}}], [], []

    def _do_come_here(self, frame):
        frames, state = self._frames_state(frame)
        place = frame.chosen_place if frame.chosen_place not in (None, 'here') else None
        place = place or self.world.speaker_place()
        if place is None:
            self.ask_place(frame, frames, state, 'where_you')
        return [{'intent': 'come_here', 'to': {'person': self.person, 'place': place}}], [], []

    def _do_find(self, frame):
        oids = self.objects(frame, 'find')
        known = [o for o in oids if self.world.where(o)]
        unknown = [o for o in oids if not self.world.where(o)]
        answers = [self.where_text(known)] if known else []
        steps = [{'intent': 'find', 'objects': unknown}] if unknown else []
        return steps, answers, []

    def _do_fetch(self, frame):
        oids = self.objects(frame, 'fetch')
        risky = self.check_objects(frame, oids, offer=True)
        step = {'intent': 'fetch', 'objects': oids, 'to': self.destination(frame)}
        source = self.source_place(frame)
        if source:
            step['from'] = source
        return [step], [], risky

    def _do_move(self, frame):
        frames, state = self._frames_state(frame)
        oids = self.objects(frame, 'move')
        risky = self.check_objects(frame, oids)
        place = frame.chosen_place
        if place is None and frame.dest is not None:
            if frame.dest.kind == 'person':
                return self._do_fetch(frame)
            if frame.dest.kind == 'here':
                place = 'here'
            else:
                self.check_fuzzy(frame, frames, state, frame.dest, 'place')
                place = frame.dest.value
        if place is None:
            self.ask_place(frame, frames, state, 'where_put',
                           objects=self.lex.objects_text(oids, self.lang))
        if place == 'here':
            return [{'intent': 'place_here', 'objects': oids}], [], risky
        self._reachable_place(place)
        return [{'intent': 'move', 'objects': oids, 'to': {'place': place}}], [], risky

    def _do_give(self, frame):
        oids = self.objects(frame, 'give')
        held_or_tray = [self.world.held()] if self.world.held() else self.world.tray()
        if all(o in held_or_tray for o in oids):
            to = {'person': self.person}
            return [{'intent': 'give', 'objects': oids, 'to': to}], [], []
        return self._do_fetch(frame)

    def _do_place_here(self, frame):
        oids = self.objects(frame, 'give')
        return [{'intent': 'place_here', 'objects': oids}], [], []

    def _do_put_away(self, frame):
        if frame.chosen_place is not None:
            return self._do_move(frame)
        explicit = [m for m in frame.objects if m.kind != 'class']
        if frame.chosen is not None or explicit:
            oids = self.objects(frame, 'put_away')
            risky = self.check_objects(frame, oids)
            missing = [o for o in oids if not self.lex.obj(o).get('home')]
            if missing:
                frames, state = self._frames_state(frame)
                self.ask_place(frame, frames, state, 'where_put',
                               objects=self.lex.objects_text(missing, self.lang))
            away = [o for o in oids if self.world.where(o) != self.lex.obj(o)['home']]
            if not away:
                return [], [self.say('already_there', Object=cap(self.lex.objects_text(
                    oids, self.lang)), at=self.lex.at(self.lex.obj(oids[0])['home'], self.lang),
                    **{'is': self.is_word(oids)})], []
        else:
            classes = [m.value for m in frame.objects if m.kind == 'class']
            pool = ([o for c in classes for o in self.lex.members(c)] if classes
                    else list(self.lex.objects))
            away = [o for o in pool
                    if self.lex.obj(o).get('home') and self.world.where(o)
                    and self.world.where(o) != self.lex.obj(o)['home']
                    and self.lex.pickable(o) and not self.behind(o)
                    and not self.lex.obj(o).get('confirm')]
            away = away[:int(self.settings.get('tidy_max_objects', 6))]
            risky = []
            if not away:
                return [], [self.say('nothing_to_tidy')], []
        steps = {}
        for oid in away:
            steps.setdefault(self.lex.obj(oid)['home'], []).append(oid)
        return ([{'intent': 'move', 'objects': group, 'to': {'place': home}}
                 for home, group in steps.items()], [], risky)

    # ----- things -----

    def objects(self, frame, purpose):
        """Return object ids for a frame's mentions, asking when they don't name one thing."""
        frames, state = self._frames_state(frame)
        if frame.chosen is not None:
            return list(frame.chosen)
        mentions = frame.objects
        # A named object beats a class word said in the same breath ("paani ki bottle").
        named = {m.words for m in mentions if m.kind == 'object'}
        mentions = [m for m in mentions if not (m.kind == 'class' and m.words in named)]
        oids = []
        for mention in mentions:
            if mention.kind == 'pronoun':
                oids += self.pronoun(frame, frames, state)
            elif mention.kind == 'object':
                self.check_fuzzy(frame, frames, state, mention, 'object')
                oids.append(mention.value)
            elif mention.kind == 'class':
                oids += self.class_members(frame, frames, state, mention, purpose)
        out = []
        for oid in oids:
            if oid not in out:
                out.append(oid)
        if not out:
            self.ask_thing(frame, frames, state)
        return out

    def pronoun(self, frame, frames, state):
        if self.world.held():
            return [self.world.held()]
        if self.world.tray():
            return self.world.tray()
        if self.ctx.last_objects:
            return list(self.ctx.last_objects)
        self.ask_thing(frame, frames, state)

    def class_members(self, frame, frames, state, mention, purpose):
        cls = mention.value
        entry = self.lex.classes.get(cls) or {}
        if entry.get('never') and purpose != 'find':
            raise Stop(self.refusal(f'never_{entry["never"]}'))
        members = self.lex.members(cls)
        known = [o for o in members if self.world.known(o)] or members
        if purpose == 'find':
            return known
        if frame.source is not None or frame.cold:
            source = self.source_place(frame, cls=cls)
            here = [o for o in known if self.same_place(self.world.where(o), source)]
            known = here or known
        usable = [o for o in known if self.lex.pickable(o) and not self.behind(o)]
        if not usable:
            self.check_objects(frame, known[:1], offer=False)
            raise Stop(self.refusal('cant_pick', object=self.obj_name(known[0])))
        if frame.every or entry.get('pair') or len(usable) == 1:
            return usable
        lying = self.lying_around(frame, entry, mention, usable)
        if lying:
            return lying
        self.ask_which(frame, frames, state, usable[:int(self.settings.get('max_choices', 4))])

    def lying_around(self, frame, entry, mention, usable):
        """Return the things out of place when a plural class word goes somewhere.

        "Kapde tokri mein daal do" means the clothes lying around, not the folded
        dupatta in the dressing table.
        """
        many = {fold_phrase(w) for w in entry.get('many', [])}
        if fold_phrase(mention.words) not in many or frame.dest is None:
            return []
        to = frame.chosen_place or frame.dest.value
        return [o for o in usable if self.world.where(o)
                and self.world.where(o) not in (self.lex.obj(o).get('home'), to)]

    def check_objects(self, frame, oids, offer=False):
        """Refuse what Bhidu must not or cannot take; return reasons to confirm first."""
        risky = []
        for oid in oids:
            if oid == 'on_tray':
                continue
            entry = self.lex.obj(oid)
            never = self.lex.never(oid)
            where = self.world.where(oid)
            if never:
                extra = ''
                if where:
                    extra = self.say('it_is_at', Object=self.they(oid),
                                     at=self.lex.at(where, self.lang),
                                     **{'is': self.is_word([oid])})
                raise Stop(self.refusal(f'never_{never}', extra))
            if not entry.get('pick', True):
                why = entry.get('why')
                name = cap(self.obj_name(oid))
                if why == 'heavy':
                    key, fields = 'too_heavy', {'object': name, 'grams': int(round(
                        float(self.body.get('payload_kg', 0.25)) * 1000))}
                elif why == 'flat' and where:
                    key, fields = 'too_flat', {'object': name, 'at': self.lex.at(where, self.lang)}
                elif why == 'wide':
                    key, fields = 'too_wide', {'object': name}
                else:
                    key, fields = 'cant_pick', {'object': self.obj_name(oid)}
                self.offer_instead(frame, oid, key, self.say(key, **fields), offer)
            if self.behind(oid):
                fixture = self.lex.place(where)['behind']
                text = self.say('cant_open', fixture=self.lex.name('fixture', fixture, self.lang))
                self.offer_instead(frame, oid, 'cant_open', text, offer)
            if entry.get('confirm'):
                risky.append(f'confirm {oid}')
        return risky

    def they(self, oid):
        return {'en': 'They' if self.lex.plural([oid]) else 'It',
                'hi': 'Woh'}.get(self.lang, 'It')

    def offer_instead(self, frame, oid, key, text, offer):
        """Refuse with text, offering a usable thing of the same class to fetch instead."""
        cls = self.lex.obj(oid).get('class')
        alternatives = [o for o in self.lex.members(cls) if o != oid and self.lex.pickable(o)
                        and not self.behind(o) and self.world.where(o)] if cls else []
        if not (offer and alternatives):
            raise Stop(Result(R.REFUSAL, text, self.lang, reason=key))
        alt = alternatives[0]
        return self.offer_alternative(frame, alt, text)

    def offer_alternative(self, frame, alt, text):
        to = self.destination(frame)

        def yes():
            fetch = Frame('fetch', objects=[Mention('object', alt, alt)], dest=frame.dest)
            if to.get('place') and 'person' not in to:
                fetch.dest = Mention('place', to['place'], to['place'])
            return Resolver(self.ctx).run([fetch], State(True))
        question = self.say('offer_alt', objects=self.obj_name(alt),
                            place=self.lex.name('place', self.world.where(alt), self.lang))
        raise Stop(self.ask_yes_no(question, yes, [text]))

    # ----- places -----

    def behind(self, oid):
        where = self.world.where(oid)
        return bool(where and self.lex.place(where).get('behind') and not self.body.get('doors'))

    def same_place(self, a, b):
        if a is None or b is None:
            return False
        if a == b:
            return True
        pa, pb = self.lex.place(a), self.lex.place(b)
        return bool(pa.get('surface') and pa.get('surface') == pb.get('surface'))

    def source_place(self, frame, cls=None):
        """Return the place things come from; "from the fridge" means from inside it."""
        if frame.source is None and not frame.cold:
            return None
        place = frame.source.value if frame.source is not None else None
        if frame.cold and (place is None or self.lex.place(place).get('inside')):
            place = 'fridge_inside' if 'fridge_inside' in self.lex.places else place
        elif place and self.lex.place(place).get('inside') and frame.intent == 'fetch':
            place = self.lex.place(place)['inside']
        door = self.lex.place(place).get('behind')
        if door and not self.body.get('doors'):
            text = self.say('cant_open', fixture=self.lex.name('fixture', door, self.lang))
            usable = [o for o in (self.lex.members(cls) if cls else [])
                      if self.lex.pickable(o) and not self.behind(o) and self.world.where(o)]
            if usable:
                self.offer_alternative(frame, usable[0], text)
            raise Stop(Result(R.REFUSAL, text, self.lang, reason='cant_open'))
        return place

    def destination(self, frame):
        """Return where a fetched thing goes: a place, or the person and their place if known."""
        if frame.chosen_place not in (None, 'here'):
            return {'place': frame.chosen_place}
        if frame.dest is not None and frame.dest.kind == 'place':
            self._reachable_place(frame.dest.value)
            return {'place': frame.dest.value}
        person = (frame.dest.value if frame.dest is not None and frame.dest.kind == 'person'
                  and frame.dest.value else self.person)
        to = {'person': person}
        if self.world.speaker_place():
            to['place'] = self.world.speaker_place()
        return to

    def _reachable_place(self, place):
        door = self.lex.place(place).get('behind')
        if door and not self.body.get('doors'):
            raise Stop(self.refusal('cant_open',
                                    fixture=self.lex.name('fixture', door, self.lang)))


def cap(text):
    return text[:1].upper() + text[1:] if text else text


def cap_first(names):
    return [cap(names[0])] + list(names[1:]) if names else names
