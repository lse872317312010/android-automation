#!/usr/bin/env bash
# Stage, download and verify all bytes before exposing a milestone Release.
set -euo pipefail
milestone_artifacts="${1:?milestone directory required}"
milestone_source="${2:?source bundle required}"
: "${GITHUB_SHA:?}" "${GITHUB_REPOSITORY:?}" "${RELEASE_TAG:?}"
if [ "$RELEASE_TAG" != "milestone-$GITHUB_SHA" ]; then
  printf '%s\n' 'RELEASE_IDENTITY_MISMATCH' >&2
  exit 1
fi
milestone_tools="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python3 "$milestone_tools/verify-milestone.py" --directory "$milestone_artifacts" \
  --commit "$GITHUB_SHA" --source-bundle "$milestone_source"

read_milestone_release() {
  gh release view "$RELEASE_TAG" --repo "$GITHUB_REPOSITORY" \
    --json databaseId,tagName,targetCommitish,isDraft,isPrerelease
}

# A draft from a different source or release channel must never be resumed.
checked_milestone_state() {
  jq -er --arg tag "$RELEASE_TAG" --arg sha "$GITHUB_SHA" '
    if .tagName == $tag and .targetCommitish == $sha and .isPrerelease == true
       and (.databaseId | type) == "number" and (.isDraft | type) == "boolean"
    then (if .isDraft then "draft:" else "published:" end) + (.databaseId | tostring)
    else error("RELEASE_METADATA_MISMATCH") end'
}

# targetCommitish does not override an existing tag. Only accept the exact,
# lightweight commit tag issued by this workflow. A new draft may lack it.
check_milestone_tag() {
  gh api "repos/$GITHUB_REPOSITORY/git/matching-refs/tags/$RELEASE_TAG" |
    jq -e --arg ref "refs/tags/$RELEASE_TAG" --arg sha "$GITHUB_SHA" --arg phase "$1" '
      if type != "array" then error("INVALID_TAG_RESPONSE") else . end |
      map(select(.ref == $ref)) |
      if length == 0 then $phase == "draft"
      else length == 1 and .[0].object.type == "commit" and .[0].object.sha == $sha end' >/dev/null ||
    { printf '%s\n' 'RELEASE_TAG_MISMATCH' >&2; return 1; }
}

if metadata="$(read_milestone_release)"; then
  milestone_state="$(checked_milestone_state <<< "$metadata")"
  check_milestone_tag "${milestone_state%%:*}"
  if [[ "$milestone_state" == draft:* ]]; then
    gh release upload "$RELEASE_TAG" "$milestone_artifacts"/* --repo "$GITHUB_REPOSITORY" --clobber
  fi
else
  check_milestone_tag draft
  gh release create "$RELEASE_TAG" "$milestone_artifacts"/* \
    --repo "$GITHUB_REPOSITORY" --target "$GITHUB_SHA" --draft --prerelease \
    --title "Android Automation milestone ${GITHUB_SHA:0:12}" \
    --notes "CI-tested milestone APK for commit $GITHUB_SHA. Verify SHA256SUMS. Debug signature; reinstall may be required for later milestones. This is not Redmi or live-game verified."
  milestone_state="$(read_milestone_release | checked_milestone_state)"
  [[ "$milestone_state" == draft:* ]] || exit 1
fi
milestone_download_dir="$(mktemp -d)"
trap 'rm -rf -- "$milestone_download_dir"' EXIT
gh release download "$RELEASE_TAG" --repo "$GITHUB_REPOSITORY" --dir "$milestone_download_dir"
python3 "$milestone_tools/verify-milestone.py" --directory "$milestone_download_dir" --commit "$GITHUB_SHA" \
  --source-bundle "$milestone_source" --expected-checksums "$milestone_artifacts/SHA256SUMS"
if [[ "$milestone_state" == draft:* ]]; then
  # Do not promote a different draft that appeared during asset verification.
  current="$(read_milestone_release | checked_milestone_state)"
  if [[ "$current" != "$milestone_state" ]]; then
    printf '%s\n' 'RELEASE_CHANGED_DURING_VERIFICATION' >&2
    exit 1
  fi
  check_milestone_tag draft
  gh release edit "$RELEASE_TAG" --repo "$GITHUB_REPOSITORY" --draft=false --prerelease
fi
