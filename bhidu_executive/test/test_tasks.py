"""
The task executive in a virtual home: from what is said to things moved.

Each test says a command, runs its goal through the executor against FakeSkills (the
virtual home) and checks the home afterwards, and the calls on the way where the order
matters. The living-room chores run in BotCore's DEMO living room
(config/worlds/living_room.yaml).
"""
import copy
import os

from bhidu_executive.language import results as R
from bhidu_executive.language.dialogue import LanguageToGoal
from bhidu_executive.language.lexicon import config_dir, Lexicon, load_yaml
from bhidu_executive.language.world import StaticWorld
from bhidu_executive.tasks import skills as S
from bhidu_executive.tasks.belief import Belief
from bhidu_executive.tasks.executor import Executor
from bhidu_executive.tasks.fake_skills import FakeSkills
from bhidu_executive.tasks.planners import loads, TaskContext
import pytest

LEXICON = Lexicon.load()


def world(home, changes=None):
    data = copy.deepcopy(load_yaml(os.path.join(config_dir(), 'worlds', f'{home}.yaml')))
    for key, value in (changes or {}).items():
        if isinstance(value, dict):
            data.setdefault(key, {}).update(value)
        else:
            data[key] = value
    return StaticWorld.from_dict(data)


def goal_for(lines, home, changes=None, lexicon=LEXICON):
    talk = LanguageToGoal(lexicon, world(home, changes))
    result = None
    for line in [lines] if isinstance(lines, str) else lines:
        result = talk.handle(line)
    assert result.kind == R.GOAL, result.say
    return result.goal


def run(lines, home='living_room', changes=None, lexicon=LEXICON, cancel_after=None,
        **fake_args):
    goal = goal_for(lines, home, changes, lexicon)
    fake = FakeSkills(lexicon, world(home, changes), **fake_args)
    belief = Belief.from_world(world(home, changes))

    def cancelled():
        return cancel_after is not None and len(fake.calls) >= cancel_after
    report = Executor(fake, lexicon, belief, cancelled=cancelled).run(goal)
    return report, fake, belief


def motions(fake):
    return [str(c) for c in fake.calls if c.skill not in ('say', 'ask')]


# ----- the living-room chores -----

def test_take_the_plates_to_the_sink_in_one_trip():
    report, fake, belief = run('plates le jao')
    assert report.code == S.SUCCESS
    for oid in ('steel_thali_1', 'steel_thali_2', 'steel_thali_3'):
        assert fake.places[oid] == 'kitchen_sink'
        assert belief.places[oid] == 'kitchen_sink'
    assert fake.places['ceramic_plate'] == 'dining_table'   # too heavy: left
    assert motions(fake).count('go_to(place=kitchen_sink)') == 1
    assert fake.held is None and fake.tray == []


def test_wipe_a_spill_with_the_cloth_then_put_the_cloth_in_the_sink():
    report, fake, belief = run(['spill saaf karo', 'sofa wala'])
    assert report.code == S.SUCCESS
    assert motions(fake) == [
        'go_to(place=kitchen_sink)', 'pick(object=duster, place=kitchen_counter)',
        'go_to(place=sofa)', 'wipe(place=sofa, surface=floor, spill=floor_by_sofa)',
        'go_to(place=kitchen_sink)', 'place(place=kitchen_sink, object=duster)']
    assert 'floor_by_sofa' not in fake.spills and 'floor_by_sofa' not in belief.spills
    assert 'dining_table_end' in fake.spills


def test_two_spills_use_the_cloth_once():
    report, fake, _ = run('wipe all the spills')
    assert report.code == S.SUCCESS and report.steps_done == 2
    assert fake.spills == {}
    assert len(fake.skills_called('pick')) == 1
    assert fake.skills_called('place') == ['place(place=kitchen_sink, object=duster)']


def test_a_missed_patch_is_wiped_again_and_said_when_still_missed():
    report, fake, _ = run('dining table ponchho', coverage=[0.6, 1.0])
    assert len(fake.skills_called('wipe')) == 2 and fake.spills.keys() == {'floor_by_sofa'}
    report, fake, _ = run('dining table ponchho', coverage=[0.6, 0.7])
    assert len(fake.skills_called('wipe')) == 2
    assert any('poora nahi ponchh paaya' in s for s in report.said)
    assert 'dining_table_end' in fake.spills


def test_no_cloth_no_wipe():
    report, fake, _ = run('dining table ponchho', failures={'pick:duster': [S.NOT_FOUND]})
    assert report.code == S.NOT_FOUND
    assert fake.skills_called('wipe') == []
    assert any('kapda' in s for s in report.said)


def test_bring_the_shoes_to_the_person():
    report, fake, _ = run('joote laao')
    assert report.code == S.SUCCESS
    assert fake.places['kids_shoe_left'] == 'person' and fake.places['kids_shoe_right'] == 'person'
    assert motions(fake)[-3:] == ['give(object=kids_shoe_right)',
                                  'from_tray(object=kids_shoe_left)',
                                  'give(object=kids_shoe_left)']


def test_nobody_takes_it_so_it_is_put_down():
    report, fake, _ = run('chappal laao', people_place='dining_table')
    assert report.code == S.SUCCESS
    assert fake.places['slipper_left'] == 'sofa' and fake.places['slipper_right'] == 'sofa'
    assert any("I've put" in s or 'rakh diya' in s for s in report.said)


def test_throw_the_trash_in_the_dustbin():
    report, fake, _ = run('throw the trash in the dustbin')
    assert report.code == S.SUCCESS
    assert fake.places['paper_ball'] == 'dustbin' and fake.places['juice_box'] == 'dustbin'
    assert fake.places['chips_wrapper'] == 'coffee_table'   # flat: left
    assert motions(fake).count('go_to(place=dustbin)') == 1


def test_sort_shows_each_thing_and_asks():
    report, fake, _ = run('pick each item on the coffee table and ask me if it is trash',
                          answers={'paper_ball': 0, 'juice_box': 0, 'tv_remote': 1})
    assert report.code == S.SUCCESS
    asked = [c.args['about'] for c in fake.calls if c.skill == 'ask']
    assert asked == ['tv_remote', 'paper_ball', 'juice_box']
    assert len(fake.skills_called('perform')) == 3
    assert fake.places['tv_remote'] == 'coffee_table'
    assert fake.places['paper_ball'] == 'dustbin' and fake.places['juice_box'] == 'dustbin'
    assert 'I threw away the paper ball and the juice box.' in report.said


def test_sort_with_no_answer_puts_everything_back():
    report, fake, _ = run('coffee table ki har cheez utha ke poochho kachra hai ya nahi')
    assert report.code == S.SUCCESS
    for oid in ('tv_remote', 'paper_ball', 'juice_box'):
        assert fake.places[oid] == 'coffee_table'
    assert 'go_to(place=dustbin)' not in motions(fake)
    assert any('wapas' in s for s in report.said)   # in Hindi, as it was asked


def test_sort_asks_the_camera_when_nothing_is_known_there():
    goal = {'schema': 'bhidu.task/1', 'lang': 'en',
            'steps': [{'intent': 'sort', 'at': {'place': 'coffee_table'}}]}
    fake = FakeSkills(LEXICON, world('living_room'), answers={'juice_box': 0})
    report = Executor(fake, LEXICON, Belief.from_world(world('living_room'))).run(goal)
    assert report.code == S.SUCCESS
    assert fake.skills_called('find') == ['find(object=, place=coffee_table)']
    assert fake.places['juice_box'] == 'dustbin' and fake.places['paper_ball'] == 'coffee_table'


def test_switch_on_the_tv_and_say_where_its_remote_is():
    report, fake, belief = run('tv chalu karo')
    assert report.code == S.SUCCESS
    assert motions(fake) == ['go_to(place=switchboard)', 'press(switch=tv_socket)']
    assert fake.switches['tv_socket']['state'] == 'on' == belief.switches['tv_socket']['state']
    assert any('remote' in s for s in report.said)


def test_switch_off_the_lights_presses_only_what_is_on():
    on = {'switches': {'main_light': {'board': 'switchboard', 'state': 'on'},
                       'lamp': {'board': 'switchboard', 'state': 'on'}}}
    report, fake, _ = run('switch off the lights', changes=on)
    assert report.code == S.SUCCESS
    assert fake.skills_called('press') == ['press(switch=main_light)', 'press(switch=lamp)']
    assert {s['state'] for s in fake.switches.values()} == {'off'}


def test_pressing_frees_the_hand_first():
    report, fake, _ = run('tv chalu karo', changes={'held': 'tv_remote'})
    assert report.code == S.SUCCESS
    assert motions(fake)[:2] == ['to_tray(object=tv_remote)', 'go_to(place=switchboard)']


# ----- when things go wrong -----

def test_a_slipped_grasp_is_tried_once_more():
    report, fake, _ = run('juice ka dabba phenk do',
                          failures={'pick:juice_box': [S.GRASP_FAILED]})
    assert report.code == S.SUCCESS and fake.places['juice_box'] == 'dustbin'
    assert fake.skills_called('pick').count('pick(object=juice_box, place=coffee_table)') == 2


def test_a_thing_that_will_not_come_is_skipped_and_said():
    report, fake, _ = run('kachra phenk do',
                          failures={'pick:juice_box': [S.GRASP_FAILED, S.GRASP_FAILED]})
    assert report.code == S.SUCCESS
    assert fake.places['paper_ball'] == 'dustbin' and fake.places['juice_box'] == 'coffee_table'
    assert any('juice ka dabba' in s and 'nahi utha paaya' in s for s in report.said)


def test_a_thing_not_where_it_was_is_looked_for():
    report, fake, belief = run('juice box dustbin mein daal do')
    assert report.code == S.SUCCESS
    moved = FakeSkills(LEXICON, world('living_room'))
    moved.places['juice_box'] = 'dining_table'
    belief = Belief.from_world(world('living_room'))
    goal = goal_for('juice box dustbin mein daal do', 'living_room')
    report = Executor(moved, LEXICON, belief).run(goal)
    assert report.code == S.SUCCESS and moved.places['juice_box'] == 'dustbin'
    assert 'find(object=juice_box, place=)' in moved.skills_called('find')


def test_a_thing_gone_is_said_and_the_task_fails():
    gone = FakeSkills(LEXICON, world('living_room'))
    del gone.places['tv_remote']
    goal = goal_for('remote laao', 'living_room')
    report = Executor(gone, LEXICON, Belief.from_world(world('living_room'))).run(goal)
    assert report.code == S.NOT_FOUND and report.steps_done == 0
    assert any('TV ka remote nahi mila' in s for s in report.said)


def test_a_safety_stop_ends_the_task_at_once():
    report, fake, _ = run('plates le jao', failures={'pick:steel_thali_2': [S.SAFETY_STOP]})
    assert report.code == S.SAFETY_STOP and report.steps_done == 0
    assert str(fake.calls[-1]) == 'pick(object=steel_thali_2, place=dining_table)'


def test_cancel_stops_between_skills():
    report, fake, _ = run('plates le jao', cancel_after=3)
    assert report.code == S.PREEMPTED
    assert len([c for c in fake.calls if c.skill != 'say']) == 3
    assert report.said[-1] == 'Theek hai, ruk gaya.'


def test_a_full_tray_means_another_trip():
    small_tray = Lexicon.load(body={**LEXICON.body, 'tray_items': 2})
    report, fake, _ = run('dining table saaf karo', lexicon=small_tray)
    assert report.code == S.SUCCESS
    for oid in ('steel_thali_1', 'steel_thali_2', 'steel_thali_3', 'steel_glass'):
        assert fake.places[oid] == 'kitchen_sink'
    assert motions(fake).count('go_to(place=kitchen_sink)') == 2


def test_loads_keep_to_the_tray_count_and_weight():
    ctx = TaskContext(Lexicon.load(body={**LEXICON.body, 'tray_items': 4, 'tray_kg': 0.5}),
                      None)
    assert loads(ctx, ['steel_thali_1', 'steel_thali_2', 'steel_thali_3', 'steel_glass']) == [
        ['steel_thali_1', 'steel_thali_2'], ['steel_thali_3', 'steel_glass']]


def test_a_failed_step_drops_the_rest():
    goal = goal_for('tv chalu karo', 'living_room')
    goal['steps'].append({'intent': 'dock'})
    fake = FakeSkills(LEXICON, world('living_room'),
                      failures={'press': [S.UNREACHABLE]})
    report = Executor(fake, LEXICON, Belief.from_world(world('living_room'))).run(goal)
    assert report.code == S.UNREACHABLE and report.steps_done == 0
    assert 'go_to(place=charger)' not in fake.skills_called('go_to')


# ----- the bedroom jobs run too -----

@pytest.mark.parametrize('command, check', [
    ('paani laao', lambda f: f.places['small_water_bottle'] == 'person'),
    ('charge pe jao', lambda f: f.robot == 'charger'),
    ('thoda naach ke dikhao', lambda f: f.skills_called('perform') == ['perform(routine=dance)']),
    ('kapde samet do', lambda f: f.places['dirty_shirt'] == 'laundry_basket'),
    ('arm neeche karo', lambda f: f.skills_called('arm') == ['arm(preset=floor)']),
])
def test_bedroom_jobs(command, check):
    report, fake, _ = run(command, home='bedroom_suite', people_place='bed')
    assert report.code == S.SUCCESS, (report.detail, report.said)
    assert check(fake), fake.skills_called()


def test_every_intent_has_a_planner():
    from bhidu_executive.language.goal import load_schema
    from bhidu_executive.tasks.planners import PLANNERS
    intents = {s['properties']['intent']['const']
               for s in load_schema()['$defs']['step']['oneOf']}
    assert intents == set(PLANNERS)


def test_the_repl_runs_tasks_in_a_virtual_home(capsys):
    from bhidu_executive.language import repl
    repl.main(['--home', 'living_room', '--run', 'kachra phenk do', 'kachra phenk do'])
    out = capsys.readouterr().out
    assert 'place(place=dustbin, object=paper_ball)' in out
    assert out.rstrip().endswith('Sab kuch apni jagah par hai.')   # the home kept what moved
