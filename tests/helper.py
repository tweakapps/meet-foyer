#!/usr/bin/env python3
"""Test helpers: fixture builds and shape checks. Standard library only.

  helper.py mkbuild DIR [--commit C] [--version V] [--build B] [--minos M]
                        [--whats-new TEXT|--no-whats-new|--text-file F]
                        [--bad ios|tvos] [--missing ios|tvos] [--same-bundle]
  helper.py shape APPS_JSON SHAPE_JSON
  helper.py get APPS_JSON EXPR            (python expression on variable d)
  helper.py edit APPS_JSON STATEMENT      (python statement on variable d)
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
    e = sp.add_parser("edit"); e.add_argument("json"); e.add_argument("statement")
    a = p.parse_args()
    if a.cmd == "mkbuild":
        mkbuild(a)
    elif a.cmd == "edit":
        d = json.load(open(a.json))
        exec(a.statement, {"d": d})
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
            f.write("\n")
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
