#!/bin/bash
#
# Scan each image named in a file (one per line) with Trivy and upload the
# results to GitHub code scanning, one category per image repository.
#
# Usage: ./scripts/scan-images.sh IMAGES_FILE
#
# Findings go only to code scanning, never to stdout: workflow logs of a public
# repository are public, while the alert list needs write access.
#
# Needs trivy (with its databases already downloaded), jq, gzip and gh, plus
# GITHUB_REPOSITORY, GITHUB_SHA, GITHUB_REF and GH_TOKEN.

set -euo pipefail

images_file=$1
ignore_policy=$(cd "$(dirname "$0")/.." && pwd)/.github/trivy/ignore.rego
parallel=${SCAN_PARALLEL:-4}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

scan() {
  local ref=$1 category=$2
  local sarif="$work/$(echo "$category" | tr '/:@' '___').sarif"

  if ! trivy image --quiet --skip-db-update --skip-java-db-update \
      --cache-backend memory --scanners vuln --severity HIGH,CRITICAL \
      --ignore-unfixed --ignore-policy "$ignore_policy" --format sarif --output "$sarif" "$ref" 2>"$sarif.err"; then
    echo "::error::scan failed: $ref"
    tail -n 5 "$sarif.err" >&2
    return 1
  fi

  jq --arg id "trivy/$category/" '.runs[0].automationDetails = {id: $id}' "$sarif" \
    | gzip -c | base64 -w0 > "$sarif.b64"

  if ! gh api "repos/$GITHUB_REPOSITORY/code-scanning/sarifs" \
      -f commit_sha="$GITHUB_SHA" -f ref="$GITHUB_REF" -F sarif=@"$sarif.b64" \
      >/dev/null 2>"$sarif.err"; then
    echo "::error::upload failed: $ref"
    tail -n 5 "$sarif.err" >&2
    return 1
  fi
  echo "scanned $ref"
}
export -f scan
export work ignore_policy

# The category is the repository, so a version bump replaces the old version's
# alerts instead of leaving them open; only a repository listed under several
# tags at once needs the tag to tell them apart.
mapfile -t refs < <(grep -v '^\s*$' "$images_file")
declare -A per_repository
for ref in "${refs[@]}"; do
  repository=${ref%%@*}
  repository=${repository%:*}
  per_repository[$repository]=$(( ${per_repository[$repository]:-0} + 1 ))
done

for ref in "${refs[@]}"; do
  repository=${ref%%@*}
  repository=${repository%:*}
  if (( per_repository[$repository] > 1 )); then
    printf '%s\t%s\n' "$ref" "${ref%%@*}"
  else
    printf '%s\t%s\n' "$ref" "$repository"
  fi
done | xargs -P "$parallel" -L 1 bash -c 'scan "$0" "$1"'
