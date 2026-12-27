#!/usr/bin/env python3
"""Helper for publish.sh: reads a build folder, plans and merges the two lists.

apps.json is the iPhone list, apps-tv.json the Apple TV list: a source cannot
hold two apps with the same bundle id.

Standard library only. Subcommands:
  init    --dir DIR                             (two empty lists)
  plan    --folder DIR --now ISO --out FILE     (validates; no repo change)
  merge   --plan FILE --dir REPO --out-dir DIR  (writes both lists and README.md
                                                 to DIR; prints "FILE ADDED" or
                                                 "FILE ALREADY" for each)
  diff    --old FILE --new FILE --name NAME
  convert --dir REPO [--log BUILD=FILE]...      (once: splits an old apps.json
                                                 that holds both apps; FILE is
                                                 the new text of that build)
"""
import argparse, difflib, json, os, plistlib, re, sys, zipfile

REPO = "tweakapps/meet-foyer"
RAW = "https://raw.githubusercontent.com/%s/main" % REPO
ICON = RAW + "/icons/foyer.png"
TINT = "#0B0B0C"
MAX_KEEP = 5
FALLBACK_LINES = 12
LISTS = [("ios", "apps.json", "iPhone"), ("tvos", "apps-tv.json", "Apple TV")]
README = "README.md"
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


def blank(device):
    return {
        "name": "Foyer for %s" % device,
        "subtitle": "Family builds of Foyer for %s" % device,
        "description": "Family builds of Foyer, a simple way to watch your media "
                       "library on %s." % device,
        "iconURL": ICON,
        "tintColor": TINT,
        "website": "https://meetfoyer.app",
        "featuredApps": [],
        "apps": [],
        "news": [],
    }


def read_list(path):
    name = os.path.basename(path)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        ok = isinstance(data, dict) and isinstance(data["apps"], list)
    except (ValueError, KeyError):
        ok = False
    if not ok:
        fail("%s is not valid; nothing was changed" % name)
    return data


def check_list(name, device, data):
    """The rules every list must meet before it is written."""
    ids = [x["bundleIdentifier"] for x in data["apps"]]
    for i in ids:
        if ids.count(i) > 1:
            fail("%s would hold the same bundle id (%s) twice; nothing was changed"
                 % (name, i))
    names = [x["name"] for x in data["apps"]]
    if names != ["Foyer for %s" % device]:
        fail("%s must hold only \"Foyer for %s\", but holds: %s; nothing was changed"
             % (name, device, ", ".join(names) or "no app"))


def caption(log):
    return "\n".join(log.split("\n")[:2])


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


def direct_links(text, ios, tvos):
    """README.md with the block between the markers on the newest build."""
    if text.count(LINKS_START) != 1 or text.count(LINKS_END) != 1 \
            or text.index(LINKS_START) > text.index(LINKS_END):
        fail("README.md needs %s and then %s, once each; nothing was changed"
             % (LINKS_START, LINKS_END))
    tv = {(v["version"], v["buildVersion"]): v for v in tvos["apps"][0]["versions"]}
    for v in ios["apps"][0]["versions"]:
        t = tv.get((v["version"], v["buildVersion"]))
        if t:
            break
    else:
        fail("the two lists have no build in common; nothing was changed")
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
    for _, name, device in LISTS:
        write_json(os.path.join(a.dir, name), blank(device))


def merge_list(data, device, i, plan, date):
    """Adds the planned build to one list, unless it is there already."""
    app = next((x for x in data["apps"] if x["name"] == "Foyer for %s" % device), None)
    if app is None:
        app = {"name": "Foyer for %s" % device, "bundleIdentifier": i["bundle"],
               "developerName": "tweakapps",
               "subtitle": "Your media library on %s" % device,
               "localizedDescription": "Foyer is a calm, simple way to watch your "
                                       "family media library on %s." % device,
               "iconURL": ICON, "tintColor": TINT, "category": "entertainment",
               "versions": []}
        data["apps"].append(app)
    app["bundleIdentifier"] = i["bundle"]
    if not any(v["version"] == i["version"] and v["buildVersion"] == i["build"]
               for v in app["versions"]):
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
            "caption": caption(plan["log"]), "date": date, "tintColor": TINT,
            "notify": False, "appID": app["bundleIdentifier"]}, news_order)


def cmd_merge(a):
    with open(a.plan, encoding="utf-8") as f:
        plan = json.load(f)
    old, new = {}, {}
    for kind, name, device in LISTS:
        path = os.path.join(a.dir, name)
        if os.path.exists(path):
            new[kind] = read_list(path)
            old[name] = read_text(path)
        else:
            new[kind] = blank(device)
        for k, v in blank(device).items():
            new[kind].setdefault(k, v)
    # A build that one list has already keeps its date in the other.
    date = next((v["date"] for d in new.values() for x in d["apps"] for v in x["versions"]
                 if (v["version"], v["buildVersion"]) == (plan["version"], plan["build"])),
                plan["date"])
    out = {}
    for kind, name, device in LISTS:
        merge_list(new[kind], device, plan[kind], plan, date)
        check_list(name, device, new[kind])
        out[name] = list_text(new[kind])
    old[README] = read_text(os.path.join(a.dir, README))
    out[README] = direct_links(old[README], new["ios"], new["tvos"])
    for name, text in out.items():
        write_text(os.path.join(a.out_dir, name), text)
        print(name, "ALREADY" if old.get(name) == text else "ADDED")


def cmd_convert(a):
    src = read_list(os.path.join(a.dir, LISTS[0][1]))
    if len(src["apps"]) != len(LISTS):
        fail("apps.json does not hold both apps: it is already converted")
    if os.path.exists(os.path.join(a.dir, LISTS[1][1])):
        fail("%s is there already; nothing was changed" % LISTS[1][1])
    logs = {}
    for item in a.log:
        build, _, path = item.partition("=")
        logs[build] = read_text(path).rstrip("\n")
        check_words(logs[build])
    new, used = {}, set()
    for kind, name, device in LISTS:
        data = dict(src, **{k: blank(device)[k] for k in ("name", "subtitle", "description")})
        data["apps"] = [x for x in src["apps"] if x["name"] == "Foyer for %s" % device]
        check_list(name, device, data)
        app = data["apps"][0]
        data["featuredApps"] = [app["bundleIdentifier"]]
        data["news"] = [dict(n, appID=app["bundleIdentifier"]) for n in src["news"]]
        for v in app["versions"]:
            log = logs.get(v["buildVersion"])
            if log is None:
                continue
            title = "Foyer %s (%s)" % (v["version"], v["buildVersion"])
            if log.split("\n")[0] != title:
                fail("the new text of build %s must start with %r" % (v["buildVersion"], title))
            v["localizedDescription"] = log
            used.add(v["buildVersion"])
            for n in data["news"]:
                if n["title"] == title:
                    n["caption"] = caption(log)
        new[kind] = data
    if set(logs) - used:
        fail("no such build in apps.json: %s" % ", ".join(sorted(set(logs) - used)))
    out = {name: list_text(new[kind]) for kind, name, _ in LISTS}
    out[README] = direct_links(read_text(os.path.join(a.dir, README)), new["ios"], new["tvos"])
    for name, text in out.items():
        write_text(os.path.join(a.dir, name + ".new"), text)
    for name in out:
        os.replace(os.path.join(a.dir, name + ".new"), os.path.join(a.dir, name))
        print("wrote", name)


def cmd_diff(a):
    old = open(a.old, encoding="utf-8").read().splitlines() if os.path.exists(a.old) else []
    new = open(a.new, encoding="utf-8").read().splitlines()
    for l in difflib.unified_diff(old, new, a.name + " (current)", a.name + " (planned)",
                                  lineterm="", n=1):
        print(l)


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("init"); x.add_argument("--dir", required=True)
    x = s.add_parser("plan"); x.add_argument("--folder", required=True)
    x.add_argument("--now", required=True); x.add_argument("--out", required=True)
    x = s.add_parser("merge"); x.add_argument("--plan", required=True)
    x.add_argument("--dir", required=True); x.add_argument("--out-dir", required=True)
    x = s.add_parser("diff"); x.add_argument("--old", required=True)
    x.add_argument("--new", required=True); x.add_argument("--name", required=True)
    x = s.add_parser("convert"); x.add_argument("--dir", required=True)
    x.add_argument("--log", action="append", default=[])
    a = p.parse_args()
    try:
        {"init": cmd_init, "plan": cmd_plan, "merge": cmd_merge, "diff": cmd_diff,
         "convert": cmd_convert}[a.cmd](a)
    except Fail as e:
        print("ERROR: %s" % e, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
