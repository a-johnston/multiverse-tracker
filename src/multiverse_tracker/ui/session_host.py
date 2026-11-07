"""QProcess IPC hosts; credentials travel only on stdin."""
import sys
from PySide6.QtCore import QObject, QProcess, QTimer, Signal
from multiverse_tracker.session import protocol as p


class SessionHost(QObject):
    message = Signal(object)
    crashed = Signal(str)
    module = 'multiverse_tracker.session'

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.setProgram(sys.executable)
        self.process.setArguments(['-m', self.module])
        self._buffer = b''; self._pending = []; self._stopping = False
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(lambda: self.process.readAllStandardError())
        self.process.started.connect(self._flush)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)

    def start(self):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self._stopping = False; self._buffer = b''; self.process.start()

    def send(self, message):
        data = (message.to_json() + '\n').encode('utf-8')
        if self.process.state() != QProcess.ProcessState.Running:
            self._pending.append(data); self.start()
        else:
            self.process.write(data)

    def _flush(self):
        for data in self._pending: self.process.write(data)
        self._pending.clear()

    def _read(self):
        self._buffer += bytes(self.process.readAllStandardOutput())
        while b'\n' in self._buffer:
            line, self._buffer = self._buffer.split(b'\n', 1)
            try: self.message.emit(p.Message.from_json(line))
            except p.ProtocolError:
                self.crashed.emit('Invalid response from session process.')
                self.process.kill()

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart and not self._stopping:
            self.crashed.emit('Could not start session process. Check the Python installation.')

    def _finished(self, code, status):
        self._read()
        if not self._stopping:
            self.crashed.emit('Session process stopped. Restarting; reconnect when ready.')
            QTimer.singleShot(1000, self._restart)

    def _restart(self):
        if not self._stopping:
            self.start()

    def stop(self):
        self._stopping = True; self._pending.clear()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.write((p.Shutdown().to_json() + '\n').encode())
            if not self.process.waitForFinished(3000):
                self.process.kill(); self.process.waitForFinished(1000)


class BotHost(SessionHost):
    module = 'multiverse_tracker.bot'

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process.setArguments(['-m', self.module, '--ipc'])
        self.running = False
        self.message.connect(self._status)

    def _status(self, message):
        if isinstance(message, p.BotStatus): self.running = message.running

    def _finished(self, code, status):
        self.running = False
        self.message.emit(p.BotStatus(False, 'Bot process stopped'))
        super()._finished(code, status)
