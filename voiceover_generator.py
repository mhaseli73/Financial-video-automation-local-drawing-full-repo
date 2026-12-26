"""Uniform-rate warm documentary voiceover generation.

Generates one MP3 per video (long and short) from the approved narration
stored in output/scripts/{video_type_script}.json.

Design choices for What If Tomorrow:
- Warm, mature American male narrator (en-US-ChristopherNeural by default) —
  the classic science-documentary voice.
- One single TTS request per video at the default voice speed — no prosody
  manipulation, no per-scene emotional shaping.
- The video renderer falls back to text-length scene timing automatically.

Override the voice with the TTS_VOICE environment variable (set in daily.yml).
"""
import asyncio
import os
import time
from pathlib import Path

import edge_tts

from common import clean_for_speech, load_json


# ============================================================
# VOICE CONFIGURATION
# ============================================================

# Warm, mature American male — the What If Tomorrow documentary voice.
DEFAULT_VOICE = "en-US-ChristopherNeural"

# Informational list of Edge neural voices suitable for documentary narration.
# The active voice is chosen via TTS_VOICE (set in daily.yml).
VOICES = [
    "en-US-ChristopherNeural",  # warm, mature, authoritative (default)
    "en-US-AndrewNeural",       # warm, confident, conversational
    "en-US-GuyNeural",          # warm, passionate, confident
    "en-US-BrianNeural",        # mature, professional, casual
    "en-US-EricNeural",         # calm, clear (less warm)
]


# ============================================================
# EDGE TTS GENERATION (uniform rate, uniform pitch)
# ============================================================

async def generate_audio(text: str, output_file: str, voice: str) -> None:
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_file)


def generate_with_retry(text: str, output_file: str, voice: str, tries: int = 4) -> None:
    """edge-tts occasionally fails for a moment (no audio received). Retry."""
    for attempt in range(1, tries + 1):
        try:
            asyncio.run(generate_audio(text, output_file, voice))
            p = Path(output_file)
            if p.exists() and p.stat().st_size > 0:
                return
            raise RuntimeError("audio file is empty")
        except Exception as error:  # noqa: BLE001
            print(f"  TTS attempt {attempt}/{tries} failed: {error}", flush=True)
            if attempt == tries:
                raise
            time.sleep(5 * attempt)


# ============================================================
# MAIN VOICEOVER PIPELINE
# ============================================================

def main():

    output_dir = Path("output")
    scene_plans_dir = output_dir / "scene_plans"
    scripts_dir = output_dir / "scripts"
    audio_dir = output_dir / "audio"

    audio_dir.mkdir(parents=True, exist_ok=True)

    plan_files = sorted(scene_plans_dir.glob("*_scene_plan.json"))
    if not plan_files:
        raise FileNotFoundError("No scene plan files found in output/scene_plans/")

    voice = os.getenv("TTS_VOICE") or DEFAULT_VOICE

    print("=" * 55, flush=True)
    print("STARTING WHAT IF TOMORROW VOICEOVER GENERATION", flush=True)
    print(f"Selected voice: {voice}", flush=True)
    print("=" * 55, flush=True)

    for plan_file in plan_files:

        video_type = plan_file.name.replace("_scene_plan.json", "")

        # The approved script is the source of truth for what is spoken.
        script_path = scripts_dir / f"{video_type}_script.json"
        text = load_json(script_path).get("narration", "") if script_path.exists() else ""

        # Fallback: join scene narrations if the script file is missing.
        if not text.strip():
            plan = load_json(plan_file)
            text = " ".join(
                str(s.get("narration", "")) for s in plan.get("scenes", [])
            )

        text = clean_for_speech(text)

        if not text:
            raise RuntimeError(f"No narration text for {video_type}")

        output_audio_path = audio_dir / f"{video_type}_narration.mp3"

        print(
            f"\nProcessing {video_type}: "
            f"{len(text.split())} words, "
            f"{len(text)} chars -> {output_audio_path.name}",
            flush=True
        )

        generate_with_retry(text, str(output_audio_path), voice)

        print(
            f"Successfully created {output_audio_path}",
            flush=True
        )

    print("\n" + "=" * 55, flush=True)
    print("VOICEOVER GENERATION COMPLETE!", flush=True)
    print("=" * 55, flush=True)


if __name__ == "__main__":
    main()
