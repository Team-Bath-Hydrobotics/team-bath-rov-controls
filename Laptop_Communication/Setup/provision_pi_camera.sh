#!/usr/bin/env bash
# One-time offline provisioning for the Pi camera stack.
# The laptop needs internet access and Docker; the Pi does not.
set -euo pipefail

PI_TARGET=${PI_TARGET:-tbhy@10.0.0.2}
PI_CACHE_DIR=${PI_CACHE_DIR:-.cache/rov-camera-debs}

CAMERA_PACKAGES=(
    python3-gi
    gir1.2-gstreamer-1.0
    gir1.2-gst-rtsp-server-1.0
    gstreamer1.0-tools
    gstreamer1.0-plugins-base
    gstreamer1.0-plugins-good
    gstreamer1.0-plugins-bad
    gstreamer1.0-plugins-ugly
    gstreamer1.0-libcamera
    v4l-utils
)

fail() {
    echo "Error: $*" >&2
    exit 1
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || fail "'$1' is required. $2"
}

for command in docker ssh rsync tar; do
    require_command "$command" "Install it and try again."
done
docker info >/dev/null 2>&1 || fail "Docker is installed but not running. Start Docker Desktop and try again."

echo "Inspecting the Pi's operating system..."
PI_INFO=$(ssh "$PI_TARGET" '. /etc/os-release; printf "%s|%s|%s\n" "$ID" "$VERSION_CODENAME" "$(dpkg --print-architecture)"')
IFS='|' read -r PI_OS_ID PI_CODENAME PI_ARCH <<< "$PI_INFO"

[ -n "$PI_CODENAME" ] || fail "Could not determine the Pi OS release codename."
case "$PI_ARCH" in
    arm64) DOCKER_PLATFORM=linux/arm64 ;;
    armhf) DOCKER_PLATFORM=linux/arm/v7 ;;
    *) fail "Unsupported Pi architecture '$PI_ARCH'. Expected arm64 or armhf." ;;
esac

STAGE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/rov-camera-provision.XXXXXX")
cleanup() {
    rm -rf "$STAGE_DIR"
}
trap cleanup EXIT
mkdir -p "$STAGE_DIR/pi-apt" "$STAGE_DIR/debs/partial"

echo "Copying the Pi's public apt sources and signing keys..."
ssh "$PI_TARGET" \
    'tar --ignore-failed-read -C / -czf - etc/apt/sources.list etc/apt/sources.list.d etc/apt/trusted.gpg.d usr/share/keyrings/raspberrypi-archive-keyring.gpg' \
    | tar -xzf - -C "$STAGE_DIR/pi-apt"

echo "Downloading $PI_CODENAME/$PI_ARCH camera packages with Docker..."
docker run --rm --platform "$DOCKER_PLATFORM" \
    -v "$STAGE_DIR/pi-apt:/pi-apt:ro" \
    -v "$STAGE_DIR/debs:/debs" \
    "debian:$PI_CODENAME" \
    bash -ceu '
        rm -f /etc/apt/sources.list
        rm -rf /etc/apt/sources.list.d
        [ ! -d /pi-apt/etc/apt/sources.list.d ] || cp -a /pi-apt/etc/apt/sources.list.d /etc/apt/
        [ ! -f /pi-apt/etc/apt/sources.list ] || cp -a /pi-apt/etc/apt/sources.list /etc/apt/
        [ ! -d /pi-apt/etc/apt/trusted.gpg.d ] || cp -a /pi-apt/etc/apt/trusted.gpg.d /etc/apt/
        [ ! -d /pi-apt/usr/share/keyrings ] || cp -a /pi-apt/usr/share/keyrings/. /usr/share/keyrings/
        apt-get update
        apt-get -y --download-only -o Dir::Cache::archives=/debs install "$@"
    ' bash "${CAMERA_PACKAGES[@]}"

DEB_COUNT=$(find "$STAGE_DIR/debs" -maxdepth 1 -name '*.deb' -type f | wc -l | tr -d ' ')
[ "$DEB_COUNT" -gt 0 ] || fail "Docker did not download any .deb packages."
echo "Prepared $DEB_COUNT packages for the Pi."

read -r -p "Install these system packages on $PI_TARGET now? [y/N] " CONFIRM
[[ "$CONFIRM" =~ ^[Yy] ]] || fail "Provisioning cancelled."

echo "Uploading the offline package bundle..."
rsync -az --delete "$STAGE_DIR/debs/" "$PI_TARGET:$PI_CACHE_DIR/"

echo "Installing and verifying camera dependencies on the Pi..."
REMOTE_CACHE_QUOTED=$(printf '%q' "$PI_CACHE_DIR")
ssh -tt "$PI_TARGET" "PI_CACHE_DIR=$REMOTE_CACHE_QUOTED bash -s" <<'REMOTE_SCRIPT'
set -euo pipefail

cache="$HOME/$PI_CACHE_DIR"
sudo -v

# dpkg configures the complete downloaded dependency closure without the Pi
# contacting package repositories. Missing dependencies make the next command
# fail instead of allowing apt to download anything.
sudo dpkg -i "$cache"/*.deb || true
sudo dpkg --configure -a
sudo usermod -aG dialout,video "$(id -un)"

python3 - <<'PYTHON_CHECK'
import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer
Gst.init(None)
print("PyGObject and GStreamer bindings are available")
PYTHON_CHECK

gst-inspect-1.0 libcamerasrc >/dev/null
gst-inspect-1.0 h264parse >/dev/null
v4l2-ctl --version >/dev/null
echo "Camera system dependencies installed successfully."
REMOTE_SCRIPT

echo ""
echo "Provisioning complete. Log out and back in on the Pi before using new video or serial group permissions."
