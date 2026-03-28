"""Async wrapper for the Uptime Kuma Socket.IO API.

The uptime-kuma-api library is synchronous, so all calls are dispatched to
a thread executor to avoid blocking the async event loop.
"""

import asyncio
from functools import partial
from typing import Any

from uptime_kuma_api import UptimeKumaApi, MaintenanceStrategy


class UptimeKumaClient:
    """Async context-manager client for Uptime Kuma."""

    def __init__(self, url: str, username: str, password: str) -> None:
        self.url = url
        self.username = username
        self.password = password
        self._api: UptimeKumaApi | None = None

    async def __aenter__(self) -> "UptimeKumaClient":
        loop = asyncio.get_event_loop()
        self._api = await loop.run_in_executor(None, UptimeKumaApi, self.url)
        await loop.run_in_executor(
            None, partial(self._api.login, self.username, self.password)
        )
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._api:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, self._api.disconnect)

    async def _run(self, method: str, *args: Any, **kwargs: Any) -> Any:
        if self._api is None:
            raise RuntimeError("Client not started — use as async context manager")
        fn = getattr(self._api, method)
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, partial(fn, *args, **kwargs))

    # ── Maintenance ───────────────────────────────────────────────────────

    async def create_maintenance(
        self,
        title: str,
        description: str,
        start: str,
        end: str,
    ) -> dict:
        """Create a single-window maintenance.

        Args:
            title: Maintenance window title.
            description: Reason / details.
            start: ISO datetime string for start (e.g. "2026-03-29 02:00:00").
            end: ISO datetime string for end (e.g. "2026-03-29 04:00:00").
        """
        result = await self._run(
            "add_maintenance",
            strategy=MaintenanceStrategy.MANUAL,
            title=title,
            description=description,
            dateRange=[start, end],
        )
        return result

    async def end_maintenance(self, maintenance_id: int) -> dict:
        """End (pause) a maintenance window."""
        return await self._run("pause_maintenance", id_=maintenance_id)

    async def resume_maintenance(self, maintenance_id: int) -> dict:
        """Resume a paused maintenance window."""
        return await self._run("resume_maintenance", id_=maintenance_id)

    async def list_maintenance(self) -> list[dict]:
        """List all maintenance windows."""
        return await self._run("get_maintenances")

    async def delete_maintenance(self, maintenance_id: int) -> dict:
        """Delete a maintenance window."""
        return await self._run("delete_maintenance", id_=maintenance_id)

    # ── Monitors ──────────────────────────────────────────────────────────

    async def list_monitors(self) -> list[dict]:
        """List all monitors (useful for resolving names to IDs)."""
        return await self._run("get_monitors")

    async def get_monitor(self, monitor_id: int) -> dict:
        """Get a single monitor's details and status."""
        return await self._run("get_monitor", monitor_id)
