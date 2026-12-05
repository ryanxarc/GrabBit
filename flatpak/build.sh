#!/usr/bin/env bash
# Builds Grabbit as a Flatpak, installs it for you, and checks that the recording tools are inside.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
id=io.github.ryanxarc.grabbit
work="$HOME/grabbit-flatpak-build"
command -v flatpak >/dev/null || { echo "Flatpak isn't installed:  sudo apt install flatpak"; exit 1; }
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y --noninteractive flathub org.flatpak.Builder
mkdir -p "$work"
flatpak run org.flatpak.Builder --user --install --force-clean --install-deps-from=flathub \
  --state-dir="$work/state" "$work/build" "$here/$id.yml"

echo
echo "---- checks ----"
if flatpak run --command=ffmpeg $id -hide_banner -devices 2>/dev/null | grep -q x11grab; then
  echo "screen recording: OK"; else echo "screen recording: MISSING (x11grab)"; fi
if flatpak run --command=sh $id -c 'command -v pactl' >/dev/null; then
  echo "system audio: OK"; else echo "system audio: MISSING (pactl)"; fi
if flatpak run --command=ffmpeg $id -hide_banner -encoders 2>/dev/null | grep -q libx264; then
  echo "mp4 export: OK"; else echo "mp4 export: MISSING (libx264)"; fi
echo
echo "Start it with:  flatpak run $id"
