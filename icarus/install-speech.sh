#!/bin/bash
# Provision speech independently of the main inference environment and user Python tools.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ "$(uname -sm)" != "Darwin arm64" ]]; then
    echo "Speech support requires an Apple silicon Mac." >&2
    exit 1
fi
for tool in uv /usr/bin/sandbox-exec /usr/bin/curl /opt/homebrew/bin/ffmpeg; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

venv="$HOME/.local/share/icarus/speech-venv"
if [[ -L "$venv" || ( -e "$venv" && ! -f "$venv/pyvenv.cfg" ) ]]; then
    echo "Preserving unexpected speech environment. Check $venv before installing." >&2
    exit 1
fi
if [[ ! -d "$venv" ]]; then
    mkdir -p "$(dirname "$venv")"
    uv --no-config venv --python 3.12 "$venv"
fi
py="$venv/bin/python"
"$py" -IB -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) and sys.prefix != sys.base_prefix else "Expected an isolated Python 3.12 speech environment.")'

# Whisper ships a source distribution. Bootstrap its pinned build backend from
# the same hash lock so PEP 517 cannot fetch additional build dependencies.
lock=speech-requirements.lock
awk '/^setuptools==/{emit=1} emit {print; if (!/\\$/) exit}' "$lock" |
    uv --no-config pip install --python "$py" --require-hashes --only-binary :all: -r -
uv --no-config pip install --python "$py" --require-hashes --only-binary :all: \
    --no-binary openai-whisper --no-build-isolation -r "$lock"
uv --no-config pip check --python "$py"

# The installer alone may fetch a missing model. Preserve preexisting files.
"$py" -IB - <<'PY'
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

sys.path.insert(0, str(Path.cwd()))
from speech import MODEL, MODEL_BYTES, SHA256, _verify, _verify_model

if not MODEL.exists() and not MODEL.is_symlink():
    if os.environ.get("UV_OFFLINE", "").lower() in {"true", "1", "yes"}:
        sys.exit("Whisper base.pt is missing and the installer is offline.")
    MODEL.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    url = f"https://openaipublic.azureedge.net/main/whisper/models/{SHA256}/base.pt"
    with NamedTemporaryFile(dir=MODEL.parent, prefix=".icarus-") as download:
        subprocess.run(["/usr/bin/curl", "-q", "--fail", "--silent", "--show-error", "--location",
                        "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "20",
                        "--max-time", "600", "--max-filesize", str(MODEL_BYTES), url],
                       check=True, stdin=subprocess.DEVNULL, stdout=download)
        _verify_model(Path(download.name))
        os.link(download.name, MODEL)
_verify()
print("Offline Whisper ready. Verified base.pt against its published SHA-256.")
PY
