"""A data-only, fileless solid-color source; no arbitrary lavfi expression."""
import re

COLOR = re.compile(r"#[a-fA-F0-9]{6}")

def solid_source(layer):
    color=layer.get("source_color")
    if color is None:
        return None
    if not isinstance(color,str) or not COLOR.fullmatch(color) or layer.get("media_file"):
        raise ValueError("منبع رنگ باید یک رنگ RGB معتبر و بدون فایل رسانه باشد.")
    if (layer.get("audio_enabled") or layer.get("key_enabled") or layer.get("rotation")
            or any(layer.get(k,0) for k in ("crop_left","crop_top","crop_right","crop_bottom"))
            or any(layer.get(k,False) for k in ("flip_h","flip_v"))
            or any(layer.get(k,100)!=100 for k in ("brightness","contrast","saturation"))):
        raise ValueError("منبع رنگ فقط تنظیمات رنگ، کادر، شفافیت و زمان‌بندی را پشتیبانی می‌کند.")
    return color.lower()
