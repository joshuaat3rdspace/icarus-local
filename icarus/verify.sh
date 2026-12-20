#!/bin/bash
# Run only synthetic examples. No cloud inference, remote sites or paid accounts.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
case "${1:-}" in
    ""|--live|--chrome) ;;
    *) echo "Usage: bash icarus/verify.sh [--live | --chrome]" >&2; exit 2 ;;
esac
if [[ $# -gt 1 ]]; then exit 2; fi
py="$HOME/.local/share/icarus/venv/bin/python"
for link in "$HOME/.local/bin/icarus" "$HOME/.agents/skills/icarus" "$HOME/.claude/skills/icarus"; do
    if [[ "$link" == "$HOME/.local/bin/icarus" ]]; then target="./icarus"; else target=./skills/icarus; fi
    [[ -L "$link" && "$link" -ef "$target" ]] || { echo "Link mismatch for $link" >&2; exit 1; }
done
./icarus doctor --verify
./icarus skills
ICARUS_TEST_SPEECH=1 "$py" -B -m unittest discover -s .
echo "PASS  Component, workflow and offline Whisper checks."
if [[ -n "${1:-}" ]]; then
    ./icarus benchmark
    "$py" -IBu test_media_live.py
    "$py" -IBu test_memory_live.py
    echo "PASS  Local inference and audio/video review."
fi
if [[ "${1:-}" == "--chrome" ]]; then
    "$py" -IBu test_live.py
    "$py" -IBu test_chrome.py
    "$py" -IBu test_companion_live.py
    echo "PASS  Chrome navigation, handoff and disposable form."
fi
