#!/usr/bin/env bash
# Adds Pack Creator Studio to your app menu. No root needed.
# Run with --uninstall to remove it again.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
program="$HOME/.local/bin/pack-creator-studio"
icon="$data/icons/hicolor/512x512/apps/pack-creator-studio.png"
entry="$data/applications/pack-creator-studio.desktop"

if [ "${1:-}" = "--uninstall" ]; then
    rm -f "$program" "$icon" "$entry"
    echo "Removed Pack Creator Studio."
    exit 0
fi

install -Dm755 "$here/pack-creator-studio" "$program"
install -Dm644 "$here/icon.png" "$icon"
mkdir -p "$(dirname "$entry")"
cat > "$entry" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Pack Creator Studio
Comment=Turn Minecraft modpacks into server packs
Exec="$program"
Icon=pack-creator-studio
Categories=Utility;Game;
StartupWMClass=pack-creator-studio
DESKTOP
echo "Installed. Look for Pack Creator Studio in your app menu."
