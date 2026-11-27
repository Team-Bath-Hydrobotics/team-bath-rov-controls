#!/usr/bin/env bash
# Deploy the repository and an offline Python environment to the ROV Pi.
# Run this script from macOS or from WSL. The laptop needs internet access;
# the Pi does not.
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd -- "$SCRIPT_DIR/../.." && pwd)
SOFTWARE_DIR="$REPO_ROOT/Rov/Software"
PI_TARGET=${PI_TARGET:-tbhy@10.0.0.2}
PI_REMOTE_DIR=${PI_REMOTE_DIR:-dev/team-bath-rov-controls}
DEPLOY_DELETE=${DEPLOY_DELETE:-1}

fail() {
    echo "Error: $*" >&2
    exit 1
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || fail "'$1' is required. $2"
}

for command in ssh rsync curl tar awk; do
    require_command "$command" "Install it and try again."
done

if [ ! -f "$SOFTWARE_DIR/pyproject.toml" ] || [ ! -f "$SOFTWARE_DIR/poetry.lock" ]; then
    fail "Could not find Rov/Software/pyproject.toml and poetry.lock."
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv on this computer so it can prepare the offline bundle..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
require_command uv "The uv installer completed, but uv is not on PATH. Restart your terminal and try again."

echo "Checking the Pi's architecture and Python version..."
PI_ARCH=$(ssh "$PI_TARGET" 'uname -m')
PI_PYTHON=$(ssh "$PI_TARGET" "python3 -c 'import sys; print(f\"{sys.version_info.major}.{sys.version_info.minor}\")'")

case "$PI_ARCH" in
    aarch64)
        UV_TARGET=aarch64-unknown-linux-gnu
        ;;
    armv7l)
        UV_TARGET=armv7-unknown-linux-gnueabihf
        ;;
    *)
        fail "Unsupported Pi architecture '$PI_ARCH'. Supported architectures are aarch64 and armv7l."
        ;;
esac

PI_PYTHON_MAJOR=${PI_PYTHON%%.*}
PI_PYTHON_MINOR=${PI_PYTHON#*.}
if [ "$PI_PYTHON_MAJOR" -ne 3 ] || [ "$PI_PYTHON_MINOR" -lt 10 ]; then
    fail "The control software requires Python 3.10 or newer; the Pi has Python $PI_PYTHON."
fi

STAGE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/rov-deploy.XXXXXX")
cleanup() {
    rm -rf "$STAGE_DIR"
}
trap cleanup EXIT

REQUIREMENTS_FILE="$STAGE_DIR/requirements.txt"
# Poetry's lockfile is the source of truth for this project. Build a fully
# pinned requirements file from its main dependency group without requiring
# Poetry to be installed on the deployment computer.
awk '
    function emit() {
        if (name != "" && version != "" && groups ~ /"main"/ && optional != "true") {
            print name "==" version
        }
    }
    /^\[\[package\]\]$/ { emit(); name = version = groups = optional = ""; next }
    /^name = / { name = $3; gsub(/"/, "", name); next }
    /^version = / { version = $3; gsub(/"/, "", version); next }
    /^optional = / { optional = $3; next }
    /^groups = / { groups = $0; next }
    END { emit() }
' "$SOFTWARE_DIR/poetry.lock" > "$REQUIREMENTS_FILE"

[ -s "$REQUIREMENTS_FILE" ] || fail "No main dependencies were found in poetry.lock."

UV_VERSION=$(uv --version | awk '{print $2}')
UV_ARCHIVE="$STAGE_DIR/uv.tar.gz"
echo "Downloading uv $UV_VERSION for Linux $PI_ARCH..."
curl --fail --location --silent --show-error \
    "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$UV_TARGET.tar.gz" \
    --output "$UV_ARCHIVE"
tar -xzf "$UV_ARCHIVE" -C "$STAGE_DIR"
UV_BINARY="$STAGE_DIR/uv-$UV_TARGET/uv"
[ -f "$UV_BINARY" ] || fail "The uv archive did not contain the expected uv binary."

echo "Preparing Linux ARM wheels for Python $PI_PYTHON..."
UV_CACHE_DIR="$STAGE_DIR/uv-cache" uv pip install \
    --target "$STAGE_DIR/site-packages" \
    --python-platform "$UV_TARGET" \
    --python-version "$PI_PYTHON" \
    --only-binary :all: \
    --requirement "$REQUIREMENTS_FILE"

RSYNC_DELETE=()
if [ "$DEPLOY_DELETE" = "1" ]; then
    RSYNC_DELETE=(--delete)
fi

echo "Uploading repository contents to $PI_TARGET..."
rsync -az "${RSYNC_DELETE[@]}" \
    --exclude .git/ \
    --exclude .idea/ \
    --exclude .venv/ \
    --exclude __pycache__/ \
    --exclude '*.pyc' \
    --exclude .env \
    "$REPO_ROOT/" "$PI_TARGET:~/$PI_REMOTE_DIR/"

echo "Uploading the offline Python bundle..."
rsync -az --delete \
    --exclude uv-cache/ \
    --exclude uv.tar.gz \
    "$STAGE_DIR/" "$PI_TARGET:~/$PI_REMOTE_DIR/.deploy_bundle/"

echo "Installing the offline bundle on the Pi..."
REMOTE_DIR_QUOTED=$(printf '%q' "$PI_REMOTE_DIR")
ssh "$PI_TARGET" "PI_REMOTE_DIR=$REMOTE_DIR_QUOTED bash -s" <<'REMOTE_SCRIPT'
set -euo pipefail

repo="$HOME/$PI_REMOTE_DIR"
bundle="$repo/.deploy_bundle"
software="$repo/Rov/Software"

install -d -m 755 "$HOME/.local/bin"
install -m 755 "$bundle/uv-aarch64-unknown-linux-gnu/uv" "$HOME/.local/bin/uv" 2>/dev/null || \
    install -m 755 "$bundle/uv-armv7-unknown-linux-gnueabihf/uv" "$HOME/.local/bin/uv"

rm -rf "$software/.venv"
"$HOME/.local/bin/uv" venv --python "$(command -v python3)" --no-python-downloads "$software/.venv"
site_packages=$("$software/.venv/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
cp -a "$bundle/site-packages/." "$site_packages/"

"$software/.venv/bin/python" -c 'import dotenv, pygame, serial; print("Offline dependencies installed successfully")'
"$HOME/.local/bin/uv" --version
REMOTE_SCRIPT

echo ""
echo "Deployment complete."
echo "Pi uv: ~/.local/bin/uv"
echo "Control environment: ~/$PI_REMOTE_DIR/Rov/Software/.venv"
