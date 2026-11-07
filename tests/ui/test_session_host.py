from multiverse_tracker.ui.session_host import SessionHost
from multiverse_tracker.session import protocol as p


def test_process_reads_json_and_stops(qtbot):
    host = SessionHost()
    host.process.setArguments(['-c', 'import sys; '
        'print(\'{"type":"Status","state":"disconnected","message":"Ready"}\',flush=True); '
        'sys.stdin.readline()'])
    with qtbot.waitSignal(host.message) as signal: host.start()
    assert signal.args[0] == p.Status('disconnected', 'Ready')
    host.stop()


def test_process_crash_is_reported_and_stop_cancels_restart(qtbot):
    host = SessionHost(); host.process.setArguments(['-c', 'raise SystemExit(2)'])
    with qtbot.waitSignal(host.crashed): host.start()
    host.stop(); qtbot.wait(1100)
    assert host._stopping
    assert host.process.state() == host.process.ProcessState.NotRunning
