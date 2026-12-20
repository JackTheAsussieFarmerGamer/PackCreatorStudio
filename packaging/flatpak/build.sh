#!/usr/bin/env bash
# Packs a finished build into one .flatpak file people can install.
#   packaging/flatpak/build.sh target/release/pack-creator-studio PackCreatorStudio-linux.flatpak
#
# This was written with AI help, so it must not be sent to Flathub. Flathub needs a
# manifest written by a person, that builds the app from source. See CONTRIBUTING.md.
set -euo pipefail

binary=$(realpath "$1")
output=$(realpath -m "$2")
here=$(cd "$(dirname "$0")" && pwd)
id=io.github.jacktheasussiefarmergamer.PackCreatorStudio
runtime=org.gnome.Platform
version=51

flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak info "$runtime//$version" >/dev/null 2>&1 || flatpak install --user --noninteractive flathub "$runtime//$version"

work=$(mktemp -d)
# Nothing is compiled here, so the runtime can stand in for the much bigger SDK.
flatpak build-init "$work/app" "$id" "$runtime" "$runtime" "$version"
install -Dm755 "$binary" "$work/app/files/bin/pack-creator-studio"
install -Dm644 "$here/$id.desktop" "$work/app/files/share/applications/$id.desktop"
install -Dm644 "$here/$id.metainfo.xml" "$work/app/files/share/metainfo/$id.metainfo.xml"
for size in 32 128 512; do
    case $size in 32) icon=32x32 ;; 128) icon=128x128 ;; *) icon=icon ;; esac
    install -Dm644 "$here/../../app/src-tauri/icons/$icon.png" "$work/app/files/share/icons/hicolor/${size}x$size/apps/$id.png"
done

# host:ro lets people drop in packs from any folder. Only Downloads can be written to;
# other folders are opened through the system's own file picker.
flatpak build-finish "$work/app" --command=pack-creator-studio \
    --share=network --share=ipc --socket=wayland --socket=fallback-x11 --device=dri \
    --filesystem=host:ro --filesystem=xdg-download

mkdir -p "$(dirname "$output")"
flatpak build-export "$work/repo" "$work/app"
flatpak build-bundle "$work/repo" "$output" "$id" --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
echo "Saved $output. The work files are in $work."
