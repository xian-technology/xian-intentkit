"""Feed indexed Xian events into the v4 scheduler without running the v2 engine."""

import asyncio
import logging
import time
from typing import Any, override

import psycopg
from psycopg.rows import dict_row
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from xian_py.models import IndexedEvent

from intentkit.config.config import config
from intentkit.config.redis import init_redis
from intentkit.config.xian import is_xian_network
from intentkit.core.xian_event_triggers import (
    XianEventTask,
    XianEventTriggerService,
    build_xian_event_prompt,
)
from intentkit.models.autonomous import XianEventTrigger


class V4Events(XianEventTriggerService):
    def __init__(self, redis: Redis, db: psycopg.AsyncConnection):
        super().__init__(redis)
        self.db = db

    async def load_tasks(self) -> None:
        async with self.db.cursor(row_factory=dict_row) as cursor:
            await cursor.execute("""
                SELECT t.id, t.team_id, t.target_agent_id, t.prompt, t.xian_event
                FROM autonomous_tasks t JOIN agents a
                  ON a.id=t.target_agent_id AND a.team_id=t.team_id
                WHERE t.enabled AND t.xian_event IS NOT NULL AND a.archived_at IS NULL
            """)
            rows = await cursor.fetchall()
        tasks = {}
        for row in rows:
            spec = row["xian_event"]
            runtime_id = f"v4:{row['team_id']}:{row['id']}"
            try:
                trigger = XianEventTrigger.model_validate(spec)
                network_id = spec["network_id"]
            except (ValidationError, KeyError):
                logging.warning("Skipping invalid Xian event task %s", runtime_id)
                continue
            if not is_xian_network(network_id):
                logging.warning(
                    "Skipping Xian event task %s without a configured profile", runtime_id
                )
                continue
            tasks[runtime_id] = XianEventTask(
                runtime_id=runtime_id,
                team_id=row["team_id"],
                task_id=row["id"],
                target_agent_id=row["target_agent_id"],
                network_id=network_id,
                prompt=row["prompt"],
                trigger=trigger,
                owner_user_id="",
                has_memory=False,  # Resolved by the Go runner.
            )
        await self.install_tasks(tasks)

    @override
    async def _dispatch_event(
        self,
        task: XianEventTask,
        event: IndexedEvent,
        *,
        trigger_metrics: dict[str, Any] | None = None,
    ) -> None:
        if not await self._passes_cooldown(task):
            return
        params = {
            "task": task.task_id,
            "team": task.team_id,
            "agent": task.target_agent_id,
            "original": task.prompt,
            "id": event.id,
            "prompt": build_xian_event_prompt(task, event, trigger_metrics=trigger_metrics),
        }
        # A single pending event per task applies backpressure to the indexed
        # reader. The cursor advances only after the enqueue has committed.
        while True:
            result = await self.db.execute(
                """
                UPDATE autonomous_tasks SET xian_pending_prompt=%(prompt)s, xian_last_event_id=%(id)s
                WHERE id=%(task)s AND team_id=%(team)s AND enabled AND target_agent_id=%(agent)s
                  AND prompt=%(original)s AND xian_pending_prompt IS NULL
                  AND (xian_last_event_id IS NULL OR xian_last_event_id < %(id)s)
            """,
                params,
            )
            if result.rowcount:
                # The autocommit UPDATE is durable. A lost wake-up only delays
                # dispatch until the next scheduler recovery scan.
                try:
                    await self.redis.publish("intentkit:xian_event:pending", "")
                except RedisError:
                    logging.getLogger(__name__).warning(
                        "Could not wake the Xian scheduler for task %s", task.task_id, exc_info=True
                    )
                await self.redis.set(task.last_run_key, str(time.time()))
                return
            check = await self.db.execute(
                """
                SELECT 1 FROM autonomous_tasks WHERE id=%(task)s AND team_id=%(team)s
                  AND enabled AND target_agent_id=%(agent)s AND prompt=%(original)s
                  AND xian_last_event_id < %(id)s
            """,
                params,
            )
            if not await check.fetchone():
                return
            await asyncio.sleep(self.poll_interval_seconds)


async def main() -> None:
    db = config.db
    redis = await init_redis(
        config.redis_host,
        config.redis_port,
        config.redis_db,
        config.redis_password,
        config.redis_ssl,
    )
    async with await psycopg.AsyncConnection.connect(
        host=db["host"],
        port=db["port"],
        user=db["username"],
        password=db["password"],
        dbname=db["dbname"],
        autocommit=True,
    ) as conn:
        listener = V4Events(redis, conn)
        await listener.start()
        try:
            while True:
                if config.xian_event_trigger_enabled:
                    await listener.load_tasks()
                await asyncio.sleep(listener.poll_interval_seconds)
        finally:
            await listener.close()
            await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
