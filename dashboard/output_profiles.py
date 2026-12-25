"""Finite scene profiles, bounded by the server's existing encoder settings."""
PROFILE_NAMES = ("server", "balanced", "economy")

def validate_output_profile(profile):
    if profile not in PROFILE_NAMES:
        raise ValueError("پروفایل خروجی معتبر نیست.")
    return profile

def resolve_output_profile(profile, server):
    """Return x264 preset, thread limit, video bitrate cap (kbps), FPS."""
    validate_output_profile(profile)
    preset, threads, bitrate = server
    if profile == "economy":
        return "ultrafast", threads, min(bitrate, 1200), 15
    if profile == "balanced":
        return preset, threads, min(bitrate, 2000), 20
    return preset, threads, bitrate, 25
