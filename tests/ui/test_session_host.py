import stat

from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.session_host import SessionHost


def test_process_reads_json_and_stops(qtbot):
    host = SessionHost()
    host.process.setArguments(
        [
            "-c",
            (
                "import sys; "
                'print(\'{"type":"Status","state":"disconnected","message":"Ready"}\',flush=True); '
                "sys.stdin.readline()"
            ),
        ]
    )
    with qtbot.waitSignal(host.message) as signal:
        host.start()
    assert signal.args[0] == p.Status("disconnected", "Ready")
    host.stop()


def test_process_crash_is_reported_and_stop_cancels_restart(qtbot):
    host = SessionHost()
    host.process.setArguments(["-c", "raise SystemExit(2)"])
    with qtbot.waitSignal(host.crashed):
        host.start()
    host.stop()
    qtbot.wait(1100)
    assert host._stopping
    assert host.process.state() == host.process.ProcessState.NotRunning


def test_unapproved_version_waits_for_user_instead_of_restarting(qtbot):
    host = SessionHost()
    host.process.setArguments(["-c", 'print(\'{"type":"UnapprovedVersion","version":"9.9.9","sha256":"abc"}\',flush=True)'])
    crashes = []
    host.crashed.connect(crashes.append)
    with qtbot.waitSignal(host.process.finished):
        host.start()
    qtbot.wait(1100)
    assert host._stopping
    assert not crashes
    host.stop()


def test_quick_crashes_back_off_and_a_long_run_resets_it():
    host = SessionHost()
    delays = [host._next_restart_delay(ran_seconds=0.5) for _ in range(9)]
    assert delays[0] == 1000 and delays == sorted(delays) and delays[-1] == 60000
    assert host._next_restart_delay(ran_seconds=120) == 1000


def _run_to_exit(qtbot, host, code):
    host.process.setArguments(["-c", code])
    with qtbot.waitSignal(host.process.finished, timeout=10000):
        host.start()
    host.stop()


def test_child_stderr_is_kept_in_a_private_log(qtbot, tmp_path):
    host = SessionHost()
    _run_to_exit(qtbot, host, 'import sys; sys.stderr.write("world traceback\\n")')
    log = tmp_path / "logs" / "session.log"
    assert "world traceback" in log.read_text()
    assert stat.S_IMODE(log.stat().st_mode) == 0o600


def test_log_survives_a_restart_and_rolls_over_when_large(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(SessionHost, "LOG_LIMIT_BYTES", 100)
    host = SessionHost()
    _run_to_exit(qtbot, host, 'import sys; sys.stderr.write("first run\\n")')
    _run_to_exit(qtbot, host, 'import sys; sys.stderr.write("second run\\n")')
    log = tmp_path / "logs" / "session.log"
    assert "first run" in log.read_text() and "second run" in log.read_text()
    _run_to_exit(qtbot, host, 'import sys; sys.stderr.write("x" * 200)')
    _run_to_exit(qtbot, host, 'import sys; sys.stderr.write("newest\\n")')
    assert log.read_text() == "newest\n"
    assert "x" * 200 in (tmp_path / "logs" / "session.log.1").read_text()
