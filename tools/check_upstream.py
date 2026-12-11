#!/usr/bin/env python3
"""Check what the theme's CSS targets against Firefox builds.

Every ID, class, element name, ::part() and var(--x) the theme uses is looked
up in the build's omni.ja (all of Firefox's own markup, CSS and JS). A name
that appears nowhere in a build was almost certainly removed or renamed
upstream, so the rules using it are now dead.

    tools/check_upstream.py                    # every build in .firefox/
    tools/check_upstream.py release nightly    # selected builds
    tools/check_upstream.py --json out/upstream.json

Exits 1 if a name exists in some checked builds but not others (an upstream
change: usually Nightly/Beta renaming something the theme styles), or the theme
has a broken @import. Names gone from every build are listed as dead rules. Names listed in tests/upstream-allowlist.txt
are reported but do not fail the check.
No Firefox needs to be running: only the unpacked builds (tools/fetch-firefox.sh).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from theme_css import ROOT, load_theme  # noqa: E402

FIREFOX_DIR = ROOT / ".firefox"
ALLOWLIST = ROOT / "tests" / "upstream-allowlist.txt"
TEXT_EXT = (".css", ".js", ".mjs", ".xhtml", ".html", ".xml", ".inc", ".ftl", ".json")
CACHE = ROOT / "out" / "cache"

# Names that are not Firefox-specific: always present, never worth checking.
SKIP_TAGS = {"html", "body", "div", "span", "img", "image", "label", "input", "button", "a", "p"}


def firefox_version(build: Path) -> str:
    ini = build / "application.ini"
    if ini.exists():
        m = re.search(r"^Version=(.+)$", ini.read_text(), re.M)
        if m:
            return m.group(1).strip()
    return "?"


def version_key(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", v)[:3]]
    pre = 0 if re.search(r"[ab]\d", v) else 1   # 164.0a1 < 164.0
    return (*nums, *[0] * (3 - len(nums)), pre)


def build_tokens(build: Path) -> set[str]:
    """Every identifier-like token in the build's chrome files (cached per version)."""
    ver = firefox_version(build)
    cache = CACHE / f"tokens-{ver}.txt"
    if cache.exists():
        return set(cache.read_text().split("\n"))
    tokens: set[str] = set()
    with tempfile.TemporaryDirectory() as tmp:
        for i, ja in enumerate([build / "omni.ja", build / "browser" / "omni.ja"]):
            if not ja.exists():
                continue
            out = Path(tmp) / str(i)
            # omni.ja is an "optimized" jar: unzip warns but extracts it fine (rc 1/2).
            subprocess.run(["unzip", "-qq", "-o", str(ja), "-d", str(out)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for f in out.rglob("*"):
                if f.is_file() and f.suffix in TEXT_EXT:
                    tokens.update(re.findall(r"[\w-]+", f.read_text("utf-8", "replace")))
    if not tokens:
        sys.exit(f"could not read any omni.ja in {build} (is `unzip` installed?)")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("\n".join(sorted(tokens)))
    return tokens


def load_allowlist() -> dict[str, str]:
    out = {}
    if ALLOWLIST.exists():
        for ln in ALLOWLIST.read_text().splitlines():
            ln = ln.split("#", 1)
            name, why = ln[0].strip(), (ln[1].strip() if len(ln) > 1 else "")
            if name:
                out[name] = why
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("builds", nargs="*", help="names under .firefox/ or paths (default: all)")
    ap.add_argument("--json", type=Path, help="also write results as JSON")
    args = ap.parse_args()

    if not shutil.which("unzip"):
        sys.exit("needs `unzip`")
    names = args.builds
    if not names and FIREFOX_DIR.exists():
        names = sorted(p.name for p in FIREFOX_DIR.iterdir() if (p / "firefox").exists())
    if not names:
        sys.exit("no Firefox builds: run tools/fetch-firefox.sh first")
    builds = {n: (Path(n) if "/" in n else FIREFOX_DIR / n) for n in names}

    sheets, missing_imports, unused = load_theme()
    allow = load_allowlist()

    # name -> list of "file:line  selector"
    uses: dict[tuple[str, str], list[str]] = defaultdict(list)
    defined_vars = set().union(*(s.vars_defined for s in sheets))
    # var(--x, fallback): optional knobs (e.g. MrOtherGuy's --uc-*), fine if absent.
    defined_vars |= set().union(*(s.vars_with_fallback for s in sheets))
    for s in sheets:
        for r in s.rules:
            where = f"{r.file}:{r.line}  {r.selector}"
            for kind, names_ in (("id", r.ids), ("class", r.classes), ("element", r.tags - SKIP_TAGS),
                                 ("part", r.parts)):
                for n in names_:
                    uses[(kind, n)].append(where)
        for v, lines in s.vars_used.items():
            if v not in defined_vars:   # the theme's own variables are fine
                for ln in lines:
                    uses[("var", v)].append(f"{s.path.relative_to(ROOT)}:{ln}")

    versions = {n: firefox_version(p) for n, p in builds.items()}
    builds = dict(sorted(builds.items(), key=lambda kv: version_key(versions[kv[0]])))  # oldest first
    present = {n: build_tokens(p) for n, p in builds.items()}
    results = []
    for (kind, name), where in sorted(uses.items()):
        missing_in = [b for b in builds if name not in present[b]]
        if missing_in:
            results.append({"kind": kind, "name": name, "missing_in": missing_in,
                            "allowlisted": name in allow, "note": allow.get(name, ""), "used_at": where})

    problems = [(str(s.path.relative_to(ROOT)), ln, msg) for s in sheets for ln, msg in s.problems]

    # ---- report ---------------------------------------------------------
    print("Firefox builds: " + ", ".join(f"{n} {versions[n]}" for n in builds))
    print(f"Theme: {len(sheets)} stylesheets, {sum(len(s.rules) for s in sheets)} selectors, "
          f"{len(uses)} distinct names checked\n")
    fail = False
    if missing_imports:
        print("BROKEN @import (Firefox silently skips these):")
        for f, ln, t in missing_imports:
            known = f"import:{t}" in allow
            fail |= not known
            note = f"  (allowlisted: {allow[f'import:{t}']})" if known else ""
            print(f"  {f}:{ln}  @import \"{t}\"  -> file not found{note}")
        print()
    if problems:
        print("INVALID CSS (Firefox drops these declarations):")
        for f, ln, msg in problems:
            print(f"  {f}:{ln}  {msg}")
        print()
    def show(rs):
        for r in rs:
            print(f"  {r['kind']} {r['name']!r}  missing in: {', '.join(f'{b} {versions[b]}' for b in r['missing_in'])}")
            for w in r["used_at"][:6]:
                print(f"      {w}")
            if len(r["used_at"]) > 6:
                print(f"      ... and {len(r['used_at']) - 6} more")
        print()

    hard = [r for r in results if not r["allowlisted"]]
    newest = list(builds)[-1]
    dead = [r for r in hard if len(r["missing_in"]) == len(builds)]
    removed = [r for r in hard if r not in dead and newest in r["missing_in"]]
    added = [r for r in hard if r not in dead and r not in removed]
    if removed:
        fail = True
        print(f"REMOVED/RENAMED UPSTREAM: exists in older builds, gone by {newest} {versions[newest]} (fix these)")
        show(removed)
    if added:
        print("NEWER-ONLY: only exists in newer builds (theme already styles new UI; fine)")
        show(added)
    if dead:
        print("DEAD RULES: gone from every checked build (cleanup candidates; not a failure)")
        show(dead)
    soft = [r for r in results if r["allowlisted"]]
    if soft:
        print("Allowlisted (expected to be missing):")
        for r in soft:
            print(f"  {r['kind']} {r['name']!r}  ({', '.join(r['missing_in'])})  {r['note']}")
        print()
    if unused:
        print("Not imported by userChrome.css (inactive): " + ", ".join(unused) + "\n")
    print("FAIL" if fail else "OK")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({
            "builds": versions, "missing_imports": missing_imports, "invalid_css": problems,
            "missing_upstream": results, "unused_files": unused}, indent=2))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
