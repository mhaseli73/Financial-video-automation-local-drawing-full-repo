"""Deterministic, local stick-figure scene renderer built with Pillow.

The renderer interprets a small visual vocabulary in each scene JSON. It does not call an
image-generation model or download images. Extend OBJECTS / action handling as the scenario
library grows.
"""
import hashlib
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
INK = (35, 42, 52)
PAPER = (248, 246, 239)
PALETTE = [(241, 179, 83), (112, 174, 174), (226, 128, 112), (137, 151, 202), (163, 185, 130)]


def _seed(package_id, video_type, scene_id):
    raw = f"{package_id}|{video_type}|{scene_id}".encode()
    return int(hashlib.sha256(raw).hexdigest()[:8], 16)


def _line(draw, points, fill=INK, width=9):
    # Accept both point-pairs and legacy flat/mixed x,y sequences.
    flat = []
    for point in points:
        flat.extend(point if isinstance(point, (tuple, list)) else [point])
    points = list(zip(flat[0::2], flat[1::2]))
    draw.line(points, fill=fill, width=width, joint="curve")


def _draw_stickman(draw, x, y, scale, pose, color=INK, expression="neutral"):
    r = int(31 * scale)
    head = (x-r, y-int(175*scale)-r, x+r, y-int(175*scale)+r)
    draw.ellipse(head, outline=color, width=max(4, int(8*scale)), fill=(255, 251, 242))
    # Face is intentionally minimal.
    eye_y = y-int(183*scale)
    draw.ellipse((x-int(10*scale), eye_y, x-int(4*scale), eye_y+int(6*scale)), fill=color)
    draw.ellipse((x+int(5*scale), eye_y, x+int(11*scale), eye_y+int(6*scale)), fill=color)
    if expression in ("worried", "shocked", "confused"):
        draw.arc((x-int(13*scale), y-int(157*scale), x+int(13*scale), y-int(140*scale)), 200, 340, fill=color, width=max(3,int(4*scale)))
    else:
        draw.arc((x-int(13*scale), y-int(164*scale), x+int(13*scale), y-int(143*scale)), 10, 170, fill=color, width=max(3,int(4*scale)))
    neck = (x, y-int(143*scale))
    hip = (x, y-int(65*scale))
    _line(draw, [neck, hip], color, max(5,int(10*scale)))
    arm_y = y-int(123*scale)
    if pose in ("holding", "shopping"):
        _line(draw, [x, arm_y, x+int(48*scale), arm_y-int(22*scale), x+int(78*scale), arm_y-int(5*scale)], color, max(5,int(9*scale)))
        _line(draw, [x, arm_y, x-int(42*scale), arm_y+int(18*scale), x-int(62*scale), arm_y+int(2*scale)], color, max(5,int(9*scale)))
    elif pose in ("pointing", "explaining"):
        _line(draw, [x, arm_y, x+int(48*scale), arm_y-int(40*scale), x+int(95*scale), arm_y-int(58*scale)], color, max(5,int(9*scale)))
        _line(draw, [x, arm_y, x-int(45*scale), arm_y+int(20*scale)], color, max(5,int(9*scale)))
    elif pose == "thinking":
        _line(draw, [x, arm_y, x+int(34*scale), arm_y-int(42*scale), x+int(18*scale), y-int(178*scale)], color, max(5,int(9*scale)))
        _line(draw, [x, arm_y, x-int(45*scale), arm_y+int(20*scale)], color, max(5,int(9*scale)))
    elif pose == "sitting":
        _line(draw, [x, arm_y, x+int(42*scale), arm_y+int(8*scale), x+int(72*scale), arm_y-int(4*scale)], color, max(5,int(9*scale)))
        _line(draw, [x, arm_y, x-int(35*scale), arm_y+int(8*scale)], color, max(5,int(9*scale)))
    else:
        _line(draw, [x, arm_y, x+int(48*scale), arm_y+int(25*scale)], color, max(5,int(9*scale)))
        _line(draw, [x, arm_y, x-int(48*scale), arm_y+int(25*scale)], color, max(5,int(9*scale)))
    if pose == "sitting":
        _line(draw, [hip, x+int(48*scale), y-int(42*scale), x+int(86*scale), y-int(42*scale)], color, max(5,int(10*scale)))
        _line(draw, [hip, x-int(45*scale), y-int(42*scale), x-int(80*scale), y-int(42*scale)], color, max(5,int(10*scale)))
    else:
        _line(draw, [hip, x-int(34*scale), y, x-int(44*scale), y], color, max(5,int(10*scale)))
        _line(draw, [hip, x+int(34*scale), y, x+int(44*scale), y], color, max(5,int(10*scale)))


def _label(draw, xy, text, size=24, fill=INK):
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
    except OSError:
        font = ImageFont.load_default()
    draw.text(xy, text, font=font, fill=fill)


def _object(draw, name, cx, cy, s, accent):
    name = str(name).lower().replace(" ", "_")
    x, y = int(cx), int(cy)
    if name in {"phone", "smartphone", "mobile"}:
        w, h = int(72*s), int(125*s)
        draw.rounded_rectangle((x-w//2,y-h//2,x+w//2,y+h//2), radius=int(10*s), fill=(55,63,76), outline=INK, width=4)
        draw.rounded_rectangle((x-w//2+7,y-h//2+9,x+w//2-7,y+h//2-12), radius=5, fill=(188,219,222))
        draw.ellipse((x-4,y+h//2-8,x+4,y+h//2), fill=(240,240,240))
    elif name in {"wallet", "purse"}:
        draw.rounded_rectangle((x-65*s,y-42*s,x+65*s,y+42*s), radius=14, fill=(135,83,58), outline=INK, width=5)
        draw.rounded_rectangle((x+15*s,y-16*s,x+75*s,y+18*s), radius=8, fill=(177,117,75), outline=INK, width=4)
    elif name in {"credit_card", "card", "bank_card"}:
        draw.rounded_rectangle((x-78*s,y-48*s,x+78*s,y+48*s), radius=10, fill=accent, outline=INK, width=5)
        draw.rectangle((x-72*s,y-18*s,x+72*s,y-2*s), fill=(245,235,210))
        draw.rectangle((x-52*s,y+20*s,x-8*s,y+27*s), fill=(245,235,210))
    elif name in {"coin", "coins", "money", "cash"}:
        for i in range(3):
            yy=y+i*int(14*s)
            draw.ellipse((x-45*s,yy-18*s,x+45*s,yy+18*s), fill=(242,190,65), outline=INK, width=4)
    elif name in {"piggy_bank", "piggybank"}:
        draw.ellipse((x-76*s,y-48*s,x+76*s,y+48*s), fill=(235,143,145), outline=INK, width=5)
        draw.ellipse((x+45*s,y-18*s,x+95*s,y+18*s), fill=(235,143,145), outline=INK, width=5)
        draw.polygon([(x-45*s,y-40*s),(x-25*s,y-85*s),(x+2*s,y-42*s)], fill=(235,143,145), outline=INK)
        draw.ellipse((x+25*s,y-22*s,x+35*s,y-12*s), fill=INK)
        draw.line((x-12*s,y-48*s,x+20*s,y-48*s), fill=INK, width=5)
    elif name in {"shopping_bag", "bag", "shopping"}:
        draw.polygon([(x-55*s,y-35*s),(x+55*s,y-35*s),(x+43*s,y+65*s),(x-43*s,y+65*s)], fill=accent, outline=INK)
        draw.arc((x-30*s,y-78*s,x+30*s,y+5*s), 180, 360, fill=INK, width=6)
    elif name in {"house", "home"}:
        draw.rectangle((x-65*s,y-15*s,x+65*s,y+70*s), fill=(224,194,151), outline=INK, width=5)
        draw.polygon([(x-82*s,y-15*s),(x,y-85*s),(x+82*s,y-15*s)], fill=accent, outline=INK)
        draw.rectangle((x-15*s,y+25*s,x+18*s,y+70*s), fill=(125,89,65), outline=INK, width=3)
    elif name in {"chart", "bar_chart", "graph"}:
        base=y+58*s
        draw.line((x-90*s,base,x+90*s,base), fill=INK, width=5)
        for i, ht in enumerate((55,95,140)):
            xx=x-65*s+i*58*s
            draw.rectangle((xx,base-ht*s,xx+35*s,base), fill=PALETTE[i], outline=INK, width=3)
        draw.line((x-75*s,y-5*s,x-5*s,y-55*s,x+70*s,y-105*s), fill=(55,145,105), width=8)
    elif name in {"calculator", "receipt", "bill", "document"}:
        draw.rounded_rectangle((x-55*s,y-80*s,x+55*s,y+80*s), radius=8, fill=(255,255,250), outline=INK, width=5)
        for i in range(4):
            yy=y-45*s+i*30*s
            draw.line((x-32*s,yy,x+32*s,yy), fill=(135,145,150), width=4)
    elif name in {"clock", "time"}:
        draw.ellipse((x-65*s,y-65*s,x+65*s,y+65*s), fill=(255,255,250), outline=INK, width=6)
        draw.line((x,y,x,y-40*s), fill=INK, width=6)
        draw.line((x,y,x+34*s,y+18*s), fill=INK, width=6)
    elif name in {"laptop", "computer"}:
        draw.rounded_rectangle((x-75*s,y-60*s,x+75*s,y+35*s), radius=8, fill=(75,88,105), outline=INK, width=5)
        draw.rectangle((x-62*s,y-48*s,x+62*s,y+22*s), fill=(190,220,224))
        draw.polygon([(x-90*s,y+40*s),(x+90*s,y+40*s),(x+70*s,y+58*s),(x-70*s,y+58*s)], fill=(150,160,170), outline=INK)
    elif name in {"car", "vehicle"}:
        draw.rounded_rectangle((x-100*s,y-28*s,x+100*s,y+35*s), radius=22, fill=accent, outline=INK, width=5)
        draw.polygon([(x-55*s,y-28*s),(x-25*s,y-72*s),(x+45*s,y-72*s),(x+78*s,y-28*s)], fill=(170,210,220), outline=INK)
        for wx in (x-60*s,x+60*s):
            draw.ellipse((wx-18*s,y+18*s,wx+18*s,y+55*s), fill=(55,60,68), outline=INK, width=3)
    elif name in {"stairs", "steps"}:
        for i in range(4):
            xx=x-85*s+i*42*s
            yy=y+50*s-i*34*s
            draw.rectangle((xx,yy,xx+44*s,y+70*s), fill=PALETTE[i], outline=INK, width=3)
    elif name in {"bank", "building", "office"}:
        draw.rectangle((x-85*s,y-35*s,x+85*s,y+75*s), fill=(229,224,208), outline=INK, width=5)
        draw.polygon([(x-100*s,y-35*s),(x,y-95*s),(x+100*s,y-35*s)], fill=accent, outline=INK)
        for dx in (-48,0,48):
            draw.rectangle((x+dx-12*s,y-15*s,x+dx+12*s,y+45*s), fill=(170,194,200), outline=INK, width=2)
    else:
        # Unknown nouns are rendered as a clean symbolic box rather than silently omitted.
        draw.rounded_rectangle((x-55*s,y-42*s,x+55*s,y+42*s), radius=12, fill=accent, outline=INK, width=5)


def draw_scene(visual, output_path, package_id="package", video_type="long", scene_id=1, size=(W,H)):
    rng = random.Random(_seed(package_id, video_type, scene_id))
    w, h = size
    accent = rng.choice(PALETTE)
    bg_name = str(visual.get("background", "plain")).lower()
    bg = (249,247,240) if bg_name in ("plain", "white", "studio") else (241,239,229)
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    # Subtle room/floor geometry creates context without busy detail.
    d.rectangle((0, int(h*.82), w, h), fill=(231,226,215))
    d.line((0,int(h*.82),w,int(h*.82)), fill=(198,192,180), width=4)
    if bg_name in {"room", "home", "office", "desk", "store", "bank", "street"}:
        d.rectangle((int(w*.08),int(h*.12),int(w*.34),int(h*.48)), fill=(220,235,235), outline=(125,145,145), width=5)
        d.line((int(w*.21),int(h*.12),int(w*.21),int(h*.48)), fill=(125,145,145), width=4)
        d.line((int(w*.08),int(h*.30),int(w*.34),int(h*.30)), fill=(125,145,145), width=4)
    objects = visual.get("objects", [])
    if isinstance(objects, str):
        objects = [objects]
    objects = [str(x) for x in objects][:4]
    action = str(visual.get("action", "standing" )).lower()
    pose = "thinking" if any(k in action for k in ("think", "wonder", "consider")) else \
           "shopping" if any(k in action for k in ("shop", "buy", "carry")) else \
           "pointing" if any(k in action for k in ("point", "show", "explain")) else \
           "sitting" if any(k in action for k in ("sit", "desk", "work")) else \
           "holding" if any(k in action for k in ("hold", "pay", "save", "put", "take")) else "standing"
    expression = str(visual.get("expression", "neutral"))
    character = str(visual.get("character", "stickman")).lower()
    show_person = character not in ("none", "object_only", "no_character") and visual.get("person", True)
    vertical = h > w
    scale = min(w/580, h/1000) if vertical else min(w/1280, h/720)
    person_x = int(w * (0.28 if objects else 0.5))
    person_y = int(h * (0.73 if vertical else 0.79))
    if show_person:
        _draw_stickman(d, person_x, person_y, scale, pose, expression=expression)
    # Place objects to the right, with scene-seeded variation to avoid identical layouts.
    positions = ([(0.68,0.43),(0.78,0.57),(0.66,0.68),(0.82,0.34)] if vertical else
                 [(0.70,0.65),(0.83,0.52),(0.62,0.43),(0.86,0.76)])
    rng.shuffle(positions)
    for idx, name in enumerate(objects):
        px, py = positions[idx]
        _object(d, name, int(w*px), int(h*py), scale*rng.uniform(.82,1.08), accent if idx % 2 == 0 else PALETTE[(idx+1)%len(PALETTE)])
    # Optional simple visual metaphor: a label is never drawn; only shapes and symbols.
    metaphor = str(visual.get("metaphor", "")).lower()
    if metaphor in {"growth", "increase", "rising"}:
        d.line((int(w*.55),int(h*.40),int(w*.68),int(h*.30),int(w*.78),int(h*.34),int(w*.91),int(h*.18)), fill=(55,145,105), width=12)
        d.polygon([(int(w*.91),int(h*.18)),(int(w*.87),int(h*.19)),(int(w*.90),int(h*.25))], fill=(55,145,105))
    elif metaphor in {"loss", "decline", "falling"}:
        d.line((int(w*.55),int(h*.25),int(w*.68),int(h*.35),int(w*.78),int(h*.32),int(w*.91),int(h*.52)), fill=(190,80,70), width=12)
    # small visual variation per scene: framing accent and a few floating dots.
    for _ in range(5):
        x = rng.randint(int(w*.42), int(w*.95)); y = rng.randint(int(h*.12), int(h*.72))
        r = rng.randint(3,7)
        d.ellipse((x-r,y-r,x+r,y+r), fill=accent)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, "JPEG", quality=92, optimize=True)
    return output_path
