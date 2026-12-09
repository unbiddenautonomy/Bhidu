# From an order to the robot doing it

How what a person says becomes skill calls on BotCore, and the virtual trials that check every order under things going wrong. The code is in `bhidu_executive`; the skill names are BotCore's (`docs/contracts.md` there).

## The chain

1. **Words to a goal.** Language to goal (`bhidu_executive/language`) turns a command, and its answers to Bhidu's questions, into one `RunTask` goal: a list of intent steps with resolved ids (`config/task_schema.json`). It refuses what the body can't do yet, using the flags in `config/language.yaml` (`doors`, `receive`, ...).
2. **Goal to skill calls.** The task executive runs one planner per intent (`tasks/planners.py`). Each planner yields skill calls one at a time and reads each result, so it can skip a thing, try another way, or put things back.
3. **Skill calls to the robot.** `tasks/ros_skills.py` sends each call to its BotCore action. In the trials and the virtual home, `tasks/fake_skills.py` plays them out with BotCore's rules instead.

## What each intent becomes

| Intent | Skill calls, in order | When something goes wrong |
|---|---|---|
| `fetch`, `give` | for each tray load: `go_to` where the thing is, open its door if it is behind one, `pick`, `to_tray` (all but the last), close the door; then `go_to` the person, `from_tray`, `give` | A slipped grasp is tried once more; a thing not where it was is looked for with `find`; nobody takes it: put down where the person was, or, if the person can't be found, put back where it came from, and said |
| `move` | as fetch, then `go_to` the place, open its door if behind one, `from_tray`, `place`, close the door | The way is blocked or the door won't open: everything picked is put back where it came from, and said |
| `place_here` | as move, to where the person is (or the robot is) | as move |
| `go_to`, `come_here`, `dock` | `go_to` the saved place (`nav` in the lexicon), the person's place, or the charger | said |
| `find` | `find` each thing, then say where it is | each thing not found is said |
| `operate` | the hand freed onto the tray, `go_to` where the door is worked (`nav` of the fixture in the lexicon), `operate` | A door that won't open or close is said ("please close it") |
| `switch` | the hand freed, `go_to` the switchboard, `press` only the switches not already in the asked state | said; where the remote is, for a TV on standby |
| `wipe` | fetch the cloth, `go_to` the spill, `wipe`, `wipe` again if a part was missed, cloth back to its `after_use` place | a missed patch after two passes is said |
| `sort` | `find` what's at the place, then for each: `pick`, `perform show`, `ask`; trash goes on the tray and into the dustbin, the rest back | no answer means put back |
| `perform`, `arm` | the hand freed, then `perform` or `arm` | said |

Throughout: the executor tries a failed motion once more (`GRASP_FAILED`, `BLOCKED`, `TIMEOUT`), stops at once on `SAFETY_STOP`, `PREEMPTED` or `FAULT`, and keeps a belief of the hand, the tray, the base, where things are and which doors are open.

## Virtual trials

`python3 -m bhidu_executive.trials` runs every order from words to a changed virtual home. Orders are `config/trials/orders.yaml` (the living-room chores, doors, things already in the hand, several steps) plus every goal of the command corpus (`test/commands.yaml`). Each order runs once as said and once for each thing that can go wrong:

| Perturbation | What happens | Must |
|---|---|---|
| `slip_once` | the first grasp of a thing slips | still succeed |
| `slip_always` | a thing will not come into the hand | skip it, say so, do the rest |
| `moved` | a thing is not where world memory had it | find it and still succeed |
| `gone` | a thing is nowhere | say so, do the rest |
| `blocked_once` | the first drive is blocked once | still succeed |
| `blocked_dest` | the way to where things go stays blocked | put things back, say so |
| `nobody_takes` | nobody takes the thing, or the person can't be found | put it down or back, say so |
| `wipe_partial` | the first wipes miss part of the spill | wipe again, or say so |
| `tray_one` | the tray takes one thing | more trips, still succeed |
| `door_stuck` | a door will not open or close | say so, nothing left aboard |
| `arm_model` | picks answer as BotCore's arm model says (`config/worlds/bedroom_suite_reach.yaml`, from `bb_sim/manipulation.py`) | skip what the arm can't pick, say so, do the rest |
| `safety_stop`, `cancel` | a stop part way, on the middle motion | nothing moves after it |

Every trial is checked for: a skill call the virtual home calls a mapping bug (a pick with the hand full, a press from across the room, a door worked from where it can't be reached, a pick through a closed door); the goal's end state (things where they go, switches, spills, doors, and doors opened on the way closed again); the result code; a failure with nothing said; things left in the hand or on the tray; the executive's belief disagreeing with the home; motion after a stop; and runaway loops. `test/test_trials.py` runs them all in CI (about 7 s).

```bash
python3 -m bhidu_executive.trials                                  # all, with a summary
python3 -m bhidu_executive.trials --order 'plates le jao' --trace  # one order's skill calls
python3 -m bhidu_executive.trials --markdown report.md             # findings as a table
```

## What the trials found, and what changed

| Round | Trials | Failed | What was wrong | Fix |
|---|---|---|---|---|
| 1, as said | 76 | 8 orders | `operate` was called from wherever the robot stood: "fridge kholo", "open the bathroom door", "almari kholo" all failed | `operate` drives to where the door is worked first; each fixture has a `nav` in the lexicon |
| | | | With the door skill on, a thing in the fridge was picked, or put, through the closed door | Open the door from its stand with the hand free, pick or place, close it again; what is in the hand rides on the tray while the door is worked |
| | | | "ye bed pe rakh do" (an unnamed thing on the tray) failed: the executive dropped unnamed things from its belief | The belief and the virtual home keep `on_tray`; RosSkills sends it as an empty name, which takes what is there |
| 2, all trouble | 673 | 59 | A blocked way to the destination left things riding on the tray, unsaid (66 findings) | What can't be delivered is put back where it came from (or its home), and said; anything that can't be is said to be on the tray |
| | | | A person who couldn't be found: the thing stayed in the hand (39 findings) | Put back, and said |
| | | | Blocked on the way to a thing: Bhidu named the place but not the thing | "I couldn't get to the coffee table for the TV remote" |
| 3, stuck doors and the arm model | 681 | 0 after the fix | A door that wouldn't open was reported as "I can't open the fridge yet", which means the body has no door skill | "I couldn't open the fridge." |
| | | | The arm model says three things the lexicon lets Bhidu pick can't be picked as the room stands: the steel tumbler and the spectacles case (a sock is where the base must park) and the toothpaste (the toothbrush holder is in the way) | They are skipped and said, and the rest is done |

Now: 76 orders, 681 trials, no findings.

## Next

- **Clear a blocker first.** When the arm model names what is in the way (the sock by the bedside table), the planner could pick that first and put it away, as `bb_sim`'s `clear_cluster` does. That needs `Pick` to say what blocks it.
- **Real arm in the loop.** The trials use BotCore's rules, not physics. Running the same orders against the mock robot with the real `Pick` server, when it lands, is the next step.
- **Doors stay off on the robot** (`doors: false`) until the door skill is real; the trials run door orders with the flag on, so the mapping is ready.
