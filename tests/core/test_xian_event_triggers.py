import asyncio
import os
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psycopg
import pytest
from redis.exceptions import RedisError
from xian_py.models import IndexedEvent, IndexedEventPage

from intentkit.core.xian_event_triggers import (
    XianEventTask,
    XianEventTriggerService,
    build_xian_event_prompt,
)
from intentkit.models.autonomous import (
    AutonomousTaskTable,
    AutonomousTaskTriggerType,
    XianDexPriceChangeTrigger,
    XianEventTrigger,
)


class FakeRedis:
    def __init__(self):
        self.values: dict[str, str] = {}

    async def exists(self, key: str) -> bool:
        return key in self.values

    async def get(self, key: str):
        return self.values.get(key)

    async def set(self, key: str, value):
        self.values[key] = str(value)

    async def delete(self, key: str):
        self.values.pop(key, None)


class FakeClient:
    def __init__(self, batches):
        self._batches = list(batches)
        self.calls: list[int] = []
        self.filters = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def event_page(self, contract, event, *, filters, limit, after_id=None):
        self.calls.append(after_id or 0)
        self.filters.append(filters)
        batch = self._batches.pop(0) if self._batches else []
        if isinstance(batch, IndexedEventPage):
            return batch
        return IndexedEventPage(
            batch, max((item.id for item in batch), default=after_id or 0), len(batch) == limit
        )


class FakeSession:
    def __init__(self, agent):
        self.agent = agent

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def get(self, *_):
        return self.agent


def _indexed_event(
    *,
    event_id: int,
    block_height: int | None = None,
    contract: str = "currency",
    event: str = "Transfer",
    payload: dict | None = None,
) -> IndexedEvent:
    return IndexedEvent.from_dict(
        {
            "id": event_id,
            "contract": contract,
            "event": event,
            "data_indexed": payload or {},
            "tx_hash": f"tx-{event_id}",
            "block_height": 100 + event_id if block_height is None else block_height,
        }
    )


def _task(*, cooldown_seconds: int = 0, filters: dict[str, str] | None = None):
    return XianEventTask(
        runtime_id="team-1-task-1",
        team_id="team-1",
        owner_user_id="owner-1",
        target_agent_id="agent-1",
        network_id="xian-localnet",
        task_id="task-1",
        prompt="Act on the event",
        has_memory=False,
        trigger=XianEventTrigger(
            contract="currency",
            event="Transfer",
            filters=filters,
            cooldown_seconds=cooldown_seconds,
        ),
    )


def _task_row(*, enabled: bool = True) -> AutonomousTaskTable:
    return AutonomousTaskTable(
        id="task-1",
        team_id="team-1",
        target_agent_id="agent-1",
        created_by="owner-1",
        name=None,
        description=None,
        cron=None,
        trigger_type=AutonomousTaskTriggerType.XIAN_EVENT.value,
        xian_event={
            "contract": "currency",
            "event": "Transfer",
            "filters": {"to": "alice"},
        },
        prompt="Act on the event",
        enabled=enabled,
        has_memory=False,
    )


def notification(query, request_id=1, height=101):
    return {
        "id": request_id,
        "result": {
            "query": query,
            "data": {
                "type": "xian/event/Tx",
                "value": {"TxResult": {"height": str(height), "matchedEventIndexes": [1]}},
            },
        },
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("xian_localnet")
async def test_refresh_rebuilds_active_tasks_and_drops_disabled_tasks(monkeypatch):
    redis = FakeRedis()
    service = XianEventTriggerService(redis, batch_limit=10, poll_interval_seconds=1.0)
    seeded: list[str] = []
    sync_listeners = AsyncMock()

    async def fake_seed_cursor(task):
        seeded.append(task.runtime_id)
        await redis.set(task.cursor_key, 99)

    monkeypatch.setattr(service, "_seed_cursor", fake_seed_cursor)
    monkeypatch.setattr(service, "_sync_network_listeners", sync_listeners)
    monkeypatch.setattr(
        "intentkit.core.xian_event_triggers.get_session",
        lambda: FakeSession(SimpleNamespace(network_id="xian-localnet", archived_at=None)),
    )
    monkeypatch.setattr(
        "intentkit.core.xian_event_triggers.Team.get_owner",
        AsyncMock(return_value="owner-1"),
    )

    await service.refresh([_task_row()])
    await service.refresh([_task_row()])

    assert list(service._tasks) == ["team-1-task-1"]
    assert service._tasks_by_source[_task(filters={"to": "alice"}).source_key] == {"team-1-task-1"}
    assert seeded == ["team-1-task-1"]
    assert sync_listeners.await_count == 2

    await service.refresh([_task_row(enabled=False)])

    assert service._tasks == {}
    assert service._tasks_by_source == {}
    assert sync_listeners.await_count == 3


@pytest.mark.asyncio
async def test_handle_ws_message_wakes_only_tasks_sharing_that_subscription(monkeypatch):
    service = XianEventTriggerService(AsyncMock(wraps=FakeRedis()))
    a, b = (_task(filters={"to": name}).source_key for name in ["alice", "bob"])
    service._tasks_by_source[a] = {"a", "a2"}
    service._tasks_by_source[b] = {"b"}
    service._tasks_by_source[("xian-mainnet", a[1])] = {"other"}
    request = AsyncMock()
    monkeypatch.setattr(service, "request_sync", request)
    queries = (a[1], b[1])
    for invalid in [
        {"id": 1, "result": {}},
        notification(a[1], 2),
        notification(a[1], 0),
        notification(a[1], True),
    ]:
        await service._handle_ws_message(a[0], queries, invalid)
    request.assert_not_awaited()
    await service._handle_ws_message(a[0], queries, notification(a[1]))
    assert {call.args[0] for call in request.await_args_list} == {"a", "a2"}
    assert all(call.kwargs == {"through_height": 101} for call in request.await_args_list)
    with pytest.raises(RuntimeError, match="rejected"):
        await service._handle_ws_message(a[0], queries, {"id": 2, "error": {"code": -32602}})


@pytest.mark.asyncio
async def test_listener_batches_refresh_and_cancel(monkeypatch):
    service = XianEventTriggerService(AsyncMock(wraps=FakeRedis()))

    async def listen(*args):
        await asyncio.Future()

    monkeypatch.setattr(service, "_network_listener_loop", listen)
    seed_cursor = AsyncMock()
    monkeypatch.setattr(service, "_seed_cursor", seed_cursor)
    tasks = {str(i): replace(_task(filters={"to": str(i)}), runtime_id=str(i)) for i in range(33)}
    tasks["dup"] = replace(tasks["0"], runtime_id="dup")
    try:
        await service.install_tasks(tasks)
        before = dict(service._network_listeners)
        assert sorted(len(q) for _, q in before) == [1, 32]
        await service.install_tasks(dict(reversed(list(tasks.items()))))
        assert before == service._network_listeners
        changed = replace(_task(filters={"to": "changed"}), runtime_id="0")
        await service.install_tasks({"0": changed})
        assert list(service._network_listeners) == [(changed.network_id, (changed.source_key[1],))]
        assert all(t.done() for t in before.values())
        seed_cursor.assert_awaited_with(changed, reset=True)
        await service.install_tasks({})
        assert not service._network_listeners
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_listener_sends_only_native_queries_on_reconnect(monkeypatch):
    from unittest.mock import MagicMock

    session = MagicMock()
    ws = MagicMock()
    ws.send_json = AsyncMock()
    ws.__aiter__.return_value = []
    session.ws_connect.return_value.__aenter__.return_value = ws
    service = XianEventTriggerService(AsyncMock(wraps=FakeRedis()), session=session)

    async def pause(delay):
        if ws.send_json.await_count >= 4:
            service._closed = True

    monkeypatch.setattr("intentkit.core.xian_event_triggers.asyncio.sleep", pause)
    monkeypatch.setattr(
        "intentkit.core.xian_event_triggers.get_xian_network_config",
        lambda _: SimpleNamespace(rpc_url="http://node"),
    )
    queries = (_task().source_key[1], _task(filters={"to": "bob"}).source_key[1])
    await service._network_listener_loop("xian-localnet", queries)
    expected = [
        {"jsonrpc": "2.0", "id": i, "method": "subscribe", "params": {"query": q}}
        for i, q in enumerate(queries, 1)
    ]
    assert [c.args[0] for c in ws.send_json.await_args_list] == expected * 2


def test_build_xian_event_prompt_includes_event_context():
    task = _task()
    event = _indexed_event(event_id=7, payload={"to": "alice", "amount": 5})

    prompt = build_xian_event_prompt(task, event)

    assert "Xian event trigger fired" in prompt
    assert '"event_id": 7' in prompt
    assert '"contract": "currency"' in prompt
    assert '"to": "alice"' in prompt
    assert "Original autonomous task instructions" in prompt


def test_build_xian_event_prompt_includes_trigger_metrics():
    task = _task()
    event = _indexed_event(event_id=8, payload={"to": "alice", "amount": 7})

    prompt = build_xian_event_prompt(
        task,
        event,
        trigger_metrics={"price_change_pct": 6.2, "pair": "1"},
    )

    assert '"trigger_metrics"' in prompt
    assert '"price_change_pct": 6.2' in prompt
    assert '"pair": "1"' in prompt


@pytest.mark.asyncio
async def test_sync_task_advances_cursor_and_dispatches_matching_events(monkeypatch):
    redis = FakeRedis()
    service = XianEventTriggerService(redis, batch_limit=10, poll_interval_seconds=1.0)
    task = _task(filters={"to": "alice"})
    fake_client = FakeClient(
        [
            [
                _indexed_event(event_id=2, payload={"to": "alice"}),
            ]
        ]
    )
    dispatched: list[int] = []

    async def fake_dispatch(runtime_task, event):
        dispatched.append(event.id)

    monkeypatch.setattr(service, "_xian_client", lambda network_id: fake_client)
    monkeypatch.setattr(service, "_dispatch_event", fake_dispatch)
    await redis.set(task.cursor_key, 0)

    await service._sync_task(task)

    assert fake_client.filters == [{"to": "alice"}]
    assert dispatched == [2]
    assert await redis.get(task.cursor_key) == "2"


@pytest.mark.asyncio
async def test_process_custom_event_dispatches_without_dex_metrics(monkeypatch):
    redis = FakeRedis()
    service = XianEventTriggerService(redis, batch_limit=10, poll_interval_seconds=1.0)
    task = XianEventTask(
        runtime_id="team-1-task-custom",
        team_id="team-1",
        owner_user_id="owner-1",
        target_agent_id="agent-1",
        network_id="xian-localnet",
        task_id="task-custom",
        prompt="Act on custom payments",
        has_memory=False,
        trigger=XianEventTrigger(
            contract="con_custom_payments",
            event="Paid",
            filters={"account": "alice"},
        ),
    )
    dispatched: list[tuple[str, int, dict | None]] = []

    async def fake_dispatch(runtime_task, event, *, trigger_metrics=None):
        dispatched.append((runtime_task.runtime_id, event.id, trigger_metrics))

    monkeypatch.setattr(service, "_dispatch_event", fake_dispatch)

    await service._process_event(
        task,
        _indexed_event(
            event_id=11,
            contract="con_custom_payments",
            event="Paid",
            payload={"account": "alice", "amount": "12.5"},
        ),
    )
    assert dispatched == [(task.runtime_id, 11, None)]


@pytest.mark.asyncio
async def test_dispatch_event_respects_cooldown(monkeypatch):
    redis = FakeRedis()
    service = XianEventTriggerService(redis, batch_limit=10, poll_interval_seconds=1.0)
    task = _task(cooldown_seconds=60)
    event = _indexed_event(event_id=3, payload={"to": "alice"})

    run_mock = AsyncMock()
    status_mock = AsyncMock()
    monkeypatch.setattr(
        "intentkit.core.xian_event_triggers.run_autonomous_task",
        run_mock,
    )
    monkeypatch.setattr(
        "intentkit.core.xian_event_triggers.update_autonomous_task_status",
        status_mock,
    )

    await service._dispatch_event(task, event)
    await service._dispatch_event(task, event)

    assert run_mock.await_count == 1
    assert status_mock.await_count == 2
    assert await redis.get(task.last_run_key) is not None


@pytest.mark.asyncio
async def test_dex_price_trigger_seeds_baseline_then_dispatches_matching_move(
    monkeypatch,
):
    redis = FakeRedis()
    service = XianEventTriggerService(redis, batch_limit=10, poll_interval_seconds=1.0)
    task = XianEventTask(
        runtime_id="team-1-task-dex",
        team_id="team-1",
        owner_user_id="owner-1",
        target_agent_id="agent-1",
        network_id="xian-localnet",
        task_id="task-dex",
        prompt="Trade on big moves",
        has_memory=False,
        trigger=XianEventTrigger(
            contract="con_pairs",
            event="Sync",
            filters={"pair": "1"},
            dex_price_change=XianDexPriceChangeTrigger(
                threshold_pct=5.0,
                direction="either",
            ),
        ),
    )
    fake_client = FakeClient(
        [
            [
                _indexed_event(
                    event_id=1,
                    contract="con_pairs",
                    event="Sync",
                    payload={"pair": 1, "reserve0": "100", "reserve1": "100"},
                ),
                _indexed_event(
                    event_id=2,
                    contract="con_pairs",
                    event="Sync",
                    payload={"pair": 1, "reserve0": "100", "reserve1": "112"},
                ),
            ]
        ]
    )
    dispatched: list[tuple[int, dict[str, object] | None]] = []

    async def fake_dispatch(runtime_task, event, *, trigger_metrics=None):
        dispatched.append((event.id, trigger_metrics))

    monkeypatch.setattr(service, "_xian_client", lambda network_id: fake_client)
    monkeypatch.setattr(service, "_dispatch_event", fake_dispatch)
    await redis.set(task.cursor_key, 0)

    await service._sync_task(task)

    assert len(dispatched) == 1
    event_id, metrics = dispatched[0]
    assert event_id == 2
    assert metrics is not None
    assert metrics["pair"] == "1"
    assert metrics["price_change_pct_abs"] >= 12


@pytest.mark.asyncio
async def test_seed_cursor_primes_dex_baseline(monkeypatch):
    redis = FakeRedis()
    service = XianEventTriggerService(redis, batch_limit=10, poll_interval_seconds=1.0)
    task = XianEventTask(
        runtime_id="team-1-task-seed",
        team_id="team-1",
        owner_user_id="owner-1",
        target_agent_id="agent-1",
        network_id="xian-localnet",
        task_id="task-seed",
        prompt="Trade on big moves",
        has_memory=False,
        trigger=XianEventTrigger(
            contract="con_pairs",
            event="Sync",
            filters={"pair": "1"},
            dex_price_change=XianDexPriceChangeTrigger(threshold_pct=3.0),
        ),
    )
    fake_client = FakeClient(
        [
            [
                _indexed_event(
                    event_id=9,
                    contract="con_pairs",
                    event="Sync",
                    payload={"pair": 1, "reserve0": "50", "reserve1": "75"},
                )
            ]
        ]
    )

    monkeypatch.setattr(service, "_xian_client", lambda network_id: fake_client)

    await service._seed_cursor(task)

    baseline_raw = await redis.get(task.dex_baseline_key("1"))
    assert baseline_raw is not None
    assert '"price": "1.5"' in baseline_raw


@pytest.mark.asyncio
async def test_seed_cursor_primes_dex_baseline_from_fixed_payload(monkeypatch):
    redis = FakeRedis()
    service = XianEventTriggerService(redis, batch_limit=10, poll_interval_seconds=1.0)
    task = XianEventTask(
        runtime_id="team-1-task-fixed",
        team_id="team-1",
        owner_user_id="owner-1",
        target_agent_id="agent-1",
        network_id="xian-localnet",
        task_id="task-fixed",
        prompt="Trade on big moves",
        has_memory=False,
        trigger=XianEventTrigger(
            contract="con_pairs",
            event="Sync",
            filters={"pair": "1"},
            dex_price_change=XianDexPriceChangeTrigger(threshold_pct=3.0),
        ),
    )
    fake_client = FakeClient(
        [
            [
                _indexed_event(
                    event_id=10,
                    contract="con_pairs",
                    event="Sync",
                    payload={
                        "pair": 1,
                        "reserve0": {"__fixed__": "50"},
                        "reserve1": {"__fixed__": "75"},
                    },
                )
            ]
        ]
    )

    monkeypatch.setattr(service, "_xian_client", lambda network_id: fake_client)

    await service._seed_cursor(task)

    baseline_raw = await redis.get(task.dex_baseline_key("1"))
    assert baseline_raw is not None
    assert '"price": "1.5"' in baseline_raw


@pytest.mark.asyncio
@pytest.mark.parametrize("publish_error", [None, RedisError("unavailable")])
async def test_v4_event_worker_queues_only_matching_events(monkeypatch, publish_error):
    from app.xian_events_v4 import V4Events

    redis = AsyncMock(wraps=FakeRedis())
    redis.publish = AsyncMock(side_effect=publish_error)
    db = AsyncMock()
    service = V4Events(redis, db)
    task = _task(filters={"to": "alice"})
    client = FakeClient(
        [
            [
                _indexed_event(event_id=2, payload={"to": "alice"}),
            ]
        ]
    )
    monkeypatch.setattr(service, "_xian_client", lambda network_id: client)
    await redis.set(task.cursor_key, 0)
    await service._sync_task(task)
    assert client.filters == [{"to": "alice"}]
    db.execute.assert_awaited_once()
    params = db.execute.await_args.args[1]
    assert '"event_id": 2' in params["prompt"]
    assert params["task"] == task.task_id
    assert params["team"] == task.team_id
    assert await redis.get(task.cursor_key) == "2"
    redis.publish.assert_awaited_once_with("intentkit:xian_event:pending", "")


@pytest.mark.asyncio
async def test_v4_burst_waits_for_pending_slot_and_ignores_replay(monkeypatch):
    from app import xian_events_v4

    dsn = os.getenv("INTENTKIT_TEST_PG")
    if not dsn:
        pytest.skip("INTENTKIT_TEST_PG not set")

    task = _task(filters={"to": "alice"})
    redis = AsyncMock(wraps=FakeRedis())
    redis.publish = AsyncMock()
    events = [
        _indexed_event(event_id=i, block_height=100, payload={"to": to})
        for i, to in enumerate(("alice", "alice", "bob", "alice", "alice"), start=1)
    ]
    pages = [events[:2], IndexedEventPage([events[3]], 4, True), events[4:]]
    client = FakeClient(pages * 2)

    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as db:
        await db.execute("""
            CREATE TEMP TABLE autonomous_tasks (
                id text, team_id text, target_agent_id text, prompt text, enabled boolean,
                xian_pending_prompt text, xian_last_event_id bigint
            )
        """)
        await db.execute(
            "INSERT INTO autonomous_tasks (id, team_id, target_agent_id, prompt, enabled) "
            "VALUES (%s, %s, %s, %s, true)",
            (task.task_id, task.team_id, task.target_agent_id, task.prompt),
        )
        service = xian_events_v4.V4Events(redis, db)
        service.batch_limit = 2
        monkeypatch.setattr(service, "_xian_client", lambda network_id: client)
        claimed = []

        # Leave every prompt pending until the next matching event has to wait.
        async def claim_pending(_delay=0):
            cursor = await db.execute(
                "SELECT xian_last_event_id, xian_pending_prompt FROM autonomous_tasks"
            )
            row = await cursor.fetchone()
            assert row is not None, "expected a pending event"
            event_id, prompt = row
            assert f'"tx_hash": "tx-{event_id}"' in prompt
            claimed.append(event_id)
            await db.execute("UPDATE autonomous_tasks SET xian_pending_prompt = NULL")

        monkeypatch.setattr(xian_events_v4, "asyncio", SimpleNamespace(sleep=claim_pending))
        await redis.set(task.cursor_key, 0)
        await service._sync_task(task)
        await claim_pending()
        assert claimed == [1, 2, 4, 5]
        assert await redis.get(task.cursor_key) == "5"

        # A stale Redis cursor must not republish a prompt already accepted by PostgreSQL.
        await redis.set(task.cursor_key, 0)
        await service._sync_task(task)
        assert client.calls == [0, 2, 4] * 2
        assert await redis.get(task.cursor_key) == "5"
        assert redis.publish.await_count == 4


@pytest.mark.asyncio
async def test_websocket_wakes_reader_before_bds_has_indexed_block(monkeypatch):
    redis = AsyncMock(wraps=FakeRedis())
    task = _task()
    service = XianEventTriggerService(redis, poll_interval_seconds=60)
    service._tasks[task.runtime_id] = task
    service._tasks_by_source[task.source_key].add(task.runtime_id)
    await redis.set(task.cursor_key, 0)
    event = _indexed_event(event_id=1)
    client = FakeClient([[], [event]])
    monkeypatch.setattr(service, "_xian_client", lambda network_id: client)
    dispatch = AsyncMock()
    monkeypatch.setattr(service, "_dispatch_event", dispatch)
    query = task.source_key[1]
    await service._handle_ws_message(task.network_id, (query,), notification(query))
    await service._task_drains[task.runtime_id]
    dispatch.assert_awaited_once_with(task, event)
    assert client.calls == [0, 0]
    assert await redis.get(task.cursor_key) == "1"


@pytest.mark.asyncio
async def test_websocket_retry_is_bounded_and_preserves_cursor(monkeypatch):
    redis = AsyncMock(wraps=FakeRedis())
    task = _task()
    service = XianEventTriggerService(redis)
    await redis.set(task.cursor_key, 7)
    client = FakeClient([])
    monkeypatch.setattr(service, "_xian_client", lambda network_id: client)
    monkeypatch.setattr("intentkit.core.xian_event_triggers.asyncio.sleep", AsyncMock())
    await service._sync_task(task, through_height=108)
    assert 1 < len(client.calls) <= 11
    assert await redis.get(task.cursor_key) == "7"
    client._batches.append([_indexed_event(event_id=8)])
    dispatch = AsyncMock()
    monkeypatch.setattr(service, "_dispatch_event", dispatch)
    await service._sync_task(task)
    dispatch.assert_awaited_once()
    assert await redis.get(task.cursor_key) == "8"


def test_query_groups_by_indexed_predicates_in_canonical_order():
    one = _task(filters={"to": "alice", "from": "bob"})
    two = _task(filters={"from": "bob", "to": "alice"})
    assert one.source_key == two.source_key
    assert one.source_key != _task(filters={"to": "bob"}).source_key
    assert one.source_key == (
        "xian-localnet",
        "xian.event='Tx' AND Transfer.contract='currency' AND Transfer.from='bob' AND Transfer.to='alice'",
    )


@pytest.mark.parametrize("filters", [{" ": "bad"}, {"a": "", "b": "", "c": "", "d": ""}])
def test_trigger_rejects_invalid_indexed_fields(filters):
    with pytest.raises(ValueError):
        _task(filters=filters)


@pytest.mark.asyncio
async def test_sparse_replay_skips_full_unmatched_pages_and_preserves_delivery_cursor(monkeypatch):
    task = _task(filters={"to": "bob"})
    redis = AsyncMock(wraps=FakeRedis())
    service = XianEventTriggerService(redis, batch_limit=2)
    hit = _indexed_event(event_id=5, payload={"to": "bob"})
    client = FakeClient(
        [
            IndexedEventPage([], 2, True),
            IndexedEventPage([], 4, True),
            IndexedEventPage([hit], 6, True),
        ]
    )
    monkeypatch.setattr(service, "_xian_client", lambda _: client)
    dispatch = AsyncMock(side_effect=RuntimeError("busy"))
    monkeypatch.setattr(service, "_dispatch_event", dispatch)
    await service._seed_cursor(task)
    assert await redis.get(task.cursor_key) == "2"
    with pytest.raises(RuntimeError, match="busy"):
        await service._sync_task(task)
    assert await redis.get(task.cursor_key) == "4"
    assert client.calls == [0, 2, 4]
    assert client.filters == [{"to": "bob"}] * 3
    client._batches = [IndexedEventPage([hit], 6, True)]
    dispatch.side_effect = None
    await service._sync_task(task)
    assert await redis.get(task.cursor_key) == "6"
    assert client.calls == [0, 2, 4, 4, 6]


@pytest.mark.asyncio
async def test_filter_change_stops_old_sync_during_index_outage(monkeypatch):
    from xian_py.exception import AbciError

    service = XianEventTriggerService(AsyncMock(wraps=FakeRedis()))
    monkeypatch.setattr(service, "_sync_network_listeners", AsyncMock())
    original = _task(filters={"to": "alice"})
    other = replace(original, runtime_id="other")
    updated = _task(filters={"to": "bob"})
    key = original.runtime_id
    await service.redis.set(original.cursor_key, 50)
    await service.redis.set(other.cursor_key, 30)
    await service.install_tasks({key: original, "other": other})

    async def unavailable(*args, **kwargs):
        await service.request_sync(key)
        assert key not in service._task_drains
        raise AbciError("Index unavailable")

    client = FakeClient([])
    monkeypatch.setattr(service, "_xian_client", lambda network: client)
    monkeypatch.setattr(client, "event_page", unavailable)
    tasks = {key: updated, "other": other}
    await service.install_tasks(tasks)
    assert service._tasks == {"other": other}
    assert await service.redis.get(other.cursor_key) == "30"
    monkeypatch.setattr(
        client, "event_page", AsyncMock(return_value=IndexedEventPage([], 90, False))
    )
    await service.install_tasks(tasks)
    assert await service.redis.get(updated.cursor_key) == "90"
    assert service._tasks == tasks


@pytest.mark.asyncio
@pytest.mark.usefixtures("xian_localnet")
async def test_v4_skips_missing_profile_without_disabling_other_events(monkeypatch):
    from unittest.mock import ANY, MagicMock

    from app.xian_events_v4 import V4Events

    monkeypatch.setenv("XIAN_REMOVED_CHAIN_ID", "")
    db = MagicMock()
    cursor = db.cursor.return_value.__aenter__.return_value
    cursor.fetchall = AsyncMock(
        return_value=[
            {
                "id": network,
                "team_id": "team",
                "target_agent_id": "agent",
                "prompt": "Describe",
                "xian_event": {"network_id": network, "contract": "currency", "event": "Transfer"},
            }
            for network in ("xian-removed", "xian-localnet")
        ]
    )
    service = V4Events(AsyncMock(), db)
    install = AsyncMock()
    monkeypatch.setattr(service, "install_tasks", install)
    await service.load_tasks()
    install.assert_awaited_once_with({"v4:team:xian-localnet": ANY})
