"""Generate scene images for What If Tomorrow via Cloudflare Workers AI (FLUX.1 Schnell).

Reads output/scene_plans/*.json (created by library_runner), calls Cloudflare's
FLUX.1 Schnell endpoint for each scene, and saves JPEGs at the exact sizes the
video renderer expects. Images already on disk are skipped (cached) unless
FORCE_REGENERATE=1 is set.

Style: photorealistic cinematic science documentary. Realistic photographs or
live-action documentary frames showing hypothetical scenarios at real-world
scale — cities, landscapes, environments, infrastructure, ordinary people.
Never cartoons, anime, fantasy concept art, or plastic faces. Prompt length
must stay <= 2000 characters (Cloudflare limit is 2048).
"""
import base64
import os
import time
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

from common import load_json, save_json

CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.getenv("CF_API_TOKEN", "").strip()
MODEL = "@cf/black-forest-labs/flux-1-schnell"
ENDPOINT = (
    "https://api.cloudflare.com/client/v4/accounts/"
    f"{CF_ACCOUNT_ID}/ai/run/{MODEL}"
)
FORCE = os.getenv("FORCE_REGENERATE", "0") == "1"

# Hard limit from Cloudflare: prompt must be <= 2048 characters. Leave headroom.
MAX_PROMPT_CHARS = 2000

# What If Tomorrow style: photorealistic science documentary.
STYLE_PREFIX = (
    "Photorealistic cinematic documentary photography, ultra-realistic, "
    "professional documentary cinematography, natural lighting, 35mm lens, "
    "detailed environmental textures, realistic materials, "
    "believable weather and atmospheric conditions, "
)

STYLE_SUFFIX = (
    ", realistic human anatomy, realistic proportions, "
    "absolutely no text, no letters, no numbers, no words, "
    "no signature, no watermark, no logo, "
    "no cartoon, no illustration, no anime, no comic-book aesthetic, "
    "no flat vector art, no fantasy concept art, no plastic skin, "
    "no collage, no split screen, "
    "no blood, no gore, no graphic injuries"
)

# Thumbnail composition hints. The model's output is square; save_jpeg crops
# to 16:9 (long) or 9:16 (short), so the subject must be placed where the crop
# keeps it and where the text overlay will sit.
THUMBNAIL_LONG = (
    "Horizontal 16:9 thumbnail composition: one dominant focal subject positioned "
    "on the RIGHT third of the frame, clear visual hierarchy, dramatic but "
    "realistic lighting, strong contrast, left side uncluttered for text overlay. "
)
THUMBNAIL_SHORT = (
    "Vertical 9:16 thumbnail composition: one dominant focal subject positioned "
    "slightly right of center, clear visual hierarchy, dramatic but realistic "
    "lighting, strong contrast, top third uncluttered for text overlay. "
)

# Character values that mean "no named person in the shot".
_NO_PERSON = {"", "none", "null", "object_only", "no_character", "no_people", "no people"}


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _short(text, max_len):
    """Trim text at the nearest space to at most max_len characters."""
    text = str(text or "").strip()
    if len(text) <= max_len:
        return text
    cut = text[:max_len]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(",.;: ") + "."


def _ensure_period(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return text
    return text if text[-1] in ".!?" else text + "."


def _fit_prompt(body: str, suffix: str) -> str:
    """Return body + suffix, guaranteed <= MAX_PROMPT_CHARS, preserving suffix."""
    budget = MAX_PROMPT_CHARS - len(suffix)
    if budget < 100:
        budget = 100
    if len(body) > budget:
        body = body[:budget]
        if " " in body:
            body = body.rsplit(" ", 1)[0]
        body = body.rstrip(",.;: ") + ". "
    return (body + suffix)[:MAX_PROMPT_CHARS]


def build_prompt(visual: dict, for_thumbnail: bool = False, vertical: bool = False) -> str:
    """Convert a scene's visual dict into a What If Tomorrow image prompt."""
    character = str(visual.get("character") or "").strip().lower()
    action = _short(visual.get("action", ""), 380)
    expression = _short(visual.get("expression", ""), 60)
    background = _short(visual.get("background", ""), 60)
    objects = [str(o).strip() for o in _as_list(visual.get("objects")) if str(o).strip()][:4]
    action_l = action.lower()

    parts = [STYLE_PREFIX]

    if for_thumbnail:
        parts.append(THUMBNAIL_SHORT if vertical else THUMBNAIL_LONG)
    elif vertical:
        # Short-video scene on a 9:16 canvas — hint vertical framing if the
        # author didn't already include it in the action.
        if "vertical" not in action_l and "9:16" not in action_l:
            parts.append("Vertical 9:16 framing, subject centered. ")

    # The action written by the package author is a complete, self-contained
    # prompt (shot type + subject + environment + lighting). Use it verbatim;
    # only append expression, objects, and setting when they add information.
    if action:
        parts.append(_ensure_period(action) + " ")
    elif character in _NO_PERSON:
        parts.append("Wide environmental establishing shot of the scene. ")
    else:
        parts.append(f"People in the environment ({character}). ")

    if expression and expression.lower() != "neutral" and expression.lower() not in action_l:
        parts.append(f"Emotional tone: {expression}. ")

    if objects:
        missing = [o for o in objects if o.lower() not in action_l]
        if missing:
            parts.append(f"Visible details: {', '.join(missing)}. ")

    if background and background.lower() not in action_l:
        parts.append(f"Setting: {background}. ")

    body = "".join(parts)
    return _fit_prompt(body, STYLE_SUFFIX)


def generate_image(prompt: str) -> bytes:
    """POST to Cloudflare and return raw image bytes.

    Handles 429 rate limiting and specific Error 4006 (Daily Quota Exhausted).
    Cloudflare flux-1-schnell accepts only prompt and steps (max 8).
    Prompt length must be <= 2048 characters.
    """
    if len(prompt) > 2048:
        prompt = prompt[:2048].rsplit(" ", 1)[0]
        print(f"  WARNING: prompt trimmed to {len(prompt)} chars for Cloudflare limit.")

    payload = {"prompt": prompt, "steps": 4}
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}

    max_attempts = 5
    for attempt in range(1, max_attempts + 1):
        try:
            r = requests.post(ENDPOINT, headers=headers, json=payload, timeout=90)

            if r.status_code == 200:
                data = r.json()
                if not data.get("success"):
                    raise RuntimeError(f"API error: {data.get('errors')}")
                result = data.get("result") or {}
                b64 = result.get("image") if isinstance(result, dict) else None
                if not b64:
                    raise RuntimeError(f"No image in response: {str(data)[:300]}")
                time.sleep(2)
                return base64.b64decode(b64)

            if r.status_code == 429:
                try:
                    error_code = r.json().get("errors", [{}])[0].get("code")
                    if error_code == 4006:
                        raise RuntimeError(
                            "Cloudflare Daily Quota Exhausted (Error 4006). "
                            "Wait for the quota to reset at 00:00 UTC (03:30 Iran time)."
                        )
                except (ValueError, IndexError, KeyError):
                    pass

                wait = 30 * attempt
                print(f"  Rate limited (429). Waiting {wait}s before retry {attempt}/{max_attempts}...")
                time.sleep(wait)
                continue

            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")

        except (requests.RequestException, RuntimeError) as error:
            print(f"  Attempt {attempt}/{max_attempts} failed: {error}")
            if attempt == max_attempts:
                raise RuntimeError(f"Failed to generate image after {max_attempts} attempts.")
            time.sleep(10 * attempt)


def save_jpeg(raw: bytes, path: Path, target_size: tuple[int, int]) -> None:
    """Decode, crop to target aspect ratio, resize with LANCZOS, save as JPEG."""
    img = Image.open(BytesIO(raw)).convert("RGB")
    target_w, target_h = target_size
    target_ratio = target_w / target_h
    src_w, src_h = img.size
    src_ratio = src_w / src_h

    if abs(src_ratio - target_ratio) > 0.01:
        if src_ratio > target_ratio:
            new_w = int(src_h * target_ratio)
            left = (src_w - new_w) // 2
            img = img.crop((left, 0, left + new_w, src_h))
        else:
            new_h = int(src_w / target_ratio)
            top = (src_h - new_h) // 2
            img = img.crop((0, top, src_w, top + new_h))

    if img.size != target_size:
        img = img.resize(target_size, Image.LANCZOS)

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=92, optimize=True)


def _already_ok(path: Path) -> bool:
    return (not FORCE) and path.exists() and path.stat().st_size > 1000


def main():
    if not CF_ACCOUNT_ID or not CF_API_TOKEN:
        raise RuntimeError(
            "CF_ACCOUNT_ID and CF_API_TOKEN must be set. "
            "Locally: export both. In GitHub Actions: add them as repository secrets."
        )

    output = Path("output")
    plans_dir = output / "scene_plans"
    images_dir = output / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    plan_files = sorted(plans_dir.glob("*_scene_plan.json"))
    if not plan_files:
        raise FileNotFoundError("No prepared scene plans found in output/scene_plans/")

    assets = []
    generated = 0
    cached = 0

    for plan_file in plan_files:
        video_type = plan_file.name.replace("_scene_plan.json", "")
        data = load_json(plan_file)
        is_short = video_type == "short"
        final_size = (1080, 1920) if is_short else (1920, 1080)

        for scene in data.get("scenes", []):
            path = images_dir / f"{video_type}_scene_{scene['scene_id']}.jpg"
            assets.append(str(path))

            if _already_ok(path):
                print(f"  [cached] {path.name}")
                cached += 1
                continue

            prompt = build_prompt(scene.get("visual", {}), vertical=is_short)
            print(f"  [{video_type} scene {scene['scene_id']}] generating (prompt {len(prompt)} chars)...")
            raw = generate_image(prompt)
            save_jpeg(raw, path, final_size)
            print(f"    -> {path.name}")
            generated += 1

        thumb_path = images_dir / f"{video_type}_thumb_art.jpg"
        assets.append(str(thumb_path))
        if _already_ok(thumb_path):
            print(f"  [cached] {thumb_path.name}")
            cached += 1
        else:
            prompt = build_prompt(
                data.get("thumbnail_visual", {}),
                for_thumbnail=True,
                vertical=is_short,
            )
            print(f"  [{video_type} thumbnail] generating (prompt {len(prompt)} chars)...")
            raw = generate_image(prompt)
            save_jpeg(raw, thumb_path, final_size)
            print(f"    -> {thumb_path.name}")
            generated += 1

    save_json(output / "video_assets.json", assets)
    print(f"\nDone. {generated} generated, {cached} cached, {len(assets)} total images.")


if __name__ == "__main__":
    main()
