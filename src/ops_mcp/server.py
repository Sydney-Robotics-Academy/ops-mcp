"""Ops MCP server — Statuspage + Uptime Kuma maintenance management."""

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from .statuspage import StatuspageClient
from .uptimekuma import UptimeKumaClient

app = Server("ops-mcp")


def _coerce_int(val, default=0):
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def get_statuspage_client() -> StatuspageClient:
    api_key = os.environ["STATUSPAGE_API_KEY"]
    page_id = os.environ["STATUSPAGE_PAGE_ID"]
    return StatuspageClient(api_key, page_id)


def get_uptimekuma_client() -> UptimeKumaClient:
    url = os.environ["UPTIME_KUMA_URL"]
    username = os.environ.get("UPTIME_KUMA_USERNAME", "admin")
    password = os.environ["UPTIME_KUMA_PASSWORD"]
    return UptimeKumaClient(url, username, password)


# ── Tool definitions ──────────────────────────────────────────────────────────

@app.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        # ── Combined ──────────────────────────────────────────────────────
        types.Tool(
            name="ops_schedule_maintenance",
            description=(
                "Create a maintenance window on BOTH Statuspage and Uptime Kuma "
                "in a single call. Returns IDs from both systems."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Maintenance title (e.g. 'Database upgrade')",
                    },
                    "start_time": {
                        "type": "string",
                        "description": "ISO 8601 start time (e.g. '2026-03-29T02:00:00+11:00')",
                    },
                    "duration_minutes": {
                        "type": "integer",
                        "description": "Duration in minutes",
                    },
                    "reason": {
                        "type": "string",
                        "description": "Description of the maintenance work",
                    },
                    "component_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Statuspage component IDs to mark (optional)",
                    },
                },
                "required": ["name", "start_time", "duration_minutes", "reason"],
            },
        ),

        # ── Statuspage ────────────────────────────────────────────────────
        types.Tool(
            name="ops_create_maintenance",
            description="Create scheduled maintenance on Statuspage",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Maintenance title"},
                    "scheduled_for": {
                        "type": "string",
                        "description": "ISO 8601 start time",
                    },
                    "scheduled_until": {
                        "type": "string",
                        "description": "ISO 8601 end time",
                    },
                    "body": {
                        "type": "string",
                        "description": "Description / reason",
                    },
                    "component_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Affected component IDs",
                    },
                    "auto_in_progress": {
                        "type": "boolean",
                        "description": "Auto-transition to in_progress at start time (default true)",
                    },
                    "auto_completed": {
                        "type": "boolean",
                        "description": "Auto-complete at end time (default true)",
                    },
                },
                "required": ["name", "scheduled_for", "scheduled_until"],
            },
        ),
        types.Tool(
            name="ops_update_maintenance",
            description="Update or resolve a Statuspage incident/maintenance",
            inputSchema={
                "type": "object",
                "properties": {
                    "incident_id": {"type": "string", "description": "Incident ID"},
                    "status": {
                        "type": "string",
                        "description": "New status: investigating, identified, monitoring, resolved, scheduled, in_progress, verifying, completed",
                    },
                    "body": {
                        "type": "string",
                        "description": "Update message",
                    },
                },
                "required": ["incident_id", "status"],
            },
        ),
        types.Tool(
            name="ops_list_incidents",
            description="List Statuspage incidents and scheduled maintenance",
            inputSchema={
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "description": "Filter: 'scheduled', 'unresolved', or omit for all",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max results (default 10)",
                    },
                },
            },
        ),
        types.Tool(
            name="ops_list_components",
            description="List all Statuspage components (resolve names to IDs)",
            inputSchema={"type": "object", "properties": {}},
        ),

        # ── Uptime Kuma ───────────────────────────────────────────────────
        types.Tool(
            name="ops_create_uk_maintenance",
            description="Create a maintenance window in Uptime Kuma",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Maintenance title"},
                    "description": {
                        "type": "string",
                        "description": "Reason / details",
                    },
                    "start": {
                        "type": "string",
                        "description": "Start datetime (e.g. '2026-03-29 02:00:00')",
                    },
                    "end": {
                        "type": "string",
                        "description": "End datetime (e.g. '2026-03-29 04:00:00')",
                    },
                },
                "required": ["title", "start", "end"],
            },
        ),
        types.Tool(
            name="ops_end_uk_maintenance",
            description="End (pause) an Uptime Kuma maintenance window early",
            inputSchema={
                "type": "object",
                "properties": {
                    "maintenance_id": {
                        "type": "integer",
                        "description": "Maintenance ID",
                    },
                },
                "required": ["maintenance_id"],
            },
        ),
        types.Tool(
            name="ops_list_uk_maintenance",
            description="List all Uptime Kuma maintenance windows",
            inputSchema={"type": "object", "properties": {}},
        ),
        types.Tool(
            name="ops_list_uk_monitors",
            description="List all Uptime Kuma monitors with their current status",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


# ── Tool dispatch ─────────────────────────────────────────────────────────────

@app.call_tool(validate_input=False)
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    # Coerce integer fields that MCP clients may send as strings
    for int_field in ("maintenance_id", "duration_minutes", "limit"):
        if int_field in arguments and isinstance(arguments[int_field], str):
            arguments[int_field] = _coerce_int(arguments[int_field])

    try:
        # ── Combined maintenance ──────────────────────────────────────────
        if name == "ops_schedule_maintenance":
            start_str = arguments["start_time"]
            duration = arguments["duration_minutes"]
            start_dt = datetime.fromisoformat(start_str)
            end_dt = start_dt + timedelta(minutes=duration)
            end_str = end_dt.isoformat()

            results = {}
            errors = {}

            # Statuspage
            try:
                async with get_statuspage_client() as sp:
                    sp_result = await sp.create_incident(
                        name=arguments["name"],
                        status="scheduled",
                        body=arguments.get("reason", ""),
                        component_ids=arguments.get("component_ids"),
                        scheduled_for=start_str,
                        scheduled_until=end_str,
                    )
                    results["statuspage"] = {
                        "id": sp_result.get("id"),
                        "shortlink": sp_result.get("shortlink"),
                    }
            except Exception as e:
                errors["statuspage"] = str(e)

            # Uptime Kuma
            try:
                uk_start = start_dt.strftime("%Y-%m-%d %H:%M:%S")
                uk_end = end_dt.strftime("%Y-%m-%d %H:%M:%S")
                async with get_uptimekuma_client() as uk:
                    uk_result = await uk.create_maintenance(
                        title=arguments["name"],
                        description=arguments.get("reason", ""),
                        start=uk_start,
                        end=uk_end,
                    )
                    results["uptime_kuma"] = uk_result
            except Exception as e:
                errors["uptime_kuma"] = str(e)

            response = {"created": results}
            if errors:
                response["errors"] = errors
            return [types.TextContent(type="text", text=json.dumps(response, indent=2))]

        # ── Statuspage tools ──────────────────────────────────────────────
        elif name == "ops_create_maintenance":
            async with get_statuspage_client() as sp:
                result = await sp.create_incident(
                    name=arguments["name"],
                    status="scheduled",
                    body=arguments.get("body", ""),
                    component_ids=arguments.get("component_ids"),
                    scheduled_for=arguments["scheduled_for"],
                    scheduled_until=arguments["scheduled_until"],
                    auto_in_progress=arguments.get("auto_in_progress", True),
                    auto_completed=arguments.get("auto_completed", True),
                )
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "ops_update_maintenance":
            async with get_statuspage_client() as sp:
                result = await sp.update_incident(
                    incident_id=arguments["incident_id"],
                    status=arguments["status"],
                    body=arguments.get("body"),
                )
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "ops_list_incidents":
            async with get_statuspage_client() as sp:
                result = await sp.list_incidents(
                    status=arguments.get("status"),
                    limit=arguments.get("limit", 10),
                )
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "ops_list_components":
            async with get_statuspage_client() as sp:
                result = await sp.list_components()
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        # ── Uptime Kuma tools ─────────────────────────────────────────────
        elif name == "ops_create_uk_maintenance":
            async with get_uptimekuma_client() as uk:
                result = await uk.create_maintenance(
                    title=arguments["title"],
                    description=arguments.get("description", ""),
                    start=arguments["start"],
                    end=arguments["end"],
                )
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "ops_end_uk_maintenance":
            async with get_uptimekuma_client() as uk:
                result = await uk.end_maintenance(arguments["maintenance_id"])
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "ops_list_uk_maintenance":
            async with get_uptimekuma_client() as uk:
                result = await uk.list_maintenance()
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "ops_list_uk_monitors":
            async with get_uptimekuma_client() as uk:
                result = await uk.list_monitors()
            return [types.TextContent(type="text", text=json.dumps(result, indent=2))]

        else:
            return [types.TextContent(
                type="text",
                text=json.dumps({"error": f"Unknown tool: {name}"}),
            )]

    except Exception as e:
        return [types.TextContent(
            type="text",
            text=json.dumps({"error": str(e)}),
        )]


# ── Entry point ───────────────────────────────────────────────────────────────

async def _run() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
