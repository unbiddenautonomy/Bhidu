"""
The words Bhidu knows, and the scanner that finds them in a command.

The words come from lexicon.yaml (the home) and grammar.yaml (command words).

The scanner folds every token (text.fold) and takes the longest known phrase at each
position, so "tv ka remote" is one object, not the TV and a remote. A phrase can mean
several things at once, such as "fridge" (a place and a door) or "band karo" (close,
stop or switch off); the grammar decides from the rest of the command. Words left
unknown get one more try by spelling likeness, which the resolver confirms with a
question before acting on.
"""
from dataclasses import dataclass, field
import difflib
import os
import re

from bhidu_executive.language.text import fold, fold_phrase, tokens
import yaml

ENTITY_KINDS = ('object', 'class', 'place', 'fixture', 'appliance', 'person')
# grammar.yaml lists that are a single kind of word: (yaml key, meaning kind)
ROMAN_WORD = re.compile(r"[A-Za-z][A-Za-z']*")
PUNCTUATION = '.,!?;:"()[]{}'
WORD_LISTS = (
    ('fillers', 'filler'), ('then', 'then'), ('also', 'also'), ('all', 'all'), ('me', 'me'),
    ('here', 'here'), ('pronouns', 'pronoun'), ('arm', 'arm'), ('cold', 'cold'),
    ('spill', 'spill'), ('to_after', 'to_after'), ('to_before', 'to_before'),
    ('from_after', 'from_after'), ('from_before', 'from_before'),
)


def config_dir():
    """Return the source config folder when run from the repository, else the installed one."""
    here = os.path.dirname(os.path.abspath(__file__))
    source = os.path.normpath(os.path.join(here, '..', '..', 'config'))
    if os.path.isfile(os.path.join(source, 'lexicon.yaml')):
        return source
    from ament_index_python.packages import get_package_share_directory
    return os.path.join(get_package_share_directory('bhidu_executive'), 'config')


def load_yaml(path):
    with open(path, encoding='utf-8') as stream:
        return yaml.safe_load(stream) or {}


@dataclass
class Span:
    """Tokens start..end of a command and every meaning they can have."""

    start: int
    end: int
    words: str
    meanings: list = field(default_factory=list)  # (kind, value) pairs
    fuzzy: str = ''  # the known phrase it was taken for, when matched by likeness

    def kinds(self):
        return {kind for kind, _ in self.meanings}

    def values(self, kind):
        return [value for k, value in self.meanings if k == kind]

    def has(self, kind, value=None):
        return any(k == kind and (value is None or v == value) for k, v in self.meanings)


class Lexicon:

    def __init__(self, lexicon, grammar, phrases, settings, devanagari=None):
        self.objects = lexicon.get('objects') or {}
        self.classes = lexicon.get('classes') or {}
        self.places = lexicon.get('places') or {}
        self.fixtures = lexicon.get('fixtures') or {}
        self.appliances = lexicon.get('appliances') or {}
        self.people = lexicon.get('people') or {}
        self.grammar = grammar
        self.phrases = phrases
        self.settings = settings
        self.body = settings.get('body') or {}
        devanagari = devanagari or {}
        self.devanagari = dict(devanagari.get('english') or {})
        self.devanagari.update(devanagari.get('hindi') or {})
        self.written = set()   # every word of every phrase, as written in the YAML
        self.default_person = next(
            (pid for pid, p in self.people.items() if p.get('default')),
            next(iter(self.people), 'person'))
        self.index = {}
        self._entity_phrases = []
        for kind, table in (('object', self.objects), ('class', self.classes),
                            ('place', self.places), ('fixture', self.fixtures),
                            ('appliance', self.appliances), ('person', self.people)):
            for key, entry in table.items():
                for said in entry.get('say') or []:
                    self._add(said, kind, key)
                    self._entity_phrases.append((' '.join(fold_phrase(said)), kind, key, said))
        for intent, words in (grammar.get('cues') or {}).items():
            for said in words:
                self._add(said, 'cue', intent)
        for name, kind in WORD_LISTS:
            for said in grammar.get(name) or []:
                self._add(said, kind, None)
        for kind, words in (grammar.get('liquids') or {}).items():
            for said in words:
                self._add(said, 'liquid', kind)
        self.max_len = max(len(k) for k in self.index)
        self.answers = {}
        answer_words = list(grammar.get('yes') or []) + list(grammar.get('no') or [])
        answer_words += [w for words in grammar.get('ordinals') or [] for w in words]
        self.written.update(w for said in answer_words for w in str(said).lower().split())
        for said in grammar.get('yes') or []:
            self.answers.setdefault(fold_phrase(said), []).append(('yes', None))
        for said in grammar.get('no') or []:
            self.answers.setdefault(fold_phrase(said), []).append(('no', None))
        for number, words in enumerate(grammar.get('ordinals') or []):
            for said in words:
                self.answers.setdefault(fold_phrase(str(said)), []).append(('ordinal', number))
        self.hindi_markers = {fold_phrase(w)[0] for w in grammar.get('hindi_markers') or []}

    @classmethod
    def load(cls, folder=None, **overrides):
        folder = folder or config_dir()
        parts = {name: load_yaml(os.path.join(folder, f'{name}.yaml'))
                 for name in ('lexicon', 'grammar', 'phrases', 'language')}
        settings = dict(parts['language'])
        settings.update(overrides)
        script = os.path.join(folder, 'devanagari.yaml')
        devanagari = load_yaml(script) if os.path.isfile(script) else {}
        return cls(parts['lexicon'], parts['grammar'], parts['phrases'], settings, devanagari)

    def _add(self, said, kind, value):
        self.written.update(w.strip(PUNCTUATION) for w in str(said).lower().split())
        key = fold_phrase(str(said))
        if not key:
            return
        meanings = self.index.setdefault(key, [])
        if (kind, value) not in meanings:
            meanings.append((kind, value))

    # ----- scanning -----

    def scan(self, words, fuzzy=True):
        """Return spans over the tokens, taking the longest known phrase first."""
        keys = fold_phrase(' '.join(words))
        spans = []
        i = 0
        while i < len(keys):
            for n in range(min(self.max_len, len(keys) - i), 0, -1):
                meanings = self.index.get(keys[i:i + n])
                if meanings:
                    spans.append(Span(i, i + n, ' '.join(words[i:i + n]), list(meanings)))
                    i += n
                    break
            else:
                spans.append(Span(i, i + 1, words[i], [('word', words[i])]))
                i += 1
        if fuzzy:
            spans = self._fuzzy(spans, keys)
        return spans

    def _fuzzy(self, spans, keys):
        """Give unknown words a second chance by spelling likeness to known things."""
        threshold = float(self.settings.get('fuzzy_score', 0.84))
        out = []
        i = 0
        while i < len(spans):
            if spans[i].kinds() != {'word'}:
                out.append(spans[i])
                i += 1
                continue
            best = None
            for n in (3, 2, 1):
                run = spans[i:i + n]
                if len(run) < n or any(s.kinds() != {'word'} for s in run):
                    continue
                text = ' '.join(keys[run[0].start:run[-1].end])
                if len(text) < 4:
                    continue
                for phrase, kind, value, said in self._entity_phrases:
                    score = difflib.SequenceMatcher(None, text, phrase).ratio()
                    if score >= threshold and (best is None or score > best[0]):
                        best = (score, n, kind, value, said)
            if best is None:
                out.append(spans[i])
                i += 1
                continue
            _, n, kind, value, said = best
            run = spans[i:i + n]
            out.append(Span(run[0].start, run[-1].end, ' '.join(s.words for s in run),
                            [(kind, value)], fuzzy=said))
            i += n
        return out

    def answer_meanings(self, words):
        """Return yes, no or an ordinal, when the whole answer is one of them."""
        key = fold_phrase(' '.join(words))
        kept = tuple(k for k in key if self.index.get((k,)) != [('filler', None)])
        return self.answers.get(key) or self.answers.get(kept) or []

    def is_hindi(self, words):
        return any(k in self.hindi_markers for k in fold_phrase(' '.join(words)))

    # ----- facts about things -----

    def obj(self, oid):
        return self.objects.get(oid) or {}

    def place(self, pid):
        return self.places.get(pid) or {}

    def surfaces(self):
        """Return the furniture tops places stand for, such as dining_table."""
        return {p['surface'] for p in self.places.values() if p.get('surface')}

    def cloths(self):
        """Return the objects Bhidu wipes with."""
        return [oid for oid, o in self.objects.items() if o.get('cloth')]

    def members(self, cls):
        return [oid for oid, o in self.objects.items() if o.get('class') == cls]

    def pickable(self, oid):
        o = self.obj(oid)
        return o.get('pick', True) and not o.get('never')

    def never(self, oid):
        o = self.obj(oid)
        return o.get('never') or (self.classes.get(o.get('class')) or {}).get('never')

    # ----- names, as Bhidu says them -----

    def name(self, kind, key, lang):
        table = {'object': self.objects, 'place': self.places, 'fixture': self.fixtures,
                 'appliance': self.appliances, 'person': self.people}[kind]
        entry = table.get(key) or {}
        return entry.get(lang) or entry.get('en') or key.replace('_', ' ')

    def at(self, pid, lang):
        entry = self.place(pid)
        return entry.get(f'at_{lang}') or entry.get('at_en') or self.name('place', pid, lang)

    def join(self, names, lang):
        names = list(names)
        if len(names) <= 1:
            return ''.join(names)
        word = self.phrase('and', lang)
        return ', '.join(names[:-1]) + word + names[-1]

    def objects_text(self, oids, lang):
        """Name things for a reply: a pair by its pair name, alike things as "the thalis"."""
        pair_of = {}
        for cls, entry in self.classes.items():
            both = [o for o in oids if self.obj(o).get('class') == cls]
            if entry.get('pair') and entry.get(lang) and len(both) > 1:
                pair_of.update({o: entry[lang] for o in both})
        groups = {}
        for oid in oids:
            if oid in pair_of:
                name = pair_of[oid]
            elif oid in self.objects:
                name = self.name('object', oid, lang)
            else:
                name = self.say_unknown_object(oid, lang)
            groups.setdefault(name, []).append(oid)
        names = []
        for name, group in groups.items():
            entry = self.obj(group[0])
            if len(group) > 1 and group[0] not in pair_of:
                name = entry.get(f'many_{lang}') or entry.get('many_en') or name
            names.append(name)
        return self.join(names, lang)

    def say_unknown_object(self, oid, lang):
        return {'en': 'that', 'hi': 'woh'}.get(lang, 'that') if oid == 'on_tray' else oid

    def plural(self, oids):
        return len(oids) > 1 or any(self.obj(o).get('plural') for o in oids)

    def phrase(self, key, lang, **fields):
        entry = self.phrases.get(key)
        if entry is None:
            raise KeyError(f'no phrase "{key}" in phrases.yaml')
        text = entry.get(lang) or entry.get('en')
        return text.format(**fields)

    # ----- speech -----

    def speakable(self, text, lang):
        """Write a Hindi reply in Devanagari for the Hindi voice; other text is unchanged."""
        if lang != 'hi' or not self.devanagari:
            return text
        return ROMAN_WORD.sub(lambda m: self.devanagari.get(m.group().lower(), m.group()), text)

    def known_words(self):
        """Return the folded form of every word in every phrase the scanner knows."""
        keys = list(self.index) + list(self.answers)
        return {word for key in keys for word in key}

    def vocabulary(self, candidates=None):
        """Return the words a speech recogniser should listen for.

        With no candidates: every word as written in the YAML, plus the Devanagari of
        those in devanagari.yaml. With candidates, such as a recogniser model's own word
        list in any script: the ones that fold to a word Bhidu knows, so "पानी", "paani"
        and "pani" all count.
        """
        if candidates is None:
            words = {w for w in self.written if w}
            words.update(self.devanagari[w] for w in list(words) if w in self.devanagari)
            return sorted(words)
        known = self.known_words()
        out = []
        for word in candidates:
            parts = tokens(word)
            if parts and all(fold(p) in known for p in parts):
                out.append(word)
        return out
