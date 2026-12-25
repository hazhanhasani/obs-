#!/usr/bin/env python3
"""Read official GitHub Releases and return a newer tag on the selected channel."""
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

RELEASE_URL = "https://api.github.com/repos/hazhanhasani/obs-/releases/latest"
ALPHA_URL = "https://api.github.com/repos/hazhanhasani/obs-/releases?per_page=100"
NUMBER = r"(0|[1-9][0-9]*)"
PUBLISHED = re.compile(rf"^v{NUMBER}\.{NUMBER}\.{NUMBER}(-alpha)?$")
INSTALLED = re.compile(rf"^v?{NUMBER}\.{NUMBER}\.{NUMBER}(-alpha|-beta|-rc[0-9]+)?$")
CHANNELS = {"stable", "alpha"}


def version_key(match):
    suffix = match.group(4)
    rank = 3 if suffix is None else 0 if suffix == "-alpha" else 1 if suffix == "-beta" else 2
    return (*map(int, match.group(1, 2, 3)), rank)


def new_release(installed: str, release: dict, channel: str = "stable") -> str | None:
    if channel not in CHANNELS or not isinstance(release, dict) or release.get("draft"):
        return None
    tag = release.get("tag_name", "")
    match = PUBLISHED.fullmatch(tag) if isinstance(tag, str) and len(tag)<=64 else None
    previous = INSTALLED.fullmatch(installed) if isinstance(installed,str) and len(installed)<=64 else None
    if not match or not previous:
        return None
    alpha = match.group(4) == "-alpha"
    # Both the tag and the GitHub prerelease flag must agree.
    if alpha:
        if channel != "alpha" or release.get("prerelease") is not True:
            return None
    elif release.get("prerelease"):
        return None
    return tag if version_key(match) > version_key(previous) else None


def select_release(installed, releases, channel):
    if channel == "stable":
        return new_release(installed, releases, channel)
    if channel != "alpha" or not isinstance(releases, list):
        return None
    # GitHub orders by creation date, not semantic version. Bound the fetched
    # list to one page; all published alpha versions advance the numeric patch.
    options = [tag for item in releases[:100] if (tag := new_release(installed,item,channel))]
    return max(options,key=lambda tag:version_key(PUBLISHED.fullmatch(tag)),default=None)


def main() -> int:
    if len(sys.argv) not in (2,4) or (len(sys.argv)==4 and (sys.argv[2]!="--channel" or sys.argv[3] not in CHANNELS)):
        print("usage: release-check.py /path/to/VERSION [--channel stable|alpha]", file=sys.stderr)
        return 2
    channel=sys.argv[3] if len(sys.argv)==4 else "stable"
    installed = Path(sys.argv[1]).read_text(encoding="utf-8").strip()
    request = urllib.request.Request(ALPHA_URL if channel=="alpha" else RELEASE_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "StreamCore-Updater",
    })
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            # Bound response size even if the network returns unexpected data.
            raw=response.read(4*1024*1024+1)
            if len(raw)>4*1024*1024:
                raise ValueError("release response too large")
            release=json.loads(raw)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            print("No published GitHub Release yet (HTTP 404).", file=sys.stderr)
            return 1
        print(f"GitHub Release API error: HTTP {error.code}", file=sys.stderr)
        return 2
    except (urllib.error.URLError, ValueError, UnicodeError) as error:
        print("Cannot verify GitHub Releases.", file=sys.stderr)
        return 2
    tag = select_release(installed, release, channel)
    if not tag:
        return 1
    print(tag)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
