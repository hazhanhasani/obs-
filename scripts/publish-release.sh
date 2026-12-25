#!/usr/bin/env bash
# Called only by the validated release workflow. --metadata has no side effects.
set -Eeuo pipefail
umask 077

release_metadata(){
  local version="$1" ref="$2"
  local semver='(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
  [[ "$version" =~ ^${semver}(-alpha)?$ ]] || return 1
  RELEASE_TAG="v$version"
  RELEASE_KIND=stable
  [[ "$version" != *-alpha ]] || RELEASE_KIND=alpha
  case "$ref" in
    refs/heads/main) [[ "$RELEASE_KIND" == alpha ]] || return 1 ;;
    refs/tags/*) [[ "$ref" == "refs/tags/$RELEASE_TAG" ]] || return 1 ;;
    *) return 1 ;;
  esac
}

main(){
  local version sha
  version="$(cat VERSION)"
  release_metadata "$version" "${GITHUB_REF:-}" || {
    echo "Expected valid alpha VERSION on main or an exact matching version tag." >&2; exit 1;
  }
  if [[ "${1:-}" == --metadata ]]; then printf '%s %s\n' "$RELEASE_TAG" "$RELEASE_KIND"; return; fi
  sha="${GITHUB_SHA:-}"
  [[ "$sha" =~ ^[0-9a-f]{40}$ && "$(git rev-parse HEAD)" == "$sha" ]] || {
    echo "Checkout SHA does not match validated run." >&2; exit 1;
  }
  git fetch --quiet origin main
  git merge-base --is-ancestor "$sha" origin/main || { echo "Release commit not reachable from official main." >&2; exit 1; }

  # Never rewrite an existing tag or overwrite a previous release.
  local tagref="refs/tags/$RELEASE_TAG" remote_tag
  remote_tag="$(git ls-remote --refs --tags origin "$tagref")"
  if [[ -n "$remote_tag" ]]; then
    git fetch --quiet --no-tags origin "$tagref:$tagref"
    [[ "$(git rev-parse "$tagref^{commit}")" == "$sha" ]] || {
      echo "Release tag already points to another revision. Refusing overwrite." >&2; exit 1;
    }
  elif [[ "${GITHUB_REF}" == refs/tags/* ]]; then
    echo "Expected tag absent from remote." >&2; exit 1
  fi
  if gh release view "$RELEASE_TAG" --json isDraft,isPrerelease >/tmp/streamcore-release-state-$$.json 2>/dev/null; then
    # Existing release must also have the exact tag and expected prerelease metadata.
    [[ -n "$remote_tag" ]] || { echo "Release without matching tag." >&2; exit 1; }
    python3 - "$RELEASE_KIND" /tmp/streamcore-release-state-$$.json <<'PY'
import json,sys
data=json.load(open(sys.argv[2]))
assert data["isDraft"] is False
assert data["isPrerelease"] is (sys.argv[1]=="alpha")
PY
    rm -f /tmp/streamcore-release-state-$$.json
    echo "Release already published for this exact revision."; return
  fi
  rm -f /tmp/streamcore-release-state-$$.json

  local tmp
  tmp="$(mktemp -d)"
  trap 'rm -rf -- "$PUBLISH_TEMP"' EXIT
  PUBLISH_TEMP="$tmp"
  cp install.sh "$tmp/streamcore-install.sh"
  printf '%s\n' "$sha" > "$tmp/REVISION"
  (cd "$tmp" && sha256sum streamcore-install.sh REVISION > SHA256SUMS)
  # This static release note is generated from validated version/SHA only.
  cat > "$tmp/release-notes.md" <<EOF
## StreamCore $RELEASE_TAG
Validated source revision: \`$sha\`.

$(if [[ "$RELEASE_KIND" == alpha ]]; then printf '%s\n' '**Alpha evaluation release.** Real production VPS validation is not implied.'; else printf '%s\n' 'Stable-channel release.'; fi)

### نصب روی Ubuntu
\`\`\`bash
REF=$sha
curl -fsSL "https://raw.githubusercontent.com/hazhanhasani/obs-/\$REF/install.sh" -o streamcore-install.sh &&
sudo bash streamcore-install.sh --ref "\$REF"$(if [[ "$RELEASE_KIND" == alpha ]]; then printf " --updates alpha"; fi)
\`\`\`

- فایل نصب و SHA256SUMS در ضمیمه قرار دارند.
- برای ارتقا پخش‌های فعال و برنامه‌های قریب‌الوقوع را متوقف کنید.
- دریافت آلفا روی VPS فقط با AUTO_UPDATE_CHANNEL=alpha انجام می‌شود.
- [راهنمای نصب](https://github.com/hazhanhasani/obs-/blob/$sha/docs/DEPLOYMENT.md)
- [تاریخچهٔ تغییرات](https://github.com/hazhanhasani/obs-/blob/$sha/CHANGELOG.md)
- [آزمون انتشار](https://github.com/hazhanhasani/obs-/actions/runs/${GITHUB_RUN_ID:-})
EOF
  local flags=(--target "$sha")
  if [[ -n "$remote_tag" ]]; then flags+=(--verify-tag); fi
  if [[ "$RELEASE_KIND" == alpha ]]; then flags+=(--prerelease --latest=false); else flags+=(--latest); fi
  gh release create "$RELEASE_TAG" --title "StreamCore $RELEASE_TAG" --notes-file "$tmp/release-notes.md" \
    "${flags[@]}" "$tmp/streamcore-install.sh" "$tmp/REVISION" "$tmp/SHA256SUMS"
}

if [[ "${STREAMCORE_SOURCE_ONLY:-0}" != 1 ]]; then main "$@"; fi
