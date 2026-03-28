"""Async client for the Atlassian Statuspage REST API."""

import httpx
from typing import Any


class StatuspageClient:
    """Async client for Statuspage incident and maintenance management."""

    BASE_URL = "https://api.statuspage.io"

    def __init__(self, api_key: str, page_id: str) -> None:
        self.api_key = api_key
        self.page_id = page_id
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "StatuspageClient":
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            headers={"Authorization": f"OAuth {self.api_key}"},
            timeout=30.0,
        )
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._client:
            await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        if self._client is None:
            raise RuntimeError("Client not started — use as async context manager")
        response = await self._client.request(method, path, **kwargs)
        response.raise_for_status()
        if response.status_code == 204:
            return {}
        return response.json()

    # ── Incidents / Maintenance ───────────────────────────────────────────

    async def create_incident(
        self,
        name: str,
        *,
        status: str = "investigating",
        body: str = "",
        component_ids: list[str] | None = None,
        scheduled_for: str | None = None,
        scheduled_until: str | None = None,
        auto_in_progress: bool = True,
        auto_completed: bool = True,
    ) -> dict:
        """Create an incident or scheduled maintenance."""
        incident: dict[str, Any] = {
            "name": name,
            "status": status,
            "body": body,
        }
        if component_ids:
            incident["component_ids"] = component_ids
        if scheduled_for:
            incident["scheduled_for"] = scheduled_for
        if scheduled_until:
            incident["scheduled_until"] = scheduled_until
        if status == "scheduled":
            incident["scheduled_auto_in_progress"] = auto_in_progress
            incident["scheduled_auto_completed"] = auto_completed

        return await self._request(
            "POST",
            f"/v1/pages/{self.page_id}/incidents",
            json={"incident": incident},
        )

    async def update_incident(
        self,
        incident_id: str,
        *,
        status: str | None = None,
        body: str | None = None,
    ) -> dict:
        """Update an existing incident (e.g. resolve it)."""
        incident: dict[str, Any] = {}
        if status:
            incident["status"] = status
        if body:
            incident["body"] = body
        return await self._request(
            "PATCH",
            f"/v1/pages/{self.page_id}/incidents/{incident_id}",
            json={"incident": incident},
        )

    async def list_incidents(
        self,
        *,
        limit: int = 10,
        status: str | None = None,
    ) -> list[dict]:
        """List incidents, optionally filtered by status."""
        if status == "scheduled":
            path = f"/v1/pages/{self.page_id}/incidents/scheduled"
        elif status == "unresolved":
            path = f"/v1/pages/{self.page_id}/incidents/unresolved"
        else:
            path = f"/v1/pages/{self.page_id}/incidents"
        result = await self._request("GET", path, params={"per_page": limit})
        return result if isinstance(result, list) else [result]

    # ── Components ────────────────────────────────────────────────────────

    async def list_components(self) -> list[dict]:
        """List all components on the status page."""
        return await self._request("GET", f"/v1/pages/{self.page_id}/components")
