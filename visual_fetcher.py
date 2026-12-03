"""Create every scene illustration locally with the built-in Pillow stickman renderer."""
from pathlib import Path

from common import load_json, save_json
from local_drawer import draw_scene


def main():
    output = Path("output")
    plans_dir = output / "scene_plans"
    images_dir = output / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    plan_files = sorted(plans_dir.glob("*_scene_plan.json"))
    if not plan_files:
        raise FileNotFoundError("No prepared scene plans found in output/scene_plans/")

    plan = load_json(output / "video_plan.json")
    package_id = plan[0].get("package_id", "package")
    assets = []
    for plan_file in plan_files:
        video_type = plan_file.name.replace("_scene_plan.json", "")
        data = load_json(plan_file)
        for scene in data.get("scenes", []):
            path = images_dir / f"{video_type}_scene_{scene['scene_id']}.jpg"
            canvas = (1080, 1920) if video_type == "short" else (1920, 1080)
            draw_scene(scene.get("visual", {}), path, package_id, video_type, scene["scene_id"], size=canvas)
            assets.append(str(path))
            print(f"  Drew {video_type} scene {scene['scene_id']}: {path.name}", flush=True)
        thumb_path = images_dir / f"{video_type}_thumb_art.jpg"
        canvas = (1080, 1920) if video_type == "short" else (1920, 1080)
        draw_scene(data.get("thumbnail_visual", {}), thumb_path, package_id, video_type, 9000, size=canvas)
        assets.append(str(thumb_path))
    save_json(output / "video_assets.json", assets)
    print(f"Local illustration generation complete: {len(assets)} images.", flush=True)


if __name__ == "__main__":
    main()
