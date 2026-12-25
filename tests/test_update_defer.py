"""Exercise the updater's actual control flow without modifying a host."""

import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("mode", "desired", "near", "allow_live", "expected_fetch", "expected_guard", "message"),
    [
        ("", "1", "0", "false", False, True, "Live channels active"),
        ("", "0", "1", "false", False, True, "Imminent schedule"),
        ("", "invalid", "0", "false", False, True, "Invalid active channel count"),
        ("", "unavailable", "0", "false", False, True, "Cannot determine live stream state"),
        ("", "0", "0", "false", True, True, "Could not fetch release tag"),
        ("", "1", "0", "true", True, False, "Could not fetch release tag"),
        ("--check", "1", "0", "false", False, False, "Dry run: release available"),
    ],
)
def test_release_detection_defers_before_git_fetch(
    tmp_path, mode, desired, near, allow_live, expected_fetch, expected_guard, message
):
    # Keep the real release discovery/check-mode/guard order and real safety
    # helper. Redirect only installation/lock paths and external boundaries.
    root = Path(__file__).resolve().parents[1]
    app = tmp_path / "app"
    (app / ".git").mkdir(parents=True)
    (app / "scripts").mkdir()
    (app / "scripts/update-safety.sh").write_bytes((root / "scripts/update-safety.sh").read_bytes())
    (app / ".env").write_text(
        f"AUTO_UPDATE_ENABLED=true\nAUTO_UPDATE_CHANNEL=alpha\nAUTO_UPDATE_ALLOW_LIVE={allow_live}\n"
    )
    (app / "VERSION").write_text("0.10.5-alpha\n")
    original = (root / "scripts/update-release.sh").read_text()
    script = original.replace("APP=/opt/streamcore", 'APP="$TEST_APP"')
    script = script.replace("BACKUPS=/var/backups/streamcore", 'BACKUPS="$TEST_APP/backups"')
    script = script.replace("exec 9>/run/lock/streamcore-update.lock", 'exec 9>"$TEST_APP/lock"')
    wrapper = r'''
TEST_APP="$1"; DESIRED="$2"; NEAR="$3"; shift 3
id(){ printf '0\n'; }
git(){
  case "$*" in
    *"remote get-url origin") printf 'https://github.com/hazhanhasani/obs-.git\n';;
    *"status --porcelain --untracked-files=no") :;;
    *"branch --show-current") printf 'main\n';;
    fetch*) echo fetch >> "$TEST_APP/calls"; return 1;;
    *) echo unexpected-git >> "$TEST_APP/calls"; return 99;;
  esac
}
python3(){
  if [[ "$*" == "scripts/release-check.py VERSION --channel alpha" ]]; then
    echo discovery >> "$TEST_APP/calls"
    printf 'v0.10.6-alpha\n'
  else
    return 99
  fi
}
docker(){
  case "$*" in
    *"SELECT count(*) FROM channels"*)
      echo active >> "$TEST_APP/calls"
      [[ "$DESIRED" != unavailable ]] || return 1
      printf '%s\n' "$DESIRED";;
    *"channel_schedules"*)
      echo schedule >> "$TEST_APP/calls"
      return "$NEAR";;
    *) echo unexpected-docker >> "$TEST_APP/calls"; return 99;;
  esac
}
'''
    result = subprocess.run(
        ["bash", "-c", wrapper + script, "test", str(app), desired, near, mode],
        capture_output=True, text=True, timeout=5,
    )
    calls = (app / "calls").read_text().splitlines()
    assert calls[0] == "discovery"
    assert ("fetch" in calls) == expected_fetch, (calls, result.stdout, result.stderr)
    assert ("active" in calls) == expected_guard
    if expected_fetch and expected_guard:
        assert calls.index("active") < calls.index("fetch")
        assert calls.index("schedule") < calls.index("fetch")
    assert result.returncode == (1 if expected_fetch else 0)
    assert message in result.stdout + result.stderr
    assert not (app / "backups").exists()
    assert not any(c.startswith("unexpected-") for c in calls)
