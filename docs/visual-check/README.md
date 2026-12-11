# Visual check: example output

Sample output from the tools in `tools/`, captured 2026-12-11. These images aren't
used by any check and can be regenerated at any time.

- `stock-vs-themed.png`: `tools/snap.py release --no-theme` vs `tools/snap.py release`
- `contact-sheet-release.png`: all 11 states for Firefox 162 (`out/screens/release/contact-sheet.png`)
- `toolbar-by-build.png`: the navigation toolbar in ESR 153, Release 162, Beta 163 and Nightly 164
- `diff-release-vs-beta.png`: what `tools/compare.py release beta` highlights. From Firefox 163
  the toolbar button icons render squashed.
- `fix-163-toolbar-icons.png`: the toolbar before and after the Firefox 163 squashed-icon fix
  (`tools/snap.py <build> --theme-dir <fix branch>/IE6/chrome`)
