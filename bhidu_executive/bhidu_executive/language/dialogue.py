"""
Language to goal: what a person says, in, and a task goal, a question or a reply, out.

LanguageToGoal holds the conversation between commands: the open question, the
things talked about last (for "it" and "ye"), and how many commands in a row were
not understood. It has no ROS in it; language_node wraps it for the robot, and repl
for a keyboard.
"""
import os

from bhidu_executive.language import results as R
from bhidu_executive.language.goal import GoalChecker
from bhidu_executive.language.grammar import GrammarBackend
from bhidu_executive.language.lexicon import config_dir, Lexicon
from bhidu_executive.language.resolver import Context, Resolver
from bhidu_executive.language.results import Result
from bhidu_executive.language.text import has_devanagari, tokens
from bhidu_executive.language.world import StaticWorld


class LanguageToGoal:

    def __init__(self, lexicon=None, world=None, backend=None, checker=None):
        self.lex = lexicon or Lexicon.load()
        self.world = world or StaticWorld()
        self.backend = backend or GrammarBackend(self.lex)
        self.checker = checker or GoalChecker(self.lex)
        self.pending = None          # the open Question
        self.pending_lang = 'en'
        self.pending_tries = 0
        self.last_objects = []
        self.misses = 0              # commands in a row not understood

    @classmethod
    def from_config(cls, folder=None, world_file=None, **settings):
        lex = Lexicon.load(folder, **settings)
        world_file = world_file or os.path.join(folder or config_dir(), 'worlds',
                                                'bedroom_suite.yaml')
        return cls(lex, StaticWorld.load(world_file))

    # ----- input -----

    def handle(self, text, confidence=1.0, lang=''):
        """Take one thing a person said or typed and return what to do about it."""
        words = tokens(text)
        reply_lang, goal_lang = self.languages(text, words, lang)
        if self.pending is not None:
            result = self._answer(words)
            if result is not None:
                return self._after(result)
        frames = self.backend.parse(text) if words else []
        if not frames or all(f.intent == 'unknown' for f in frames):
            return self._not_understood(reply_lang)
        ctx = Context(self.lex, self.world, self.checker, reply_lang, goal_lang, text,
                      float(confidence), self.backend.name, list(self.last_objects))
        result = Resolver(ctx).resolve(frames)
        return self._after(result)

    def timeout(self):
        """Drop the open question when no answer came in time."""
        if self.pending is None:
            return None
        lang, self.pending = self.pending_lang, None
        result = Result(R.ANSWER, self.lex.phrase('gave_up', lang), lang, reason='timeout')
        result.speak = self.lex.speakable(result.say, lang)
        return result

    def languages(self, text, words, lang=''):
        """Return the reply language (en or hi) and the goal's language label."""
        hindi = has_devanagari(text) or self.lex.is_hindi(words) or lang in ('hi', 'hinglish')
        if lang == 'en' and not has_devanagari(text) and not self.lex.is_hindi(words):
            hindi = False
        setting = self.lex.settings.get('reply_language', 'match')
        reply = setting if setting in ('en', 'hi') else ('hi' if hindi else 'en')
        goal = 'hi' if has_devanagari(text) else ('hinglish' if hindi else 'en')
        return reply, goal

    # ----- bookkeeping -----

    def _answer(self, words):
        question, self.pending = self.pending, None
        result = question.answer(words) if question.answer else None
        if result is not None:
            return result
        # Not an answer. A new command replaces the question; anything else asks again once.
        frames = self.backend.parse(' '.join(words)) if words else []
        if frames and any(f.intent != 'unknown' for f in frames):
            return None
        self.pending_tries += 1
        if self.pending_tries >= 2:
            self.pending_tries = 0
            return Result(R.ANSWER, self.lex.phrase('gave_up', self.pending_lang),
                          self.pending_lang, reason='gave_up')
        self.pending = question
        return Result(R.QUESTION,
                      self.lex.phrase('ask_again', self.pending_lang, question=question.text),
                      self.pending_lang, question=question)

    def _after(self, result):
        if result.kind == R.QUESTION:
            if self.pending is None or self.pending is not result.question:
                self.pending_tries = 0
            self.pending = result.question
            self.pending_lang = result.lang
        else:
            self.pending = None
            self.pending_tries = 0
        if result.kind == R.NOT_UNDERSTOOD:
            self.misses += 1
            if self.misses >= 2:
                result.say = self.lex.phrase('say_another_way', result.lang)
        else:
            self.misses = 0
        if result.kind == R.GOAL:
            objects = [o for s in result.goal['steps'] for o in s.get('objects', [])]
            if objects:
                self.last_objects = objects
        result.speak = self.lex.speakable(result.say, result.lang)
        return result

    def _not_understood(self, lang):
        return self._after(Result(R.NOT_UNDERSTOOD, self.lex.phrase('not_understood', lang),
                                  lang))
