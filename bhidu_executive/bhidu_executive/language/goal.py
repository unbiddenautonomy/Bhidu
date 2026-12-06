"""
The task goal, a JSON document checked against config/task_schema.json and the lexicon.

It names only things the lexicon knows. Both backends of language to goal produce it,
and the task executive accepts nothing else.
"""
import json
import os

from bhidu_executive.language.lexicon import config_dir
import jsonschema

SCHEMA_ID = 'bhidu.task/1'
SPECIAL_OBJECTS = ('on_tray',)   # whatever is on the tray, when its name isn't known


def load_schema(folder=None):
    with open(os.path.join(folder or config_dir(), 'task_schema.json'), encoding='utf-8') as f:
        return json.load(f)


class GoalChecker:

    def __init__(self, lexicon, schema=None):
        self.lex = lexicon
        self.validator = jsonschema.Draft202012Validator(schema or load_schema())

    def problems(self, goal):
        """List every way the goal is wrong; empty when it is a valid goal."""
        errors = [f'{"/".join(str(p) for p in e.absolute_path) or "goal"}: {e.message}'
                  for e in self.validator.iter_errors(goal)]
        if errors:
            return errors
        body = self.lex.body
        for n, step in enumerate(goal['steps']):
            where = f'steps/{n}'
            for oid in step.get('objects', []):
                if oid not in self.lex.objects and oid not in SPECIAL_OBJECTS:
                    errors.append(f'{where}: unknown object {oid}')
            for field in ('to', 'at'):
                to = step.get(field) or {}
                for key, table in (('place', self.lex.places), ('person', self.lex.people)):
                    if key in to and to[key] not in table:
                        errors.append(f'{where}: unknown {key} {to[key]}')
            if 'from' in step and step['from'] not in self.lex.places:
                errors.append(f'{where}: unknown place {step["from"]}')
            if 'fixture' in step and step['fixture'] not in self.lex.fixtures:
                errors.append(f'{where}: unknown fixture {step["fixture"]}')
            if 'routine' in step and step['routine'] not in body.get('routines', []):
                errors.append(f'{where}: unknown routine {step["routine"]}')
            if 'preset' in step and step['preset'] not in body.get('arm_presets', []):
                errors.append(f'{where}: unknown arm preset {step["preset"]}')
            if 'appliance' in step:
                entry = self.lex.appliances.get(step['appliance'])
                if entry is None:
                    errors.append(f'{where}: unknown appliance {step["appliance"]}')
                else:
                    for sid in step.get('switches', []):
                        if sid not in (entry.get('switches') or []):
                            errors.append(f'{where}: {sid} does not run {step["appliance"]}')
            surface = step.get('surface')
            if surface and surface != 'floor' and surface not in self.lex.surfaces():
                errors.append(f'{where}: unknown surface {surface}')
        return errors

    def check(self, goal):
        errors = self.problems(goal)
        if errors:
            raise ValueError('invalid task goal: ' + '; '.join(errors))
        return goal
