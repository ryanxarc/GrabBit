import argparse
import os
import sys

from . import ipc
from .qt import QtCore, QtWidgets


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="grabbit", description="Screenshot, annotate and screen-record for Linux (X11)."
    )
    parser.add_argument("--image", action="store_true", help="capture a region as an image")
    parser.add_argument("--video", action="store_true", help="record a region (run again to stop)")
    parser.add_argument("--stop", action="store_true", help="stop a recording in progress")
    parser.add_argument("--edit", metavar="FILE", help="open an image in the editor")
    parser.add_argument("--library", action="store_true", help="open the library of everything you've captured")
    parser.add_argument("--settings", action="store_true", help="open the settings dialog")
    parser.add_argument("--tray", action="store_true", help="start quietly in the tray (no window); used at login")
    parser.add_argument("--quit", action="store_true", help="quit the running Grabbit (do this before updating)")
    args = parser.parse_args(argv)

    cmds = []
    if args.library:
        cmds.append("library")
    if args.settings:
        cmds.append("settings")
    if args.quit:
        cmds.append("quit")
    if args.image:
        cmds.append("image")
    if args.video:
        cmds.append("video")
    if args.stop:
        cmds.append("stop")
    if args.edit:
        cmds.append("edit:" + os.path.abspath(args.edit))

    # Qt prints a harmless "Failed to compute left/right minimum bearings" for exotic fonts; mute it.
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts.warning=false")
    qt_app = QtWidgets.QApplication([sys.argv[0]])
    qt_app.setApplicationName("Grabbit")
    qt_app.setQuitOnLastWindowClosed(False)

    # If Grabbit is already running, hand it the command and exit.
    if ipc.send(cmds or (["noop"] if args.tray else ["show"])):
        return 0
    if cmds in (["stop"], ["quit"]):
        return 0  # nothing running, nothing to do

    from . import theme
    from .app import Controller

    theme.apply(qt_app)

    ctl = Controller(qt_app)
    if args.tray and ctl.tray is not None:
        ctl.resident = True  # stay alive in the tray with no window open
    elif not cmds:
        ctl.show_launcher()
    for c in cmds:
        QtCore.QTimer.singleShot(0, lambda c=c: ctl.handle(c))
    return qt_app.exec()


if __name__ == "__main__":
    sys.exit(main())
