# bhidu_voice

The voice pipeline: speech to text, text to speech, end of speech and the stop-word spotter, plus the ROS node that joins them to the rest of Bhidu. Everything runs offline on the robot's CPU once the models are fetched.

## How it fits

| Direction | Topic | Type | Notes |
|---|---|---|---|
| out | `/hmi/heard` | `bb_interfaces/Heard` | Every transcript, spoken or typed: text, confidence, lang, source, engine. Read by language to goal in `bhidu_executive`. Read by `language_node`. Falls back to JSON on `/hmi/heard_text` only if built against a BotCore without `Heard` |
| out | `/hmi/stop_word` | `std_msgs/String` | "stop", "ruko" or "bas", heard by the always-on spotter. Never reaches `/hmi/heard`. Draft: the supervisor does not listen yet |
| in | `/hmi/say` | `std_msgs/String` | Spoken. Devanagari goes to the Hindi voice, anything else to the English one |
| in | `/hmi/type` | `std_msgs/String` | Typed text, published on `/hmi/heard` with confidence 1.0 and source `text` |

## Engines

Two small interfaces in `bhidu_voice/engines.py`, each engine chosen by name in `config/voice.yaml`:

- speech to text: `transcribe(audio) -> Transcript(text, confidence, lang, engine)`
- text to speech: `synthesize(text, lang) -> Audio`; a sink (ALSA, a wav folder or nothing) plays it

| Name | Kind | What it is | Licence |
|---|---|---|---|
| `vosk` | STT | Vosk small Indian English and small Hindi models, both run, the more confident wins. Held by default to each model's word list from Bhidu's lexicon (`bhidu_voice_fetch --grammar`, rerun when the lexicon or corpora change); free without one. The small models ship no word list of their own, so the Hindi model's Devanagari words come from the command corpora | Apache-2.0 |
| `whisper` | STT | faster-whisper, int8 on the CPU. `model` is a size (`base`, `small`) or the path of a CTranslate2 model, such as a converted Hinglish fine-tune. Language detection is held to English and Hindi | MIT |
| `piper` | TTS | Piper voices `en_US-lessac-medium` and `hi_IN-pratham-medium`. Piper has no Indian English voice; `hi_IN` also has `priyamvada` and `rohan` | GPL-3.0 (piper1-gpl); voices have their own |
| `espeak` | TTS | eSpeak NG, `en-in` and `hi`: robotic, tiny, a fallback | GPL-3.0 |
| `scripted`, `tone` | both | No model, for tests | |

Add an engine by writing a class with `transcribe` or `synthesize` and one line in `STT_ENGINES` or `TTS_ENGINES`. Nothing else changes.

Hindi and Hinglish come out of the recognisers in Devanagari (Vosk Hindi, Whisper with `hi`); language to goal folds them to Roman before parsing. Gujarati can be added later the same way (Piper has `gu` voices).

## Install and run

```bash
pip install -r bhidu_voice/requirements.txt     # in a venv, or --break-system-packages
ros2 run bhidu_voice bhidu_voice_fetch --grammar # models into ~/.cache/bhidu_voice, once,
                                                 # plus word lists from the lexicon
ros2 launch bhidu_voice voice.launch.py          # laptop microphone and speaker
ros2 topic pub --once /hmi/say std_msgs/String "data: 'Bringing the TV remote.'"
```

Set `mic_device` to the ReSpeaker's ALSA name when it arrives (`arecord -L` lists them). Audio goes through `arecord` and `aplay` (alsa-utils), which also reach PipeWire.

## Testing without a microphone

- `test/test_core.py`: audio, end of speech, scoring, the pipeline with scripted engines. No models.
- `test/test_engines.py`: Piper, Vosk, Whisper and the stop spotter on synthetic speech. Skip when the models are missing.
- `test_launch/test_voice_node.py`: the node in ROS, from a wav file to `/hmi/heard` and from `/hmi/say` to a wav file.
- `bhidu_voice_bench`: scores recognisers on `corpus/commands.yaml` (the 43 sample commands from the command-mapping plan, with each alternative phrasing as its own line), clean and with noise, and writes `report.md`. The Voice workflow runs it on every pull request that touches this package and puts the report in the job summary.

To score your own voice, record each command as `<id>.wav` (16-bit mono, any rate) and run `bhidu_voice_bench --recorded path/to/folder`.

## Baseline results

First run in CI (4-core runner, 58 phrasings, synthetic Piper speech, so real voices will differ):

| Engine | WER clean | Key words heard, clean | Key words heard, 10 dB noise | Latency per command |
|---|---|---|---|---|
| `vosk` with the corpus word list | 33% | 76% | 53% | 0.07 s |
| `vosk` free | 47% | 63% | 36% | 0.8 s |
| `whisper` small | 32% | 70% | 57% | 4.2 s |
| `whisper` base | 62% | 45% | 40% | 1.7 s |

Vosk held to a word list is the best default for the first build: about as accurate as Whisper small at sixty times the speed. Feed it the lexicon's words plus the command words once those settle. Whisper base hears Hindi badly; Whisper small is the fallback for free phrasing if the mini PC can spare the time. The stop spotter fired on "stop", "ruko" and "bas" within 0.2 s of the word ending.

## Not yet

- Wake word "Bhidu" and openWakeWord stop words: the spotter here uses Vosk grammars until those models are trained.
- The supervisor's side of the stop word: something in `bb_safety` must subscribe to `/hmi/stop_word` (or a pause service must exist) to meet the 0.5 s limit in the contracts.
- Voice direction from the ReSpeaker.
