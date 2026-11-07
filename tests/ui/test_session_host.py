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


def test_quick_crashes_back_off_and_a_long_run_resets_it():
    host = SessionHost()
    delays = [host._next_restart_delay(ran_seconds=0.5) for _ in range(9)]
    assert delays[0] == 1000 and delays == sorted(delays) and delays[-1] == 60000
    assert host._next_restart_delay(ran_seconds=120) == 1000
