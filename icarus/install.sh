#!/bin/bash
# One-time install or repair. No personal API keys and no old-model cleanup.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ "$(uname -sm)" != "Darwin arm64" ]]; then
    echo "Icarus is packaged for Apple silicon." >&2
    exit 1
fi
for command in uv npm /opt/homebrew/bin/node /opt/homebrew/bin/ffmpeg /opt/homebrew/bin/ffprobe /usr/bin/sandbox-exec; do
    command -v "$command" >/dev/null || { echo "Missing $command" >&2; exit 1; }
done
if ! /opt/homebrew/bin/ffmpeg -hide_banner -encoders 2>/dev/null | grep -E '[[:space:]]libx264[[:space:]]' >/dev/null; then
    echo "FFmpeg must include the libx264 encoder for local video review." >&2
    exit 1
fi
check_target() {
    if [[ -e "$1" || -L "$1" ]]; then
        if [[ ! -L "$1" || ! "$1" -ef "$2" ]]; then
            echo "Preserving existing $1. Resolve this conflict before installing." >&2
            exit 1
        fi
    fi
}
check_target "$HOME/.local/bin/icarus" ./icarus
check_target "$HOME/.claude/skills/icarus" ./skills/icarus
check_target "$HOME/.agents/skills/icarus" ./skills/icarus
base="$HOME/.local/share/icarus"
if [[ -s "$base/inference.lock" ]] && read -r pid _ < "$base/inference.lock" &&
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] && kill -0 "$pid" 2>/dev/null; then
    echo "Close Icarus before updating." >&2
    exit 1
fi
mkdir -p "$base"
if [[ ! -x "$base/venv/bin/python" ]]; then
    uv venv --python 3.12 "$base/venv"
fi
py="$base/venv/bin/python"
uv pip install --python "$py" --require-hashes --only-binary :all: -r requirements.lock
uv pip check --python "$py"
bash install-speech.sh
for component in terminal chrome; do
    mkdir -p "$base/$component"
    cp "$component/package.json" "$component/package-lock.json" "$base/$component/"
    npm ci --prefix "$base/$component" --no-audit --no-fund --ignore-scripts
done
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 HF_HUB_DISABLE_TELEMETRY=1 "$py" -IB - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from runtime import EXPORT, REV, VARIANT, REPO, WEIGHTS, validate_weights
from huggingface_hub import hf_hub_download
for name, (size, _) in WEIGHTS.items():
    existing = EXPORT / name
    if not existing.is_file() or existing.stat().st_size != size:
        hf_hub_download(REPO, VARIANT + "/" + name, revision=REV, token=False,
                        force_download=existing.exists(),
                        cache_dir=str(Path.home() / ".cache/huggingface/hub"))
validate_weights(full=True)
PY
./icarus doctor
./icarus install-links
echo "Ready. Run icarus"
