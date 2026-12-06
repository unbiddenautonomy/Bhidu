"""
Every command in commands.yaml must become the goal, question or reply it lists.

The commands run through the whole of language to goal (normaliser, grammar backend,
resolver, goal check and the conversation), against the simulated bedroom suite, or the
DEMO living room for entries with home: living_room.
"""
import copy
import os

from bhidu_executive.language import results as R
from bhidu_executive.language.dialogue import LanguageToGoal
from bhidu_executive.language.goal import GoalChecker
from bhidu_executive.language.lexicon import config_dir, Lexicon, load_yaml
from bhidu_executive.language.world import StaticWorld
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = load_yaml(os.path.join(HERE, 'commands.yaml'))
WORLDS = {name: load_yaml(os.path.join(config_dir(), 'worlds', f'{name}.yaml'))
          for name in ('bedroom_suite', 'living_room')}
LEXICON = Lexicon.load()
CHECKER = GoalChecker(LEXICON)


def world_with(changes, home='bedroom_suite'):
    data = copy.deepcopy(WORLDS[home])
    for key, value in (changes or {}).items():
        if isinstance(value, dict):
            data.setdefault(key, {}).update(value)
            data[key] = {k: v for k, v in data[key].items() if v is not None}
        else:
            data[key] = value
    return StaticWorld.from_dict(data)


def cases():
    for n, entry in enumerate(CORPUS):
        lines = entry['say'] if isinstance(entry['say'], list) else [entry['say']]
        yield pytest.param(entry, lines, id=f'{n:02d} {lines[0]}')
        for k, other in enumerate(entry.get('also') or []):
            if len(lines) == 1:
                yield pytest.param(entry, [other], id=f'{n:02d}.{k + 1} {other}')


def run(lines, world_changes=None, home='bedroom_suite'):
    talk = LanguageToGoal(LEXICON, world_with(world_changes, home), checker=CHECKER)
    result = None
    for line in lines:
        result = talk.handle(line)
    return result


@pytest.mark.parametrize('entry,lines', list(cases()))
def test_command(entry, lines):
    result = run(lines, entry.get('world'), entry.get('home', 'bedroom_suite'))
    expect = entry['expect']
    detail = f'{lines} -> {result.kind}: {result.say!r} {result.goal and result.goal["steps"]}'
    if 'goal' in expect:
        assert result.kind == R.GOAL, detail
        assert result.goal['steps'] == expect['goal'], detail
        assert CHECKER.problems(result.goal) == []
    elif 'question' in expect:
        assert result.kind == R.QUESTION, detail
        if expect['question'] == 'yesno':
            assert result.question.kind == 'yesno', detail
        elif isinstance(expect['question'], list):
            first = entry['say'][0] if isinstance(entry['say'], list) else entry['say']
            if lines[-1] == first:
                assert result.question.choices == expect['question'], detail
            else:  # said another way, perhaps in English: the same number of choices
                assert len(result.question.choices) == len(expect['question']), detail
    elif 'refusal' in expect:
        assert result.kind == R.REFUSAL, detail
        assert result.reason == expect['refusal'], detail
    elif 'answer' in expect:
        assert result.kind == R.ANSWER, detail
        assert str(expect['answer']).lower() in result.say.lower(), detail
    elif 'control' in expect:
        assert result.kind == R.CONTROL, detail
        assert result.control == expect['control'], detail
    elif 'not_understood' in expect:
        assert result.kind == R.NOT_UNDERSTOOD, detail
    else:
        pytest.fail(f'entry has no expectation: {entry}')
    for words in entry.get('says') or []:
        assert str(words).lower() in result.say.lower(), detail
    assert result.say.strip(), 'Bhidu must always say something'


def test_corpus_covers_every_job():
    jobs = {entry['job'] for entry in CORPUS}
    assert {'water', 'clothes', 'remotes', 'snacks', 'charging', 'moving', 'fun', 'helping',
            'control', 'refused', 'dishes', 'spills', 'shoes', 'trash', 'switches'} <= jobs
    assert len(list(cases())) >= 250
