"""Single-instance control, so a keyboard shortcut can run `grabbit --image` and talk to the running app."""
import os

from .qt import QtCore, QtNetwork, Signal

NAME = f"grabbit-{os.getuid()}"


def send(commands, timeout=800):
    """Send commands to an already-running instance. Returns False if none is running."""
    sock = QtNetwork.QLocalSocket()
    sock.connectToServer(NAME)
    if not sock.waitForConnected(timeout):
        return False
    sock.write(("\n".join(commands) + "\n").encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(timeout)
    sock.disconnectFromServer()
    return True


class Server(QtCore.QObject):
    command = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        QtNetwork.QLocalServer.removeServer(NAME)  # clear a stale socket from a crashed run
        self.server = QtNetwork.QLocalServer(self)
        self.ok = self.server.listen(NAME)
        self.server.newConnection.connect(self._on_connection)

    def _on_connection(self):
        sock = self.server.nextPendingConnection()
        sock.readyRead.connect(lambda s=sock: self._read(s))
        sock.disconnected.connect(sock.deleteLater)

    def _read(self, sock):
        data = bytes(sock.readAll()).decode("utf-8", "replace")
        for line in data.splitlines():
            line = line.strip()
            if line:
                self.command.emit(line)
