import asyncio
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import edge_tts

from common import clean_for_speech, load_json


# ============================================================
# VOICE CONFIGURATION
# ============================================================

DEFAULT_VOICE = "en-US-ChristopherNeural"

VOICES = [
    "en-US-ChristopherNeural",
    "en-US-GuyNeural",
    "en-US-EricNeural",
    "en-GB-RyanNeural",
    "en-AU-WilliamNeural",
]

# ============================================================
# EMOTION-BASED VOICE EXPRESSION
#
# Format: (rate, pitch)
#
# IMPORTANT:
# Edge TTS requires signed percentages and signed pitch:
#   rate:  +0%, +5%, -5%
#   pitch: +0Hz, +3Hz, -2Hz
#
# Avoid excessively strong pitch/rate changes.
# The objective is natural documentary narration.
# ============================================================

EXPRESSION_PROSODY = {

    # DANGER AND IMMEDIATE THREAT
    "alarmed":       ("+12%", "+4Hz"),
    "frightened":    ("+13%", "+4Hz"),
    "terrified":     ("+15%", "+5Hz"),
    "panicked":      ("+14%", "+5Hz"),
    "shocked":       ("+8%",  "+4Hz"),

    # TENSION AND FEAR
    "worried":       ("+6%",  "+2Hz"),
    "tense":         ("+8%",  "+2Hz"),
    "anxious":       ("+7%",  "+3Hz"),
    "nervous":       ("+6%",  "+2Hz"),
    "uncertain":     ("+2%",  "+1Hz"),

    # ALERTNESS AND CAUTION
    "alert":         ("+7%",  "+2Hz"),
    "cautious":      ("+3%",  "+0Hz"),
    "watchful":      ("+3%",  "+1Hz"),
    "focused":       ("+2%",  "+0Hz"),
    "attentive":     ("+2%",  "+0Hz"),

    # CONFIDENCE AND ACTION
    "determined":    ("+2%",  "-2Hz"),
    "confident":     ("+2%",  "-1Hz"),
    "assertive":     ("+3%",  "-1Hz"),
    "urgent":        ("+10%", "+2Hz"),
    "commanding":    ("-2%",  "-3Hz"),

    # SERIOUS DOCUMENTARY NARRATION
    "serious":       ("+0%",  "-2Hz"),
    "grave":         ("-3%",  "-3Hz"),
    "stern":         ("-2%",  "-2Hz"),
    "authoritative": ("-2%",  "-2Hz"),

    # FATIGUE AND PHYSICAL EXHAUSTION
    "exhausted":     ("-12%", "-4Hz"),
    "tired":         ("-8%",  "-3Hz"),
    "weak":          ("-8%",  "-3Hz"),
    "breathless":    ("+3%",  "+2Hz"),

    # RELIEF AND RECOVERY
    "relieved":      ("-4%",  "-2Hz"),
    "calm":          ("-5%",  "-2Hz"),
    "peaceful":      ("-6%",  "-2Hz"),
    "reassured":     ("-3%",  "-1Hz"),
    "grateful":      ("-2%",  "+1Hz"),

    # POSITIVE EMOTIONS
    "hopeful":       ("+1%",  "+1Hz"),
    "happy":         ("+4%",  "+2Hz"),
    "excited":       ("+8%",  "+3Hz"),
    "encouraging":   ("+3%",  "+2Hz"),
    "optimistic":    ("+2%",  "+1Hz"),

    # REFLECTION AND EXPLANATION
    "thoughtful":    ("-3%",  "-1Hz"),
    "wise":          ("-4%",  "-2Hz"),
    "reflective":    ("-3%",  "-2Hz"),
    "curious":       ("+3%",  "+2Hz"),
    "mysterious":    ("-5%",  "-3Hz"),

    # SADNESS
    "sad":           ("-8%",  "-3Hz"),
    "somber":        ("-6%",  "-3Hz"),
    "disappointed":  ("-5%",  "-2Hz"),

    # DEFAULT
    "neutral":       ("+0%",  "+0Hz"),
}


# ============================================================
# EMOTION NORMALIZATION
# ============================================================

def get_prosody(expression):

    expression = str(expression or "neutral").strip().lower()

    rate, pitch = EXPRESSION_PROSODY.get(
        expression,
        ("+0%", "+0Hz")
    )

    # Ensure Edge TTS always receives a valid signed rate.
    rate = str(rate).strip()

    if rate == "0%":
        rate = "+0%"
    elif rate and not rate.startswith(("+", "-")):
        rate = "+" + rate

    # Validate rate format.
    if not re.fullmatch(r"[+-]\d+%", rate):
        print(
            f"  WARNING: Invalid rate for '{expression}'. "
            "Using +0%.",
            flush=True
        )
        rate = "+0%"

    # Ensure Edge TTS always receives a valid signed pitch.
    pitch = str(pitch).strip()

    # Auto-normalize unsigned pitch like "0Hz" or "2Hz" -> "+0Hz", "+2Hz"
    if re.fullmatch(r"\d+Hz", pitch):
        pitch = "+" + pitch

    # Validate pitch format.
    if not re.fullmatch(r"[+-]\d+Hz", pitch):
        print(
            f"  WARNING: Invalid pitch for '{expression}'. "
            "Using +0Hz.",
            flush=True
        )
        pitch = "+0Hz"

    return expression, rate, pitch


# ============================================================
# EDGE TTS GENERATION
# ============================================================

async def _generate(text, output_file, voice, rate, pitch):

    communicate = edge_tts.Communicate(
        text,
        voice,
        rate=rate,
        pitch=pitch
    )

    await communicate.save(output_file)


def generate_scene_with_retry(
    text,
    output_file,
    voice,
    rate,
    pitch,
    tries=4
):

    output_path = Path(output_file)

    for attempt in range(1, tries + 1):

        try:

            # Remove incomplete audio from previous attempts.
            output_path.unlink(missing_ok=True)

            asyncio.run(
                _generate(
                    text,
                    str(output_path),
                    voice,
                    rate,
                    pitch
                )
            )

            if output_path.exists() and output_path.stat().st_size > 1000:
                return

            raise RuntimeError("Generated audio is missing or too small.")

        except Exception as error:

            print(
                f"  Scene TTS attempt {attempt}/{tries} failed: {error}",
                flush=True
            )

            if attempt == tries:
                raise

            time.sleep(5 * attempt)


# ============================================================
# AUDIO SILENCE TRIMMING
# ============================================================

def trim_silence(src, dst):

    """
    Remove excessive silence at the beginning and end
    while preserving natural pauses inside narration.
    """

    src = Path(src)
    dst = Path(dst)

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i", str(src),
            "-af",
            (
                "silenceremove="
                "start_periods=1:"
                "start_duration=0.08:"
                "start_threshold=-48dB:"
                "stop_periods=1:"
                "stop_duration=0.08:"
                "stop_threshold=-48dB"
            ),
            "-c:a", "libmp3lame",
            "-b:a", "128k",
            str(dst)
        ],
        check=True,
        capture_output=True
    )

    # Safety: retain original audio if trimming is too aggressive.
    if (
        not dst.exists()
        or dst.stat().st_size < src.stat().st_size * 0.4
    ):

        print(
            f"  WARNING: Aggressive trimming detected on {src}; "
            "using original audio.",
            flush=True
        )

        dst.write_bytes(src.read_bytes())


# ============================================================
# AUDIO CONCATENATION
# ============================================================

def concat_clips(clips, output_file):

    with tempfile.NamedTemporaryFile(
        "w",
        suffix=".txt",
        delete=False,
        encoding="utf-8"
    ) as f:

        for clip in clips:

            resolved = Path(clip).resolve()

            # Escape special characters for FFmpeg concat syntax.
            safe_path = str(resolved).replace("'", "'\\''")

            f.write(f"file '{safe_path}'\n")

        list_path = f.name

    try:

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", list_path,
                "-c:a", "libmp3lame",
                "-b:a", "128k",
                str(output_file)
            ],
            check=True,
            capture_output=True
        )

    finally:

        Path(list_path).unlink(missing_ok=True)


# ============================================================
# MAIN VOICEOVER PIPELINE
# ============================================================

def main():

    output_dir = Path("output")

    scene_plans_dir = output_dir / "scene_plans"
    audio_dir = output_dir / "audio"

    audio_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    plan_files = sorted(
        scene_plans_dir.glob("*_scene_plan.json")
    )

    if not plan_files:

        raise FileNotFoundError(
            "No scene plan files found in output/scene_plans/"
        )

    voice = os.getenv("TTS_VOICE") or DEFAULT_VOICE

    print("=" * 55, flush=True)
    print("STARTING EMOTION-AWARE VOICEOVER GENERATION", flush=True)
    print(f"Selected voice: {voice}", flush=True)
    print("=" * 55, flush=True)

    for plan_file in plan_files:

        video_type = plan_file.name.replace(
            "_scene_plan.json",
            ""
        )

        plan = load_json(plan_file)

        scenes = plan.get("scenes", [])

        if not scenes:

            raise RuntimeError(
                f"No scenes found in {plan_file}"
            )

        print(
            f"\nProcessing {video_type}: {len(scenes)} scenes",
            flush=True
        )

        scene_clips = []

        scenes_dir = audio_dir / f"{video_type}_scenes"

        scenes_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        for scene in scenes:

            sid = scene.get("scene_id")

            text = clean_for_speech(
                scene.get("narration", "")
            )

            if not text:
                continue

            visual = scene.get("visual", {})

            expression = visual.get(
                "expression",
                scene.get("expression", "neutral")
            )

            expression, rate, pitch = get_prosody(expression)

            raw_clip = scenes_dir / f"scene_{sid}.mp3"

            trimmed_clip = scenes_dir / f"scene_{sid}_trim.mp3"

            print(
                f"  [{video_type} scene {sid}] "
                f"Emotion: {expression} | "
                f"Rate: {rate} | Pitch: {pitch}",
                flush=True
            )

            # Reuse an existing valid raw audio file.
            if raw_clip.exists() and raw_clip.stat().st_size > 1000:

                print(
                    f"    Reusing existing audio: {raw_clip.name}",
                    flush=True
                )

            else:

                generate_scene_with_retry(
                    text,
                    str(raw_clip),
                    voice,
                    rate,
                    pitch
                )

            try:

                trim_silence(
                    raw_clip,
                    trimmed_clip
                )

                scene_clips.append(trimmed_clip)

            except Exception as error:

                print(
                    f"  WARNING: Trimming failed for scene {sid}: "
                    f"{error}. Using original audio.",
                    flush=True
                )

                scene_clips.append(raw_clip)

        if not scene_clips:

            raise RuntimeError(
                f"No scene audio generated for {video_type}"
            )

        output_audio_path = (
            audio_dir / f"{video_type}_narration.mp3"
        )

        concat_clips(
            scene_clips,
            output_audio_path
        )

        print(
            f"\nSuccessfully created {output_audio_path}",
            flush=True
        )

        print(
            f"Total scenes: {len(scene_clips)}",
            flush=True
        )

    print("\n" + "=" * 55, flush=True)
    print("VOICEOVER GENERATION COMPLETE!", flush=True)
    print("=" * 55, flush=True)


if __name__ == "__main__":
    main()
