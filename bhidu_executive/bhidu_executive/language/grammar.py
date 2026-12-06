"""
The fixed-grammar backend of language to goal, from a command's text to frames.

A frame is one step as said: an intent and the raw mentions of things, places and
people, before they are looked up in the home (resolver.py does that). The command
is split into steps at "phir", "then" and the like, and at "aur" or "and" when both
sides have a command word. Each step's intent comes from an ordered list of rules
over its command words (grammar.yaml) and mentions (lexicon.yaml).

A later LLM backend returns the same frames, so the resolver, the safety rules and
the questions stay the same whichever backend understood the command.
"""
from dataclasses import dataclass, field

from bhidu_executive.language.text import tokens

TEACH_WORDS = {'remember', 'this', 'spot', 'place', 'jagah', 'is', 'iss', 'ye', 'yeh', 'ko',
               'ka', 'naam', 'hai', 'yaad', 'rakho', 'as', 'call', 'the', 'a', 'please', 'bhidu',
               'karo', 'rakh', 'lo'}
CONTROL_CUES = ('cancel', 'pause', 'resume')
ROUTINES = {'dance': 'dance', 'wave': 'wave', 'namaste': 'namaste'}


@dataclass
class Mention:
    kind: str           # object, class, pronoun, liquid, place, person, here
    value: object       # an id from the lexicon, or None
    words: str          # as said
    fuzzy: str = ''     # the known phrase it was taken for, when matched by likeness


@dataclass
class Frame:
    intent: str                     # see the rules in _interpret
    words: str = ''
    objects: list = field(default_factory=list)   # Mentions
    dest: Mention = None
    source: Mention = None
    fixture: str = None
    appliance: str = None
    motion: str = None              # open, close, on, off
    routine: str = None
    preset: str = None
    control: str = None             # pause, resume, cancel
    status: str = None              # battery, doing
    refusal: str = None             # a phrases.yaml key
    name: str = None                # teach_place
    every: bool = False             # dono, sab, both: all the matching things
    cold: bool = False
    spill: bool = False             # a spill word was said
    report: bool = False            # only a spill was said, with no command: offer to wipe
    unknown: list = field(default_factory=list)   # unknown words, as said
    # Filled in by answers to Bhidu's questions.
    chosen: list = None             # object ids
    chosen_place: str = None
    confirmed_words: bool = False
    known_state: str = None         # on or off, when the person said what a switch is now
    more_appliances: list = field(default_factory=list)


class GrammarBackend:
    name = 'grammar'

    def __init__(self, lexicon):
        self.lex = lexicon

    def parse(self, text):
        """Return frames for each step of the command, in order; none when nothing was said."""
        words = tokens(text)
        spans = self.lex.scan(words)
        frames = []
        for clause in self._clauses(spans):
            frame = self._interpret(clause, words)
            if frame is None:
                continue
            if frames and self._carries_on(frames[-1], frame):
                frames[-1].intent, frames[-1].dest = 'move', frame.dest
                frames[-1].words += ' ' + frame.words
                continue
            frames.append(frame)
        return self._absorb_sort(frames)

    @staticmethod
    def _carries_on(first, then):
        """Tell whether a step only says where the last one's things go.

        "Kapde uthao aur tokri mein daal do" and "pick up the shirt, then put it in the
        basket" are one move, not a tidy-up followed by a second move of the same things.
        """
        return (first.intent == 'put_away' and first.dest is None and first.objects
                and then.intent == 'move' and then.dest is not None
                and then.dest.kind == 'place'
                and all(m.kind == 'pronoun' for m in then.objects))

    @staticmethod
    def _absorb_sort(frames):
        """Make one sort step of a command that sorts, whatever else it says on the way.

        "Coffee table ki cheezein uthao aur poochho kachra hai kya" is one sort of the coffee
        table, not a tidy-up followed by a sort.
        """
        sort = next((f for f in frames if f.intent == 'sort'), None)
        if sort is None or len(frames) == 1:
            return frames
        others = [f for f in frames if f is not sort]
        if not all(f.intent in ('sort', 'put_away', 'clear', 'move', 'unknown', 'find')
                   or f.refusal == 'unknown_word' for f in others):
            return frames
        for f in others:
            sort.dest = sort.dest or f.dest or f.source
            sort.words = f'{f.words} {sort.words}'
        return [sort]

    # ----- splitting -----

    def _clauses(self, spans):
        parts, current = [], []
        for span in spans:
            if span.has('then'):
                parts.append(current)
                current = []
            else:
                current.append(span)
        parts.append(current)
        clauses = []
        for part in parts:
            clauses.extend(self._split_also(part))
        return [c for c in clauses if any(not self._ignorable(s) for s in c)]

    def _split_also(self, spans):
        """Split at aur / and only when both sides have a command word."""
        out, start = [], 0
        for i, span in enumerate(spans):
            if span.kinds() == {'also'} or (span.has('also') and not span.has('cue')):
                left, right = spans[start:i], spans[i + 1:]
                right_end = next((j for j, s in enumerate(right) if s.has('also')), len(right))
                if self._has_cue(left) and self._has_cue(right[:right_end]):
                    out.append(left)
                    start = i + 1
        out.append(spans[start:])
        return out

    @staticmethod
    def _has_cue(spans):
        return any(s.has('cue') for s in spans)

    @staticmethod
    def _ignorable(span):
        return span.kinds() <= {'filler', 'also', 'then'}

    # ----- one step -----

    def _interpret(self, spans, words):
        said = ' '.join(s.words for s in spans)
        cues = {v for s in spans for v in s.values('cue')}
        frame = Frame(intent='unknown', words=said)
        frame.every = any(s.has('all') for s in spans)
        frame.cold = any(s.has('cold') for s in spans)
        frame.unknown = [s.words for s in spans if s.kinds() == {'word'}]
        entity_kinds = {'object', 'class', 'place', 'fixture', 'appliance', 'person'}
        entities = [s for s in spans if s.kinds() & entity_kinds]
        has_arm = any(s.has('arm') for s in spans)
        liquids = {v for s in spans for v in s.values('liquid')}
        spill = any(s.has('spill') for s in spans)
        has_things = any((s.has('object') or s.has('class')) and not s.has('liquid')
                         for s in spans)

        if 'teach' in cues:
            name = [w for s in spans for w in s.words.split() if w not in TEACH_WORDS
                    and not s.has('cue', 'teach')]
            frame.intent, frame.name = 'teach_place', ' '.join(name)
            return frame
        control = [c for c in CONTROL_CUES if c in cues]
        other = {'dock', 'come', 'fetch', 'battery', 'doing', 'dance', 'wave', 'namaste'}
        if control and not entities and not cues & other:
            frame.intent, frame.control = 'control', control[0]
            return frame
        if 'battery' in cues or 'doing' in cues:
            frame.intent, frame.status = 'status', 'battery' if 'battery' in cues else 'doing'
            return frame
        routine = next((ROUTINES[c] for c in ('dance', 'wave', 'namaste') if c in cues), None)
        if routine:
            frame.intent, frame.routine = 'perform', routine
            return frame
        if 'receive' in cues:
            return self._refuse(frame, 'cant_receive')
        if 'dock' in cues:
            frame.intent = 'dock'
            return frame
        if 'sort' in cues:
            frame.intent = 'sort'
            frame.dest, frame.source = self._places(spans, cues)
            return frame
        appliances = [v for s in entities for v in s.values('appliance')]
        if appliances and cues & {'switch_on', 'switch_off', 'close', 'open', 'ignite'}:
            frame.intent, frame.appliance = 'appliance', appliances[0]
            frame.more_appliances = appliances[1:]   # "the main light and the fan"
            frame.motion = 'off' if cues & {'switch_off', 'close'} else 'on'
            return frame
        if 'ignite' in cues:
            return self._refuse(frame, 'cant_fire')
        if 'wipe' in cues or (spill and not has_things and (
                cues & {'put_away', 'sweep', 'pick_up'} or not cues)):
            frame.intent, frame.spill, frame.report = 'wipe', spill, spill and not cues
            frame.dest, frame.source = self._places(spans, cues)
            return frame
        if 'other' in liquids:
            return self._refuse(frame, 'cant_open_drink')
        if 'pour' in cues or ('water' in liquids and 'put' in cues):
            return self._refuse(frame, 'cant_pour')
        if 'sweep' in cues:
            return self._refuse(frame, 'cant_sweep')
        if 'fold' in cues:
            if has_arm:
                frame.intent, frame.preset = 'arm', 'stow'
                return frame
            return self._refuse(frame, 'cant_fold')
        if 'change' in cues and any(s.has('object', 'bedsheet_stack') for s in entities):
            return self._refuse(frame, 'cant_bedsheet')
        if has_arm and cues & {'arm_down', 'arm_up', 'stow', 'put_away'}:
            frame.intent = 'arm'
            frame.preset = ('floor' if 'arm_down' in cues else
                            'table' if 'arm_up' in cues else 'stow')
            return frame
        fixture = next((v for s in entities for v in s.values('fixture')), None)
        if fixture and cues & {'open', 'close'}:
            frame.intent, frame.fixture = 'operate', fixture
            frame.motion = 'open' if 'open' in cues else 'close'
            return frame

        frame.objects = self._objects(spans)
        frame.dest, frame.source = self._places(spans, cues)
        if 'throw' in cues and frame.dest is None and 'dustbin' in self.lex.places:
            frame.dest = Mention('place', 'dustbin', '')
        if not frame.objects and not frame.unknown and cues & {'put', 'give', 'carry', 'throw'} \
                and not cues & {'go', 'come'}:
            frame.objects = [Mention('pronoun', None, '')]  # "bed pe rakh do": put it there
        if 'find' in cues:
            frame.intent = 'find'
            return frame if frame.objects else self._unknown(frame)
        if frame.objects:
            return self._with_objects(frame, cues)
        if 'put_away' in cues:
            # "Dining table saaf karo": put away what is on it.
            place = frame.source or frame.dest
            frame.intent = 'clear' if place and place.kind == 'place' else 'put_away'
            frame.source = place if frame.intent == 'clear' else None
            return frame
        if 'come' in cues or ('go' in cues and frame.dest and frame.dest.kind == 'here'):
            frame.intent = 'come_here'
            return frame
        if 'go' in cues or 'carry' in cues:
            if frame.dest and frame.dest.kind == 'place' and frame.dest.value == 'charger':
                frame.intent = 'dock'
            else:
                frame.intent = 'go_to'
            return frame
        return self._unknown(frame, cues)

    def _with_objects(self, frame, cues):
        dest = frame.dest
        pronoun_only = all(m.kind == 'pronoun' for m in frame.objects)
        if 'throw' in cues:
            frame.intent = 'move'
        elif 'put_away' in cues:
            frame.intent = 'put_away'
        elif 'fetch' in cues:
            frame.intent = 'fetch'
        elif 'give' in cues:
            frame.intent = 'give' if pronoun_only and not (dest and dest.kind == 'place') \
                else 'fetch'
        elif 'carry' in cues and dest is None and 'put' not in cues:
            frame.intent = 'put_away'   # "plates le jao", "take the plates": to where they go
        elif cues & {'put', 'carry'}:
            frame.intent = 'place_here' if (dest and dest.kind == 'here') or (
                dest is None and pronoun_only and 'put' in cues) else 'move'
        elif 'pick_up' in cues:
            frame.intent = 'move' if dest and dest.kind == 'place' else 'put_away'
        elif dest and dest.kind == 'place':
            frame.intent = 'move'
        else:
            frame.intent = 'unknown'
        return frame

    def _unknown(self, frame, cues=()):
        acting = set(cues) & {'fetch', 'give', 'put', 'carry', 'pick_up', 'find', 'put_away'}
        if acting and frame.unknown and not frame.objects:
            frame.intent, frame.refusal = 'refuse', 'unknown_word'
        else:
            frame.intent = 'unknown'
        return frame

    @staticmethod
    def _refuse(frame, key):
        frame.intent, frame.refusal = 'refuse', key
        return frame

    # ----- mentions -----

    def _objects(self, spans):
        out = []
        for i, span in enumerate(spans):
            for kind in ('object', 'class'):
                for value in span.values(kind):
                    out.append(Mention(kind, value, span.words, span.fuzzy))
            if span.has('liquid', 'water') and not span.has('class'):
                out.append(Mention('class', 'water_bottle', span.words))
            if span.has('pronoun') and not self._before_place(spans, i):
                out.append(Mention('pronoun', None, span.words))
        # Exact matches beat likeness, and a named object beats a class word for the same span.
        return out

    @staticmethod
    def _before_place(spans, i):
        """Tell whether a pronoun starts a place, as 'is jagah' (this spot) does."""
        return i + 1 < len(spans) and spans[i + 1].has('here')

    def _places(self, spans, cues):
        """Find the place or person a step goes to, and the place it takes from."""
        dest = source = None
        fetching = bool(cues & {'fetch', 'find'})
        for i, span in enumerate(spans):
            before = self._neighbour(spans, i, -1)
            after = self._neighbour(spans, i, +1)
            if span.has('me') and not (before and before.kinds() & {'place', 'object', 'class'}):
                dest = dest or Mention('person', None, span.words)
                continue
            if span.has('person'):
                dest = dest or Mention('person', span.values('person')[0], span.words)
                continue
            if span.has('here') and not span.has('place'):
                dest = dest or Mention('here', None, span.words)
                continue
            places = span.values('place')
            if not places:
                continue
            mention = Mention('place', places[0], span.words, span.fuzzy)
            if (after and after.has('from_after')) or (before and before.has('from_before')):
                source = source or mention
            elif (after and after.kinds() & {'to_after', 'me'}) or (
                    before and before.has('to_before')):
                dest = dest or mention
            elif fetching:
                source = source or mention
            else:
                dest = dest or mention
        return dest, source

    @staticmethod
    def _neighbour(spans, i, step):
        j = i + step
        while 0 <= j < len(spans) and spans[j].kinds() == {'filler'}:
            j += step
        return spans[j] if 0 <= j < len(spans) else None
