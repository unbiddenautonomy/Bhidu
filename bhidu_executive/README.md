# bhidu_executive

Language to goal and the task executive, for autonomous mode.

Both are written. The executive calls BotCore's skill actions; until those skills exist, BotCore's stubs answer UNSUPPORTED and Bhidu says what it couldn't do. The virtual home (`fake_skills_node`) plays the skills out instead, so every task runs end to end with no robot.

| Component | In | Out | Fails as |
|---|---|---|---|
| Language to goal | `/hmi/heard` (`bb_interfaces/Heard`), battery, tray | one `RunTask` goal per task, a question, a refusal or a pause, spoken on `/hmi/say` | A question is asked once more, then dropped; after two commands it can't read, Bhidu asks to hear it another way |
| Task executive | `RunTask` goal | skill action calls, `/hmi/say`, `/hmi/ask_user`, `/plan/belief` | Tries a failed motion once more, skips a thing it can't get and says so, stops at once on a cancel or a safety stop |

A whole task is one `RunTask` goal: a JSON document that passes `config/task_schema.json` (`bhidu.task/1`). Fixed commands and a later LLM are two backends of language to goal, so the executive cannot tell which one produced a goal. The executive calls only the skill actions in BotCore's `docs/contracts.md`, and returns to the charge spot on low battery.

When a person takes over, the running skill returns PREEMPTED and the task pauses. On hand back the executive replans from where the robot stands.

## Language to goal

English, Hindi in Devanagari, and Hinglish in Latin letters all go the same way:

1. **Words.** Devanagari is written out in Latin letters (`पानी लाओ` becomes `paani laao`), then each word is folded so that spellings meet (`paani`, `pani` and `panee` are one word).
2. **Phrases.** The longest known phrase wins (`tv ka remote` before `remote`). An unknown word close to a known one is taken for it, and Bhidu asks "Did you mean ...?" first.
3. **Steps.** The command is split at "phir", "then", and at "aur" or "and" when both sides have a command word. "Pick up X and put it in Y" stays one move.
4. **Frames.** Ordered rules in `grammar.py` turn each step into a frame: an intent and the raw mentions of things, places and people.
5. **Resolve.** `resolver.py` looks each mention up in the home: which remote, where the speaker is, whether Bhidu may carry it. Too many matches, an unknown place or a risky thing is a question. A thing on the never list (knives and scissors) is a refusal that says where it is. Medicine is allowed. A skill the body doesn't have yet (doors, taking from a hand) is a refusal, and a flag in `language.yaml` turns it into a task when the skill lands.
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
| `config/worlds/living_room.yaml` | BotCore's DEMO living room: things, spills and wall switches |
| `config/worlds/bedroom_suite_reach.yaml` | What BotCore's arm model says can't be picked in the bedroom suite, for the trials |
| `config/trials/orders.yaml` | The orders the virtual trials run, besides the command corpus |

The household words live in YAML so that a new thing, place or spelling is a one-line change. Python holds only the rules.

## The living room

The living-room jobs run on BotCore's DEMO living room (`bb_sim/homes/living_room*.yaml`, planned by `bb_sim/chores.py`). Only the definitions are demo values: where each thing is, which switch runs what, which shoes are whose. Change `lexicon.yaml` and the world file and the same code runs in the real room.

| Say | Bhidu does |
|---|---|
| "plates le jao", "take the plates", "dining table saaf karo" | Picks each steel thali onto the tray and takes them to the sink in one trip; says it leaves the ceramic plate (too heavy) |
| "spill saaf karo", "sofa ke paas ponchh do", "wipe the dining table" | Asks which spill when there are two; fetches the cloth, wipes (driving over a floor spill, the wheels either side), goes over a missed patch once more, puts the cloth in the sink |
| "sofa ke paas paani gira hai" | Offers to wipe it |
| "joote laao", "chappal laao" | Brings the pair; "mere joote" (the sneakers) are too wide |
| "kachra phenk do", "throw the trash in the dustbin" | Takes every known bit of trash it can pick to the dustbin; asks first before binning a thing that isn't trash |
| "coffee table ki har cheez utha ke poochho kachra hai ya nahi" | Picks each thing, holds it up (`show`), asks "Is the paper ball trash?", bins the yes ones and puts the rest back |
| "tv chalu karo", "lights band karo", "tube light jala do aur fan chalao" | Presses only the wall switches that need it (a rocker toggles); asks when a switch's state is unknown; says where the TV remote is in case the TV stays on standby |

## The task executive

`bhidu_executive/tasks` is plain Python: one planner per intent (`planners.py`), each a generator that yields skill calls and reads their results, so a failed pick can skip that thing and carry on. `executor.py` runs them, tries a failed motion once more (a slipped grasp, a blocked path, a timeout), stops at once on a cancel or a safety stop, and keeps a belief of what is held, on the tray and where (`belief.py`). Things go on the tray, up to `tray_items` and `tray_kg` in `language.yaml` (PLACEHOLDER until the tray is built), so one trip carries several.

| Skill call | BotCore server |
|---|---|
| `go_to`, `pick`, `place`, `to_tray`, `from_tray`, `give` | `/act/go_to_place`, `/act/pick`, `/act/place`, `/act/tray_transfer`, `/act/give` |
| `press` (a wall switch), `operate` (a door) | `/act/operate_fixture` |
| `wipe`, `perform` (including `show`), `arm` | `/act/wipe`, `/act/perform`, `/act/stow` or `/act/set_height` |
| `find`, `ask`, `say` | `/perceive/find_objects`, `/hmi/ask_user` (served by language to goal), `/hmi/say` |

`ros_skills.py` makes these calls on the robot; `fake_skills.py` plays them out in a virtual home with BotCore's rules (pick only where the base is parked, a full tray refuses, a switch only from its board, a wipe only with the cloth in the hand). `task_node` serves `/plan/run_task`; `fake_skills_node` serves the skill actions for the virtual home.

## Try it

Without ROS, from this folder:

```bash
python3 -m bhidu_executive.language.repl "fridge se thanda paani laao" "do a small dance"
python3 -m bhidu_executive.language.repl --confirm always "TV ka remote laao"
python3 -m bhidu_executive.language.repl --home living_room --run "plates le jao" "tv chalu karo"
```

`--run` carries out each goal in the virtual home and prints the skill calls; `--answer yes` answers Bhidu's questions while it works.

In the virtual home, where tasks run end to end:

```bash
ros2 launch bhidu_executive virtual_home.launch.py
ros2 run bhidu_executive say_to_bhidu "pick each item on the coffee table and ask me if it is trash"
ros2 run bhidu_executive say_to_bhidu "haan"      # answers "Is the TV remote trash?"
ros2 topic echo /virtual_home/state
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

## Virtual trials

`bhidu_executive/trials.py` runs every order from words to a changed virtual home, once as said and once for each thing that can go wrong (a slipped grasp, a moved thing, a blocked way, nobody to give it to, a stuck door, what BotCore's arm model says can't be picked, a safety stop, a cancel), and checks the end state, what Bhidu said, what is left on the tray and whether any skill call broke the contract. [docs/order_to_execution.md](../docs/order_to_execution.md) has the intent-to-skill table, the checks and what the trials found.

```bash
python3 -m bhidu_executive.trials --order 'plates le jao' --trace
```

Add an order to `config/trials/orders.yaml` for every job Bhidu gets wrong in the house.

## Tests

- `test/commands.yaml` is the command corpus: each command, its other wordings and conversations, and the goal, question or refusal it must give. Add a line for every command Bhidu gets wrong.
- `test_commands.py` runs the corpus; `test_language.py` covers transliteration, spelling folds, the never list, questions, timeouts and the goal checker. Both are plain Python (`python3 -m pytest test/test_commands.py test/test_language.py`).
- `test_language_node.py` launches the node with BotCore's stub servers and checks what it publishes.
- `test_tasks.py` runs each chore from words to a changed virtual home, and what happens when a grasp slips, a thing has moved or gone, the tray is full, a safety stop comes or the task is cancelled. Plain Python.
- `test_trials.py` runs every virtual trial and fails on any finding. Plain Python.
- `test_virtual_home.py` launches language to goal, the task executive and the virtual home, and sorts the coffee table by answering Bhidu's questions.
