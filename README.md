# Story Voice Generator (Gemini TTS)

Turn a scene-based story script (`.txt`) into **one complete narration MP3** using Google AI Studio's Gemini text-to-speech. Made for YouTube story channels: write your story once, run one command, get `story_voice.mp3` plus a list of scene start times for your video editor.

## Features

- Reads a simple scene format (`[Scene 1: Title]`, paragraphs, `[pause 1.5]`) and speaks only the narration
- Joins every scene and pause into **one MP3 file**
- Choose any voice and any speaking style from the command line
- **Unlimited API keys**: if one key hits its limit, the script moves to the next one automatically
- Skips keys whose daily limit is used up, and never freezes when Google stops answering
- **Cooldown between scenes** (15 to 30 seconds) to stay under per-minute limits
- **Resumable**: finished clips are saved, so a stopped run continues where it stopped
- Writes `story_voice_timings.txt` with the start time of every scene
- Works on Windows, macOS and Linux

---

## Table of contents

1. [Quick start](#quick-start)
2. [Requirements](#requirements)
3. [Installation](#installation)
4. [API keys](#api-keys)
5. [Script (story) format](#script-story-format)
6. [Usage](#usage)
7. [Changing the voice](#changing-the-voice)
8. [Changing the style](#changing-the-style)
9. [All command-line options](#all-command-line-options)
10. [Settings inside the script](#settings-inside-the-script)
11. [How it works](#how-it-works)
12. [Troubleshooting](#troubleshooting)
13. [Project files](#project-files)
14. [Security](#security)
15. [Notes and disclaimer](#notes-and-disclaimer)

---

## Quick start

```bash
# 1. create and activate a virtual environment
python -m venv .venv
.venv\Scripts\activate            # Windows (cmd)
# source .venv/bin/activate       # macOS / Linux

# 2. install packages
pip install -r requirements.txt

# 3. add your API key(s): copy .env.example to .env and paste your key(s)

# 4. test with the first scene only
python make_story_voice.py sample_story.txt --only 1 -o test.mp3

# 5. make the full story
python make_story_voice.py sample_story.txt -o story_voice.mp3
```

---

## Requirements

- Python **3.10 or newer** (check with `python --version`)
- A free Google AI Studio API key
- Internet connection
- Packages in `requirements.txt`:
  - `google-genai` (Google's official package)
  - `lameenc` (turns the audio into MP3; if it is missing the script saves a `.wav` instead)

## Installation

**Windows (Command Prompt)**

```bat
cd path\to\story-voice-generator
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

If you use PowerShell and activation is blocked, run this first:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
```

**macOS / Linux**

```bash
cd path/to/story-voice-generator
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

You will see `(.venv)` at the start of your terminal line when the environment is active. Activate it every time you open a new terminal.

---

## API keys

1. Go to <https://aistudio.google.com/apikey>, sign in and click **Create API key**.
2. Copy `.env.example` to a new file named exactly `.env` (same folder as the script).
3. Paste your key(s):

```env
GEMINI_API_KEY=your_first_key
GEMINI_API_KEY_2=your_second_key
GEMINI_API_KEY_3=your_third_key
```

Rules:

- One key per line, no quotes, no spaces around `=`
- Add as many as you like: `GEMINI_API_KEY_4`, `_5`, `_6` ... (any number)
- You can also write them on one line: `GEMINI_API_KEYS=key1,key2,key3`
- Empty lines such as `GEMINI_API_KEY_8=` are ignored
- On Windows, make sure the file is not secretly named `.env.txt` (turn on *View > Show > File name extensions*, then rename it to `.env`)
- Alternative for a single key: set the environment variable `GEMINI_API_KEY`

**Important:** on the free tier, quota is counted **per Google project**, not per key. Several keys inside the same project share one limit, so create each key in a **different project** (AI Studio: *Create API key in new project*). Check Google's terms and quota rules before relying on many free projects; enabling billing on one project is the cleaner way to get higher limits.

### How multiple keys behave

- The script starts with key 1 and keeps using it until it fails.
- On a per-minute limit it switches to the next key.
- If a key's **daily** limit is used up, it is skipped for the rest of the run.
- If a key is rejected (invalid or deleted), it is skipped too.
- If every key is limited at the same time, it waits 65 seconds and tries again.
- If every key has used its daily limit, it stops with a clear message. Run the same command later and it continues from where it stopped.

---

## Script (story) format

See `sample_story.txt`.

| Line | Meaning |
|---|---|
| `# note` | Note, **not spoken** |
| `[Scene 3: Title]` | Scene label, **not spoken** (used for progress and timings) |
| paragraph text | One block of narration |
| blank line | Ends a paragraph |
| `[pause 1.5]` | Silence of 1.5 seconds |
| any other `[label]` line | Not spoken |

Example:

```text
# This is a note and will not be spoken

[Scene 1: Hook]

Your first paragraph of narration goes here.

[pause 1.2]

[Scene 2: Next part]

Your next paragraph goes here.
```

Tips:

- Save the file as **UTF-8** (Notepad: *Save as > Encoding: UTF-8*).
- Write in the script of your language (for Urdu, use Urdu script, not Roman Urdu) and use proper punctuation (`۔` `؟` `،` `!`).
- Very long paragraphs are split automatically at sentence ends.
- A short silence (default 0.3 s) is added after every paragraph; `[pause x]` adds extra silence on top.

---

## Usage

Replace `your_story.txt` with your file name.

**Test one scene (about 30 seconds of audio):**

```bash
python make_story_voice.py your_story.txt --only 1 -o test.mp3
```

**Make the full story:**

```bash
python make_story_voice.py your_story.txt -o story_voice.mp3
```

**Output files:**

| File | Contents |
|---|---|
| `story_voice.mp3` | The complete narration |
| `story_voice_timings.txt` | Start time of every scene (for placing images in your editor) |
| `.tts_cache/` | Saved clips so you can resume |

**Resuming:** if the run stops (limit, internet, Ctrl+C), run the same command again. Finished scenes print `cached` and are skipped.

**Redoing audio:** every clip is saved by *text + voice + style + model*.

- Change the voice or style, and new audio is made automatically.
- Edit a paragraph, and only that paragraph is regenerated.
- To regenerate the same text with the same settings (another take), delete the `.tts_cache` folder.

---

## Changing the voice

List or search the voices available to your account:

```bash
python make_story_voice.py --list-voices
python make_story_voice.py --list-voices --search Riko
python make_story_voice.py --list-voices --search warm
```

Each line looks like: `voice_id | Name (language, accent, gender): description`.

Use a voice:

```bash
# by name
python make_story_voice.py your_story.txt --voice "Riko" -o story_voice.mp3

# by exact ID (most reliable)
python make_story_voice.py your_story.txt --voice-id en-us-riko -o story_voice.mp3
```

Google's documentation also lists prebuilt voice names such as `Kore`, `Puck`, `Achird` (friendly) and `Sulafat` (warm), which you can try with `--voice-id`:

```bash
python make_story_voice.py your_story.txt --only 1 --voice-id Sulafat -o test_sulafat.mp3
```

To change the default voice permanently, edit this line near the top of `make_story_voice.py`:

```python
DEFAULT_VOICE_NAME = "Riko"
```

> The default voice, Riko, is an English (US) voice. Google's published language list does not name Urdu explicitly (the model detects language automatically), so **always test one scene and listen for pronunciation** before generating a whole story. If a word sounds wrong, try another voice or adjust the spelling and punctuation in your script.

---

## Changing the style

The style is a short English instruction about *how* the text is spoken. The AI Studio "Friendly" preset sends this text, which you can use exactly:

```bash
python make_story_voice.py your_story.txt --style "Warm and neutral delivery with micro-pauses" -o story_voice.mp3
```

Style ideas:

| Style text | Feel |
|---|---|
| `Warm and neutral delivery with micro-pauses` | AI Studio "Friendly" preset |
| `Warm and neutral delivery with micro-pauses, friendly and gently smiling` | A bit more cheerful |
| `cheerful and friendly` | Bright |
| `warm, friendly and welcoming, like a kind storyteller` | Storyteller |
| `commanding, rich vocal modulation, dramatic pauses` | AI Studio "Narration" preset |
| `soft, emotional and sincere, speaking slowly` | Emotional scenes |
| `whisper quietly` | AI Studio "Whisper" preset |
| `High energy, elongated vowels` | AI Studio "Promote" preset |

Tips:

- Keep it short; long style paragraphs can make the voice drift.
- Describe only delivery (mood, pace, warmth). Do not put age, gender, name or accent in the style.
- Compare styles on one scene, giving each test its own file name:

```bash
python make_story_voice.py your_story.txt --only 1 --style "cheerful and friendly" -o test_a.mp3
python make_story_voice.py your_story.txt --only 1 --style "soft, emotional and sincere" -o test_b.mp3
```

- Voice and style together:

```bash
python make_story_voice.py your_story.txt --voice-id Sulafat --style "soft, emotional and sincere" -o story_voice.mp3
```

To change the default style permanently, edit this line in `make_story_voice.py`:

```python
DEFAULT_STYLE = "Friendly"
```

> Saved clips are matched by style. If you change the style after generating part of a story, those scenes are generated again. Decide on your style first using `--only 1`.

---

## All command-line options

| Option | Meaning |
|---|---|
| `script` | Path to the story `.txt` file |
| `-o`, `--output` | Output file name (default `story_voice.mp3`) |
| `--voice NAME` | Speaker name (default `Riko`) |
| `--voice-id ID` | Use this exact voice ID instead of looking up the name |
| `--style "TEXT"` | Speaking style (default `Friendly`) |
| `--model NAME` | TTS model (default `gemini-3.8-flash-tts`; `gemini-3.8-flash-lite-tts` is cheaper and faster) |
| `--only 1`, `1-5`, `1-3,7` | Only these scene numbers (good for tests) |
| `--gap SECONDS` | Silence after each paragraph (default 0.3) |
| `--delay SECONDS` | Wait between API requests (default 1.0) |
| `--list-voices` | Print available voices and exit |
| `--search WORD` | Filter for `--list-voices` |
| `-h`, `--help` | Show help |

Example with several options:

```bash
python make_story_voice.py your_story.txt --only 1-5 --gap 0.5 --delay 2 -o first_five.mp3
```

---

## Settings inside the script

Near the top of `make_story_voice.py`:

| Setting | Default | Meaning |
|---|---|---|
| `DEFAULT_MODEL` | `gemini-3.8-flash-tts` | TTS model |
| `DEFAULT_VOICE_NAME` | `Riko` | Speaker name |
| `DEFAULT_STYLE` | `Friendly` | Speaking style |
| `DEFAULT_GAP_SECONDS` | `0.3` | Silence after each paragraph |
| `DEFAULT_DELAY_SECONDS` | `1.0` | Wait between API requests |
| `COOLDOWN_MIN_SECONDS` / `COOLDOWN_MAX_SECONDS` | `15` / `30` | Random cooldown after each newly generated scene |
| `REQUEST_TIMEOUT_SECONDS` | `90` | If Google gives no answer in this time, treat the key as limited and switch |
| `MAX_RETRIES` | `5` | Retries for temporary errors |
| `MAX_CHARS_PER_REQUEST` | `1800` | Longer paragraphs are split at sentence ends |

---

## How it works

1. **Parse**: the script reads your `.txt`, ignores notes and labels, and builds a list of narration blocks and pauses.
2. **Voice lookup**: the speaker name (for example `Riko`) is looked up in Google's voice library to get its ID. `--voice-id` skips this step.
3. **Generate**: each paragraph is sent to the Gemini TTS model (Interactions API) with the chosen voice and style. The audio comes back as 24 kHz mono 16-bit.
4. **Cache**: every clip is saved in `.tts_cache/`, so reruns and resumes are instant for finished parts.
5. **Cooldown**: after each scene that needed new audio, the script waits 15 to 30 seconds (random) to stay under per-minute limits. Cached scenes and the last scene get no cooldown.
6. **Join**: all clips and pauses are joined and encoded as MP3 (via `lameenc`, or `ffmpeg` if installed, or WAV as a fallback).
7. **Timings**: scene start times are written to `<output>_timings.txt`.

---

## Troubleshooting

| Problem | What to do |
|---|---|
| `pip install` fails with `ResolutionImpossible` | Check `python --version` (3.10+ needed) and that the right `.venv` is active |
| Nothing prints when I run the script | The script file is empty or incomplete. Check its size (about 25 KB) and run `python make_story_voice.py --help` |
| `No API key found` | `.env` is missing, in the wrong folder, or named `.env.txt` |
| `API key not valid` | The key is wrong or deleted. Create a new one |
| `limit reached ... switching to key 2` | Normal. The script switches keys by itself |
| `all N working key(s) are limited. Waiting 65s` | Per-minute limit on every key. It waits and retries by itself |
| `DAILY limit used up ... skipping this key` | That key is finished for today. Other keys continue |
| Stops with "Every key has used its daily limit" | Add new keys (from new projects) or run the same command later. Finished scenes are saved |
| The window looks frozen (Windows) | If the title bar starts with **Select**, click the window and press Enter or Esc. To prevent it: window Properties > Options > turn off **QuickEdit Mode** |
| `Voice 'Riko' not found in the Voice Library` | Run `--list-voices --search Riko` and use `--voice-id` |
| `The API rejected the request (not retrying)` | Read the full message. Run `pip install -U google-genai lameenc` |
| I got a `.wav` instead of `.mp3` | Run `pip install lameenc` (or install ffmpeg) and run the same command again. Nothing is regenerated |
| Voice does not sound friendly | Use the exact preset text from [Changing the style](#changing-the-style), or try another voice |
| Pronunciation is wrong | Try another voice, check spelling and punctuation, and test the scene alone with `--only N` |

---

## Project files

```text
story-voice-generator/
├── make_story_voice.py   the script
├── requirements.txt      packages to install
├── sample_story.txt      example story in the supported format
├── .env.example          template for your API keys
├── .gitignore            keeps secrets and generated files out of Git
└── README.md             this guide
```

Created when you run it: `.env` (yours), `.venv/`, `.tts_cache/`, `story_voice.mp3`, `story_voice_timings.txt`.

---

## Security

- **Never commit or share your `.env` file.** API keys work like passwords: anyone who has them can use your quota. The included `.gitignore` already excludes `.env`.
- Before every `git push`, check with `git status` that `.env` is not listed.
- If a key is ever exposed (committed, pasted in a screenshot, shared in a chat), delete it at <https://aistudio.google.com/apikey> and create a new one. Removing the file from a later commit is not enough, because Git history keeps old versions.
- Hide the key text when you share screenshots for help.

## Notes and disclaimer

- This is an unofficial community tool and is not affiliated with or endorsed by Google.
- Model names, voices, quotas and the API itself can change. If something stops working, update the package (`pip install -U google-genai`) and check Google's current Gemini speech documentation.
- Free-tier limits are low and may change. Check Google's current terms and quota rules.
- Many platforms, including YouTube, have rules about disclosing AI-generated or synthetic audio and about repetitive mass-produced content. Check the current rules of the platform you publish on.
- Add a `LICENSE` file of your choice (for example MIT) before publishing if you want others to reuse the code.
