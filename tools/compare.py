#!/usr/bin/env python3
"""Compare two sets of screenshots from tools/snap.py.

    tools/compare.py baseline release   # committed baseline vs a fresh Release run
    tools/compare.py release nightly    # what the next Firefox versions will break
    tools/compare.py before after       # any two folders under out/screens/ (or paths)

"baseline" means tests/baseline/. For each state that differs it writes
out/diff/<a>-vs-<b>/<state>.png: A | B | changed pixels in red, so a person or
an AI can look at only what changed. Exits 1 if any state differs.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCREENS = ROOT / "out" / "screens"
BASELINE = ROOT / "tests" / "baseline"


def resolve(name: str) -> Path:
    if name == "baseline":
        return BASELINE
    p = Path(name)
    return p if p.is_dir() and ("/" in name or not (SCREENS / name).is_dir()) else SCREENS / name


def label(d: Path) -> str:
    r = d / "result.json"
    if r.exists():
        j = json.loads(r.read_text())
        return f"{j.get('build', d.name)} {j.get('version', '')}".strip()
    return d.name


def changed_pixels(a: Path, b: Path, fuzz: str) -> int:
    # compare prints the count on stderr; exit code 1 just means "different".
    p = subprocess.run(["compare", "-metric", "AE", "-fuzz", fuzz, str(a), str(b), "null:"],
                       capture_output=True, text=True)
    try:
        return int(float(p.stderr.split()[0]))
    except (ValueError, IndexError):
        return -1   # different sizes etc.


def changed_box(a: Path, b: Path, fuzz: str) -> str:
    """Bounding box of the changed pixels as WxH+X+Y, to say *where* without an image."""
    p = subprocess.run(
        ["convert", str(a), str(b), "-compose", "difference", "-composite", "-fuzz", fuzz,
         "-fill", "black", "-opaque", "black", "-threshold", "0", "-trim", "-format", "%wx%h%O", "info:"],
        capture_output=True, text=True)
    return p.stdout.strip().replace("+-", "-") or "?"


def diff_image(a: Path, b: Path, out: Path, la: str, lb: str, fuzz: str):
    tmp = out.with_suffix(".mask.png")
    subprocess.run(["compare", "-fuzz", fuzz, "-highlight-color", "red", "-lowlight-color", "white",
                    str(a), str(b), str(tmp)], capture_output=True)
    cmd = ["montage", "-font", "DejaVu-Sans", "-label", la, str(a), "-label", lb, str(b), "-label", "changed pixels", str(tmp),
           "-tile", "3x", "-geometry", "+4+4", "-pointsize", "16", "-background", "#ccc", str(out)]
    subprocess.run(cmd, capture_output=True)
    tmp.unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--fuzz", default="2%", help="per-pixel colour tolerance (default 2%%)")
    ap.add_argument("--threshold", type=int, default=0, help="changed pixels to ignore per state")
    args = ap.parse_args()
    if not shutil.which("compare"):
        sys.exit("needs ImageMagick (compare, montage)")

    a, b = resolve(args.a), resolve(args.b)
    for d in (a, b):
        if not d.is_dir():
            sys.exit(f"no screenshots at {d}")
    la, lb = label(a), label(b)
    out = ROOT / "out" / "diff" / f"{args.a}-vs-{args.b}".replace("/", "_")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    states = sorted({p.stem for p in a.glob("*.png")} | {p.stem for p in b.glob("*.png")} - {"contact-sheet"})
    states = [s for s in states if s != "contact-sheet"]
    print(f"{la}  vs  {lb}")
    rows, differs = [], False
    for s in states:
        pa, pb = a / f"{s}.png", b / f"{s}.png"
        if not pa.exists() or not pb.exists():
            rows.append((s, None, f"missing in {la if not pa.exists() else lb}"))
            differs = True
            continue
        n = changed_pixels(pa, pb, args.fuzz)
        if n == -1 or n > args.threshold:
            differs = True
            diff_image(pa, pb, out / f"{s}.png", la, lb, args.fuzz)
            box = changed_box(pa, pb, args.fuzz) if n != -1 else "?"
            rows.append((s, n, f"area {box:<18} out/diff/{out.name}/{s}.png"))
        else:
            rows.append((s, n, "same"))
    for s, n, note in sorted(rows, key=lambda r: -(r[1] or 0)):
        print(f"  {s:18} {'' if n is None else ('size differs' if n == -1 else f'{n:>7} px')}  {note}")
    print("DIFFERENT" if differs else "SAME")
    return 1 if differs else 0


if __name__ == "__main__":
    sys.exit(main())
