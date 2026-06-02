#!/usr/bin/env bash
set -euo pipefail

# install.sh — deploy workspace_manager to target directory
#
# Usage:
#   ./deploy/install.sh                           # install to /softwares/workspace_manager
#   ./deploy/install.sh /opt/my_toolkit            # custom install dir
#   ./deploy/install.sh /opt/my_toolkit /usr/bin   # custom install + symlink dir

INSTALL_DIR="${1:-/softwares/workspace_manager}"
SYMLINK_DIR="${2:-/usr/local/bin}"

# Determine WM_SOURCE: the directory containing this script's parent (workspace_manager root)
WM_SOURCE="$(cd "$(dirname "$0")/.." && pwd)"

echo "=== workspace_manager deploy ==="
echo "  Source      : $WM_SOURCE"
echo "  Install to  : $INSTALL_DIR"
echo "  Symlink to  : $SYMLINK_DIR"
echo ""

mkdir -p "$INSTALL_DIR"

rsync -av --delete \
    --exclude='.git' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='deploy' \
    "$WM_SOURCE/" "$INSTALL_DIR/"

chmod +x "$INSTALL_DIR/bin/wm" "$INSTALL_DIR/bin/wm.csh"

ln -sf "$INSTALL_DIR/bin/wm" "$SYMLINK_DIR/wm"

echo ""
echo "Installation complete. Run: wm"
