"""
Language to goal beyond the corpus.

Spelling, the safety rules over the whole lexicon, the conversation's rules and the goal check.
"""
import copy
import difflib
import os
import re

from bhidu_executive.language import results as R
from bhidu_executive.language import vocabulary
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
        # Alike things, such as three steel thalis, go by their class word alone.
        assert (entry.get('say') or entry.get('class') in LEXICON.classes) \
            and entry.get('en') and entry.get('hi'), oid
    for pid, entry in LEXICON.places.items():
        assert entry.get('en') and entry.get('at_en'), pid


@pytest.mark.parametrize('name', ['bedroom_suite', 'living_room'])
def test_homes_and_world_places_are_known_places(name):
    world = load_yaml(os.path.join(config_dir(), 'worlds', f'{name}.yaml'))
    for oid, entry in LEXICON.objects.items():
        assert entry.get('home') is None or entry['home'] in LEXICON.places, oid
        assert entry.get('after_use') is None or entry['after_use'] in LEXICON.places, oid
    for oid, place in world['objects'].items():
        assert oid in LEXICON.objects and place in LEXICON.places, oid
    for sid, spill in (world.get('spills') or {}).items():
        assert spill['place'] in LEXICON.places, sid
        assert spill['surface'] == 'floor' or spill['surface'] in LEXICON.surfaces(), sid
    switches = {s for a in LEXICON.appliances.values() for s in a.get('switches') or []}
    for sid, switch in (world.get('switches') or {}).items():
        assert sid in switches and switch['board'] in LEXICON.places, sid
        assert switch['state'] in ('on', 'off', 'unknown'), sid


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


# ----- speech -----

DEVANAGARI = load_yaml(os.path.join(config_dir(), 'devanagari.yaml'))
ROMAN = re.compile(r'[A-Za-z]')


def hindi_reply_words():
    """Every Roman word a Hindi reply can be made of: phrases and Hindi names."""
    texts = [entry['hi'] for entry in LEXICON.phrases.values()
             if isinstance(entry, dict) and isinstance(entry.get('hi'), str)]
    for table in (LEXICON.objects, LEXICON.classes, LEXICON.places, LEXICON.fixtures,
                  LEXICON.appliances, LEXICON.people):
        for entry in table.values():
            texts += [v for k, v in entry.items()
                      if (k == 'hi' or k.endswith('_hi')) and isinstance(v, str)]
    words = set()
    for text in texts:
        words.update(w.lower() for w in re.findall(r"[A-Za-z']+", re.sub(r'{[^}]*}', ' ', text)))
    return sorted(words)


def test_every_word_of_a_hindi_reply_can_be_written_in_devanagari():
    missing = [w for w in hindi_reply_words() if w not in LEXICON.devanagari]
    assert not missing, f'add these to devanagari.yaml: {missing}'


@pytest.mark.parametrize('roman, devanagari', sorted(DEVANAGARI['hindi'].items()))
def test_devanagari_reads_back_as_its_roman_word(roman, devanagari):
    back = fold(transliterate(devanagari).lower())
    assert difflib.SequenceMatcher(None, fold(roman), back).ratio() >= 0.6, back


def test_hindi_replies_are_spoken_in_devanagari_and_english_as_is():
    hindi = talk().handle('remote laao')
    assert hindi.say == 'TV ka remote ya AC ka remote?'
    assert hindi.speak == 'टीवी का रिमोट या एसी का रिमोट?'
    assert hindi.to_dict()['speak'] == hindi.speak
    english = talk().handle('bring me the remote')
    assert english.speak == english.say and 'speak' not in english.to_dict()
    timeout = talk()
    timeout.handle('remote laao')
    assert not ROMAN.search(timeout.timeout().speak)


@pytest.mark.parametrize('command', [
    'charge pe jao', 'meri dawai laao', 'fridge se thanda paani laao', 'kapde samet do',
    'battery kitni hai', 'thoda naach ke dikhao', 'मुझे चॉकलेट दो', 'ruko', 'kuch bhi nahi',
])
def test_no_roman_letters_left_in_spoken_hindi(command):
    result = talk().handle(command)
    assert result.lang == 'hi', result.say
    assert not ROMAN.search(result.speak), result.speak


def test_vocabulary_lists_every_word_in_both_scripts():
    words = LEXICON.vocabulary()
    for word in ('paani', 'पानी', 'remote', 'रिमोट', 'laao', 'ruko', 'bring', 'yes', 'haan'):
        assert word in words, word


def test_vocabulary_keeps_the_words_of_a_model_list_that_bhidu_knows():
    model = ['<eps>', '!SIL', '[unk]', 'पानी', 'लाओ', 'pani', 'रिमोट', 'the', 'bring',
             'कपड़े', 'समेट', 'xylophone', 'अंतरिक्ष']
    assert LEXICON.vocabulary(model) == ['पानी', 'लाओ', 'pani', 'रिमोट', 'the', 'bring',
                                         'कपड़े', 'समेट']


def test_vocabulary_command_reads_a_words_txt(tmp_path, capsys):
    words = tmp_path / 'words.txt'
    words.write_text('<eps> 0\nपानी 1\nxylophone 2\nlaao 3\n', encoding='utf-8')
    vocabulary.main([str(words)])
    assert capsys.readouterr().out.split() == ['पानी', 'laao']
