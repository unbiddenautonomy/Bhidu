# bhidu_executive

Language to goal and the task executive, for autonomous mode.

Empty for now. BotCore's `stub_servers` answers UNSUPPORTED on `/plan/run_task`.

| Component | In | Out | Fails as |
|---|---|---|---|
| Language to goal | transcript, scene summary | a `RunTask` goal, or an `AskUser` question | An invalid goal is asked once more, then "please rephrase" |
| Task executive | `RunTask` goal, `/plan/mode` | skill action calls, `/hmi/say` | Runs the recovery ladder; ends in success, an explanation, a takeover offer or a safe stop |

A whole task is one `RunTask` goal: a JSON document that passes the task schema, which this package will own. Fixed commands and the LLM are two backends of language to goal, so the executive cannot tell which one produced a goal. The executive calls only the skill actions in BotCore's `docs/contracts.md`, and returns to the charge spot on low battery.

When a person takes over, the running skill returns PREEMPTED and the task pauses. On hand back the executive replans from where the robot stands.
