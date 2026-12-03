"""Generate scene illustrations via Cloudflare Workers AI (FLUX.1 Schnell).

Reads output/scene_plans/*.json (created by library_runner), calls Cloudflare's
FLUX.1 Schnell endpoint for each scene, and saves JPEGs at the exact sizes the
video renderer expects. Images already on disk are skipped (cached) unless
FORCE_REGENERATE=1 is set, so retries don't waste Neurons.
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

# Consistent style = consistent look across all 30 packages. Do not change lightly.
STYLE_PREFIX = (
    "Flat 2D vector illustration, clean modern cartoon style, "
    "solid colors, minimal shading, high contrast, "
    "finance education channel illustration, friendly and professional, "
)
STYLE_SUFFIX = (
    ", simple composition, clear focal point, "
    "absolutely no text, no letters, no numbers, no words, "
    "no signature, no watermark, no logo"
)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def build_prompt(visual: dict) -> str:
    """Convert a scene's visual dict into a natural-language image prompt."""
    character = str(visual.get("character", "stickman")).lower()
    action = str(visual.get("action", "")).strip()
    expression = str(visual.get("expression", "neutral")).strip()
    background = str(visual.get("background", "plain")).strip()
    objects = _as_list(visual.get("objects"))

    parts = [STYLE_PREFIX]

    if character in ("none", "object_only", "no_character"):
        if action:
            parts.append(f"Still-life composition: {action}. ")
        if objects:
            parts.append(f"Showing {', '.join(objects)}. ")
    else:
        # Reinterpret "stickman" as a real illustrated person, not a literal stick figure.
        subject = action or "standing"
        parts.append(f"A simple stylized human character {subject}. ")
        parts.append(f"The character has a {expression} expression. ")
        if objects:
            parts.append(f"Including {', '.join(objects)}. ")

    parts.append(f"Setting: {background}. ")
    parts.append(STYLE_SUFFIX)
    return "".join(parts)


def generate_image(prompt: str, width: int, height: int) -> bytes:
    """POST to Cloudflare and return raw image bytes. Retries on 429 and transient errors."""
    payload = {"prompt": prompt, "steps": 4, "width": width, "height": height}
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}

    for attempt in range(1, 5):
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
                return base64.b64decode(b64)

            if r.status_code == 429:
                wait = 15 * attempt
                print(f"  Rate limited (429). Waiting {wait}s before retry {attempt}/4...")
                time.sleep(wait)
                continue

            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")

        except (requests.RequestException, RuntimeError) as error:
            print(f"  Attempt {attempt}/4 failed: {error}")
            if attempt == 4:
                raise
            time.sleep(5 * attempt)


def save_jpeg(raw: bytes, path: Path, target_size: tuple[int, int]) -> None:
    """Decode, upscale to the renderer's expected size with LANCZOS, save as JPEG."""
    img = Image.open(BytesIO(raw)).convert("RGB")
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

        # Generate slightly smaller than the video resolution, then upscale.
        # Keeps Neuron cost low; flat illustration upscales cleanly with LANCZOS.
        gen_size = (576, 1024) if is_short else (1024, 576)
        final_size = (1080, 1920) if is_short else (1920, 1080)

        scenes = data.get("scenes", [])
        for scene in scenes:
            path = images_dir / f"{video_type}_scene_{scene['scene_id']}.jpg"
            assets.append(str(path))

            if _already_ok(path):
                print(f"  [cached] {path.name}")
                cached += 1
                continue

            prompt = build_prompt(scene.get("visual", {}))
            print(f"  [{video_type} scene {scene['scene_id']}] generating...")
            raw = generate_image(prompt, *gen_size)
            save_jpeg(raw, path, final_size)
            print(f"    -> {path.name}")
            generated += 1

        # Thumbnail art
        thumb_path = images_dir / f"{video_type}_thumb_art.jpg"
        assets.append(str(thumb_path))
        if _already_ok(thumb_path):
            print(f"  [cached] {thumb_path.name}")
            cached += 1
        else:
            prompt = build_prompt(data.get("thumbnail_visual", {}))
            print(f"  [{video_type} thumbnail] generating...")
            raw = generate_image(prompt, *gen_size)
            save_jpeg(raw, thumb_path, final_size)
            print(f"    -> {thumb_path.name}")
            generated += 1

    save_json(output / "video_assets.json", assets)
    print(f"\nDone. {generated} generated, {cached} cached, {len(assets)} total images.")


if __name__ == "__main__":
    main()
