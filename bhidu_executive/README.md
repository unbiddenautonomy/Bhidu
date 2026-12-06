# bhidu_executive

Language to goal and the task executive, for autonomous mode.

Language to goal is written; the task executive is not yet. Until it is, BotCore's `stub_servers` answers UNSUPPORTED on `/plan/run_task`, and Bhidu says "I can't do that yet" after each goal.

| Component | In | Out | Fails as |
|---|---|---|---|
| Language to goal | `/hmi/heard` (`bb_interfaces/Heard`), battery, tray | one `RunTask` goal per task, a question, a refusal or a pause, spoken on `/hmi/say` | A question is asked once more, then dropped; after two commands it can't read, Bhidu asks to hear it another way |
| Task executive | `RunTask` goal, `/plan/mode` | skill action calls, `/hmi/say` | Runs the recovery ladder; ends in success, an explanation, a takeover offer or a safe stop |

A whole task is one `RunTask` goal: a JSON document that passes `config/task_schema.json` (`bhidu.task/1`). Fixed commands and a later LLM are two backends of language to goal, so the executive cannot tell which one produced a goal. The executive calls only the skill actions in BotCore's `docs/contracts.md`, and returns to the charge spot on low battery.

When a person takes over, the running skill returns PREEMPTED and the task pauses. On hand back the executive replans from where the robot stands.

## Language to goal

English, Hindi in Devanagari, and Hinglish in Latin letters all go the same way:

1. **Words.** Devanagari is written out in Latin letters (`पानी लाओ` becomes `paani laao`), then each word is folded so that spellings meet (`paani`, `pani` and `panee` are one word).
2. **Phrases.** The longest known phrase wins (`tv ka remote` before `remote`). An unknown word close to a known one is taken for it, and Bhidu asks "Did you mean ...?" first.
3. **Steps.** The command is split at "phir", "then", and at "aur" or "and" when both sides have a command word. "Pick up X and put it in Y" stays one move.
4. **Frames.** Ordered rules in `grammar.py` turn each step into a frame: an intent and the raw mentions of things, places and people.
5. **Resolve.** `resolver.py` looks each mention up in the home: which remote, where the speaker is, whether Bhidu may carry it. Too many matches, an unknown place or a risky thing is a question. A thing on the never list (medicine, knives and scissors) is a refusal that says where it is. A skill the body doesn't have yet (doors, taking from a hand) is a refusal, and a flag in `language.yaml` turns it into a task when the skill lands.
6. **Goal.** The steps are checked against the schema and the lexicon before they are sent. Bhidu answers in the language it was spoken to in.
7. **Reply.** Replies are composed in Roman script, which logs, tests and the phone page show. A Hindi reply is spoken in Devanagari (`devanagari.yaml`), because the voice node sends only Devanagari text to the Hindi voice.

"Ruko", "stop" and the other pause words are checked before anything else, even while Bhidu waits for an answer, and switch the supervisor to manual.

| File | Holds |
|---|---|
| `config/lexicon.yaml` | Things, kinds of things, places, fixtures, appliances and people, with their English and Hindi names and the words for them |
| `config/grammar.yaml` | Command words, fillers, "then" and "and", place markers (`mein`, `se`, `pe`), yes and no |
| `config/phrases.yaml` | Everything Bhidu says, in English and Hindi |
| `config/language.yaml` | When to confirm, step and choice limits, and what this body can do |
| `config/task_schema.json` | The `RunTask` goal schema |
| `config/devanagari.yaml` | How each word of a Hindi reply is written in Devanagari, for the Hindi voice |
| `config/worlds/bedroom_suite.yaml` | Where things are in the simulated bedroom suite, until world memory publishes `/perceive/objects` |

The household words live in YAML so that a new thing, place or spelling is a one-line change. Python holds only the rules.

## Try it

Without ROS, from this folder:

```bash
python3 -m bhidu_executive.language.repl "fridge se thanda paani laao" "do a small dance"
python3 -m bhidu_executive.language.repl --confirm always "TV ka remote laao"
```

With the mock robot:

```bash
ros2 launch bhidu_bringup mock_robot_auto.launch.py
ros2 run bhidu_executive say_to_bhidu "kapde samet do"
ros2 topic echo /plan/language_result   # every result as JSON
```

`say_to_bhidu` publishes a `Heard` message as typed text, which is what the speech-to-text node publishes for speech.

The speech recogniser listens best for only the words Bhidu knows:

```bash
python3 -m bhidu_executive.language.vocabulary                         # every word, Roman and Devanagari
python3 -m bhidu_executive.language.vocabulary model/graph/words.txt   # the model's words that Bhidu knows
```

In Python, `Lexicon.load().vocabulary(model_words)` does the same. A model word in any script counts when it folds to a known word, so "पानी", "paani" and "pani" all match.

## Tests

- `test/commands.yaml` is the command corpus: each command, its other wordings and conversations, and the goal, question or refusal it must give. Add a line for every command Bhidu gets wrong.
- `test_commands.py` runs the corpus; `test_language.py` covers transliteration, spelling folds, the never list, questions, timeouts and the goal checker. Both are plain Python (`python3 -m pytest test/test_commands.py test/test_language.py`).
- `test_language_node.py` launches the node with BotCore's stub servers and checks what it publishes.
