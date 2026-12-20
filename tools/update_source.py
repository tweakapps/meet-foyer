#!/usr/bin/env python3
"""Helper for publish.sh: reads a build folder, plans and merges apps.json.

Standard library only. Subcommands:
  init   --out FILE
  plan   --folder DIR --now ISO --out FILE      (validates; no repo change)
  merge  --plan FILE --json FILE --out FILE     (prints ADDED or ALREADY)
  diff   --old FILE --new FILE
"""
import argparse, difflib, json, os, plistlib, re, sys, zipfile

REPO = "tweakapps/meet-foyer"
RAW = "https://raw.githubusercontent.com/%s/main" % REPO
ICON = RAW + "/icons/foyer.png"
TINT = "#0B0B0C"
MAX_KEEP = 5
FALLBACK_LINES = 12
APPS = [
    ("ios", "Foyer for iPhone", "Your media library on iPhone",
     "Foyer is a calm, simple way to watch your family media library on iPhone."),
    ("tvos", "Foyer for Apple TV", "Your media library on Apple TV",
     "Foyer is a calm, simple way to watch your family media library on Apple TV."),
]
URL_RE = re.compile(
    r"(https?://|www\.|\b[a-z0-9-]+\.(app|com|tv|net|org|io)\b)", re.I)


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
    m = URL_RE.search(text)
    if m:
        fail("the change log contains a web address (%r); remove it and run again"
             % m.group(0))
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
    if i["bundle"] == t["bundle"]:
        warnings.append("WARNING: iOS and tvOS IPAs share the bundle id %s; both app "
                        "entries will use it." % i["bundle"])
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
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def cmd_init(a):
    write_json(a.out, blank())


def cmd_merge(a):
    plan = json.load(open(a.plan, encoding="utf-8"))
    data = json.load(open(a.json, encoding="utf-8")) if os.path.exists(a.json) else blank()
    for k, v in blank().items():
        data.setdefault(k, v)
    base = "https://github.com/%s/releases/download/%s/" % (REPO, plan["tag"])
    changed = False
    for kind, name, sub, desc in APPS:
        i = plan[kind]
        app = next((x for x in data["apps"] if x["name"] == name), None)
        if app is None:
            app = {"name": name, "bundleIdentifier": i["bundle"],
                   "developerName": "tweakapps", "subtitle": sub,
                   "localizedDescription": desc, "iconURL": ICON,
                   "tintColor": TINT, "category": "entertainment", "versions": []}
            data["apps"].append(app)
            changed = True
        if app["bundleIdentifier"] != i["bundle"]:
            app["bundleIdentifier"] = i["bundle"]
            changed = True
        if any(v["version"] == i["version"] and v["buildVersion"] == i["build"]
               for v in app["versions"]):
            continue
        app["versions"].insert(0, {
            "version": i["version"], "buildVersion": i["build"], "date": plan["date"],
            "localizedDescription": plan["log"], "downloadURL": base + i["file"],
            "size": i["size"], "minOSVersion": i["minos"]})
        del app["versions"][MAX_KEEP:]
        changed = True
    data["apps"].sort(key=lambda x: [n for _, n, _, _ in APPS].index(x["name"])
                      if x["name"] in [n for _, n, _, _ in APPS] else 99)
    ios_app = next(x for x in data["apps"] if x["name"] == APPS[0][1])
    data["featuredApps"] = [x["bundleIdentifier"] for x in data["apps"]]
    ident = plan["tag"]
    if not any(n.get("identifier") == ident for n in data["news"]):
        data["news"].insert(0, {
            "title": plan["title"], "identifier": ident,
            "caption": "\n".join(plan["log"].split("\n")[:2]),
            "date": plan["date"], "tintColor": TINT, "notify": False,
            "appID": ios_app["bundleIdentifier"]})
        del data["news"][MAX_KEEP:]
        changed = True
    write_json(a.out, data)
    print("ADDED" if changed else "ALREADY")


def cmd_diff(a):
    old = open(a.old, encoding="utf-8").read().splitlines() if os.path.exists(a.old) else []
    new = open(a.new, encoding="utf-8").read().splitlines()
    for l in difflib.unified_diff(old, new, "apps.json (current)", "apps.json (planned)",
                                  lineterm="", n=1):
        print(l)


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("init"); x.add_argument("--out", required=True)
    x = s.add_parser("plan"); x.add_argument("--folder", required=True)
    x.add_argument("--now", required=True); x.add_argument("--out", required=True)
    x = s.add_parser("merge"); x.add_argument("--plan", required=True)
    x.add_argument("--json", required=True); x.add_argument("--out", required=True)
    x = s.add_parser("diff"); x.add_argument("--old", required=True)
    x.add_argument("--new", required=True)
    a = p.parse_args()
    try:
        {"init": cmd_init, "plan": cmd_plan, "merge": cmd_merge, "diff": cmd_diff}[a.cmd](a)
    except Fail as e:
        print("ERROR: %s" % e, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
