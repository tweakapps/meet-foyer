#!/usr/bin/env python3
"""Helper for publish.sh: reads a build folder, plans and merges apps.json.

apps.json is one source with two apps, which may share one bundle id.

Standard library only. Subcommands:
  init   --out FILE
  plan   --folder DIR --now ISO --out FILE     (validates; no repo change)
  merge  --plan FILE --dir REPO --out-dir DIR  (writes apps.json and README.md to
                                                DIR; prints "FILE ADDED" or
                                                "FILE ALREADY" for each)
  diff   --old FILE --new FILE --name NAME
"""
import argparse, difflib, json, os, plistlib, re, sys, zipfile

REPO = "tweakapps/meet-foyer"
RAW = "https://raw.githubusercontent.com/%s/main" % REPO
ICON = RAW + "/icons/foyer.png"
TINT = "#0B0B0C"
MAX_KEEP = 5
FALLBACK_LINES = 12
LIST, README = "apps.json", "README.md"
APPS = [
    ("ios", "Foyer for iPhone", "Your media library on iPhone",
     "Foyer is a calm, simple way to watch your family media library on iPhone."),
    ("tvos", "Foyer for Apple TV", "Your media library on Apple TV",
     "Foyer is a calm, simple way to watch your family media library on Apple TV."),
]
LINKS_START, LINKS_END = "<!-- direct-links:start -->", "<!-- direct-links:end -->"
URL_RE = re.compile(
    r"(https?://|www\.|\b[a-z0-9-]+\.(app|com|tv|net|org|io)\b)", re.I)
# Words the family should not read, and ids: 7 to 40 hex digits with both a
# letter and a digit among them.
WORDS_RE = re.compile(
    r"aether|\bcommits?\b|\bbranch(?:es)?\b"
    r"|\b(?=[0-9]*[a-f])(?=[a-f]*[0-9])[0-9a-f]{7,40}\b", re.I)


class Fail(Exception):
    pass


def fail(msg):
    raise Fail(msg)


def blank():
    return {
        "name": "Foyer",
        "subtitle": "Family builds of Foyer for iPhone and Apple TV",
        "description": "Family builds of Foyer, a simple way to watch your media "
                       "library on iPhone and Apple TV.",
        "iconURL": ICON,
        "tintColor": TINT,
        "website": "https://meetfoyer.app",
        "featuredApps": [],
        "apps": [],
        "news": [],
    }


def read_list(path):
    """apps.json, or an empty one. It holds no app yet, or exactly the two."""
    if not os.path.exists(path):
        return blank()
    try:
        data = json.loads(read_text(path))
        names = [x["name"] for x in data["apps"]]
    except (ValueError, KeyError, TypeError):
        fail("%s is not valid; nothing was changed" % LIST)
    want = [name for _, name, _, _ in APPS]
    if names and names != want:
        fail("%s must hold exactly these apps, in this order: %s. It holds: %s. "
             "Nothing was changed" % (LIST, ", ".join(want), ", ".join(map(str, names))))
    return data


def order(version, build):
    return [int(n) for n in re.findall(r"\d+", version)], [int(n) for n in re.findall(r"\d+", build)]


def insert_newest_first(items, item, key):
    at = next((n for n, x in enumerate(items) if key(x) <= key(item)), len(items))
    items.insert(at, item)
    del items[MAX_KEEP:]


def version_order(v):
    return order(v["version"], v["buildVersion"])


def news_order(n):  # identifier: v<version>-<build>-<id>
    parts = n["identifier"].lstrip("v").split("-")
    return order(parts[0], parts[1] if len(parts) > 1 else "")


def direct_links(text, apps):
    """README.md with the block between the markers on the newest build."""
    if text.count(LINKS_START) != 1 or text.count(LINKS_END) != 1 \
            or text.index(LINKS_START) > text.index(LINKS_END):
        fail("README.md needs %s and then %s, once each; nothing was changed"
             % (LINKS_START, LINKS_END))
    ios, tvos = apps
    tv = {(v["version"], v["buildVersion"]): v for v in tvos["versions"]}
    for v in ios["versions"]:
        t = tv.get((v["version"], v["buildVersion"]))
        if t:
            break
    else:
        fail("the two apps have no build in common; nothing was changed")
    block = "\n".join([
        LINKS_START, "Foyer %s (%s):" % (v["version"], v["buildVersion"]), "",
        "- [Foyer for iPhone (.ipa)](%s)" % v["downloadURL"],
        "- [Foyer for Apple TV (.ipa)](%s)" % t["downloadURL"], ""])
    return text[:text.index(LINKS_START)] + block + text[text.index(LINKS_END):]


def read_text(path):
    if not os.path.isfile(path):
        fail("%s not found: %s" % (os.path.basename(path), path))
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def list_text(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def read_ipa(path, kind):
    if not os.path.isfile(path):
        fail("%s IPA not found: %s" % (kind, path))
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist()
                     if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]
            if len(names) != 1:
                fail("%s IPA has no single Payload/*.app/Info.plist: %s" % (kind, path))
            info = plistlib.loads(z.read(names[0]))
    except (zipfile.BadZipFile, OSError, plistlib.InvalidFileException, ValueError) as e:
        fail("%s IPA is unreadable (%s): %s" % (kind, e.__class__.__name__, path))
    out = {}
    for key, name in (("CFBundleIdentifier", "bundle"),
                      ("CFBundleShortVersionString", "version"),
                      ("CFBundleVersion", "build"),
                      ("MinimumOSVersion", "minos")):
        v = info.get(key)
        if not isinstance(v, str) or not v.strip():
            fail("%s IPA Info.plist is missing %s: %s" % (kind, key, path))
        out[name] = v.strip()
    out["size"] = os.path.getsize(path)
    out["file"] = os.path.basename(path)
    return out


def find_ipa(folder, kind):
    rx = re.compile(r"Foyer-%s-([0-9a-fA-F]{7,40})\.ipa" % kind)
    hits = [f for f in sorted(os.listdir(folder)) if rx.fullmatch(f)]
    if not hits:
        fail("no Foyer-%s-<commit>.ipa in %s" % (kind, folder))
    if len(hits) > 1:
        fail("more than one Foyer-%s-*.ipa in %s: %s" % (kind, folder, ", ".join(hits)))
    return hits[0], rx.fullmatch(hits[0]).group(1)


def check_words(text):
    m = URL_RE.search(text)
    if m:
        fail("the change log contains a web address (%r); remove it and run again"
             % m.group(0))
    m = WORDS_RE.search(text)
    if m:
        fail("the change log contains %r, which the family should not read; "
             "say it in plain words and run again" % m.group(0))


def change_log(folder, version, build, warnings):
    p = os.path.join(folder, "WHAT-TO-NOTICE.md")
    if not os.path.isfile(p):
        fail("WHAT-TO-NOTICE.md not found in %s" % folder)
    with open(p, encoding="utf-8") as f:
        lines = f.read().splitlines()
    section = None
    for i, l in enumerate(lines):
        if re.match(r"^##\s+What['\u2019]s new\s*$", l.strip(), re.I):
            section = []
            for l2 in lines[i + 1:]:
                if re.match(r"^#{1,2}\s", l2):
                    break
                section.append(l2.rstrip())
            break
    if section is None:
        warnings.append("WARNING: WHAT-TO-NOTICE.md has no '## What's new' heading; "
                        "using its first %d non-empty lines as the change log."
                        % FALLBACK_LINES)
        section = [l.rstrip() for l in lines if l.strip()][:FALLBACK_LINES]
    body = [l for l in section if l.strip()]
    if not body:
        fail("the change log is empty")
    text = "\n".join(["Foyer %s (%s)" % (version, build)] + body)
    check_words(text)
    return text


def cmd_plan(a):
    folder = a.folder
    if not os.path.isdir(folder):
        fail("build folder not found: %s" % folder)
    warnings, info, commits = [], {}, set()
    for kind in ("ios", "tvos"):
        fname, commit = find_ipa(folder, kind)
        d = read_ipa(os.path.join(folder, fname), kind)
        info[kind] = d
        commits.add(commit.lower())
    if len(commits) != 1:
        fail("the iOS and tvOS IPAs have different commit ids in their names")
    commit = commits.pop()
    i, t = info["ios"], info["tvos"]
    if (i["version"], i["build"]) != (t["version"], t["build"]):
        fail("the iOS and tvOS IPAs disagree on version/build: %s (%s) vs %s (%s)"
             % (i["version"], i["build"], t["version"], t["build"]))
    log = change_log(folder, i["version"], i["build"], warnings)
    tag = "v%s-%s-%s" % (i["version"], i["build"], commit)
    plan = {"version": i["version"], "build": i["build"], "commit": commit,
            "tag": tag, "title": "Foyer %s (%s)" % (i["version"], i["build"]),
            "date": a.now, "log": log, "folder": os.path.abspath(folder),
            "ios": i, "tvos": t, "warnings": warnings}
    write_json(a.out, plan)
    for w in warnings:
        print(w, file=sys.stderr)


def write_json(path, obj):
    write_text(path, list_text(obj))


def cmd_init(a):
    write_json(a.out, blank())


def cmd_merge(a):
    with open(a.plan, encoding="utf-8") as f:
        plan = json.load(f)
    path = os.path.join(a.dir, LIST)
    data = read_list(path)
    for k, v in blank().items():
        data.setdefault(k, v)
    if not data["apps"]:
        data["apps"] = [
            {"name": name, "bundleIdentifier": "", "developerName": "tweakapps",
             "subtitle": sub, "localizedDescription": desc, "iconURL": ICON,
             "tintColor": TINT, "category": "entertainment", "versions": []}
            for _, name, sub, desc in APPS]
    ident = (plan["version"], plan["build"])
    # A build that one app has already keeps its date in the other.
    date = next((v["date"] for x in data["apps"] for v in x["versions"]
                 if (v["version"], v["buildVersion"]) == ident), plan["date"])
    for app, (kind, _, _, _) in zip(data["apps"], APPS):
        i = plan[kind]
        app["bundleIdentifier"] = i["bundle"]
        if any((v["version"], v["buildVersion"]) == ident for v in app["versions"]):
            continue
        insert_newest_first(app["versions"], {
            "version": i["version"], "buildVersion": i["build"], "date": date,
            "localizedDescription": plan["log"],
            "downloadURL": "https://github.com/%s/releases/download/%s/%s"
                           % (REPO, plan["tag"], i["file"]),
            "size": i["size"], "minOSVersion": i["minos"]}, version_order)
    data["featuredApps"] = [x["bundleIdentifier"] for x in data["apps"]]
    if not any(n.get("identifier") == plan["tag"] for n in data["news"]):
        insert_newest_first(data["news"], {
            "title": plan["title"], "identifier": plan["tag"],
            "caption": "\n".join(plan["log"].split("\n")[:2]), "date": date,
            "tintColor": TINT, "notify": False,
            "appID": data["apps"][0]["bundleIdentifier"]}, news_order)
    readme = read_text(os.path.join(a.dir, README))
    old = {LIST: read_text(path) if os.path.exists(path) else None, README: readme}
    new = {LIST: list_text(data), README: direct_links(readme, data["apps"])}
    for name, text in new.items():
        write_text(os.path.join(a.out_dir, name), text)
        print(name, "ALREADY" if old[name] == text else "ADDED")


def cmd_diff(a):
    old = open(a.old, encoding="utf-8").read().splitlines() if os.path.exists(a.old) else []
    new = open(a.new, encoding="utf-8").read().splitlines()
    for l in difflib.unified_diff(old, new, a.name + " (current)", a.name + " (planned)",
                                  lineterm="", n=1):
        print(l)


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("init"); x.add_argument("--out", required=True)
    x = s.add_parser("plan"); x.add_argument("--folder", required=True)
    x.add_argument("--now", required=True); x.add_argument("--out", required=True)
    x = s.add_parser("merge"); x.add_argument("--plan", required=True)
    x.add_argument("--dir", required=True); x.add_argument("--out-dir", required=True)
    x = s.add_parser("diff"); x.add_argument("--old", required=True)
    x.add_argument("--new", required=True); x.add_argument("--name", required=True)
    a = p.parse_args()
    try:
        {"init": cmd_init, "plan": cmd_plan, "merge": cmd_merge, "diff": cmd_diff}[a.cmd](a)
    except Fail as e:
        print("ERROR: %s" % e, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
