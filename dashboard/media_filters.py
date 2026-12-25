"""Bounded RGB corrections for media layers; no arbitrary filter expressions."""
import math
import re

COLOR_FIELDS = ("brightness", "contrast", "saturation")
FLIP_FIELDS = ("flip_h", "flip_v")

def color_value(value):
    if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 200:
        raise ValueError("مقدار اصلاح رنگ باید بین صفر و ۲۰۰ باشد.")
    return value

def filters_for(layer):
    brightness, contrast, saturation = (color_value(layer.get(k, 100))/100 for k in COLOR_FIELDS)
    filters = []
    if layer.get("flip_h"):
        filters.append("hflip")
    if layer.get("flip_v"):
        filters.append("vflip")
    if saturation != 1:
        weights = (.213, .715, .072)
        matrix = {out+inp: (1-saturation)*weights[j]+(saturation if i==j else 0)
                  for i,out in enumerate("rgb") for j,inp in enumerate("rgb")}
        filters.append("colorchannelmixer="+":".join(f"{k}={v:.6f}" for k,v in matrix.items()))
    if contrast != 1 or brightness != 1:
        expr = f"'clip((val-127.5)*{contrast:.6f}+127.5,0,255)*{brightness:.6f}'"
        filters.append("lutrgb="+":".join(f"{c}={expr}" for c in "rgb"))
    return filters

CROP_FIELDS = ("crop_left", "crop_top", "crop_right", "crop_bottom")
ROTATIONS = (0, 90, 180, 270)

def rotation_value(value):
    if type(value) is not int or value not in ROTATIONS:
        raise ValueError("زاویه چرخش معتبر نیست.")
    return value

def crop_value(value):
    if type(value) is not int or not 0 <= value <= 45:
        raise ValueError("برش هر ضلع باید بین صفر و ۴۵ درصد باشد.")
    return value

def source_transforms(layer):
    """Crop source axes, then rotate clockwise; fit/flip/opacity follow."""
    left, top, right, bottom = (crop_value(layer.get(k, 0)) for k in CROP_FIELDS)
    angle = rotation_value(layer.get("rotation", 0))
    result = []
    if any((left, top, right, bottom)):
        result.append(f"crop=w='max(1,trunc(iw*{100-left-right}/100))':"
                      f"h='max(1,trunc(ih*{100-top-bottom}/100))':"
                      f"x='trunc(iw*{left}/100)':y='trunc(ih*{top}/100)':exact=1")
    if angle == 90:
        result.append("transpose=clock")
    elif angle == 180:
        result.extend(("hflip", "vflip"))
    elif angle == 270:
        result.append("transpose=cclock")
    return result

# RGB distance key with original alpha preserved, at fitted layer resolution.
MAX_KEY_PIXELS = 1920*1080
MAX_KEY_SCENE_PIXELS = 2*MAX_KEY_PIXELS

def key_settings(layer):
    enabled=layer.get("key_enabled",False)
    color=layer.get("key_color","#00ff00")
    similarity=layer.get("key_similarity",10)
    blend=layer.get("key_blend",5)
    if type(enabled) not in (bool,int) or enabled not in (0,1):
        raise ValueError("وضعیت حذف رنگ معتبر نیست.")
    if not isinstance(color,str) or not re.fullmatch(r"#[a-fA-F0-9]{6}",color):
        raise ValueError("رنگ پس‌زمینه معتبر نیست.")
    if type(similarity) is not int or not 1<=similarity<=100:
        raise ValueError("شباهت رنگ باید بین ۱ تا ۱۰۰ درصد باشد.")
    if type(blend) is not int or not 0<=blend<=100:
        raise ValueError("نرمی لبه باید بین صفر تا ۱۰۰ درصد باشد.")
    return bool(enabled),color.lower(),similarity,blend

def key_chains(layer, prefix, index, width, height):
    enabled,color,similarity,blend=key_settings(layer)
    if not enabled:
        return [],prefix
    if width*height>MAX_KEY_PIXELS:
        raise ValueError("حذف رنگ برای کادر بیش از ۲٬۰۷۳٬۶۰۰ پیکسل مجاز نیست؛ اندازه لایه را کم کنید.")
    # colorkey overwrites alpha, including transparent padding. Preserve the
    # original alpha and multiply by the generated key mask before alphamerge.
    i=str(index)
    return [
        prefix+f",split=2[ks{i}][ka{i}]",
        f"[ks{i}]colorkey=color=0x{color[1:]}:similarity={similarity/100:.2f}:blend={blend/100:.2f},split=2[kr{i}][km{i}]",
        f"[ka{i}]alphaextract[ko{i}]",
        f"[km{i}]alphaextract[kk{i}]",
        f"[ko{i}][kk{i}]blend=all_mode=multiply[kf{i}]",
    ],f"[kr{i}][kf{i}]alphamerge,format=rgba"
