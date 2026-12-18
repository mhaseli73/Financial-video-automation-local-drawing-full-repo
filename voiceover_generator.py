import asyncio
import os
import subprocess
import tempfile
import time
from pathlib import Path

import edge_tts

from common import clean_for_speech, load_json

# Fixed channel voice. Change with the TTS_VOICE environment variable.
DEFAULT_VOICE = "en-US-ChristopherNeural"
VOICES = [
    "en-US-ChristopherNeural", "en-US-GuyNeural", "en-US-EricNeural",
    "en-GB-RyanNeural", "en-AU-WilliamNeural",
]

# Map scene expression -> (edge-tts rate, pitch).
# Unknown expressions safely fall back to ("0%", "0Hz").
EXPRESSION_PROSODY = {
    "alarmed":    ("+12%", "+3Hz"),
    "frightened": ("+15%", "+5Hz"),
    "worried":    ("+8%",  "+2Hz"),
    "tense":      ("+10%", "+2Hz"),
    "anxious":    ("+10%", "+3Hz"),
    "alert":      ("+8%",  "+2Hz"),
    "cautious":   ("+5%",  "0Hz"),
    "focused":    ("+5%",  "0Hz"),
    "determined": ("0%",   "-2Hz"),
    "serious":    ("0%",   "-2Hz"),
    "exhausted":  ("-15%", "-5Hz"),
    "tired":      ("-10%", "-3Hz"),
    "relieved":   ("-5%",  "-3Hz"),
    "calm":       ("-8%",  "-3Hz"),
    "peaceful":   ("-8%",  "-3Hz"),
    "hopeful":    ("-3%",  "-2Hz"),
    "thoughtful": ("-3%",  "-2Hz"),
    "wise":       ("-5%",  "-2Hz"),
    "sad":        ("-10%", "-4Hz"),
    "happy":      ("+5%",  "+3Hz"),
    "neutral":    ("0%",   "0Hz"),
}


async def _generate(text, output_file, voice, rate, pitch):
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await communicate.save(output_file)


def generate_scene_with_retry(text, output_file, voice, rate, pitch, tries=4):
    for attempt in range(1, tries + 1):
        try:
            asyncio.run(_generate(text, output_file, voice, rate, pitch))
            p = Path(output_file)
            if p.exists() and p.stat().st_size > 0:
                return
            raise RuntimeError("audio file is empty")
        except Exception as error:  # noqa: BLE001
            print(f"  Scene TTS attempt {attempt}/{tries} failed: {error}", flush=True)
            if attempt == tries:
                raise
            time.sleep(5 * attempt)


def trim_silence(src, dst):
    """Trim leading/trailing silence so concatenation stays tight."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(src),
            "-af",
            "silenceremove=start_periods=1:start_silence=0.08:start_threshold=-45dB,"
            "areverse,"
            "silenceremove=start_periods=1:start_silence=0.08:start_threshold=-45dB,"
            "areverse",
            "-c:a", "libmp3lame", "-b:a", "128k", str(dst),
        ],
        check=True, capture_output=True,
    )
    # Safety: if trim was too aggressive, fall back to raw clip
    if Path(dst).stat().st_size < Path(src).stat().st_size * 0.4:
        print(f"  WARNING: aggressive trim detected on {src}; using raw clip.", flush=True)
        Path(dst).write_bytes(Path(src).read_bytes())


def concat_clips(clips, output_file):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for clip in clips:
            f.write(f"file '{Path(clip).resolve()}'\n")
        list_path = f.name
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_path,
                "-c:a", "libmp3lame", "-b:a", "128k", str(output_file),
            ],
            check=True, capture_output=True,
        )
    finally:
        Path(list_path).unlink(missing_ok=True)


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
    print(f"Selected voice for this run: {voice}", flush=True)

    for plan_file in plan_files:
        video_type = plan_file.name.replace("_scene_plan.json", "")
        plan = load_json(plan_file)
        scenes = plan.get("scenes", [])

        scene_clips = []
        scenes_dir = audio_dir / f"{video_type}_scenes"
        scenes_dir.mkdir(parents=True, exist_ok=True)

        for scene in scenes:
            sid = scene.get("scene_id")
            text = clean_for_speech(scene.get("narration", ""))
            if not text:
                continue

            expression = str(scene.get("visual", {}).get("expression", "neutral")).lower()
            rate, pitch = EXPRESSION_PROSODY.get(expression, ("0%", "0Hz"))

            raw_clip = scenes_dir / f"scene_{sid}.mp3"
            trimmed_clip = scenes_dir / f"scene_{sid}_trim.mp3"

            print(f"  [{video_type} scene {sid}] TTS ({expression} -> {rate}/{pitch})", flush=True)
            generate_scene_with_retry(text, str(raw_clip), voice, rate, pitch)

            try:
                trim_silence(raw_clip, trimmed_clip)
                scene_clips.append(trimmed_clip)
            except Exception as error:  # noqa: BLE001
                print(f"  WARNING: trim failed for scene {sid}: {error}. Using raw.", flush=True)
                scene_clips.append(raw_clip)

        if not scene_clips:
            raise RuntimeError(f"No scene audio generated for {video_type}")

        output_audio_path = audio_dir / f"{video_type}_narration.mp3"
        concat_clips(scene_clips, output_audio_path)
        print(f"Successfully created {output_audio_path} ({len(scene_clips)} scenes)", flush=True)

    print("Voiceover generation complete!", flush=True)


if __name__ == "__main__":
    main()
