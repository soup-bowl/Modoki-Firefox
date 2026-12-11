#!/usr/bin/env bash
# Download Linux Firefox builds into .firefox/<channel>/ for testing.
#
#   tools/fetch-firefox.sh                 # esr, release, beta, nightly
#   tools/fetch-firefox.sh release nightly # just these
#   tools/fetch-firefox.sh 140.0esr        # a specific version (from archive.mozilla.org)
#
# Hosts needed: download.mozilla.org, download-installer.cdn.mozilla.net,
# archive.mozilla.org.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${FIREFOX_DIR:-$ROOT/.firefox}"
mkdir -p "$DEST"

channels=("$@")
[ ${#channels[@]} -eq 0 ] && channels=(esr release beta nightly)

url_for() {
	case "$1" in
		esr)     echo "https://download.mozilla.org/?product=firefox-esr-latest-ssl&os=linux64&lang=en-US" ;;
		release) echo "https://download.mozilla.org/?product=firefox-latest-ssl&os=linux64&lang=en-US" ;;
		beta)    echo "https://download.mozilla.org/?product=firefox-beta-latest-ssl&os=linux64&lang=en-US" ;;
		nightly) echo "https://download.mozilla.org/?product=firefox-nightly-latest-ssl&os=linux64&lang=en-US" ;;
		devedition) echo "https://download.mozilla.org/?product=firefox-devedition-latest-ssl&os=linux64&lang=en-US" ;;
		[0-9]*)  echo "https://download.mozilla.org/?product=firefox-$1-ssl&os=linux64&lang=en-US" ;;
		*) echo "unknown channel: $1" >&2; return 1 ;;
	esac
}

fetch() {
	local ch="$1" tmp
	tmp="$(mktemp -d)"
	echo "🦊 $ch: downloading" >&2
	curl -sSfL --retry 3 -o "$tmp/ff.tar" "$(url_for "$ch")"
	rm -rf "${DEST:?}/$ch" && mkdir -p "$DEST/$ch"
	# Older builds are .tar.bz2, newer .tar.xz: let tar sniff it.
	tar -xf "$tmp/ff.tar" -C "$DEST/$ch" --strip-components=1
	rm -rf "$tmp"
	echo "🦊 $ch: $("$DEST/$ch/firefox" --version 2>/dev/null)" >&2
}

pids=()
for ch in "${channels[@]}"; do fetch "$ch" & pids+=($!); done
rc=0; for p in "${pids[@]}"; do wait "$p" || rc=1; done
exit $rc
