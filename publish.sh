#!/usr/bin/env bash
# Publish one Foyer build folder to tweakapps/meet-foyer.
# Writes both lists (apps.json for iPhone, apps-tv.json for Apple TV) and the
# direct links in README.md, in one commit.
# Usage: ./publish.sh [--dry-run] <build-folder>
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=/usr/bin/python3
TOOL="$ROOT/tools/update_source.py"
DRY=0
FOLDER=""
FILES=(apps.json apps-tv.json README.md)
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    -h|--help) echo "Usage: $0 [--dry-run] <build-folder>"; exit 0 ;;
    -*) echo "ERROR: unknown option $arg" >&2; exit 2 ;;
    *) [ -z "$FOLDER" ] && FOLDER="$arg" || { echo "ERROR: one folder only" >&2; exit 2; } ;;
  esac
done
[ -n "$FOLDER" ] || { echo "Usage: $0 [--dry-run] <build-folder>" >&2; exit 2; }
FOLDER="${FOLDER/#\~/$HOME}"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/foyer-publish.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
die() { echo "ERROR: $*" >&2; exit 1; }

NOW="${FOYER_NOW:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"

# 1. Validate everything before any change.
"$PY" "$TOOL" plan --folder "$FOLDER" --now "$NOW" --out "$TMP/plan.json" || exit 1
pj() { jq -r "$1" "$TMP/plan.json"; }
TAG="$(pj .tag)"; TITLE="$(pj .title)"
pj .log > "$TMP/notes.txt"
IOS_FILE="$(pj .ios.file)"; TV_FILE="$(pj .tvos.file)"
echo "Build: $TITLE   tag: $TAG"

# 2. Bring the checkout up to date (not in dry-run: it writes).
if [ "$DRY" = 1 ]; then
  echo "[dry-run] would run: git pull --ff-only"
elif (cd "$ROOT" && git rev-parse -q --verify HEAD >/dev/null); then
  (cd "$ROOT" && git pull --ff-only >/dev/null) || die "git pull --ff-only failed"
else
  echo "No commits yet in this checkout; skipping git pull."
fi

# 3. Build the new files in a temp folder and validate them all.
mkdir "$TMP/new"
MERGED="$("$PY" "$TOOL" merge --plan "$TMP/plan.json" --dir "$ROOT" --out-dir "$TMP/new")" \
  || die "could not build the lists; nothing changed"
for f in apps.json apps-tv.json; do
  jq -e . "$TMP/new/$f" >/dev/null || die "generated $f is not valid JSON; nothing changed"
done
CHANGED=()
for f in "${FILES[@]}"; do
  if echo "$MERGED" | grep -qxF "$f ALREADY"; then echo "$f: up to date"
  else CHANGED+=("$f"); echo "$f: to be updated"; fi
done

# 4. Does the release exist already? If so, read its state (read-only).
RELEASE=missing
UPLOADS=(); UNDRAFT=0
if gh release view "$TAG" >/dev/null 2>&1; then
  RELEASE=exists
  REL_JSON="$(gh release view "$TAG" --json isDraft,assets)" || die "could not read release $TAG"
  echo "$REL_JSON" | jq empty 2>/dev/null || die "could not read release $TAG (unexpected reply)"
  [ "$(echo "$REL_JSON" | jq -r .isDraft)" = true ] && UNDRAFT=1
  for pair in "$IOS_FILE:$(pj .ios.size)" "$TV_FILE:$(pj .tvos.size)"; do
    f="${pair%%:*}"; want="${pair##*:}"
    have="$(echo "$REL_JSON" | jq -r --arg n "$f" '[.assets[] | select(.name == $n)][0].size // "none"')"
    if [ "$have" = none ]; then UPLOADS+=("$f")
    elif [ "$have" != "$want" ]; then
      die "release $TAG already has $f with $have bytes, but the local file has $want bytes. Nothing changed; fix or delete the release by hand."
    fi
  done
fi

if [ ${#CHANGED[@]} = 0 ] && [ "$RELEASE" = exists ] && [ ${#UPLOADS[@]} = 0 ] && [ "$UNDRAFT" = 0 ]; then
  echo "Foyer $TAG is already published. Nothing changed."
  exit 0
fi

CMSG="Publish $(pj '.version + " (" + .build + ")"')"
TRAILER="Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"

if [ "$DRY" = 1 ]; then
  echo "== planned file changes =="
  for f in "${FILES[@]}"; do
    "$PY" "$TOOL" diff --old "$ROOT/$f" --new "$TMP/new/$f" --name "$f" || true
  done
  echo "== release =="
  RELDESC="$RELEASE"
  [ "$RELEASE" = exists ] && RELDESC="exists, draft=$([ "$UNDRAFT" = 1 ] && echo yes || echo no), missing assets: ${UPLOADS[*]:-none}"
  echo "tag: $TAG (release currently: $RELDESC)"
  echo "title: $TITLE"
  echo "assets: $IOS_FILE ($(pj .ios.size) bytes), $TV_FILE ($(pj .tvos.size) bytes)"
  echo "notes:"; sed 's/^/  | /' "$TMP/notes.txt"
  echo "== commit =="
  echo "message: $CMSG"; echo "trailer: $TRAILER"
  echo "== commands it would run =="
  if [ "$RELEASE" = missing ]; then
    echo "gh release create $TAG '$FOLDER/$IOS_FILE' '$FOLDER/$TV_FILE' --title '$TITLE' --notes-file <notes>"
  else
    for f in ${UPLOADS[@]+"${UPLOADS[@]}"}; do echo "gh release upload $TAG '$FOLDER/$f'   (missing from the release)"; done
    [ "$UNDRAFT" = 1 ] && echo "gh release edit $TAG --draft=false   (release is a draft)"
    [ ${#UPLOADS[@]} = 0 ] && [ "$UNDRAFT" = 0 ] && echo "(release already complete: no upload, no edit)"
  fi
  echo "git add apps.json apps-tv.json icons publish.sh tools tests README.md"
  echo "git commit -m '$CMSG' -m '$TRAILER'"
  echo "git push origin main"
  echo "[dry-run] nothing was changed."
  exit 0
fi

# 5. Release first, so the lists never point at missing files.
if [ "$RELEASE" = missing ]; then
  gh release create "$TAG" "$FOLDER/$IOS_FILE" "$FOLDER/$TV_FILE" \
    --title "$TITLE" --notes-file "$TMP/notes.txt" >/dev/null \
    || die "gh release create failed; the lists are not changed"
  echo "Created release $TAG"
else
  for f in ${UPLOADS[@]+"${UPLOADS[@]}"}; do
    gh release upload "$TAG" "$FOLDER/$f" >/dev/null || die "gh release upload $f failed; the lists are not changed"
    echo "Uploaded $f to release $TAG"
  done
  if [ "$UNDRAFT" = 1 ]; then
    gh release edit "$TAG" --draft=false >/dev/null || die "gh release edit failed; the lists are not changed"
    echo "Published draft release $TAG"
  fi
  [ ${#UPLOADS[@]} = 0 ] && [ "$UNDRAFT" = 0 ] && echo "Release $TAG already complete; not uploading again."
fi

# 6. Install the changed files, commit and push. All copies are made before the
# first one is put in place.
cd "$ROOT"
for f in ${CHANGED[@]+"${CHANGED[@]}"}; do
  cp "$TMP/new/$f" "$f.new" || { rm -f "${FILES[@]/%/.new}"; die "could not write $f; the lists are not changed"; }
done
for f in ${CHANGED[@]+"${CHANGED[@]}"}; do mv "$f.new" "$f"; done
for p in apps.json apps-tv.json icons publish.sh tools tests README.md; do [ -e "$p" ] && git add "$p"; done
if git diff --cached --quiet; then
  echo "Nothing to commit."
else
  git commit -q -m "$CMSG" -m "$TRAILER"
  git push -q origin main
  echo "Pushed: $CMSG"
fi
echo "Published $TITLE"
