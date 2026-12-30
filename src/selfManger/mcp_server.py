"""Zero-dependency local stdio MCP Server exposing selfManger SQLite & project tools."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, BinaryIO

from .agent_bridge import AgentBridge
from .domain import UserError
from .storage import Store

SERVER_NAME = "selfManger"
SERVER_VERSION = "1.0.1"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "list_today_actions",
        "description": "List today's (or a specified day's) workbench actions, including scheduled active project tasks and recurring check-ins.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "day": {"type": "string", "description": "Optional ISO date YYYY-MM-DD (defaults to today)."},
                "include_done": {"type": "boolean", "description": "Include completed actions (default true)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_plans",
        "description": "List personal long-term plans stored in selfManger SQLite.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["all", "planned", "active", "done", "archived"],
                    "description": "Filter by plan status (default all).",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_projects",
        "description": "List projects registered in the configured selfManger project workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_archived": {"type": "boolean", "description": "Include archived projects (default false)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_project_overview",
        "description": "Read a project's overview, milestones (from PLAN.md or agent/MILESTONES.md), and SQLite task summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Registered project ID, e.g. P-2026-010."},
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_project_tasks",
        "description": "List SQLite tasks and linked personal actions for a specific project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Registered project ID, e.g. P-2026-010."},
                "status": {
                    "type": "string",
                    "enum": ["all", "open", "done"],
                    "description": "Filter by completion status (default all).",
                },
            },
            "required": ["project_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "create_action",
        "description": "Create a personal action in selfManger SQLite, optionally linked to a project or long-term plan.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Action title."},
                "due_date": {"type": "string", "description": "Optional due/scheduled date YYYY-MM-DD."},
                "priority": {"type": "string", "enum": ["high", "medium", "low"], "description": "Priority (default medium)."},
                "project_id": {"type": "string", "description": "Optional registered project ID."},
                "plan_id": {"type": "string", "description": "Optional personal plan ID."},
                "notes": {"type": "string", "description": "Optional Markdown notes."},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "create_project_task",
        "description": "Create a SQLite project task for an active project and refresh its one-way Markdown snapshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Active project ID, e.g. P-2026-010."},
                "title": {"type": "string", "description": "Task title."},
                "due_date": {"type": "string", "description": "Optional scheduled date YYYY-MM-DD."},
                "priority": {"type": "string", "enum": ["high", "medium", "low"], "description": "Priority (default medium)."},
                "status": {"type": "string", "enum": ["planned", "active", "done"], "description": "Initial status (default planned)."},
                "notes": {"type": "string", "description": "Optional Markdown notes."},
            },
            "required": ["project_id", "title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_task_status",
        "description": "Update the status of a personal action or project task (supports recurring action check-in by day).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Task or action ID."},
                "status": {"type": "string", "enum": ["planned", "active", "done"], "description": "Target status."},
                "day": {"type": "string", "description": "Optional YYYY-MM-DD occurrence date for recurring actions."},
            },
            "required": ["task_id", "status"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_review_draft",
        "description": "Create or update a weekly/monthly review record in selfManger SQLite.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "period_type": {"type": "string", "enum": ["weekly", "monthly"], "description": "Review period type."},
                "title": {"type": "string", "description": "Single-line review title."},
                "body": {"type": "string", "description": "Review body in Markdown."},
                "day": {"type": "string", "description": "Optional YYYY-MM-DD date inside the target week/month (defaults to today)."},
            },
            "required": ["period_type", "title", "body"],
            "additionalProperties": False,
        },
    },
)


class MCPServer:
    """Minimal JSON-RPC 2.0 MCP server over stdio (NDJSON or Content-Length framed)."""

    def __init__(self, bridge: AgentBridge) -> None:
        self.bridge = bridge

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        if name == "list_today_actions":
            return self.bridge.list_today_actions(
                day=args.get("day"),
                include_done=bool(args.get("include_done", True)),
            )
        if name == "list_plans":
            return self.bridge.list_plans(status=args.get("status", "all"))
        if name == "list_projects":
            return self.bridge.list_projects(include_archived=bool(args.get("include_archived", False)))
        if name == "get_project_overview":
            return self.bridge.get_project_overview(args.get("project_id", ""))
        if name == "list_project_tasks":
            return self.bridge.list_project_tasks(
                args.get("project_id", ""),
                status=args.get("status", "all"),
            )
        if name == "create_action":
            return self.bridge.create_action(
                args.get("title", ""),
                due_date=args.get("due_date"),
                priority=args.get("priority", "medium"),
                project_id=args.get("project_id"),
                plan_id=args.get("plan_id"),
                notes=args.get("notes", ""),
            )
        if name == "create_project_task":
            return self.bridge.create_project_task(
                args.get("project_id", ""),
                args.get("title", ""),
                due_date=args.get("due_date"),
                priority=args.get("priority", "medium"),
                status=args.get("status", "planned"),
                notes=args.get("notes", ""),
            )
        if name == "set_task_status":
            return self.bridge.set_task_status(
                args.get("task_id", ""),
                args.get("status", ""),
                day=args.get("day"),
            )
        if name == "save_review_draft":
            return self.bridge.save_review_draft(
                args.get("period_type", ""),
                args.get("title", ""),
                args.get("body", ""),
                day=args.get("day"),
            )
        raise UserError(f"未知工具：{name}")

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return self._error(None, -32600, "Invalid Request")
        method = message.get("method")
        msg_id = message.get("id")
        is_notification = "id" not in message

        if not isinstance(method, str):
            return None if is_notification else self._error(msg_id, -32600, "Invalid Request")

        if method in {"notifications/initialized", "notifications/cancelled"}:
            return None

        if method == "initialize":
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            protocol = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
            return self._result(msg_id, {
                "protocolVersion": protocol,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            })

        if method == "ping":
            return self._result(msg_id, {})

        if method == "tools/list":
            return self._result(msg_id, {"tools": list(TOOLS)})

        if method == "tools/call":
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            tool_name = params.get("name")
            tool_args = params.get("arguments")
            if not isinstance(tool_name, str) or not tool_name:
                return self._error(msg_id, -32602, "Missing tool name")
            try:
                payload = self.call_tool(tool_name, tool_args)
                return self._result(msg_id, {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                    "isError": False,
                })
            except (UserError, ValueError, TypeError) as exc:
                return self._result(msg_id, {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                })

        if is_notification:
            return None
        return self._error(msg_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    def serve_stdio(self, stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
        reader = stdin or sys.stdin.buffer
        writer = stdout or sys.stdout.buffer
        while True:
            raw_line = reader.readline()
            if not raw_line:
                return 0
            stripped = raw_line.strip()
            if not stripped:
                continue
            framed = False
            if stripped.lower().startswith(b"content-length:"):
                framed = True
                try:
                    length = int(stripped.split(b":", 1)[1].strip())
                except ValueError:
                    continue
                while True:
                    header = reader.readline()
                    if not header or header in (b"\r\n", b"\n"):
                        break
                payload_bytes = reader.read(length)
                if not payload_bytes:
                    return 0
            else:
                payload_bytes = stripped

            try:
                message = json.loads(payload_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                response = self._error(None, -32700, "Parse error")
            else:
                response = self.handle_message(message)

            if response is not None:
                encoded = json.dumps(response, ensure_ascii=False).encode("utf-8")
                if framed:
                    writer.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
                else:
                    writer.write(encoded + b"\n")
                writer.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="selfManger-mcp",
        description="selfManger 本地 stdio MCP Server",
    )
    parser.add_argument("--data-dir", type=Path, help="覆盖应用数据目录（默认遵循本机配置/环境变量）")
    parser.add_argument("--workspace", type=Path, help="覆盖项目工作区根目录（默认读取 SQLite 设置）")
    options = parser.parse_args(argv)
    try:
        store = Store(options.data_dir)
        bridge = AgentBridge(store, workspace_root=options.workspace)
        return MCPServer(bridge).serve_stdio()
    except UserError as exc:
        sys.stderr.write(f"selfManger-mcp 启动失败：{exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
