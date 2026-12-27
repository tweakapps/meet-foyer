#!/usr/bin/env bash
# Offline test suite for publish.sh. Run: bash tests/run.sh
# A fake `gh` is first on PATH; git talks only to a local bare repository.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$HERE")"
PY=/usr/bin/python3
H="$PY $HERE/helper.py"
SHAPE="$HERE/fixtures/model-shape.json"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/foyer-tests.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "PASS: $1"; }
bad()  { FAIL=$((FAIL+1)); echo "FAIL: $1${2:+ -- $2}"; }
check() { # name, command...
  local n="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$n"; else bad "$n"; fi
}

# fake gh
mkdir -p "$WORK/bin"
cat > "$WORK/bin/gh" <<'FAKE'
#!/usr/bin/env bash
echo "gh $*" >> "$GH_LOG"
case "$1 $2" in
  "release view")
    [ -e "$GH_STATE/$3" ] || exit 1
    case " $* " in *" --json "*) cat "$GH_STATE/$3" ;; esac
    exit 0 ;;
  "release create")
    tag="$3"; shift 3; files=()
    for a in "$@"; do case "$a" in --*) break ;; *) [ -f "$a" ] || { echo "missing asset $a" >&2; exit 1; }; files+=("$a") ;; esac; done
    /usr/bin/python3 -c 'import json,os,sys
print(json.dumps({"isDraft":False,"assets":[{"name":os.path.basename(f),"size":os.path.getsize(f)} for f in sys.argv[1:]]}))' "${files[@]}" > "$GH_STATE/$tag"
    echo "https://example.invalid/$tag"; exit 0 ;;
  "release upload")
    tag="$3"; f="$4"; [ -f "$f" ] || { echo "missing asset $f" >&2; exit 1; }
    /usr/bin/python3 -c 'import json,os,sys
p,f=sys.argv[1:3]; d=json.load(open(p)); d["assets"].append({"name":os.path.basename(f),"size":os.path.getsize(f)}); json.dump(d,open(p,"w"))' "$GH_STATE/$tag" "$f"
    exit 0 ;;
  "release edit")
    tag="$3"; [ "$4" = "--draft=false" ] || { echo "UNEXPECTED gh call: $*" >> "$GH_LOG"; exit 99; }
    /usr/bin/python3 -c 'import json,sys
p=sys.argv[1]; d=json.load(open(p)); d["isDraft"]=False; json.dump(d,open(p,"w"))' "$GH_STATE/$tag"
    exit 0 ;;
  *) echo "UNEXPECTED gh call: $*" >> "$GH_LOG"; echo "fake gh: no network" >&2; exit 99 ;;
esac
FAKE
chmod +x "$WORK/bin/gh"

export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid
export GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid
export PATH="$WORK/bin:$PATH"

SB=""; N=0
newbox() { # creates sandbox clone SB with pristine files, fresh fake-gh state
  N=$((N+1)); local d="$WORK/case$N"
  mkdir -p "$d/state"; git init -q --bare -b main "$d/remote.git"
  git clone -q "$d/remote.git" "$d/repo" 2>/dev/null
  cp "$REPO/publish.sh" "$d/repo/"; cp -R "$REPO/tools" "$d/repo/tools"
  cp -R "$REPO/icons" "$d/repo/icons"; cp "$REPO/README.md" "$d/repo/"
  $PY "$REPO/tools/update_source.py" init --out "$d/repo/apps.json"
  ( cd "$d/repo" && rm -rf tools/__pycache__ && git checkout -q -b main 2>/dev/null; git add -A && git commit -q -m init && git push -q origin main )
  SB="$d/repo"; export GH_LOG="$d/gh.log" GH_STATE="$d/state"; : > "$GH_LOG"
}
pub() { ( cd "$SB" && FOYER_NOW="$NOW" ./publish.sh "$@" ); }   # uses $NOW
NOW=2026-12-20T12:00:00Z
sum() { ( cd "$SB" && find . -path ./.git -prune -o -type f -print0 | sort -z | xargs -0 shasum | shasum | cut -c1-40 ); }
j() { $H get "$SB/apps.json" "$1"; }
same() { [ "$(shasum < "$1")" = "$(shasum < "$2")" ]; }
ghcreates() { grep -c '^gh release create' "$GH_LOG" || true; }
ghcalls() { grep -c "^gh $1" "$GH_LOG" || true; }
mkrel() { # tag draft(true|false) [asset files...]: pre-existing fake release
  local tag="$1" dr="$2"; shift 2
  $PY -c 'import json,os,sys
print(json.dumps({"isDraft":sys.argv[1]=="true","assets":[{"name":os.path.basename(f),"size":os.path.getsize(f)} for f in sys.argv[2:]]}))' "$dr" "$@" > "$GH_STATE/$tag"
}

# ---- 1. initial file parses and matches the model shape
newbox
check "initial apps.json parses" jq empty "$SB/apps.json"
check "initial apps.json matches model shape" $H shape "$SB/apps.json" "$SHAPE"
check "icon is a byte-identical copy" cmp "$SB/icons/foyer.png" "$REPO/icons/foyer.png"

# ---- 2. JSON update with fixture plists
B="$WORK/b1"; $H mkbuild "$B" --commit abc1234 --version 1.1 --build 6 --minos 26.0
out="$(pub "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && ok "publish succeeds" || bad "publish succeeds" "$out"
[ "$(j '[a["name"] for a in d["apps"]]')" = "['Foyer for iPhone', 'Foyer for Apple TV']" ] && ok "one list, iPhone first, then Apple TV" || bad "one list, iPhone first, then Apple TV"
[ ! -e "$SB/apps-tv.json" ] && ok "no second list is written" || bad "no second list is written"
[ "$(j 'd["name"]+"|"+d["subtitle"]+"|"+d["description"]')" = "Foyer|Family builds of Foyer for iPhone and Apple TV|Family builds of Foyer, a simple way to watch your media library on iPhone and Apple TV." ] && ok "source name and words cover both devices" || bad "source name and words cover both devices"
[ "$(j 'd["apps"][0]["bundleIdentifier"]')" = "com.example.foyer" ] && ok "iOS bundle id read from IPA" || bad "iOS bundle id read from IPA"
[ "$(j 'd["apps"][1]["bundleIdentifier"]')" = "com.example.foyer.tv" ] && ok "tvOS bundle id read from IPA" || bad "tvOS bundle id read from IPA"
[ "$(j 'd["featuredApps"]')" = "['com.example.foyer', 'com.example.foyer.tv']" ] && ok "featuredApps lists both" || bad "featuredApps lists both"
[ "$(j 'd["apps"][0]["versions"][0]["version"]+"/"+d["apps"][0]["versions"][0]["buildVersion"]+"/"+d["apps"][0]["versions"][0]["minOSVersion"]')" = "1.1/6/26.0" ] && ok "version, build, minOS read" || bad "version, build, minOS read"
[ "$(j 'd["apps"][0]["versions"][0]["size"]')" = "$(stat -f %z "$B/Foyer-ios-abc1234.ipa")" ] && ok "size is IPA byte size" || bad "size is IPA byte size"
[ "$(j 'd["apps"][0]["versions"][0]["downloadURL"]')" = "https://github.com/tweakapps/meet-foyer/releases/download/v1.1-6-abc1234/Foyer-ios-abc1234.ipa" ] && ok "iPhone downloadURL is the release asset" || bad "iPhone downloadURL is the release asset"
[ "$(j 'd["apps"][1]["versions"][0]["size"]')" = "$(stat -f %z "$B/Foyer-tvos-abc1234.ipa")" ] && ok "Apple TV size is IPA byte size" || bad "Apple TV size is IPA byte size"
[ "$(j 'd["apps"][1]["versions"][0]["downloadURL"]')" = "https://github.com/tweakapps/meet-foyer/releases/download/v1.1-6-abc1234/Foyer-tvos-abc1234.ipa" ] && ok "downloadURL is the release asset" || bad "downloadURL is the release asset"
[ "$(j 'd["apps"][0]["versions"][0]["date"]')" = "$NOW" ] && ok "date is ISO 8601 UTC" || bad "date is ISO 8601 UTC"
check "output matches model shape" $H shape "$SB/apps.json" "$SHAPE"
check "output parses" jq empty "$SB/apps.json"
[ "$(j 'd["news"][0]["title"]+"|"+d["news"][0]["appID"]')" = "Foyer 1.1 (6)|com.example.foyer" ] && ok "news item title and iPhone appID" || bad "news item title and iPhone appID"
[ "$(git -C "$SB" show --name-only --format= HEAD | sort | tr '\n' ' ')" = "README.md apps.json " ] && ok "the list and README.md go out in one commit" || bad "the list and README.md go out in one commit" "$(git -C "$SB" show --name-only --format= HEAD | tr '\n' ' ')"
[ "$(ghcreates)" = 1 ] && ok "one release created" || bad "one release created"
grep -q 'release create v1.1-6-abc1234 .*Foyer-ios-abc1234.ipa .*Foyer-tvos-abc1234.ipa' "$GH_LOG" && ok "both IPAs uploaded, decoy .ipa.zip not" || bad "both IPAs uploaded"
grep -q 'ipa.zip' "$GH_LOG" && bad "decoy .ipa.zip never matched" || ok "decoy .ipa.zip never matched"
! grep -q UNEXPECTED "$GH_LOG" && ok "no unexpected gh calls" || bad "no unexpected gh calls"
[ "$(git -C "$SB" log -1 --format=%s)" = "Publish 1.1 (6)" ] && ok "commit message" || bad "commit message"
git -C "$SB" log -1 --format=%B | grep -q '^Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>$' && ok "commit trailer" || bad "commit trailer"
[ "$(git -C "$SB" rev-parse HEAD)" = "$(git -C "$SB" rev-parse origin/main)" ] && ok "pushed to remote" || bad "pushed to remote"

# ---- 3. change log from '## What's new', line breaks kept
exp="$(printf 'Foyer 1.1 (6)\n- Faster start\n- Fixed the Back button\n- Better subtitles')"
[ "$(j 'd["apps"][0]["versions"][0]["localizedDescription"]')" = "$exp" ] && ok "change log from What's new, line breaks kept" || bad "change log from What's new, line breaks kept"
[ "$(j 'd["news"][0]["caption"]')" = "$(printf 'Foyer 1.1 (6)\n- Faster start')" ] && ok "news caption is first two lines" || bad "news caption is first two lines"
echo "$out" | grep -q 'WARNING: WHAT-TO-NOTICE.md has no' && bad "no fallback warning when heading exists" || ok "no fallback warning when heading exists"

# ---- 4. idempotent: run twice
before="$(sum)"; gh_before="$(ghcreates)"
out2="$(pub "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && echo "$out2" | grep -q 'already published' && ok "second run reports already published" || bad "second run reports already published" "$out2"
[ "$(j 'len(d["apps"][0]["versions"])')" = 1 ] && [ "$(j 'len(d["news"])')" = 1 ] && [ "$(j 'len(d["apps"][1]["versions"])')" = 1 ] && ok "second run adds no second entry" || bad "second run adds no second entry"
[ "$(ghcreates)" = "$gh_before" ] && ok "second run uploads nothing" || bad "second run uploads nothing"
[ "$before" = "$(sum)" ] && ok "second run changes nothing on disk" || bad "second run changes nothing on disk"
[ "$(git -C "$SB" rev-list --count HEAD)" = 2 ] && ok "second run makes no commit" || bad "second run makes no commit"

# ---- 5. fallback when heading missing
newbox
B="$WORK/b2"; $H mkbuild "$B" --commit abc1234 --no-whats-new
out="$(pub "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && ok "fallback publish succeeds" || bad "fallback publish succeeds" "$out"
echo "$out" | grep -q "WARNING: WHAT-TO-NOTICE.md has no '## What's new' heading" && ok "fallback prints WARNING" || bad "fallback prints WARNING"
[ "$(j 'len(d["apps"][0]["versions"][0]["localizedDescription"].split("\n"))')" = 13 ] && ok "fallback uses 12 lines plus the title line" || bad "fallback uses 12 lines plus the title line"
[ "$(j 'd["apps"][0]["versions"][0]["localizedDescription"].split("\n")[1]')" = "## Build 6: what to notice" ] && ok "fallback starts at file's first line" || bad "fallback starts at file's first line"

# ---- 6. web address refused, nothing changes
for bad_text in 'See https://example.org now' 'Visit www.example.net' 'Go to foyer.app today' 'a bare name.tv here'; do
  newbox; B="$WORK/b3"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234 --whats-new "- $bad_text"
  before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
  [ $rc != 0 ] && echo "$out" | grep -q 'web address' && [ "$before" = "$(sum)" ] && [ "$(ghcreates)" = 0 ] \
    && ok "web address refused, nothing changed: $bad_text" || bad "web address refused: $bad_text" "$out"
done
newbox; B="$WORK/b3b"; $H mkbuild "$B" --commit abc1234 --whats-new "- Fixed 1.1 numbering and Settings > Playback"
pub "$B" >/dev/null 2>&1 && ok "version numbers and arrows are not web addresses" || bad "version numbers and arrows are not web addresses"

# ---- 7. 5-version cap on versions and news
newbox
for n in 1 2 3 4 5 6; do
  B="$WORK/c$n"; $H mkbuild "$B" --commit "abc123$n" --version 1.1 --build "$n"
  FOYER_NOW="2026-12-2${n}T10:00:00Z"; NOW="$FOYER_NOW" pub "$B" >/dev/null 2>&1 || bad "publish build $n"
done
NOW=2026-12-20T12:00:00Z
[ "$(j 'len(d["apps"][0]["versions"])')" = 5 ] && [ "$(j 'len(d["apps"][1]["versions"])')" = 5 ] && ok "versions capped at 5 per app" || bad "versions capped at 5 per app"
[ "$(j 'len(d["news"])')" = 5 ] && ok "news capped at 5" || bad "news capped at 5"
[ "$(j '[v["buildVersion"] for v in d["apps"][0]["versions"]]')" = "['6', '5', '4', '3', '2']" ] && ok "newest first, oldest dropped (versions)" || bad "newest first, oldest dropped (versions)"
[ "$(j '[n["title"] for n in d["news"]][-1]')" = "Foyer 1.1 (2)" ] && ok "oldest dropped (news)" || bad "oldest dropped (news)"
[ "$(j '[v["buildVersion"] for v in d["apps"][1]["versions"]]')" = "['6', '5', '4', '3', '2']" ] && ok "newest first for the Apple TV app too" || bad "newest first for the Apple TV app too"
check "capped output matches model shape" $H shape "$SB/apps.json" "$SHAPE"
[ "$(ghcreates)" = 6 ] && ok "six releases created, none dropped" || bad "six releases created, none dropped"

# ---- 8. bad or missing IPA: clear message, nothing changes
for mode in "--bad ios" "--bad tvos" "--missing ios" "--missing tvos"; do
  newbox; B="$WORK/d"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234 $mode
  before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
  [ $rc != 0 ] && echo "$out" | grep -q '^ERROR:' && [ "$before" = "$(sum)" ] && [ "$(ghcreates)" = 0 ] \
    && ok "stops cleanly, nothing changed ($mode)" || bad "stops cleanly ($mode)" "$out"
done
newbox; B="$WORK/d2"; rm -rf "$B"; mkdir "$B"
before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
[ $rc != 0 ] && [ "$before" = "$(sum)" ] && ok "empty folder refused, nothing changed" || bad "empty folder refused"
newbox; B="$WORK/d3"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234; mv "$B/Foyer-tvos-abc1234.ipa" "$B/Foyer-tvos-def5678.ipa"
before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
[ $rc != 0 ] && echo "$out" | grep -q 'different commit' && [ "$before" = "$(sum)" ] && ok "mismatched commit ids refused" || bad "mismatched commit ids refused" "$out"

# ---- 9. same bundle id on both apps is normal: no warning
newbox; B="$WORK/e"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234 --same-bundle
out="$(pub "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && ! echo "$out" | grep -q WARNING && ok "shared bundle id publishes without a warning" || bad "shared bundle id publishes without a warning" "$out"
[ "$(j 'd["featuredApps"]')" = "['com.example.foyer', 'com.example.foyer']" ] && ok "featuredApps keeps both (duplicates allowed)" || bad "featuredApps keeps both"

# ---- 9b. anything but exactly the two apps is refused
while IFS='|' read -r what change; do
  newbox; B="$WORK/e2"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234 --build 5 --same-bundle
  pub "$B" >/dev/null 2>&1; $H edit "$SB/apps.json" "$change"; git -C "$SB" commit -qam change; git -C "$SB" push -q origin main; : > "$GH_LOG"
  B="$WORK/e3"; rm -rf "$B"; $H mkbuild "$B" --commit abc1235 --same-bundle
  before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
  [ $rc != 0 ] && echo "$out" | grep -q '^ERROR: apps.json must hold exactly' && [ "$before" = "$(sum)" ] && [ "$(ghcreates)" = 0 ] \
    && ok "refused, nothing changed: $what" || bad "refused, nothing changed: $what" "$out"
done <<'CHANGES'
an app there twice|d["apps"].append(d["apps"][0])
a third app|d["apps"].append(dict(d["apps"][0], name="Foyer for Mac"))
the Apple TV app missing|del d["apps"][1]
the iPhone app missing|del d["apps"][0]
an app with another name|d["apps"][1]["name"] = "Foyer TV"
the Apple TV app first|d["apps"].reverse()
CHANGES

# ---- 9c. one app has the build, the other not: only the other is repaired
for n in 0 1; do
  who="$([ $n = 0 ] && echo iPhone || echo 'Apple TV')"
  newbox
  for b in 5 6 7; do B="$WORK/r$b"; rm -rf "$B"; $H mkbuild "$B" --commit "abc123$b" --build $b
    ( NOW="2026-12-2${b}T10:00:00Z"; pub "$B" ) >/dev/null 2>&1; done
  cp "$SB/apps.json" "$WORK/want.json"; cp "$SB/README.md" "$WORK/readme.want"
  $H edit "$SB/apps.json" "del d['apps'][$n]['versions'][1], d['news'][1]"; git -C "$SB" commit -qam "lose build 6"; git -C "$SB" push -q origin main; : > "$GH_LOG"
  out="$(pub "$WORK/r6" 2>&1)"; rc=$?
  [ $rc = 0 ] && ! echo "$out" | grep -q 'already published' && same "$SB/apps.json" "$WORK/want.json" \
    && ok "$who repaired: same place, date and text; the rest untouched" || bad "$who repaired: same place, date and text; the rest untouched" "$out"
  [ $rc = 0 ] && [ "$(git -C "$SB" show --name-only --format= HEAD)" = apps.json ] && [ "$(ghcreates)" = 0 ] && [ "$(ghcalls 'release upload')" = 0 ] \
    && ok "$who repaired: one file in the commit, nothing uploaded" || bad "$who repaired: one file in the commit, nothing uploaded"
  same "$SB/README.md" "$WORK/readme.want" && grep -q 'abc1237.ipa' "$SB/README.md" && ok "$who repaired: direct links stay on the newest build" || bad "$who repaired: direct links stay on the newest build"
  pub "$WORK/r6" 2>&1 | grep -q 'already published' && ok "$who repaired: now already published" || bad "$who repaired: now already published"
done

# ---- 9d. list not valid: nothing replaced, no release made
newbox; B="$WORK/v"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
echo '{ "apps": [' > "$SB/apps.json"; git -C "$SB" commit -qam broken; git -C "$SB" push -q origin main
before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
[ $rc != 0 ] && echo "$out" | grep -q '^ERROR: apps.json is not valid' && [ "$before" = "$(sum)" ] && [ "$(ghcreates)" = 0 ] \
  && ok "broken apps.json: clear message, nothing replaced, no release" || bad "broken apps.json: clear message, nothing replaced, no release" "$out"

# ---- 9e. words the family should not read
while IFS='|' read -r word line; do
  newbox; B="$WORK/w"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234 --whats-new "- $line"
  before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
  [ $rc != 0 ] && echo "$out" | grep -q '^ERROR: the change log contains .*family should not read' && echo "$out" | grep -qF "'$word'" \
    && [ "$before" = "$(sum)" ] && [ "$(ghcreates)" = 0 ] \
    && ok "refused, nothing changed: $line" || bad "refused, nothing changed: $line" "$out"
done <<'WORDS'
Aether|New AetherEngine inside
aether|the aether engine
commit|Built from commit 12
Commits|Commits since last time
branch|From the main branch
branches|Two branches joined
d32ebee|Engine (d32ebee)
F90F1B02|Made at F90F1B02.
0123456789abcdef0123456789abcdef01234567|id 0123456789abcdef0123456789abcdef01234567
WORDS
newbox; B="$WORK/w2"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234 --whats-new "- Defaced posters are effaced, 20261227 of them, 720p and 1080p, a1b2c3 too"
out="$(pub "$B" 2>&1)" && ok "ordinary words, plain numbers and short ids are allowed" || bad "ordinary words, plain numbers and short ids are allowed" "$out"

# ---- 9f. direct links block in README.md
newbox; B="$WORK/l1"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
printf 'Before the block.\n<!-- direct-links:start -->\nold\n<!-- direct-links:end -->\nAfter, no newline' > "$SB/README.md"
git -C "$SB" commit -qam readme; git -C "$SB" push -q origin main
out="$(pub "$B" 2>&1)"; rc=$?
base=https://github.com/tweakapps/meet-foyer/releases/download/v1.1-6-abc1234
[ $rc = 0 ] && grep -qF "($base/Foyer-ios-abc1234.ipa)" "$SB/README.md" && grep -qF "($base/Foyer-tvos-abc1234.ipa)" "$SB/README.md" && ok "README has both direct links" || bad "README has both direct links" "$out"
[ "$(head -2 "$SB/README.md")" = "$(printf 'Before the block.\n<!-- direct-links:start -->')" ] && [ "$(tail -2 "$SB/README.md")" = "$(printf '<!-- direct-links:end -->\nAfter, no newline')" ] && ! grep -qx old "$SB/README.md" && ok "README outside the block is left alone" || bad "README outside the block is left alone"
B="$WORK/l2"; rm -rf "$B"; $H mkbuild "$B" --commit abc1235 --build 7; pub "$B" >/dev/null 2>&1
[ "$(grep -c '\.ipa)' "$SB/README.md")" = 2 ] && [ "$(grep -c 'v1.1-7-abc1235/.*\.ipa)' "$SB/README.md")" = 2 ] && ok "README links move to the newer build" || bad "README links move to the newer build"
git -C "$SB" show --name-only --format= HEAD | grep -qx README.md && ok "README goes out in the publish commit" || bad "README goes out in the publish commit"
for bad_readme in 'no markers' '<!-- direct-links:end --> <!-- direct-links:start -->' '<!-- direct-links:start --> <!-- direct-links:start --> <!-- direct-links:end -->'; do
  newbox; B="$WORK/l3"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
  echo "$bad_readme" > "$SB/README.md"; git -C "$SB" commit -qam readme; git -C "$SB" push -q origin main
  before="$(sum)"; out="$(pub "$B" 2>&1)"; rc=$?
  [ $rc != 0 ] && echo "$out" | grep -q '^ERROR: README.md .*direct-links' && [ "$before" = "$(sum)" ] && [ "$(ghcreates)" = 0 ] \
    && ok "README markers wrong, nothing changed: $bad_readme" || bad "README markers wrong, nothing changed: $bad_readme" "$out"
done

# ---- 9g. the real list in this repository
[ "$($H get "$REPO/apps.json" 'd["name"], [a["name"] for a in d["apps"]]')" = "('Foyer', ['Foyer for iPhone', 'Foyer for Apple TV'])" ] && ok "real apps.json: both apps, iPhone first" || bad "real apps.json: both apps, iPhone first"
[ ! -e "$REPO/apps-tv.json" ] && ok "real apps-tv.json is gone" || bad "real apps-tv.json is gone"
check "real apps.json matches model shape" $H shape "$REPO/apps.json" "$SHAPE"
! grep -Eiq 'aether|\bcommits?\b|\bbranch' "$REPO/apps.json" && ok "real apps.json: no words the family should not read" || bad "real apps.json: no words the family should not read"

# ---- 10. release exists but JSON missing: no re-upload, JSON updated
newbox; B="$WORK/f"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
mkrel v1.1-6-abc1234 false "$B/Foyer-ios-abc1234.ipa" "$B/Foyer-tvos-abc1234.ipa"
out="$(pub "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && [ "$(ghcreates)" = 0 ] && [ "$(j 'len(d["apps"][0]["versions"])')" = 1 ] && ok "existing release not re-uploaded, JSON updated" || bad "existing release not re-uploaded, JSON updated" "$out"
[ "$(ghcalls 'release upload')" = 0 ] && [ "$(ghcalls 'release edit')" = 0 ] && ok "complete public release: no upload, no edit" || bad "complete public release: no upload, no edit"

# ---- 10b. release exists as a draft with no assets: upload both, un-draft, then JSON
newbox; B="$WORK/f2"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
mkrel v1.1-6-abc1234 true
out="$(pub "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && ok "draft release with no assets: publish succeeds" || bad "draft release with no assets: publish succeeds" "$out"
[ "$(ghcalls 'release upload')" = 2 ] && grep -q 'release upload v1.1-6-abc1234 .*Foyer-ios-abc1234.ipa' "$GH_LOG" && grep -q 'release upload v1.1-6-abc1234 .*Foyer-tvos-abc1234.ipa' "$GH_LOG" && ok "both IPAs uploaded to existing release" || bad "both IPAs uploaded to existing release"
[ "$(ghcalls 'release edit v1.1-6-abc1234 --draft=false')" = 1 ] && ok "draft release un-drafted" || bad "draft release un-drafted"
[ "$(jq -r .isDraft "$GH_STATE/v1.1-6-abc1234")" = false ] && [ "$(jq '.assets|length' "$GH_STATE/v1.1-6-abc1234")" = 2 ] && ok "release ends public with both assets" || bad "release ends public with both assets"
[ "$(ghcreates)" = 0 ] && ok "no second release created" || bad "no second release created"
[ "$(j 'len(d["apps"][0]["versions"])')" = 1 ] && ok "JSON written after release steps" || bad "JSON written after release steps"
! grep -q UNEXPECTED "$GH_LOG" && ok "no unexpected gh calls (draft case)" || bad "no unexpected gh calls (draft case)"
[ "$(grep -n 'release edit' "$GH_LOG" | head -1 | cut -d: -f1)" -gt "$(grep -n 'release upload' "$GH_LOG" | tail -1 | cut -d: -f1)" ] && ok "un-draft happens after uploads" || bad "un-draft happens after uploads"

# ---- 10c. one asset present: upload only the missing one
newbox; B="$WORK/f3"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
mkrel v1.1-6-abc1234 false "$B/Foyer-ios-abc1234.ipa"
out="$(pub "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && [ "$(ghcalls 'release upload')" = 1 ] && grep -q 'release upload v1.1-6-abc1234 .*Foyer-tvos-abc1234.ipa' "$GH_LOG" && ok "only the missing asset uploaded" || bad "only the missing asset uploaded" "$out"
[ "$(ghcalls 'release edit')" = 0 ] && ok "public release with one asset: no edit call" || bad "public release with one asset: no edit call"
[ "$(jq '.assets|length' "$GH_STATE/v1.1-6-abc1234")" = 2 ] && [ "$(j 'len(d["apps"][0]["versions"])')" = 1 ] && ok "release complete, JSON written" || bad "release complete, JSON written"

# ---- 10d. asset with the wrong size: stop, change nothing
newbox; B="$WORK/f4"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
mkrel v1.1-6-abc1234 true "$B/Foyer-ios-abc1234.ipa"
sed -i '' 's/"size": *[0-9]*/"size": 1/' "$GH_STATE/v1.1-6-abc1234"
before="$(sum)"; ghbefore="$(cat "$GH_STATE/v1.1-6-abc1234")"
out="$(pub "$B" 2>&1)"; rc=$?
[ $rc != 0 ] && echo "$out" | grep -q 'bytes' && ok "wrong-size asset stops with a clear message" || bad "wrong-size asset stops with a clear message" "$out"
[ "$before" = "$(sum)" ] && ok "wrong-size asset: apps.json and icons unchanged" || bad "wrong-size asset: apps.json and icons unchanged"
[ "$(ghcalls 'release upload')" = 0 ] && [ "$(ghcalls 'release edit')" = 0 ] && [ "$ghbefore" = "$(cat "$GH_STATE/v1.1-6-abc1234")" ] && ok "wrong-size asset: release untouched" || bad "wrong-size asset: release untouched"

# ---- 10e. dry-run with a draft release and no assets
newbox; B="$WORK/f5"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
mkrel v1.1-6-abc1234 true
before="$(sum)"; ghbefore="$(cat "$GH_STATE/v1.1-6-abc1234")"
out="$(pub --dry-run "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && ok "dry-run on draft release succeeds" || bad "dry-run on draft release succeeds" "$out"
echo "$out" | grep -q "gh release upload v1.1-6-abc1234 .*Foyer-ios-abc1234.ipa" && echo "$out" | grep -q "gh release upload v1.1-6-abc1234 .*Foyer-tvos-abc1234.ipa" && ok "dry-run prints both planned uploads" || bad "dry-run prints both planned uploads" "$out"
echo "$out" | grep -q "gh release edit v1.1-6-abc1234 --draft=false" && ok "dry-run prints planned un-draft" || bad "dry-run prints planned un-draft"
[ "$before" = "$(sum)" ] && [ "$ghbefore" = "$(cat "$GH_STATE/v1.1-6-abc1234")" ] && [ "$(ghcalls 'release upload')" = 0 ] && [ "$(ghcalls 'release edit')" = 0 ] && ok "dry-run on draft release changes nothing" || bad "dry-run on draft release changes nothing"

# ---- 11. dry-run writes nothing
newbox; B="$WORK/g"; rm -rf "$B"; $H mkbuild "$B" --commit abc1234
before="$(sum)"; bsum="$(find "$B" -type f -print0 | sort -z | xargs -0 shasum | shasum)"; head="$(git -C "$SB" rev-parse HEAD)"
out="$(pub --dry-run "$B" 2>&1)"; rc=$?
[ $rc = 0 ] && ok "dry-run succeeds" || bad "dry-run succeeds" "$out"
[ "$before" = "$(sum)" ] && ok "dry-run changes no file in the repo" || bad "dry-run changes no file in the repo"
[ "$bsum" = "$(find "$B" -type f -print0 | sort -z | xargs -0 shasum | shasum)" ] && ok "dry-run changes nothing in the build folder" || bad "dry-run changes nothing in the build folder"
[ "$head" = "$(git -C "$SB" rev-parse HEAD)" ] && [ -z "$(git -C "$SB" status --porcelain)" ] && ok "dry-run makes no commit and leaves tree clean" || bad "dry-run makes no commit"
[ "$(ghcreates)" = 0 ] && ok "dry-run creates no release" || bad "dry-run creates no release"
for want in 'Foyer 1.1 (6)' 'v1.1-6-abc1234' 'Foyer-ios-abc1234.ipa' 'Foyer-tvos-abc1234.ipa' 'Publish 1.1 (6)' 'gh release create' 'git push origin main' '"version": "1.1"'; do
  echo "$out" | grep -qF -- "$want" && ok "dry-run prints: $want" || bad "dry-run prints: $want"
done
for want in '+++ apps.json (planned)' '+++ README.md (planned)' 'git add apps.json icons'; do
  echo "$out" | grep -qF -- "$want" && ok "dry-run prints: $want" || bad "dry-run prints: $want"
done

# ---- 12. no secrets in the repo files
! grep -rEiq 'ghp_|github_pat_|gho_|password|token' "$REPO/publish.sh" "$REPO/tools" "$REPO/README.md" "$REPO/apps.json" && ok "no token words in repo files" || bad "no token words in repo files"

echo
echo "RESULT: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
