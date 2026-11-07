import pytest
from session_fixtures import connect

from multiverse_tracker.session import protocol as p

pytestmark = pytest.mark.integration


async def test_ignore_and_manual_persist_after_reconnect(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await session.send(p.Input("/ignore Free 1"))
    snap = await session.expect(
        p.SnapshotMsg, predicate=lambda m: "Free 1" not in str(m.entries)
    )
    assert snap.counts["stuck"] == 2
    await session.send(p.Input("/manually_collect Cave Key"))
    await session.expect(p.SnapshotMsg, predicate=lambda m: "Cave 1" in str(m.entries))
    await session.send(p.Disconnect())
    await session.expect_status("disconnected")
    await connect(session, local_server)
    snap = await session.expect(p.SnapshotMsg)
    assert "Free 1" not in str(snap.entries) and "Cave 1" in str(snap.entries)
    assert snap.counts["stuck"] == 2
    await session.send(p.Input("/received"))
    await session.expect(
        p.Printed, predicate=lambda m: "0 received items" in str(m.parts)
    )


async def test_logical_path_unknown_is_friendly(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await session.send(p.Input("/get_logical_path No Such Place"))
    await session.expect(p.Printed, predicate=lambda m: "No Such Place" in str(m.parts))
    await session.send(p.Input("/inventory"))
    await session.expect(p.Printed, predicate=lambda m: "Inventory" in str(m.parts))
