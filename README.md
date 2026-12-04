# Grabbit

Snagit-style screenshots, annotation and screen recording for Linux (X11 / Linux Mint Cinnamon).

## About

When I left Windows I had to leave Snagit behind, and I couldn't find anything on Linux that did the same job in one place.
Grabbit is my answer: region screenshots, an easy annotation editor, screen recording, a library of everything you've
captured, and a simple video editor. It isn't super high-tech. It does the main things and makes them easier.

It can live in the system tray and start when you log in. **It runs on Linux with X11** (tested on Linux Mint Cinnamon only);
it is not a Windows or macOS app. Planned: a smoother, timeline-style video editor and animated arrows for how-to videos.

**📘 Full illustrated guide: [docs/Grabbit-Guide.pdf](docs/Grabbit-Guide.pdf)** — install, every tool, recording, the library and the video editor.

![Library tree](docs/screenshots/library-tree.png) ![Video editor sounds](docs/screenshots/video-sounds-export.png)

## Run it

    git clone https://github.com/ryanxarc/grabbit.git
    cd grabbit
    ./install.sh        # offers to install what's missing, adds `grabbit` to your PATH and app menu
    grabbit             # opens the little control window

## Keyboard shortcuts (the good part)

Menu -> Keyboard -> Shortcuts -> Custom Shortcuts -> Add. Use the full path:

    /full/path/to/grabbit-app/bin/grabbit --image     e.g. Print
    /full/path/to/grabbit-app/bin/grabbit --video     e.g. Shift+Print (press again to stop)
    /full/path/to/grabbit-app/bin/grabbit --library   open the library
    /full/path/to/grabbit-app/bin/grabbit --settings  open settings

## The library

Everything you capture is stored in `~/grabbit/library/YYYY/MM/` *before* you edit it, and the
library window shows it all: Images, Videos, Animated GIFs, Recent captures, years and months,
Applications (which app you captured), and Tags you add yourself. Search, sort by name / size /
date / modified / type / dimensions, double-click to edit or play, right-click to tag, copy, show in
folder or move to the trash. Images you open from elsewhere are copied into the library first, so the
original is never touched. Older captures in `~/grabbit/captures` and `~/grabbit/videos` still show up.

## Editor keys

V select, A arrow, L line, R rectangle, O ellipse, T text, N step numbers, H highlight,
B pixelate (redact), P pen, C crop. Hold Shift to constrain lines/shapes. Esc returns to Select.
Ctrl+Z / Ctrl+Y undo/redo, Ctrl+C copies the finished image, Ctrl+S saves (next to the original,
as `*_edited.png`, so the raw capture is never overwritten). Ctrl+wheel zooms.

## Video

Drag a region, adjust it, hit Record (3-second countdown). A red border and a small control bar sit
just outside the region so they don't appear in the video. Stop with the bar, or by pressing your
video shortcut again. Afterwards: play, open the folder, or make a GIF.

## Living in the tray

Settings → General → *Start Grabbit when I log in* adds a login entry (`grabbit --tray`) that waits quietly in the tray.
Left-click the icon for the control window, right-click for the menu. *Keep Grabbit in the tray when I close its windows*
makes it stay resident instead of quitting.

## Settings (⚙ in the launcher, tray menu, or `--settings`)

Save folder, extra source folders for the library, video format (mp4/mkv/webm), quality, fps, max resolution,
countdown, default audio/cursor, screenshot format (png/jpg/webp) and GIF fps/size. Reset to defaults is there too.

## Editing a video

Library → right-click a video → *Edit video*, or press *Edit* on the "Recording saved" popup. Drag the slider to scrub,
add draggable text boxes and a logo (optionally only between two times, optionally on a black strip below the picture), press Play to preview (silent), set trim
start/end, add sound effects or background tracks (mp3, wav, ogg…) on the timeline under the slider (drag a bar to move it; Repeat loops it to the end), pick a format/resolution and export. The result is a new `…_edited` copy in your library.

## Files

`~/grabbit/app` the code, `~/grabbit/library` your files, `~/grabbit/library.db` tags and app names,
`~/grabbit/.thumbs` cached thumbnails (safe to delete).

## Playwright / other recordings

Any .mp4/.mkv/.webm/.mov works in the video editor. Playwright's `.webm` files have no duration in their header;
Grabbit reads it off the file itself. Add Playwright's `recordVideo.dir` as a source folder in Settings and the
recordings appear in the library; or run `grabbit --edit path/to/video.webm`.

## License

Grabbit is free software, released under the [GNU GPL v3](LICENSE).
