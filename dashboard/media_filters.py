"""Bounded RGB corrections for media layers; no arbitrary filter expressions."""
import math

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
