#!/usr/bin/env bash
# Installs Grabbit: checks what it needs (offers to install it with apt), adds a `grabbit` command and an app-menu entry.
set -e
here="$(cd "$(dirname "$0")" && pwd)"

need=()
if ! python3 -c "import PySide6" 2>/dev/null && ! python3 -c "import PyQt6" 2>/dev/null; then need+=(python3-pyqt6); fi
command -v ffmpeg >/dev/null || need+=(ffmpeg)
python3 -c "import numpy" 2>/dev/null || need+=(python3-numpy)
command -v xprop  >/dev/null || need+=(x11-utils)
command -v pactl  >/dev/null || need+=(pulseaudio-utils)

if [ ${#need[@]} -gt 0 ]; then
  echo "Grabbit needs these packages: ${need[*]}"
  if command -v apt >/dev/null 2>&1; then
    read -r -p "Install them now with sudo apt? [Y/n] " answer
    case "${answer:-Y}" in
      [Yy]*) sudo apt install -y "${need[@]}" ;;
      *) echo "Okay. Install them yourself, then run ./install.sh again."; exit 1 ;;
    esac
  else
    echo "Install them with your package manager (names may differ), then run ./install.sh again."
    exit 1
  fi
fi

chmod +x "$here/bin/grabbit"
mkdir -p ~/.local/bin ~/.local/share/applications
ln -sf "$here/bin/grabbit" ~/.local/bin/grabbit

cat > ~/.local/share/applications/grabbit.desktop <<EOF
[Desktop Entry]
Type=Application
Name=Grabbit
Comment=Screenshot, annotate and screen-record
Exec=$here/bin/grabbit
Icon=camera-photo
Terminal=false
Categories=Graphics;Utility;
EOF

echo
echo "Installed. Start it with:  grabbit      (or find Grabbit in your app menu)"
echo "For keyboard shortcuts use the full path: $here/bin/grabbit --image   (and --video)"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Note: ~/.local/bin isn't on your PATH yet; log out and back in, or use the full path above." ;; esac
