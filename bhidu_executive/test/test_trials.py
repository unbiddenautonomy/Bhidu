"""
The virtual trials: every order, as said and with things going wrong, must pass its checks.

bhidu_executive/trials.py runs each order of config/trials/orders.yaml and each goal of
the command corpus from words to a changed virtual home, once as said and once for each
thing that can go wrong (a slipped grasp, a moved thing, a blocked way, a stuck door, a
safety stop and more). A finding is a mapping bug: fix the planner, not this test.

    python3 -m bhidu_executive.trials --order 'plates le jao' --trace

shows the skill calls of one order's trials.
"""
import os

from bhidu_executive import trials as T
from bhidu_executive.tasks import planners
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ORDERS = T.load_orders(corpus=os.path.join(HERE, 'commands.yaml'))


def order_ids():
    return [f'{n:02d} {o.name} [{o.home}]' for n, o in enumerate(ORDERS)]


@pytest.mark.parametrize('order', ORDERS, ids=order_ids())
def test_order(order):
    lex = T.lexicon_for(order)
    findings = []
    for trial in T.plan_trials(order, lex):
        if trial.goal is not None and not trial.findings:
            T.run_trial(trial, lex)
        findings += [f'{f.perturbation}: {f.check}: {f.detail}' for f in trial.findings]
    assert not findings, '\n'.join(findings)


def test_every_order_is_tried_under_trouble():
    trials = T.run_all(ORDERS)
    kinds = {t.perturbation for t in trials if not t.skipped}
    assert kinds == set(T.PERTURBATIONS)
    assert T.summary(trials)['trials'] > 10 * len(ORDERS) / 2


def one(say, perturbation='nominal', **order):
    order = T.Order(say=[say], **order)
    lex = T.lexicon_for(order)
    trial = next(t for t in T.plan_trials(order, lex) if t.perturbation == perturbation)
    return T.run_trial(trial, lex)


def calls(trial):
    return [str(c) for c in trial.fake.calls if c.skill not in ('say', 'ask')]


# ----- what the trials made Bhidu do -----

def test_a_door_is_opened_from_where_it_is_worked():
    trial = one('fridge kholo', body={'doors': True})
    assert calls(trial) == ['go_to(place=fridge)', 'operate(fixture=fridge_door, motion=open)']


def test_a_thing_behind_a_door_is_fetched_with_the_door_opened_and_closed_again():
    trial = one('fridge se thanda paani laao', body={'doors': True}, people_place='bed_side',
                world={'objects': {'small_water_bottle': 'fridge_inside'}})
    assert calls(trial)[:6] == [
        'go_to(place=fridge)', 'operate(fixture=fridge_door, motion=open)',
        'pick(object=small_water_bottle, place=fridge_inside)',
        'to_tray(object=small_water_bottle)', 'operate(fixture=fridge_door, motion=close)',
        'from_tray(object=small_water_bottle)']
    assert trial.fake.places['small_water_bottle'] == 'person'
    assert trial.fake.doors['fridge_door'] == 'closed'


def test_a_thing_put_away_behind_a_door_goes_in_with_the_hand_free_to_open_it():
    trial = one('chocolate fridge mein rakh do', body={'doors': True})
    assert calls(trial)[-5:] == [
        'to_tray(object=chocolate_bar)', 'operate(fixture=fridge_door, motion=open)',
        'from_tray(object=chocolate_bar)', 'place(place=fridge_inside, object=chocolate_bar)',
        'operate(fixture=fridge_door, motion=close)']


def test_a_door_that_will_not_open_sends_the_thing_back():
    trial = one('chocolate fridge mein rakh do', 'door_stuck', body={'doors': True})
    assert trial.fake.places['chocolate_bar'] == 'tv_bench'
    assert trial.fake.held is None and trial.fake.tray == []
    assert 'Chocolate wapas TV bench par rakh diya hai.' in trial.report.said


def test_a_blocked_way_puts_things_back_and_says_so():
    trial = one('plates le jao', 'blocked_dest', home='living_room')
    assert trial.fake.held is None and trial.fake.tray == []
    assert all(trial.fake.places[f'steel_thali_{n}'] == 'dining_table' for n in (1, 2, 3))
    assert any('wapas' in line for line in trial.report.said)


def test_nobody_to_give_it_to_puts_it_back():
    trial = one('paani laao', 'nobody_takes', people_place='bed_side')
    assert trial.fake.places['small_water_bottle'] == 'bench'
    assert trial.fake.held is None and trial.fake.tray == []


def test_an_unnamed_thing_on_the_tray_is_put_where_asked():
    trial = one('ye bed pe rakh do', world={'tray': ['unknown']})
    assert calls(trial) == ['go_to(place=bed_side)', 'from_tray(object=on_tray)',
                            'place(place=bed, object=on_tray)']


def test_a_pick_the_arm_model_refuses_is_skipped_and_said():
    trial = one('chocolate aur chashma dono laao', 'arm_model', people_place='bed_side')
    assert trial.report.code == 'SUCCESS'
    assert trial.fake.places['chocolate_bar'] == 'person'
    assert trial.fake.places['spectacles_case'] == 'bedside_table'


# ----- the trials catch a broken mapping -----

def test_the_trials_catch_a_door_worked_from_across_the_room(monkeypatch):
    def careless(step, ctx):
        result = yield planners.call('operate', fixture=step['fixture'], motion=step['motion'])
        return planners.Outcome() if result.ok else planners.failed('', result.code)
    monkeypatch.setitem(planners.PLANNERS, 'operate', careless)
    trial = one('fridge kholo', body={'doors': True})
    assert {f.check for f in trial.findings} >= {'violation', 'code'}


def test_the_trials_catch_things_left_on_the_tray(monkeypatch):
    monkeypatch.setattr(planners, 'put_back', lambda ctx, oids, origin: iter(()))
    trial = one('plates le jao', 'blocked_dest', home='living_room')
    assert 'aboard' in {f.check for f in trial.findings}
