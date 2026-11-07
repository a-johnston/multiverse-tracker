"""QProcess IPC hosts; credentials travel only on stdin."""

import os
import sys
import time
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QIODevice, QObject, QProcess, QTimer, Signal, SignalInstance

from multiverse_tracker.paths import data_dir
from multiverse_tracker.session import protocol as p


class ProcessHost(Protocol):
    """UI-facing IPC transport, also implemented by in-process test hosts."""

    @property
    def message(self) -> SignalInstance: ...

    @property
    def crashed(self) -> SignalInstance: ...

    def send(self, message: p.Message, /) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...


class SessionHost(QObject):
    message = Signal(object)
    crashed = Signal(str)
    module = "multiverse_tracker.session"
    log_name = "session"
    LOG_LIMIT_BYTES = 5_000_000
    RESTART_MIN_MS = 1000
    RESTART_MAX_MS = 60000
    HEALTHY_RUN_SECONDS = 30

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.setProgram(sys.executable)
        self.process.setArguments(["-m", self.module])
        self._buffer = b""
        self._pending: list[bytes] = []
        self._stopping = False
        self._started_at = 0.0
        self._restart_delay = 0
        self.log_path: Path | None = None
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.started.connect(self._flush)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)

    def start(self) -> None:
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self._stopping = False
            self._buffer = b""
            self._started_at = time.monotonic()
            self._open_log()
            self.process.start()

    def _open_log(self) -> None:
        """Keep the child's stderr, which is where apworld tracebacks go. Pipe messages never pass through it."""
        self.log_path = data_dir() / "logs" / f"{self.log_name}.log"
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            if self.log_path.exists() and self.log_path.stat().st_size > self.LOG_LIMIT_BYTES:
                os.replace(self.log_path, f"{self.log_path}.1")
            self.log_path.touch(mode=0o600, exist_ok=True)
            self.log_path.chmod(0o600)
            self.process.setStandardErrorFile(str(self.log_path), QIODevice.OpenModeFlag.Append)
        except OSError:
            self.log_path = None
            self.process.setStandardErrorFile(QProcess.nullDevice())  # logging must never stop the tracker

    def send(self, message: p.Message) -> None:
        data = (message.to_json() + "\n").encode("utf-8")
        if self.process.state() != QProcess.ProcessState.Running:
            self._pending.append(data)
            self.start()
        else:
            self.process.write(data)

    def _flush(self) -> None:
        for data in self._pending:
            self.process.write(data)
        self._pending.clear()

    def _read(self) -> None:
        self._buffer += self.process.readAllStandardOutput().data()
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            try:
                self.message.emit(p.Message.from_json(line))
            except p.ProtocolError:
                self.crashed.emit("Invalid response from session process.")
                self.process.kill()

    def _error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart and not self._stopping:
            self.crashed.emit("Could not start session process. Check the Python installation.")

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self._read()
        if not self._stopping:
            details = f" Details are in {self.log_path}." if self.log_path else ""
            self.crashed.emit(f"Session process stopped. Restarting; reconnect when ready.{details}")
            QTimer.singleShot(
                self._next_restart_delay(time.monotonic() - self._started_at),
                self._restart,
            )

    def _next_restart_delay(self, ran_seconds: float) -> int:
        # A process that dies at once, say offline on first run, shouldn't retry every second forever.
        if ran_seconds >= self.HEALTHY_RUN_SECONDS or not self._restart_delay:
            self._restart_delay = self.RESTART_MIN_MS
        else:
            self._restart_delay = min(self._restart_delay * 2, self.RESTART_MAX_MS)
        return self._restart_delay

    def _restart(self) -> None:
        if not self._stopping:
            self.start()

    def stop(self) -> None:
        self._stopping = True
        self._pending.clear()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.write((p.Shutdown().to_json() + "\n").encode())
            if not self.process.waitForFinished(3000):
                self.process.kill()
                self.process.waitForFinished(1000)


class BotHost(SessionHost):
    module = "multiverse_tracker.bot"
    log_name = "bot"

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.process.setArguments(["-m", self.module, "--ipc"])
        self.running = False
        self.message.connect(self._status)

    def _status(self, message: p.Message) -> None:
        if isinstance(message, p.BotStatus):
            self.running = message.running

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self.running = False
        self.message.emit(p.BotStatus(False, "Bot process stopped"))
        super()._finished(code, status)
