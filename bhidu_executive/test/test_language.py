"""
Language to goal beyond the corpus.

Spelling, the safety rules over the whole lexicon, the conversation's rules and the goal check.
"""
import copy
import os

from bhidu_executive.language import results as R
from bhidu_executive.language.dialogue import LanguageToGoal
from bhidu_executive.language.goal import GoalChecker
from bhidu_executive.language.lexicon import config_dir, Lexicon, load_yaml
from bhidu_executive.language.text import fold, tokens, transliterate
from bhidu_executive.language.world import StaticWorld
import pytest

LEXICON = Lexicon.load()
CHECKER = GoalChecker(LEXICON)
WORLD = load_yaml(os.path.join(config_dir(), 'worlds', 'bedroom_suite.yaml'))


def talk(**changes):
    data = copy.deepcopy(WORLD)
    data.update(changes)
    return LanguageToGoal(LEXICON, StaticWorld.from_dict(data), checker=CHECKER)


def talk_with(**settings):
    return LanguageToGoal(Lexicon.load(**settings), StaticWorld.from_dict(WORLD))


# ----- text -----

@pytest.mark.parametrize('devanagari,roman', [
    ('पानी लाओ', 'paanee laao'), ('रुको', 'ruko'), ('चार्ज पे जाओ', 'chaarj pe jaao'),
    ('कपड़े', 'kapde'), ('कहाँ', 'kahaan'), ('पकड़ो', 'pakdo'), ('समझ', 'samajh'),
    ('दरवाज़ा', 'darvaazaa'), ('चलो', 'chalo'), ('न', 'na'),
])
def test_devanagari_becomes_roman(devanagari, roman):
    assert transliterate(devanagari) == roman


@pytest.mark.parametrize('a,b', [
    ('paani', 'pani'), ('chaabi', 'chabi'), ('laao', 'lao'), ('dhoondo', 'dhundo'),
    ('kahaan', 'kahan'), ('ke paas', 'ke pass'), ('zara', 'jara'),
])
def test_spellings_fold_together(a, b):
    assert [fold(w) for w in a.split()] == [fold(w) for w in b.split()]


def test_tokens_drop_punctuation_and_join_abbreviations():
    assert tokens('A.C. band karo!') == ['ac', 'band', 'karo']
    assert tokens("Where's the Parle-G?") == ['where', 'is', 'the', 'parle', 'g']


# ----- safety over the whole lexicon -----

UNTAKEABLE = sorted(o for o, e in LEXICON.objects.items()
                    if not e.get('pick', True) or LEXICON.never(o))


def test_some_things_are_untakeable():
    assert {'copper_bottle', 'medicine_strip', 'phone', 'plastic_bucket'} <= set(UNTAKEABLE)


@pytest.mark.parametrize('oid', UNTAKEABLE)
@pytest.mark.parametrize('verb', ['{} laao', 'bring me the {}', '{} bed pe rakh do'])
def test_never_a_goal_for_what_bhidu_must_not_or_cannot_take(oid, verb):
    said = LEXICON.objects[oid]['say'][0]
    result = talk().handle(verb.format(said))
    assert result.kind != R.GOAL or oid not in str(result.goal), (said, result.say)
    if result.kind == R.QUESTION:  # an offer of something else; yes must not bring it
        follow = talk()
        follow.handle(verb.format(said))
        answered = follow.handle('haan')
        assert answered.kind != R.GOAL or oid not in str(answered.goal['steps'])


@pytest.mark.parametrize('stop', ['stop', 'ruko', 'bas', 'band karo', 'रुको', 'wait'])
def test_stop_words_win_even_over_an_open_question(stop):
    t = talk()
    assert t.handle('remote laao').kind == R.QUESTION
    result = t.handle(stop)
    assert result.kind == R.CONTROL and result.control == 'pause'
    assert t.pending is None


@pytest.mark.parametrize('place', ['fridge mein rakh do', 'put it in the fridge'])
def test_nothing_goes_behind_a_door_this_body_cannot_open(place):
    result = talk(held='tv_remote').handle(place)
    assert result.kind == R.REFUSAL and result.reason == 'cant_open'


def test_every_object_and_place_has_names_to_say():
    for oid, entry in LEXICON.objects.items():
        assert entry.get('say') and entry.get('en') and entry.get('hi'), oid
    for pid, entry in LEXICON.places.items():
        assert entry.get('en') and entry.get('at_en'), pid


def test_homes_and_world_places_are_known_places():
    for oid, entry in LEXICON.objects.items():
        assert entry.get('home') is None or entry['home'] in LEXICON.places, oid
    for oid, place in WORLD['objects'].items():
        assert oid in LEXICON.objects and place in LEXICON.places, oid


# ----- the conversation -----

def test_two_misses_in_a_row_ask_for_other_words():
    t = talk()
    assert t.handle('blah blah').say == LEXICON.phrase('not_understood', 'en')
    assert t.handle('blah blah').say == LEXICON.phrase('say_another_way', 'en')
    assert t.handle('charge pe jao').kind == R.GOAL
    assert t.handle('blah blah').say == LEXICON.phrase('not_understood', 'en')


def test_a_question_is_asked_once_more_then_dropped():
    t = talk()
    t.handle('bring me the remote')
    again = t.handle('purple')
    assert again.kind == R.QUESTION and again.say.startswith('Sorry')
    dropped = t.handle('purple')
    assert dropped.kind == R.ANSWER and t.pending is None


def test_a_new_command_replaces_an_open_question():
    t = talk()
    t.handle('remote laao')
    result = t.handle('charge pe jao')
    assert result.kind == R.GOAL and result.goal['steps'] == [{'intent': 'dock'}]


def test_a_question_times_out():
    t = talk()
    t.handle('remote laao')
    assert t.timeout().kind == R.ANSWER
    assert t.pending is None and t.timeout() is None


def test_it_means_what_was_talked_about_last():
    t = talk()
    t.handle('TV ka remote laao')
    result = t.handle('put it on the bed')
    assert result.goal['steps'] == [{'intent': 'move', 'objects': ['tv_remote'],
                                     'to': {'place': 'bed'}}]


def test_replies_follow_the_language_of_the_command():
    assert talk().handle('charge pe jao').say.startswith('Theek hai')
    assert talk().handle('go charge').say.startswith('Okay')
    assert talk_with(reply_language='en').handle('charge pe jao').say.startswith('Okay')


def test_confirm_always_asks_before_every_task():
    t = talk_with(confirm='always')
    question = t.handle('go charge')
    assert question.kind == R.QUESTION and question.question.kind == 'yesno'
    goal = t.handle('yes')
    assert goal.kind == R.GOAL and goal.goal['confirmed'] is True


def test_a_low_recogniser_confidence_asks_first():
    t = talk()
    assert t.handle('go charge', confidence=0.3).kind == R.QUESTION
    assert t.handle('haan').kind == R.GOAL


def test_a_busy_robot_asks_before_replacing_its_task():
    t = talk(busy='bringing the TV remote')
    assert t.handle('go charge').kind == R.QUESTION
    result = t.handle('haan')
    assert result.kind == R.GOAL and result.replace is True


def test_the_goal_records_the_utterance_and_backend():
    goal = talk().handle('remote laao phir charge pe jao')
    t = talk()
    t.handle('remote laao phir charge pe jao')
    goal = t.handle('pehla').goal
    assert goal['utterance'] == 'remote laao phir charge pe jao'
    assert goal['backend'] == 'grammar' and goal['lang'] == 'hinglish'


def test_body_flags_turn_refusals_into_tasks():
    t = LanguageToGoal(Lexicon.load(body={**LEXICON.body, 'doors': True}),
                       StaticWorld.from_dict(WORLD))
    result = t.handle('darwaza kholo')
    assert result.goal['steps'] == [{'intent': 'operate', 'fixture': 'bedroom_door',
                                     'motion': 'open'}]


# ----- the goal check -----

def test_goal_check_refuses_bad_shapes_and_unknown_names():
    good = {'schema': 'bhidu.task/1', 'steps': [{'intent': 'dock'}]}
    assert CHECKER.problems(good) == []
    assert CHECKER.problems({'schema': 'bhidu.task/1', 'steps': []})
    assert CHECKER.problems({'schema': 'bhidu.task/1', 'steps': [{'intent': 'fly'}]})
    assert CHECKER.problems({'schema': 'bhidu.task/1', 'steps': [
        {'intent': 'fetch', 'objects': ['unicorn'], 'to': {'person': 'nachi'}}]})
    assert CHECKER.problems({'schema': 'bhidu.task/1', 'steps': [
        {'intent': 'go_to', 'to': {'place': 'moon'}}]})
    assert CHECKER.problems({'schema': 'bhidu.task/1', 'steps': [
        {'intent': 'perform', 'routine': 'moonwalk'}]})
    with pytest.raises(ValueError):
        CHECKER.check({'steps': [{'intent': 'dock'}]})
