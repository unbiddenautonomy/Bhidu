"""What language to goal answers with: one of these for every command or answer."""
from dataclasses import dataclass, field

GOAL = 'goal'                    # a RunTask goal to send, with something to say
QUESTION = 'question'            # ask the person; their next words are the answer
REFUSAL = 'refusal'              # Bhidu won't or can't; say why
ANSWER = 'answer'                # a spoken answer, no motion (where is, battery)
CONTROL = 'control'              # pause, resume or cancel the running task
NOT_UNDERSTOOD = 'not_understood'


@dataclass
class Question:
    text: str
    choices: list = field(default_factory=list)  # labels, for AskUser and the phone page
    answer: object = None        # callable(words) -> Result, or None when not an answer
    kind: str = 'choice'         # choice, yesno, place, object


@dataclass
class Result:
    kind: str
    say: str
    lang: str = 'en'
    goal: dict = None
    question: Question = None
    control: str = None          # pause, resume, cancel
    replace: bool = False        # cancel the running task before sending this goal
    reason: str = ''             # the phrase key of a refusal, for tests and logs
    speak: str = ''              # say, in Devanagari when Hindi: what the voice speaks

    def to_dict(self):
        out = {'kind': self.kind, 'say': self.say, 'lang': self.lang}
        if self.speak and self.speak != self.say:
            out['speak'] = self.speak
        if self.goal is not None:
            out['goal'] = self.goal
        if self.question is not None:
            out['choices'] = list(self.question.choices)
        if self.control:
            out['control'] = self.control
        if self.replace:
            out['replace'] = True
        if self.reason:
            out['reason'] = self.reason
        return out
