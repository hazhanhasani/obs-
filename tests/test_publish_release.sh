#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export STREAMCORE_SOURCE_ONLY=1
source "$ROOT/scripts/publish-release.sh"
release_metadata 0.10.1-alpha refs/heads/main
[[ "$RELEASE_TAG" == v0.10.1-alpha && "$RELEASE_KIND" == alpha ]]
release_metadata 1.0.0 refs/tags/v1.0.0
[[ "$RELEASE_KIND" == stable ]]
if release_metadata 1.0.0 refs/heads/main || release_metadata 0.10.1-alpha refs/heads/feature ||
   release_metadata 0.10.1-alpha refs/tags/v0.10.1 || release_metadata 01.2.3-alpha refs/heads/main; then
  echo "Invalid release metadata accepted" >&2; exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
git init -q -b main "$tmp/origin"
git -C "$tmp/origin" config user.name test
git -C "$tmp/origin" config user.email test@example.invalid
printf '0.10.1-alpha\n' > "$tmp/origin/VERSION"
printf '#!/bin/bash\n# fixture only\n' > "$tmp/origin/install.sh"
git -C "$tmp/origin" add .
git -C "$tmp/origin" commit -qm first
git clone -q "$tmp/origin" "$tmp/checkout"
cd "$tmp/checkout"
export GITHUB_SHA="$(git rev-parse HEAD)" GITHUB_REF=refs/heads/main GITHUB_RUN_ID=123
mkdir "$tmp/bin"
export MOCK_OUTPUT="$tmp/mock-result"
cat > "$tmp/bin/gh" <<'MOCK'
#!/usr/bin/env bash
set -Eeuo pipefail
if [[ "$1 $2" == "release view" ]]; then exit 1; fi
[[ "$1 $2 $3" == "release create v0.10.1-alpha" ]]
printf '%s\n' "$@" > "$MOCK_OUTPUT"
[[ " $* " == *" --prerelease "* && " $* " == *" --latest=false "* ]]
[[ " $* " == *" --target $GITHUB_SHA "* ]]
# Inspect actual attached checksum file and notes while they exist.
for arg in "$@"; do
  if [[ "$arg" == */SHA256SUMS ]]; then (cd "$(dirname "$arg")" && sha256sum -c SHA256SUMS); fi
  if [[ "$arg" == */release-notes.md ]]; then
    grep -Fq "REF=$GITHUB_SHA" "$arg"
    grep -Fq 'sudo bash streamcore-install.sh --ref "$REF"' "$arg"
    grep -Fq 'Alpha evaluation release' "$arg"
  fi
done
MOCK
chmod +x "$tmp/bin/gh"
export PATH="$tmp/bin:$PATH"
STREAMCORE_SOURCE_ONLY=0 bash "$ROOT/scripts/publish-release.sh"
[[ -s "$MOCK_OUTPUT" ]]
# Wrong tag/commit cannot publish or rewrite, even though GitHub is mocked.
printf '0.10.2-alpha\n' > "$tmp/origin/VERSION"
git -C "$tmp/origin" commit -qam second
git -C "$tmp/origin" tag v0.10.1-alpha
rm "$MOCK_OUTPUT"
if STREAMCORE_SOURCE_ONLY=0 bash "$ROOT/scripts/publish-release.sh" >/dev/null 2>&1; then
  echo "Conflicting tag incorrectly accepted" >&2; exit 1
fi
[[ ! -e "$MOCK_OUTPUT" ]]
echo "Release validation, alpha flags, pinned asset and conflicting tag protection: PASS"
