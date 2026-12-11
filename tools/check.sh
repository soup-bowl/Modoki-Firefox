#!/usr/bin/env bash
# Run every check: upstream names, screenshots, and comparisons.
#
#   tools/check.sh                  # builds: esr release beta nightly
#   tools/check.sh release nightly  # chosen builds (first one is compared to the baseline)
#
# Results: out/upstream.json, out/screens/<build>/, out/diff/. Exit 1 if any check fails.
set -uo pipefail
cd "$(dirname "$0")/.."
builds=("$@")
[ ${#builds[@]} -eq 0 ] && builds=(esr release beta nightly)

for b in "${builds[@]}"; do
	[ -x ".firefox/$b/firefox" ] || tools/fetch-firefox.sh "$b" || exit 1
done

rc=0
echo "=== Upstream names ==="
python3 tools/check_upstream.py --json out/upstream.json "${builds[@]}" || rc=1

echo; echo "=== Screenshots ==="
python3 tools/snap.py "${builds[@]}" || rc=1

echo; echo "=== Release vs baseline (did a theme change alter the look?) ==="
ref=release; [[ " ${builds[*]} " == *" release "* ]] || ref="${builds[0]}"
python3 tools/compare.py baseline "$ref" || rc=1

for b in "${builds[@]}"; do
	[ "$b" = "$ref" ] && continue
	echo; echo "=== $ref vs $b (informational: differences other Firefox versions cause) ==="
	python3 tools/compare.py "$ref" "$b" || true
done
exit $rc
