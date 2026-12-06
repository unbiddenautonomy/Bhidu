"""
The task executive's loop: run each step's planner, one skill call at a time.

It tries a failed motion once more (a slipped grasp, a blocked path, a skill that ran
out of time), stops the whole task on a cancel, a safety stop or a hardware fault, and
keeps the belief up to date after each skill. When a step fails, the rest of the task
is dropped and Bhidu says why.

The executor has no ROS in it: RosSkills (on the robot) or FakeSkills (in tests and the
virtual home) carry out the calls.
"""
from dataclasses import dataclass, field

from bhidu_executive.tasks import skills as S
from bhidu_executive.tasks.planners import cap, Outcome, PLANNERS, TaskContext
from bhidu_executive.tasks.skills import call, SkillResult

RETRY = (S.GRASP_FAILED, S.BLOCKED, S.TIMEOUT)
STOP = (S.PREEMPTED, S.SAFETY_STOP, S.FAULT)


@dataclass
class Report:
    code: str = S.SUCCESS
    detail: str = ''
    steps_done: int = 0
    said: list = field(default_factory=list)
    trace: list = field(default_factory=list)   # (SkillCall, SkillResult), in order


class Executor:

    def __init__(self, skills, lexicon, belief, cancelled=None, feedback=None):
        self.skills = skills
        self.lex = lexicon
        self.belief = belief
        self.cancelled = cancelled or (lambda: False)
        self.feedback = feedback or (lambda phase, progress: None)

    def run(self, goal):
        """Carry out a checked task goal; return how it went."""
        self.report = Report()
        lang = 'hi' if goal.get('lang') in ('hi', 'hinglish') else 'en'
        steps = goal['steps']
        for n, step in enumerate(steps):
            self._progress = (n, len(steps))
            ctx = TaskContext(self.lex, self.belief, lang,
                              steps[n + 1] if n + 1 < len(steps) else None)
            planner = PLANNERS.get(step['intent'])
            if planner is None:
                outcome = Outcome(False, S.UNSUPPORTED, 'cant_perform')
            else:
                outcome = self._run_step(planner(step, ctx))
            if not outcome.ok:
                if outcome.code == S.PREEMPTED:
                    self._say(ctx, 'ex_stopped')
                elif outcome.code in STOP:
                    pass   # the safety supervisor and the HMI say why
                elif outcome.reason:
                    self._say(ctx, outcome.reason, **outcome.fields)
                self.report.code = outcome.code
                self.report.detail = f'step {n + 1} ({step["intent"]}): {outcome.code}'
                return self.report
            self.report.steps_done = n + 1
        self._say(TaskContext(self.lex, self.belief, lang), 'ex_done')
        self.report.detail = f'{len(steps)} steps done'
        return self.report

    def _run_step(self, planner):
        try:
            skill_call = next(planner)
            while True:
                if self.cancelled():
                    planner.close()
                    return Outcome(False, S.PREEMPTED)
                result = self.call(skill_call)
                if result.code in STOP:
                    planner.close()
                    return Outcome(False, result.code)
                skill_call = planner.send(result)
        except StopIteration as done:
            return done.value or Outcome()

    def call(self, skill_call):
        """Carry out one call, once more after a failure that may pass, and learn from it."""
        if skill_call.skill == 'say':
            self.report.said.append(skill_call.args['text'])
        n, total = self._progress
        self.feedback(str(skill_call), n / max(total, 1))
        result = self.skills.call(skill_call) or SkillResult()
        if result.code in RETRY and skill_call.skill in S.MOTIONS and not self.cancelled():
            self.report.trace.append((skill_call, result))
            result = self.skills.call(skill_call) or SkillResult()
        self.report.trace.append((skill_call, result))
        self.belief.apply(skill_call, result)
        return result

    def _say(self, ctx, key, **fields):
        self.call(call('say', text=cap(ctx.phrase(key, **fields)), lang=ctx.lang))
