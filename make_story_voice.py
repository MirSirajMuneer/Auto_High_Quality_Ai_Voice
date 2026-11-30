#!/usr/bin/env python3
"""
make_story_voice.py
===================
Turn a scene-based story script (.txt) into ONE narration file (story_voice.mp3)
using Google AI Studio / Gemini API text-to-speech.

Default voice : speaker "Riko"
Default style : "Friendly"

TXT FILE RULES (same format as your script file)
  * Lines starting with #            -> notes, NOT spoken
  * Lines like [Scene 5: Title]      -> labels, NOT spoken
  * One paragraph = one block, blocks are separated by a blank line
  * [pause 1.5]                      -> silent pause of 1.5 seconds (optional)

USAGE
  python make_story_voice.py script_rilli_wali_amma_ki_lalten.txt
  python make_story_voice.py script.txt -o story_voice.mp3
  python make_story_voice.py script.txt --only 1-2          (quick test, scenes 1 and 2)
  python make_story_voice.py --list-voices --search Riko    (find your voice ID)

INSTALL
  pip install -U google-genai lameenc   (lameenc = MP3 support; without it you get a .wav file)

API KEYS
  Put your key(s) in a .env file next to this script, one per line:
      GEMINI_API_KEY=first_key
      GEMINI_API_KEY_2=second_key
      GEMINI_API_KEY_3=third_key
  (or GEMINI_API_KEYS=key1,key2,key3). When one key hits its limit the script
  automatically switches to the next one.
"""

import argparse
import hashlib
import io
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

# --------------------------------------------------------------------------
# SETTINGS (change here, or override on the command line)
# --------------------------------------------------------------------------
DEFAULT_MODEL = "gemini-3.8-flash-tts"   # or "gemini-3.8-flash-lite-tts" (cheaper/faster)
DEFAULT_VOICE_NAME = "Riko"
DEFAULT_STYLE = "Friendly"
DEFAULT_OUTPUT = "story_voice.mp3"
DEFAULT_GAP_SECONDS = 0.3        # small silence after every paragraph
DEFAULT_DELAY_SECONDS = 1.0      # wait between API calls (helps with rate limits)
COOLDOWN_MIN_SECONDS = 15        # cooldown after each scene whose voice was newly generated
COOLDOWN_MAX_SECONDS = 30        # (a random wait between MIN and MAX; keeps you under the per-minute limit)
REQUEST_TIMEOUT_SECONDS = 90     # if Google gives no answer within this time, treat the key as limited and switch
MAX_RETRIES = 5
MAX_CHARS_PER_REQUEST = 1800     # very long paragraphs are split at sentence ends
CACHE_DIR = Path(".tts_cache")   # finished clips are saved here so you can resume

SAMPLE_RATE = 24000              # Gemini TTS output: 24 kHz, mono, 16-bit
SAMPLE_WIDTH = 2
CHANNELS = 1

SCENE_RE = re.compile(r"^\[\s*Scene\s+(\d+)\s*:?\s*(.*?)\s*\]$", re.IGNORECASE)
PAUSE_RE = re.compile(r"\[\s*pause\s+([0-9]*\.?[0-9]+)\s*\]", re.IGNORECASE)
LABEL_RE = re.compile(r"^\[[^\]]*\]$")


# --------------------------------------------------------------------------
# 1. PARSE THE TXT FILE
# --------------------------------------------------------------------------
def parse_script(text):
    """Return a list of scenes: {'number': int, 'title': str, 'items': [...]}
    where items are ('speech', text) or ('pause', seconds)."""
    scenes = []
    current = None
    buf = []

    def ensure_scene():
        nonlocal current
        if current is None:
            current = {"number": 0, "title": "Intro", "items": []}
            scenes.append(current)
        return current

    def flush():
        nonlocal buf
        if not buf:
            return
        joined = " ".join(buf).strip()
        buf = []
        if not joined:
            return
        scene = ensure_scene()
        # split on inline [pause x] tags, if any
        parts = PAUSE_RE.split(joined)
        for i, part in enumerate(parts):
            if i % 2 == 0:
                if part.strip():
                    scene["items"].append(("speech", part.strip()))
            else:
                scene["items"].append(("pause", float(part)))

    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            continue
        if not line:
            flush()
            continue

        m = SCENE_RE.match(line)
        if m:
            flush()
            current = {"number": int(m.group(1)), "title": m.group(2), "items": []}
            scenes.append(current)
            continue

        pm = PAUSE_RE.fullmatch(line)
        if pm:
            flush()
            ensure_scene()["items"].append(("pause", float(pm.group(1))))
            continue

        if LABEL_RE.match(line):          # any other [label] line is not spoken
            flush()
            continue

        buf.append(line)

    flush()
    return scenes


def parse_only(spec):
    """'1-3,7' -> {1,2,3,7}"""
    if not spec:
        return None
    wanted = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if "-" in chunk:
            a, b = chunk.split("-", 1)
            wanted.update(range(int(a), int(b) + 1))
        elif chunk:
            wanted.add(int(chunk))
    return wanted


def split_long(text, limit=MAX_CHARS_PER_REQUEST):
    """Split very long paragraphs at sentence ends (۔ ؟ ! ? .)."""
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[۔؟!?.])\s+", text)
    chunks, cur = [], ""
    for s in sentences:
        if cur and len(cur) + 1 + len(s) > limit:
            chunks.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        chunks.append(cur)
    return chunks


# --------------------------------------------------------------------------
# 2. GOOGLE AI STUDIO (GEMINI) TEXT-TO-SPEECH
# --------------------------------------------------------------------------
API_BASE = "https://generativelanguage.googleapis.com/v1beta"


def load_env_file():
    """Tiny .env reader (no extra package needed). Looks next to the script and in the current folder."""
    for folder in (Path(__file__).resolve().parent, Path.cwd()):
        env = folder / ".env"
        if not env.is_file():
            continue
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.lower().startswith("export "):
                line = line[7:]
            name, value = line.split("=", 1)
            name, value = name.strip(), value.strip().strip('"').strip("'")
            if name and value and name not in os.environ:
                os.environ[name] = value


def load_keys():
    """Collect API keys from the environment / .env file (duplicates removed)."""
    load_env_file()
    keys = []
    if os.environ.get("GEMINI_API_KEY"):
        keys.append(os.environ["GEMINI_API_KEY"])
    numbered = sorted(
        (n for n in os.environ if re.fullmatch(r"GEMINI_API_KEY_\d+", n)),
        key=lambda n: int(n.rsplit("_", 1)[1]),
    )
    keys += [os.environ[n] for n in numbered]
    keys += re.split(r"[,\s;]+", os.environ.get("GEMINI_API_KEYS", ""))
    if os.environ.get("GOOGLE_API_KEY"):
        keys.append(os.environ["GOOGLE_API_KEY"])

    clean = []
    for k in keys:
        k = k.strip().strip('"').strip("'")
        if k and k not in clean:
            clean.append(k)
    return clean


class KeyPool:
    """Holds any number of API keys. Uses one until it fails, then moves to the next working one."""

    def __init__(self, keys):
        from google import genai
        self._genai = genai
        self.keys = keys
        self.index = 0
        self.dead = set()          # keys that cannot be used in this run (daily limit used up / rejected)
        self._client = None

    @property
    def key(self):
        return self.keys[self.index]

    @property
    def client(self):
        if self._client is None:
            base = {"api_version": "v1beta"}
            # Ask the package NOT to wait and retry silently by itself, so we can switch keys at once.
            # (If this package version does not know the option, fall back to the plain settings.)
            tries = [{**base, "retry_options": {"attempts": 1}}, base]
            for i, opts in enumerate(tries):
                try:
                    self._client = self._genai.Client(api_key=self.key, http_options=opts)
                    break
                except Exception:
                    if i == len(tries) - 1:
                        raise
        return self._client

    @property
    def label(self):
        return f"key {self.index + 1} of {len(self.keys)} (ends with ...{self.key[-4:]})"

    def alive_count(self):
        return len(self.keys) - len(self.dead)

    def rotate(self):
        """Move to the next key that is not marked dead. Returns False if there is nowhere to move."""
        for step in range(1, len(self.keys) + 1):
            j = (self.index + step) % len(self.keys)
            if j not in self.dead:
                moved = j != self.index
                self.index = j
                self._client = None
                return moved
        return False


def make_pool():
    try:
        import google.genai  # noqa: F401
    except ImportError:
        sys.exit("Missing package. Run:  pip install -U google-genai lameenc")
    keys = load_keys()
    if not keys:
        sys.exit(
            "No API key found.\n"
            "Create a file named .env next to this script containing:\n"
            "    GEMINI_API_KEY=your_key_here\n"
            "(add GEMINI_API_KEY_2=..., GEMINI_API_KEY_3=... for backup keys)"
        )
    print(f"Loaded {len(keys)} API key(s).")
    return KeyPool(keys)


def error_status(e):
    """HTTP status code of an API error, if it can be found."""
    for attr in ("code", "status_code"):
        v = getattr(e, attr, None)
        if isinstance(v, int):
            return v
    m = re.match(r"\s*(\d{3})\b", str(e))
    return int(m.group(1)) if m else None


def is_quota_error(e):
    s = str(e).lower()
    return error_status(e) == 429 or any(t in s for t in ("resource_exhausted", "quota", "rate limit", "rate_limit"))


def is_bad_key_error(e):
    status = error_status(e)
    return status in (401, 403) or (status == 400 and "api key" in str(e).lower())


def list_voices(pool, search=None):
    kwargs = {"page_size": 100}
    if search:
        kwargs["search"] = search
    try:
        resp = pool.client.voices.list(**kwargs)
    except Exception as e:
        print(f"Could not list voices: {e}\nTry updating the package:  pip install -U google-genai")
        return
    voices = resp.voices or []
    if not voices:
        print("No voices found.")
    for v in voices:
        print(
            f"{getattr(v, 'id', '?')} | {getattr(v, 'display_name', '?')} "
            f"({getattr(v, 'language_code', '')}, {getattr(v, 'accent', '')}, "
            f"{getattr(v, 'gender', '')}): {getattr(v, 'description', '')}"
        )


def resolve_voice(pool, name):
    """Look up the speaker name (e.g. 'Riko') in the Voice Library and return its ID.
    If nothing is found, the name itself is used (works for prebuilt names like 'Kore')."""
    try:
        resp = pool.client.voices.list(search=name, page_size=50)
        matches = [
            v for v in (resp.voices or [])
            if (getattr(v, "display_name", "") or "").strip().lower() == name.strip().lower()
        ]
        if matches:
            if len(matches) > 1:
                print(f"Note: {len(matches)} voices are named '{name}'. Using the first one.")
                print("      Run with --list-voices --search", name, "and pass --voice-id to pick another.")
            v = matches[0]
            print(f"Voice found: {v.display_name}  (id: {v.id})")
            return v.id
        print(f"Voice '{name}' not found in the Voice Library; using the name directly.")
    except Exception as e:
        print(f"Could not search the Voice Library ({str(e)[:100]}); using '{name}' directly.")
    return name


def audio_to_pcm(data):
    """Return raw 16-bit mono PCM bytes from the API audio (WAV or raw PCM)."""
    if isinstance(data, str):
        import base64
        data = base64.b64decode(data)
    if data[:4] == b"RIFF":
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getframerate() != SAMPLE_RATE or w.getnchannels() != CHANNELS:
                print(f"Warning: unexpected audio format ({w.getframerate()} Hz, {w.getnchannels()} ch).")
            return w.readframes(w.getnframes())
    return data  # already raw 24 kHz mono 16-bit PCM


def run_with_timeout(fn, seconds):
    """Run fn() in a helper thread. If it does not finish in time, raise TimeoutError
    (this stops the script from hanging forever when Google keeps retrying silently)."""
    box = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=target, daemon=True)
    t.start()
    deadline = time.time() + seconds
    while t.is_alive() and time.time() < deadline:
        t.join(0.5)            # short waits so Ctrl+C still works
    if t.is_alive():
        raise TimeoutError(f"no answer from Google after {seconds}s")
    if "error" in box:
        raise box["error"]
    return box["value"]


def synthesize(pool, model, voice, style, text):
    """One TTS request with retries and automatic API-key switching. Returns raw PCM bytes."""
    item = {"type": "text", "text": text}
    if style:
        item["annotations"] = [{"type": "speech_metadata", "style": style}]

    attempt = 0
    limited_in_row = 0
    last_error = None
    while attempt < MAX_RETRIES:
        client = pool.client

        def call(client=client):
            interaction = client.interactions.create(
                model=model,
                input=[{"type": "user_input", "content": [item]}],
                response_format={"type": "audio"},
                generation_config={"speech_config": [{"voice": voice}]},
            )
            audio = getattr(interaction, "output_audio", None)
            data = getattr(audio, "data", None) if audio else None
            if not data:
                raise RuntimeError("The API returned no audio.")
            return data

        try:
            data = run_with_timeout(call, REQUEST_TIMEOUT_SECONDS)
            return audio_to_pcm(data)  # base64 text -> WAV -> raw PCM
        except Exception as e:
            last_error = e
            msg = str(e).lower()

            # 1) key rejected (invalid / deleted / no permission) -> skip it for the whole run
            if is_bad_key_error(e):
                print(f"    {pool.label} was rejected: {str(e)[:120]}")
                pool.dead.add(pool.index)
                if pool.alive_count() == 0:
                    raise RuntimeError("All API keys were rejected. Check the keys in your .env file.")
                pool.rotate()
                print(f"    switching to {pool.label}")
                continue

            # 2) limit reached, or Google not answering (silent retrying) -> switch to the next key
            stuck = isinstance(e, TimeoutError)
            if stuck or is_quota_error(e):
                daily = (not stuck) and any(t in msg for t in ("per day", "perday", "per_day"))
                if daily:
                    # this key's DAILY limit is finished -> skip it for the rest of this run
                    print(f"    DAILY limit used up on {pool.label}; skipping this key from now on.")
                    pool.dead.add(pool.index)
                    if pool.alive_count() == 0:
                        raise RuntimeError(
                            "Every key has used its daily limit. Add new keys to .env, "
                            "or run the same command again later (limits reset daily)."
                        )
                else:
                    limited_in_row += 1
                    if stuck:
                        print(f"    {pool.label}: {e} (it is probably rate-limited and retrying silently)")
                    else:
                        print(f"    limit reached on {pool.label}: {str(e)[:200]}")
                if pool.rotate():
                    print(f"    switching to {pool.label}")
                if limited_in_row >= pool.alive_count():
                    # every working key was limited one after another -> wait for the per-minute limit to reset
                    attempt += 1
                    limited_in_row = 0
                    print(f"    all {pool.alive_count()} working key(s) are limited. Waiting 65s (try {attempt}/{MAX_RETRIES}) ...")
                    time.sleep(65)
                continue

            # 3) bad request -> retrying cannot fix it
            if error_status(e) in (400, 404):
                raise RuntimeError(
                    f"The API rejected the request (not retrying):\n{e}\n"
                    "Hints: run  python make_story_voice.py --list-voices --search Riko  to check the voice name/ID, "
                    "and make sure the package is current:  pip install -U google-genai"
                )

            # 4) anything else -> short retry
            attempt += 1
            wait = 2 ** attempt
            print(f"    attempt {attempt}/{MAX_RETRIES} failed: {str(e)[:160]}")
            if attempt < MAX_RETRIES:
                print(f"    retrying in {wait}s ...")
                time.sleep(wait)
    raise RuntimeError(
        f"Giving up: {last_error}\n"
        "If this is a quota error, your limit is probably used up on all keys. "
        "Add another key to .env, or run the same command again later."
    )


def cached_synthesize(pool, model, voice, style, text, delay):
    CACHE_DIR.mkdir(exist_ok=True)
    key = hashlib.sha1(f"{model}|{voice}|{style}|{text}".encode("utf-8")).hexdigest()
    path = CACHE_DIR / f"{key}.pcm"
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes(), True
    pcm = synthesize(pool, model, voice, style, text)
    path.write_bytes(pcm)
    time.sleep(delay)
    return pcm, False


# --------------------------------------------------------------------------
# 3. SAVE AS MP3
# --------------------------------------------------------------------------
def silence(seconds):
    return b"\x00\x00" * int(SAMPLE_RATE * seconds)


def encode_mp3(pcm, out_path):
    """Try lameenc first (pip only), then ffmpeg. Raises if neither works."""
    try:
        import lameenc
        enc = lameenc.Encoder()
        enc.set_bit_rate(128)
        enc.set_in_sample_rate(SAMPLE_RATE)
        enc.set_channels(CHANNELS)
        enc.set_quality(2)
        Path(out_path).write_bytes(enc.encode(pcm) + enc.flush())
        return
    except ImportError:
        pass

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "tmp.wav"
            write_wav(pcm, wav_path)
            subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-i", str(wav_path),
                 "-codec:a", "libmp3lame", "-b:a", "128k", str(out_path)],
                check=True,
            )
        return
    raise RuntimeError("Neither 'lameenc' nor 'ffmpeg' is available.")


def write_wav(pcm, path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(CHANNELS)
        w.setsampwidth(SAMPLE_WIDTH)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)


def fmt_time(seconds):
    m, s = divmod(int(round(seconds)), 60)
    return f"{m:02d}:{s:02d}"


# --------------------------------------------------------------------------
# 4. MAIN
# --------------------------------------------------------------------------
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="Story script (.txt) -> one story_voice.mp3 using Gemini TTS")
    ap.add_argument("script", nargs="?", help="path to the story .txt file")
    ap.add_argument("-o", "--output", default=DEFAULT_OUTPUT, help=f"output mp3 (default {DEFAULT_OUTPUT})")
    ap.add_argument("--voice", default=DEFAULT_VOICE_NAME, help=f"speaker name (default {DEFAULT_VOICE_NAME})")
    ap.add_argument("--voice-id", default=None, help="use this exact voice ID instead of looking up the name")
    ap.add_argument("--style", default=DEFAULT_STYLE, help=f"speaking style (default {DEFAULT_STYLE})")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"TTS model (default {DEFAULT_MODEL})")
    ap.add_argument("--only", default=None, help="only these scene numbers, e.g. 1-3,7 (good for testing)")
    ap.add_argument("--gap", type=float, default=DEFAULT_GAP_SECONDS, help="silence after each paragraph (sec)")
    ap.add_argument("--delay", type=float, default=DEFAULT_DELAY_SECONDS, help="wait between API calls (sec)")
    ap.add_argument("--list-voices", action="store_true", help="print available voices and exit")
    ap.add_argument("--search", default=None, help="filter for --list-voices, e.g. Riko")
    args = ap.parse_args()

    pool = make_pool()

    if args.list_voices:
        list_voices(pool, args.search)
        return

    if not args.script:
        ap.error("please give the path to your story .txt file")
    script_path = Path(args.script)
    if not script_path.exists():
        sys.exit(f"File not found: {script_path}")

    text = script_path.read_text(encoding="utf-8-sig")
    scenes = parse_script(text)
    wanted = parse_only(args.only)
    if wanted is not None:
        scenes = [s for s in scenes if s["number"] in wanted]
    if not scenes:
        sys.exit("No scenes found. Check that your file uses lines like [Scene 1: Title].")

    total_chars = sum(len(t) for s in scenes for kind, t in s["items"] if kind == "speech")
    print(f"Found {len(scenes)} scene(s), {total_chars} characters of narration.")

    voice = args.voice_id or resolve_voice(pool, args.voice)
    print(f"Model: {args.model} | Voice: {voice} | Style: {args.style}\n")

    pcm_parts = []
    timings = []
    elapsed_samples = 0

    def add(pcm_bytes):
        nonlocal elapsed_samples
        pcm_parts.append(pcm_bytes)
        elapsed_samples += len(pcm_bytes) // SAMPLE_WIDTH

    for scene_pos, scene in enumerate(scenes, 1):
        generated_new = False
        start = elapsed_samples / SAMPLE_RATE
        timings.append((scene["number"], scene["title"], start))
        items = scene["items"]
        for idx, (kind, value) in enumerate(items):
            if kind == "pause":
                add(silence(value))
                continue
            chunks = split_long(value)
            for c_idx, chunk in enumerate(chunks, 1):
                print(f"[Scene {scene['number']}] {scene['title']} - {len(chunk)} chars", end=" ... ", flush=True)
                try:
                    pcm, from_cache = cached_synthesize(
                        pool, args.model, voice, args.style, chunk, args.delay
                    )
                except RuntimeError as e:
                    sys.exit(
                        f"\n\nStopped at scene {scene['number']}: {e}\n"
                        "Clips that were already finished are saved. Run the same command again to continue."
                    )
                print("cached" if from_cache else "done")
                if not from_cache:
                    generated_new = True
                add(pcm)
                add(silence(args.gap))

        # cooldown after a newly generated scene (skipped for cached scenes and after the last scene)
        if generated_new and scene_pos < len(scenes):
            wait = random.uniform(COOLDOWN_MIN_SECONDS, COOLDOWN_MAX_SECONDS)
            print(f"    cooldown: waiting {wait:.0f}s before the next scene ...", flush=True)
            time.sleep(wait)

    full_pcm = b"".join(pcm_parts)
    out_path = Path(args.output)
    try:
        encode_mp3(full_pcm, out_path)
    except RuntimeError as e:
        out_path = out_path.with_suffix(".wav")
        write_wav(full_pcm, out_path)
        print(f"\nCould not make an MP3 ({e}).")
        print("Saved as WAV instead. To get MP3, run:  pip install lameenc   and run again (nothing is re-generated).")

    timings_path = out_path.with_name(out_path.stem + "_timings.txt")
    with open(timings_path, "w", encoding="utf-8") as f:
        for number, title, start in timings:
            f.write(f"{fmt_time(start)}  Scene {number}: {title}\n")

    duration = len(full_pcm) / SAMPLE_WIDTH / SAMPLE_RATE
    print(f"\nDone! {out_path}  (length {fmt_time(duration)})")
    print(f"Scene start times saved to {timings_path}")


if __name__ == "__main__":
    main()
