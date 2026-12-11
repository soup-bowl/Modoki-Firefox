# Modern Modoki for Firefox

A `userChrome.css` theme that makes Firefox look like the Modern Modoki theme
(Netscape-inspired, mid-2000s). It is pure CSS plus images in `IE6/chrome/`.
Users copy that folder into their profile. There is no build step.

Most maintenance means keeping up with Firefox. Mozilla changes the browser UI
markup and CSS without notice, so rules stop matching or stop looking right.
Use the tools below to find out what broke instead of guessing.

## Layout

- `IE6/chrome/userChrome.css` is the entry point. It `@import`s the rest:
  `icons.css` (and `icon_size.css`), `tabs.css`, `statusbar.css`, `toolbars.css`
  and `urlbar.css`. A file that isn't imported is inactive.
- `IE6/chrome/hacks/` holds files **copied from MrOtherGuy/firefox-csshacks**
  (tabs below the toolbar). `.github/workflows/main.yml` overwrites them every
  week, so don't edit them. Override them from `toolbars.css` instead.
- `IE6/chrome/image/` holds button sprites (idle/hover/pressed PNGs) and other images.
- `tools/` contains the test tooling (Python standard library, bash, ImageMagick).
- `tests/baseline/` holds approved screenshots. `tests/upstream-allowlist.txt`
  lists names that are known to be missing.

## Scope

- Linux and Windows. **macOS is not supported.**
- Firefox **133+**. Firefox ESR is the reference for stability. Use version 0.9 for older Firefox.
- Expected setup: menu bar shown, title bar on (`browser.tabs.inTitlebar = 0`),
  light mode, horizontal tabs. The tabs sit below the toolbars.
- Not supported: dark mode, vertical tabs, Firefox themes, compact density as the default.

## Checking your work

```sh
tools/fetch-firefox.sh                 # once: esr, release, beta, nightly -> .firefox/
tools/check.sh                         # everything below, ~1-2 min
```

Individual steps:

| Command | What it tells you |
|---|---|
| `tools/check_upstream.py [builds…]` | Every id, class, element, `::part` and `var()` the CSS uses, looked up in each build's `omni.ja`. **REMOVED/RENAMED** means upstream changed it and the theme needs a fix. **DEAD RULES** are names gone from every build, safe to delete. Also reports broken `@import`s and invalid values. No browser needed, takes seconds. |
| `tools/snap.py <build> [--states a,b]` | Headed screenshots of 11 UI states in `out/screens/<build>/`, plus `contact-sheet.png` with all of them. `--list` names the states. `--no-theme` shows stock Firefox, to see what an element looks like unstyled. |
| `tools/compare.py baseline release` | Did my change alter the look? The diff images in `out/diff/` show A, B and the changed pixels in red. |
| `tools/compare.py release nightly` | What will the next Firefox versions break? |

Screenshots are deterministic: the same build and CSS gives 0 changed pixels.
The tools pin fonts and the GTK theme, turn off animations, experiments and
remote config, and serve test pages from a local server. Any diff is real.

### Workflow for a fix

1. Run `tools/check_upstream.py` and `tools/check.sh` to find what broke and in which build.
2. Look at `out/screens/<build>/contact-sheet.png`, then at the single-state
   PNG or the `out/diff/` image for detail. Cropping and scaling up with
   `convert in.png -crop WxH+X+Y +repage -scale 300% out.png` helps.
3. To find the new markup, run Firefox's own UI code by adding a state, or
   extract it: `unzip -o .firefox/nightly/browser/omni.ja 'chrome/browser/content/browser/browser.xhtml' -d /tmp/x`
   (unzip warns about the "optimized" jar; ignore that).
4. Change the CSS. Keep old selectors if ESR still needs them, with a comment
   naming the Firefox version, e.g. `/* FF 164+: … */`.
5. Take screenshots again with `snap.py` and compare against the baseline. If the look
   changed on purpose, show the person the before/after images and, **once they
   approve**, run `tools/snap.py release --update-baseline` and commit the new baseline.

## Conventions

- Theme rules use `!important`, because they must beat Firefox's own styles.
- Keep each file's line endings: several theme CSS files use CRLF. Rewriting a whole
  file (e.g. with Python's text mode) silently converts it and makes every line show
  up in the diff. Check with `git diff --stat` before committing.
- Prefer stable ids (`#nav-bar`, `#urlbar`) over deep class chains. Upstream
  renames internal classes more often than ids.
- Comments that name a Firefox version are how later maintainers know a rule can go.
- Don't change `tests/baseline/` without the person approving the new look.
- `out/` and `.firefox/` are scratch and gitignored.

## Environment notes

- Downloading Firefox needs `download.mozilla.org`,
  `download-installer.cdn.mozilla.net` and `archive.mozilla.org`.
- Needs `xvfb`, `imagemagick`, `unzip`, `fonts-dejavu-core`. `tests/baseline/`
  was taken in the Claude cloud environment (Ubuntu 24.04 container) and matches
  there to the pixel. Other machines render text slightly differently, even
  GitHub's Ubuntu 24.04 runners, so elsewhere compare two runs from the same
  machine: theme before vs after (`snap.py --theme-dir <old chrome> --out out/before`),
  or one build vs another.
- CI (`.github/workflows/visual-check.yml`) follows that rule. Pushes and PRs get a
  before/after of Release and Beta on the runner. Scheduled runs compare with the last
  scheduled run (Actions cache) and open an `upstream-break` issue when a Release or
  Beta update changed the look or removed a name the CSS uses. The report also
  appears as an annotation on the run, which the checks API can read.
- The test Firefox gets `MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1`, which Marionette
  needs to run scripts in the browser UI.
