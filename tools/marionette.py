"""Launch Firefox with the theme and drive its UI over Marionette.

Marionette is Firefox's built-in remote protocol (what geckodriver speaks).
Talking to it directly keeps this standard-library only. Scripts run in the
*chrome* context, i.e. inside browser.xhtml, with full access to the UI.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THEME = ROOT / "IE6" / "chrome"

# Profile prefs: the theme's documented setup, plus everything that makes the
# UI vary from run to run (first-run pages, experiments, animations) turned off.
PREFS = {
    # Theme setup, as in the README
    "toolkit.legacyUserProfileCustomizations.stylesheets": True,
    "browser.tabs.inTitlebar": 0,
    "browser.toolbars.bookmarks.visibility": "always",
    "browser.uidensity": 0,
    "browser.compactmode.show": True,
    "sidebar.verticalTabs": False,
    "browser.theme.toolbar-theme": 1,        # light
    "browser.theme.content-theme": 1,
    "ui.systemUsesDarkTheme": 0,
    # Determinism
    "layout.css.devPixelsPerPx": "1.0",
    "ui.prefersReducedMotion": 1,
    "toolkit.cosmeticAnimations.enabled": False,
    "ui.caretBlinkTime": -1,
    "font.size.systemFontScale": 100,
    "intl.locale.requested": "en-US",
    # No first-run / what's-new / onboarding UI
    "browser.startup.page": 0,
    "browser.startup.homepage": "about:blank",
    "browser.startup.homepage_override.mstone": "ignore",
    "startup.homepage_welcome_url": "",
    "startup.homepage_welcome_url.additional": "",
    "browser.aboutwelcome.enabled": False,
    "browser.shell.checkDefaultBrowser": False,
    "browser.newtabpage.enabled": False,
    "browser.newtab.preload": False,
    "browser.tabs.warnOnClose": False,
    "browser.warnOnQuit": False,
    "browser.uitour.enabled": False,
    "browser.messaging-system.whatsNewPanel.enabled": False,
    "browser.translations.automaticallyPopup": False,
    "datareporting.policy.dataSubmissionEnabled": False,
    "datareporting.policy.firstRunURL": "",
    "datareporting.healthreport.uploadEnabled": False,
    "toolkit.telemetry.reportingpolicy.firstRun": False,
    "trailhead.firstrun.didSeeAboutWelcome": True,
    # No experiments or remote config changing the UI under us
    "app.normandy.enabled": False,
    "app.shield.optoutstudies.enabled": False,
    "messaging-system.rsexperimentloader.enabled": False,
    "nimbus.debug": False,
    "services.settings.server": "data:,#remote-settings-dummy/v1",
    "browser.region.network.url": "",
    "browser.search.geoSpecificDefaults": False,
    "extensions.update.enabled": False,
    "app.update.disabledForTesting": True,
    "browser.safebrowsing.update.enabled": False,
    "network.connectivity-service.enabled": False,
    "network.captive-portal-service.enabled": False,
    "browser.urlbar.suggest.quicksuggest.sponsored": False,
    "browser.urlbar.quicksuggest.enabled": False,
    "browser.urlbar.trending.featureGate": False,
    "browser.topsites.contile.enabled": False,
    # Page fonts: pinned so screenshots match across machines (fonts-dejavu-core)
    "font.name.sans-serif.x-western": "DejaVu Sans",
    "font.name.serif.x-western": "DejaVu Serif",
    "font.name.monospace.x-western": "DejaVu Sans Mono",
    "font.default.x-western": "sans-serif",
    # Marionette on a free port; it writes the port to <profile>/MarionetteActivePort
    "marionette.port": 0,
    # Lets you inspect the UI with the Browser Toolbox when debugging by hand
    "devtools.chrome.enabled": True,
    "devtools.debugger.remote-enabled": True,
}


class MarionetteError(RuntimeError):
    pass


class Firefox:
    """A Firefox process with a throwaway profile that links IE6/chrome."""

    def __init__(self, binary: Path, width=1024, height=700, theme: Path | None = THEME,
                 extra_prefs: dict | None = None):
        self.binary = Path(binary)
        self.size = (width, height)
        self.theme = theme
        self.prefs = {**PREFS, **(extra_prefs or {})}
        self.proc = None
        self.sock = None
        self.msg_id = 0

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self):
        self.profile = Path(tempfile.mkdtemp(prefix="modoki-profile-"))
        with open(self.profile / "user.js", "w") as f:
            for k, v in self.prefs.items():
                f.write(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n")
        if self.theme:
            (self.profile / "chrome").symlink_to(self.theme.resolve())
        # The theme expects the menu bar shown (README). xulstore is where
        # Firefox remembers toolbar visibility.
        (self.profile / "xulstore.json").write_text(json.dumps({
            "chrome://browser/content/browser.xhtml": {
                "toolbar-menubar": {"autohide": "false"},
                "main-window": {"sizemode": "normal", "width": str(self.size[0]),
                                "height": str(self.size[1]), "screenX": "0", "screenY": "0"},
            }}))
        # The UI font and widget theme come from GTK: pin them in a private
        # config dir so the user's desktop settings don't leak into screenshots.
        gtk = self.profile / "xdg" / "gtk-3.0"
        gtk.mkdir(parents=True)
        (gtk / "settings.ini").write_text(
            "[Settings]\ngtk-theme-name=Adwaita\ngtk-font-name=DejaVu Sans 9\n"
            "gtk-application-prefer-dark-theme=0\ngtk-icon-theme-name=Adwaita\n"
            "gtk-xft-antialias=1\ngtk-xft-hinting=1\ngtk-xft-hintstyle=hintslight\ngtk-xft-rgba=none\n")
        env = {**os.environ, "XDG_CONFIG_HOME": str(self.profile / "xdg"), "MOZ_CRASHREPORTER_DISABLE": "1", "MOZ_ENABLE_WAYLAND": "0",
               "GTK_THEME": os.environ.get("GTK_THEME", "Adwaita:light"),
               "LANG": "en_US.UTF-8", "NO_AT_BRIDGE": "1",
               # needed for chrome-context scripts in recent Firefox
               "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1",
               # honour services.settings.server (no remote config) in release builds
               "MOZ_REMOTE_SETTINGS_DEVTOOLS": "1"}
        self.log = open(self.profile / "firefox.log", "w")
        self.proc = subprocess.Popen(
            [str(self.binary), "--no-remote", "--profile", str(self.profile), "--marionette",
             "--width", str(self.size[0]), "--height", str(self.size[1]), "about:blank"],
            env=env, stdout=self.log, stderr=subprocess.STDOUT)
        self._connect()
        self.send("WebDriver:NewSession", {"capabilities": {"alwaysMatch": {"moz:windowless": False}}})
        self.send("Marionette:SetContext", {"value": "chrome"})
        self.send("WebDriver:SetWindowRect", {"x": 0, "y": 0, "width": self.size[0], "height": self.size[1]})
        self.wait_for("gBrowserInit.delayedStartupFinished")
        return self

    def __exit__(self, *exc):
        try:
            if self.sock:
                self.send("Marionette:Quit", {"flags": ["eForceQuit"]})
        except Exception:
            pass
        if self.proc:
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()
        shutil.rmtree(self.profile, ignore_errors=True)

    def _connect(self, timeout=60):
        port_file = self.profile / "MarionetteActivePort"
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise MarionetteError(f"Firefox exited ({self.proc.returncode}); see log:\n"
                                      + (self.profile / "firefox.log").read_text()[-2000:])
            if port_file.exists() and port_file.read_text().strip():
                try:
                    self.sock = socket.create_connection(("127.0.0.1", int(port_file.read_text())), 5)
                    self.sock.settimeout(60)
                    self._recv()  # hello: {"applicationType": "gecko", ...}
                    return
                except OSError:
                    pass
            time.sleep(0.2)
        raise MarionetteError("timed out waiting for Marionette")

    # -- protocol: "<len>:<json>" frames, [0, id, command, params] ----------
    def _recv(self):
        head = b""
        while not head.endswith(b":"):
            c = self.sock.recv(1)
            if not c:
                raise MarionetteError("connection closed")
            head += c
        n, body = int(head[:-1]), b""
        while len(body) < n:
            body += self.sock.recv(n - len(body))
        return json.loads(body)

    def send(self, command, params=None):
        self.msg_id += 1
        data = json.dumps([0, self.msg_id, command, params or {}]).encode()
        self.sock.sendall(str(len(data)).encode() + b":" + data)
        while True:
            msg = self._recv()
            if msg[0] == 1 and msg[1] == self.msg_id:
                if msg[2]:
                    raise MarionetteError(f"{command}: {msg[2].get('error')}: {msg[2].get('message')}")
                return msg[3]

    # -- helpers -----------------------------------------------------------
    def js(self, script, *args):
        """Run JS in browser.xhtml. Promises are awaited; the return value is returned."""
        return self.send("WebDriver:ExecuteScript", {"script": script, "args": list(args),
                                                     "sandbox": "system"}).get("value")

    def wait_for(self, expr, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.js(f"return !!({expr});"):
                return
            time.sleep(0.2)
        raise MarionetteError(f"timed out waiting for: {expr}")

    def settle(self, frames=3, ms=150):
        """Let layout, popups and image loads finish."""
        self.js(f"""
            return new Promise(r => {{
              let n = {frames};
              const tick = () => --n ? requestAnimationFrame(tick) : setTimeout(r, {ms});
              requestAnimationFrame(tick);
            }});""")

    def version(self):
        return self.js("return Services.appinfo.version;")

    def screenshot_window(self, path: Path):
        """The browser window only (no popups: those are separate native windows)."""
        data = self.send("WebDriver:TakeScreenshot", {"full": False, "hash": False})["value"]
        Path(path).write_bytes(base64.b64decode(data))

    def screenshot_screen(self, path: Path):
        """The whole X display, so open menus and panels are included."""
        w, h = self.size
        subprocess.run(["import", "-window", "root", "-crop", f"{w}x{h}+0+0", "+repage", str(path)],
                       check=True)
