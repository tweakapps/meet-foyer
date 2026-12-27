#!/usr/bin/env python3
"""Test helpers: fixture builds and shape checks. Standard library only.

  helper.py mkbuild DIR [--commit C] [--version V] [--build B] [--minos M]
                        [--whats-new TEXT|--no-whats-new|--text-file F]
                        [--bad ios|tvos] [--missing ios|tvos] [--same-bundle]
  helper.py shape APPS_JSON SHAPE_JSON
  helper.py get APPS_JSON EXPR            (python expression on variable d)
  helper.py dupapp APPS_JSON              (adds the list's app a second time)
  helper.py dropbuild APPS_JSON BUILD     (forgets one build and its news)
  helper.py mkcombined APPS_JSON          (an old list with both apps in it)
  helper.py converted OLD IOS TV BUILD    (compares; BUILD's text may differ)
"""
import argparse, json, os, plistlib, sys, zipfile

DEFAULT_MD = ("## Build 6: what to notice\nFirst line.\n\n## Other\nline two\n"
              + "".join("extra %d\n" % i for i in range(20)))


def mk_ipa(path, bundle, version, build, minos):
    plist = {"CFBundleIdentifier": bundle, "CFBundleShortVersionString": version,
             "CFBundleVersion": build, "MinimumOSVersion": minos,
             "CFBundleDisplayName": "Foyer"}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Payload/Foyer.app/Info.plist", plistlib.dumps(plist))
        z.writestr("Payload/Foyer.app/Foyer", b"x" * 1000)


def mkbuild(a):
    os.makedirs(a.dir, exist_ok=True)
    for kind, bundle in (("ios", "com.example.foyer"),
                         ("tvos", "com.example.foyer" if a.same_bundle else "com.example.foyer.tv")):
        p = os.path.join(a.dir, "Foyer-%s-%s.ipa" % (kind, a.commit))
        if a.missing == kind:
            continue
        if a.bad == kind:
            open(p, "wb").write(b"not a zip file")
        else:
            mk_ipa(p, bundle, a.version, a.build, a.minos)
    # a decoy that must never be matched
    open(os.path.join(a.dir, "Foyer-tvos-%s.ipa.zip" % a.commit), "wb").write(b"decoy")
    if a.text_file:
        md = open(a.text_file).read()
    elif a.no_whats_new:
        md = DEFAULT_MD
    else:
        md = ("## Build notes\nignore me\n\n## What's new\n- Faster start\n\n"
              "- Fixed the Back button\n- Better subtitles\n\n## Later\nnot this\n")
        if a.whats_new:
            md = "## What's new\n" + a.whats_new.replace("\\n", "\n") + "\n\n## Later\nnot this\n"
    open(os.path.join(a.dir, "WHAT-TO-NOTICE.md"), "w").write(md)


def save(path, d):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)
        f.write("\n")


def dupapp(path):
    d = json.load(open(path))
    d["apps"].append(dict(d["apps"][0], name="Foyer again"))
    save(path, d)


def dropbuild(path, build):
    d = json.load(open(path))
    app = d["apps"][0]
    app["versions"] = [v for v in app["versions"] if v["buildVersion"] != build]
    d["news"] = [n for n in d["news"] if "(%s)" % build not in n["title"]]
    save(path, d)


def mkcombined(path):
    def text(b):
        return "Foyer 1.1 (%s)\n- line one of %s\n- line two" % (b, b)

    def app(name, kind):
        return {"name": name, "bundleIdentifier": "com.example.foyer",
                "developerName": "x", "subtitle": "s", "localizedDescription": name,
                "iconURL": "i", "tintColor": "#0B0B0C", "category": "entertainment",
                "versions": [{"version": "1.1", "buildVersion": b, "date": "2026-12-2" + b,
                              "localizedDescription": text(b),
                              "downloadURL": "https://example.invalid/%s/%s.ipa" % (b, kind),
                              "size": int(b) * 100 + len(kind), "minOSVersion": "26.0"}
                             for b in ("7", "6", "5")]}
    save(path, {"name": "Foyer", "subtitle": "both", "description": "both", "iconURL": "i",
                "tintColor": "#0B0B0C", "website": "https://meetfoyer.app",
                "featuredApps": ["com.example.foyer"] * 2,
                "apps": [app("Foyer for iPhone", "ios"), app("Foyer for Apple TV", "tvos")],
                "news": [{"title": "Foyer 1.1 (%s)" % b, "identifier": "v1.1-%s-abc1234" % b,
                          "caption": "\n".join(text(b).split("\n")[:2]),
                          "date": "2026-12-2" + b, "tintColor": "#0B0B0C", "notify": False,
                          "appID": "com.example.foyer"} for b in ("7", "6", "5")]})


def converted(old, ios, tv, build):
    """The two lists hold exactly what the old one held, but for BUILD's text."""
    old, new = json.load(open(old)), [json.load(open(ios)), json.load(open(tv))]

    def strip(o):
        o = json.loads(json.dumps(o))
        for v in o.get("versions", []):
            if v["buildVersion"] == build:
                v["localizedDescription"] = ""
        if "(%s)" % build in o.get("title", ""):
            o["caption"] = ""
        return o
    for n, d in enumerate(new):
        assert [strip(a) for a in d["apps"]] == [strip(old["apps"][n])], "app"
        assert [strip(x) for x in d["news"]] == [strip(x) for x in old["news"]], "news"
        assert d["featuredApps"] == [old["apps"][n]["bundleIdentifier"]], "featuredApps"


def types(o):
    if isinstance(o, bool):
        return "boolean"
    if isinstance(o, int):
        return "integer"
    if isinstance(o, str):
        return "string"
    return None


def check(o, s, path, errs):
    if isinstance(s, dict):
        if not isinstance(o, dict):
            errs.append("%s: expected object" % path); return
        if set(o) != set(s):
            errs.append("%s: keys differ: %s" % (path, sorted(set(o) ^ set(s))))
        for k in set(o) & set(s):
            check(o[k], s[k], path + "." + k, errs)
    elif isinstance(s, list):
        if not isinstance(o, list):
            errs.append("%s: expected list" % path); return
        if s:
            for n, item in enumerate(o):
                check(item, s[0], "%s[%d]" % (path, n), errs)
    elif types(o) != s:
        errs.append("%s: expected %s, got %r" % (path, s, o))


def main():
    p = argparse.ArgumentParser()
    sp = p.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("mkbuild")
    m.add_argument("dir")
    m.add_argument("--commit", default="abc1234")
    m.add_argument("--version", default="1.1")
    m.add_argument("--build", default="6")
    m.add_argument("--minos", default="26.0")
    m.add_argument("--whats-new")
    m.add_argument("--no-whats-new", action="store_true")
    m.add_argument("--text-file")
    m.add_argument("--bad")
    m.add_argument("--missing")
    m.add_argument("--same-bundle", action="store_true")
    s = sp.add_parser("shape"); s.add_argument("json"); s.add_argument("shape")
    g = sp.add_parser("get"); g.add_argument("json"); g.add_argument("expr")
    x = sp.add_parser("dupapp"); x.add_argument("json")
    x = sp.add_parser("dropbuild"); x.add_argument("json"); x.add_argument("build")
    x = sp.add_parser("mkcombined"); x.add_argument("json")
    x = sp.add_parser("converted")
    for n in ("old", "ios", "tv", "build"):
        x.add_argument(n)
    a = p.parse_args()
    if a.cmd == "mkbuild":
        mkbuild(a)
    elif a.cmd == "dupapp":
        dupapp(a.json)
    elif a.cmd == "dropbuild":
        dropbuild(a.json, a.build)
    elif a.cmd == "mkcombined":
        mkcombined(a.json)
    elif a.cmd == "converted":
        converted(a.old, a.ios, a.tv, a.build)
    elif a.cmd == "shape":
        errs = []
        check(json.load(open(a.json)), json.load(open(a.shape)), "$", errs)
        for e in errs:
            print(e)
        sys.exit(1 if errs else 0)
    else:
        d = json.load(open(a.json))
        print(eval(a.expr, {"d": d}))


if __name__ == "__main__":
    main()
