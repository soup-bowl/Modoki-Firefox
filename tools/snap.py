#!/usr/bin/env python3
"""Screenshot the themed Firefox UI in a fixed set of states.

    tools/snap.py release                 # -> out/screens/release/<state>.png
    tools/snap.py esr nightly             # several builds
    tools/snap.py release --states tabs,app-menu
    tools/snap.py release --no-theme      # stock Firefox, to see what is unthemed
    tools/snap.py --list                  # list the states
    tools/snap.py release --update-baseline   # accept current look as tests/baseline/

Runs headed in its own Xvfb (MODOKI_USE_DISPLAY=1 to use your screen), because
Firefox's own --screenshot cannot capture the browser UI. Also writes
contact-sheet.png (all states in one image) and result.json (version, errors).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from marionette import ROOT, THEME, Firefox  # noqa: E402

OUT = ROOT / "out" / "screens"
SCREEN = (1024, 700)

# Test pages come from a local server on a fixed port, so URLs (and so the
# address bar) are identical on every run. The profile has no other network.
PAGE_PORT = int(os.environ.get("MODOKI_PAGE_PORT", "47380"))
FAVICON = (b"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'>"
           b"<rect width='16' height='16' rx='3' fill='#2a6'/></svg>")


def page(slug, title, color="#fff"):
    return slug, (f"<!doctype html><meta charset=utf-8><title>{title}</title>"
                  f"<link rel=icon href=/favicon.svg>"
                  f"<body style='background:{color};font:14px sans-serif'><h1>{title}</h1>"
                  f"<p><a href='/link-target'>a link</a></p>").encode()


PAGES = dict([
    page("welcome", "Welcome to Modoki"),
    page("second", "Second tab — selected", "#f6f6ee"),
    page("long", "A third tab with a much longer title that should be cut off"),
    page("fourth", "Fourth"),
])


def url(slug):
    return f"http://127.0.0.1:{PAGE_PORT}/{slug}"


def start_page_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            slug = self.path.strip("/")
            body, ctype = (FAVICON, "image/svg+xml") if slug == "favicon.svg" else \
                (PAGES.get(slug, b"<!doctype html><title>404</title>404"), "text/html; charset=utf-8")
            self.send_response(200 if slug in PAGES or slug == "favicon.svg" else 404)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", PAGE_PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---------------------------------------------------------------------------
# States. Each takes the Firefox driver, sets the UI up, and may return an
# undo function (ff -> None) that puts the UI back for the next state. They
# run in this order in one browser session.
# ---------------------------------------------------------------------------
STATES = {}


def state(name, doc):
    def deco(fn):
        STATES[name] = (fn, doc)
        return fn
    return deco


def undo_js(script):
    """An undo function that runs JS in the browser UI (promises are awaited)."""
    return lambda ff: ff.js(script)


def open_popup(ff, popup, open_js, extra_ms=300):
    """Run open_js and wait until `popup` (a selector) has fired popupshown,
    then a little longer for lazily loaded images. Fixed sleeps were too short
    on slow CI machines and left half-drawn panels in the screenshots."""
    # open_js is spliced in (not eval'd): the browser window's CSP blocks eval.
    ff.js("""
      const [sel, extra] = arguments;
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('popup never shown: ' + sel)), 10000);
        document.addEventListener('popupshown', e => {
          if (!e.target.matches(sel)) return;
          clearTimeout(timer);
          setTimeout(resolve, extra);
        }, {capture: true});
        """ + open_js + """
      });
    """, popup, extra_ms)


def move_mouse(ff, x, y):
    ff.send("WebDriver:PerformActions", {"actions": [{
        "type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"},
        "actions": [{"type": "pointerMove", "x": int(x), "y": int(y), "origin": "viewport", "duration": 0}]}]})


def hover(ff, selector):
    """Move the mouse over an element so :hover styles apply."""
    r = ff.js("""
      const el = document.querySelector(arguments[0]);
      if (!el) throw new Error('no element ' + arguments[0]);
      const r = el.getBoundingClientRect();
      return [r.x + r.width / 2, r.y + r.height / 2];
    """, selector)
    move_mouse(ff, *r)


def unhover(ff):
    move_mouse(ff, SCREEN[0] - 5, SCREEN[1] - 5)
    ff.send("WebDriver:ReleaseActions")


@state("default", "One blank tab, nothing focused")
def s_default(ff):
    pass


@state("tabs", "Several loaded tabs with favicons, second selected, last one hovered")
def s_tabs(ff):
    ff.js("""
      const urls = arguments[0];
      gBrowser.loadURI(Services.io.newURI(urls[0]), {triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()});
      for (const u of urls.slice(1))
        gBrowser.addTab(u, {triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal()});
      gBrowser.selectedTab = gBrowser.tabs[1];
      return new Promise(r => setTimeout(r, 800));
    """, [url("welcome"), url("second"), url("long"), url("fourth")])
    hover(ff, ".tabbrowser-tab:last-of-type")
    return unhover


@state("urlbar-typed", "Address bar focused with text typed and the results dropdown open")
def s_urlbar(ff):
    ff.js("""
      gURLBar.focus();
      gURLBar.search('modoki');
      return new Promise(r => setTimeout(r, 800));
    """)
    return undo_js("gURLBar.view.close(); gURLBar.handleRevert(); gBrowser.selectedBrowser.focus();")


@state("menubar-file", "File menu open from the menu bar")
def s_menu(ff):
    open_popup(ff, "#menu_FilePopup", "document.getElementById('file-menu').open = true;")
    return undo_js("document.getElementById('file-menu').open = false;")


@state("app-menu", "The ☰ application menu panel")
def s_appmenu(ff):
    open_popup(ff, "#appMenu-popup", "PanelUI.show();", extra_ms=600)
    return undo_js("PanelUI.hide();")


@state("toolbar-context", "Right-click menu on the navigation toolbar")
def s_ctx(ff):
    open_popup(ff, "#toolbar-context-menu", """
      const m = document.getElementById('toolbar-context-menu');
      const nb = document.getElementById('nav-bar').getBoundingClientRect();
      m.openPopupAtScreen(window.mozInnerScreenX + 300, window.mozInnerScreenY + nb.bottom - 5, true);
    """)
    return undo_js("document.getElementById('toolbar-context-menu').hidePopup();")


@state("bookmarks", "Bookmarks toolbar with items and a folder, folder open")
def s_bookmarks(ff):
    ff.js("""
      const {PlacesUtils} = ChromeUtils.importESModule('resource://gre/modules/PlacesUtils.sys.mjs');
      const parentGuid = PlacesUtils.bookmarks.toolbarGuid;
      return (async () => {
        for (const [title, url] of [['Netscape', 'https://example.com/netscape'],
                                    ['Mozilla', 'https://example.com/mozilla'],
                                    ['SeaMonkey', 'https://example.com/seamonkey']])
          await PlacesUtils.bookmarks.insert({parentGuid, title, url});
        const f = await PlacesUtils.bookmarks.insert({parentGuid, title: 'Old Web',
                                                      type: PlacesUtils.bookmarks.TYPE_FOLDER});
        await PlacesUtils.bookmarks.insert({parentGuid: f.guid, title: 'Modoki', url: 'https://example.com/m'});
        await new Promise(r => setTimeout(r, 800));
        const folder = [...document.querySelectorAll('#PlacesToolbarItems > toolbarbutton[type=menu]')].pop();
        if (folder) folder.open = true;
        await new Promise(r => setTimeout(r, 600));
      })();
    """)
    return undo_js("""[...document.querySelectorAll('#PlacesToolbarItems > toolbarbutton[type=menu]')]
              .forEach(b => b.open = false);""")


@state("status-link", "Status panel showing a hovered link URL")
def s_status(ff):
    ff.js("""
      XULBrowserWindow.setOverLink(arguments[0]);
      return new Promise(r => setTimeout(r, 600));
    """, url("a/long/link/target.html"))
    return undo_js("XULBrowserWindow.setOverLink('');")


@state("findbar", "Find-in-page bar open with a search term")
def s_find(ff):
    ff.js("""
      return gBrowser.getFindBar().then(fb => {
        fb.open();
        fb._findField.value = 'modoki';
        return new Promise(r => setTimeout(r, 500));
      });
    """)
    return undo_js("return gBrowser.getFindBar().then(fb => fb.close(true));")


@state("toolbar-hover", "Mouse over the Reload button")
def s_hover(ff):
    hover(ff, "#reload-button")
    return unhover


@state("customize", "Customize toolbar mode")
def s_customize(ff):
    ff.js("""
      return new Promise(r => {
        window.addEventListener('customizationready', () => setTimeout(r, 500), {once: true});
        gCustomizeMode.enter();
      });
    """)
    return undo_js("""return new Promise(r => {
        window.addEventListener('aftercustomization', () => setTimeout(r, 300), {once: true});
        gCustomizeMode.exit();
      });""")


def run_build(name: str, binary: Path, states: list[str], theme: Path | None, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()
    result = {"build": name, "theme": str(theme) if theme else None, "states": {}}
    with Firefox(binary, *SCREEN, theme=theme) as ff:
        result["version"] = ff.version()
        print(f"📸 {name} {result['version']}{'' if theme else ' (no theme)'} -> {os.path.relpath(out, ROOT)}",
              file=sys.stderr)
        ff.settle()
        for st in states:
            fn, _doc = STATES[st]
            t = time.time()
            try:
                undo = fn(ff)
                ff.settle()
                ff.screenshot_screen(out / f"{st}.png")
                result["states"][st] = {"ok": True}
            except Exception as e:  # keep going: a broken state is a finding, not a crash
                result["states"][st] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                traceback.print_exc()
                undo = None
            try:
                if undo:
                    undo(ff)
                ff.settle()
            except Exception as e:
                result["states"][st]["undo_error"] = str(e)
            result["states"][st]["seconds"] = round(time.time() - t, 2)
            print(f"   {'✓' if result['states'][st]['ok'] else '✗'} {st}", file=sys.stderr)
    contact_sheet(out, states)
    (out / "result.json").write_text(json.dumps(result, indent=2))
    return result


def contact_sheet(out: Path, states: list[str]):
    """All states in one labelled image: cheap to review at a glance."""
    shots = [out / f"{s}.png" for s in states if (out / f"{s}.png").exists()]
    if shots and shutil.which("montage"):
        subprocess.run(["montage", "-font", "DejaVu-Sans", "-label", "%t", "-pointsize", "14", *map(str, shots),
                        "-tile", "3x", "-geometry", "512x350+6+6", "-background", "#ccc",
                        str(out / "contact-sheet.png")], check=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("builds", nargs="*", default=["release"], help="names under .firefox/ or paths")
    ap.add_argument("--states", help="comma-separated subset (default: all)")
    ap.add_argument("--no-theme", action="store_true", help="stock Firefox, for comparison")
    ap.add_argument("--theme-dir", type=Path, default=THEME,
                    help="chrome folder to use (default IE6/chrome), e.g. from another commit")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--update-baseline", action="store_true",
                    help="copy the (single) build's screenshots to tests/baseline/")
    args = ap.parse_args()

    if args.list:
        for k, (_, doc) in STATES.items():
            print(f"{k:18} {doc}")
        return 0

    # Always use a private Xvfb (even inside a desktop session, e.g. the
    # devcontainer) so other windows can't end up in the screenshots.
    # MODOKI_USE_DISPLAY=1 uses the current $DISPLAY instead, to watch it run.
    if not os.environ.get("MODOKI_IN_XVFB") and os.environ.get("MODOKI_USE_DISPLAY") != "1":
        if not shutil.which("xvfb-run"):
            sys.exit("needs xvfb-run (apt install xvfb), or set MODOKI_USE_DISPLAY=1")
        os.environ["MODOKI_IN_XVFB"] = "1"
        os.execvp("xvfb-run", ["xvfb-run", "-a", "-s", f"-screen 0 {SCREEN[0]}x{SCREEN[1]}x24 -dpi 96",
                               sys.executable, *sys.argv])

    if args.update_baseline and (len(args.builds) != 1 or args.states or args.no_theme):
        sys.exit("--update-baseline takes exactly one build, all states, with the theme")
    states = args.states.split(",") if args.states else list(STATES)
    unknown = [s for s in states if s not in STATES]
    if unknown:
        sys.exit(f"unknown states: {unknown} (see --list)")

    start_page_server()
    failed = False
    for b in args.builds:
        binary = Path(b) if "/" in b else ROOT / ".firefox" / b / "firefox"
        if not binary.exists():
            sys.exit(f"no Firefox at {binary}: run tools/fetch-firefox.sh {b}")
        name = binary.parent.name + ("-stock" if args.no_theme else "")
        res = run_build(name, binary, states, None if args.no_theme else args.theme_dir.resolve(),
                        args.out.resolve() / name)
        failed |= not all(s["ok"] for s in res["states"].values())
        if args.update_baseline:
            base = ROOT / "tests" / "baseline"
            shutil.rmtree(base, ignore_errors=True)
            shutil.copytree(args.out.resolve() / name, base, ignore=shutil.ignore_patterns("contact-sheet.png"))
            print(f"baseline updated from {name} {res['version']}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
