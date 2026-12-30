"""Minimal local CLI for querying and updating selfManger from terminals or external Agents."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .agent_bridge import AgentBridge
from .domain import UserError
from .storage import Store


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="selfManger-cli",
        description="selfManger 本地命令行接口（读写 SQLite 个人行动、计划、项目任务与复盘）",
    )
    parser.add_argument("--data-dir", type=Path, help="覆盖应用数据目录（默认遵循本机配置/环境变量）")
    parser.add_argument("--workspace", type=Path, help="覆盖项目工作区根目录（默认读取 SQLite 设置）")
    parser.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 格式输出结果")

    sub = parser.add_subparsers(dest="command", required=True)

    today_cmd = sub.add_parser("today", help="查看今日（或指定日期）工作台行动")
    today_cmd.add_argument("--day", help="日期 YYYY-MM-DD（默认今天）")
    today_cmd.add_argument("--open-only", action="store_true", help="仅显示未完成行动")

    plans_cmd = sub.add_parser("plans", help="查看长期计划列表")
    plans_cmd.add_argument("--status", default="all", choices=("all", "planned", "active", "done", "archived"))

    projects_cmd = sub.add_parser("projects", help="列出当前工作区登记的项目")
    projects_cmd.add_argument("--all", action="store_true", dest="include_archived", help="包含已归档项目")

    project_cmd = sub.add_parser("project", help="查看单个项目概览、里程碑与任务统计")
    project_cmd.add_argument("project_id", help="项目编号，例如 P-2026-010")

    tasks_cmd = sub.add_parser("tasks", help="查看指定项目的 SQLite 任务列表")
    tasks_cmd.add_argument("project_id", help="项目编号，例如 P-2026-010")
    tasks_cmd.add_argument("--status", default="all", choices=("all", "open", "done"))

    add_action_cmd = sub.add_parser("add-action", help="新建一条个人行动")
    add_action_cmd.add_argument("title", help="行动标题")
    add_action_cmd.add_argument("--due", dest="due_date", help="排期日期 YYYY-MM-DD")
    add_action_cmd.add_argument("--priority", default="medium", choices=("high", "medium", "low"))
    add_action_cmd.add_argument("--project", dest="project_id", help="关联项目编号")
    add_action_cmd.add_argument("--plan", dest="plan_id", help="关联长期计划编号")
    add_action_cmd.add_argument("--notes", default="", help="备注说明")

    add_task_cmd = sub.add_parser("add-task", help="为指定活跃项目新建一条项目任务并同步快照")
    add_task_cmd.add_argument("project_id", help="项目编号")
    add_task_cmd.add_argument("title", help="任务标题")
    add_task_cmd.add_argument("--due", dest="due_date", help="排期日期 YYYY-MM-DD")
    add_task_cmd.add_argument("--priority", default="medium", choices=("high", "medium", "low"))
    add_task_cmd.add_argument("--status", default="planned", choices=("planned", "active", "done"))
    add_task_cmd.add_argument("--notes", default="", help="备注说明")

    status_cmd = sub.add_parser("status", help="更新个人行动或项目任务状态")
    status_cmd.add_argument("task_id", help="任务或行动 ID")
    status_cmd.add_argument("status", choices=("planned", "active", "done"))
    status_cmd.add_argument("--day", help="周期行动打卡日期 YYYY-MM-DD（默认今天）")

    review_cmd = sub.add_parser("review", help="创建或更新周/月复盘")
    review_cmd.add_argument("period_type", choices=("weekly", "monthly"))
    review_cmd.add_argument("title", help="复盘标题")
    body_group = review_cmd.add_mutually_exclusive_group(required=True)
    body_group.add_argument("--body", help="复盘正文（Markdown）")
    body_group.add_argument("--body-file", type=Path, help="从 UTF-8 文件读取复盘正文")
    review_cmd.add_argument("--day", help="目标周期内任意日期 YYYY-MM-DD（默认今天）")

    return parser


def _format_human(command: str, data: dict[str, Any]) -> str:
    if command == "today":
        lines = [f"今日行动（{data['day']}）— 已完成 {data['done']}/{data['total']}，待办 {data['pending']}"]
        if not data["actions"]:
            lines.append("  （无符合条件的行动）")
        for item in data["actions"]:
            mark = "x" if item["done"] else ("~" if item["status"] == "active" else " ")
            tags = []
            if item["overdue"]:
                tags.append("逾期")
            if item["repeat"]:
                tags.append(f"周期:{item['repeat']}")
            if item["project_id"]:
                tags.append(item["project_id"])
            suffix = f" [{' | '.join(tags)}]" if tags else ""
            lines.append(f"  [{mark}] {item['title']}{suffix}  ({item['id']})")
        return "\n".join(lines)

    if command == "plans":
        lines = [f"长期计划（共 {data['count']} 项）"]
        for item in data["plans"]:
            due = f" · 截止 {item['due_date']}" if item["due_date"] else ""
            lines.append(f"  - [{item['status']}] {item['title']}{due}  ({item['id']})")
        return "\n".join(lines)

    if command == "projects":
        lines = [f"项目工作区：{data['workspace']}（共 {data['count']} 个项目）"]
        for item in data["projects"]:
            fmt = "v2" if item["is_v2"] else "legacy"
            lines.append(f"  - {item['id']}  {item['name']}  [{item['state']} / {fmt}]")
        return "\n".join(lines)

    if command == "project":
        tc = data["task_counts"]
        ms = data["milestones"]
        lines = [
            f"{data['id']} — {data['name']} [{data['state']}]",
            f"目录：{data['directory']}",
            f"任务：{tc['done']}/{tc['total']} 已完成（进行中 {tc['active']}，未完成 {tc['open']}）",
            f"里程碑：{ms['done']}/{ms['total']} 已完成",
        ]
        for row in ms["items"]:
            lines.append(f"  * {row.get('id', '')} {row.get('name', '')} [{row.get('status', '')}]")
        return "\n".join(lines)

    if command == "tasks":
        lines = [f"{data['project_id']} {data['project_name']} — 任务（共 {data['count']} 项）"]
        for item in data["tasks"]:
            mark = "x" if item["done"] else ("~" if item["status"] == "active" else " ")
            due = f" · {item['due_date']}" if item["due_date"] else ""
            lines.append(f"  [{mark}] {item['title']}{due}  ({item['id']})")
        return "\n".join(lines)

    if command == "add-action":
        item = data["action"]
        return f"已创建行动：{item['title']} ({item['id']})"

    if command == "add-task":
        item = data["task"]
        backup_state = (data.get("backup") or {}).get("state", "unknown")
        return f"已创建项目任务：{item['title']} ({item['id']})，快照状态：{backup_state}"

    if command == "status":
        item = data["task"]
        return f"已更新任务状态：{item['title']} -> {item['status']} ({item['id']})"

    if command == "review":
        rev = data["review"]
        verb = "已更新" if data["updated_existing"] else "已创建"
        return f"{verb}复盘：{rev['title']} [{rev['period_key']}] ({rev['start_date']} ~ {rev['end_date']})"

    return json.dumps(data, ensure_ascii=False, indent=2)


def run_cli(argv: list[str] | None = None, *, stdout=None, stderr=None) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    parser = _build_parser()
    options = parser.parse_args(argv)
    try:
        store = Store(options.data_dir)
        bridge = AgentBridge(store, workspace_root=options.workspace)
        cmd = options.command
        if cmd == "today":
            result = bridge.list_today_actions(day=options.day, include_done=not options.open_only)
        elif cmd == "plans":
            result = bridge.list_plans(status=options.status)
        elif cmd == "projects":
            result = bridge.list_projects(include_archived=options.include_archived)
        elif cmd == "project":
            result = bridge.get_project_overview(options.project_id)
        elif cmd == "tasks":
            result = bridge.list_project_tasks(options.project_id, status=options.status)
        elif cmd == "add-action":
            result = bridge.create_action(
                options.title,
                due_date=options.due_date,
                priority=options.priority,
                project_id=options.project_id,
                plan_id=options.plan_id,
                notes=options.notes,
            )
        elif cmd == "add-task":
            result = bridge.create_project_task(
                options.project_id,
                options.title,
                due_date=options.due_date,
                priority=options.priority,
                status=options.status,
                notes=options.notes,
            )
        elif cmd == "status":
            result = bridge.set_task_status(options.task_id, options.status, day=options.day)
        elif cmd == "review":
            body = options.body_file.read_text(encoding="utf-8-sig") if options.body_file else options.body
            result = bridge.save_review_draft(options.period_type, options.title, body, day=options.day)
        else:
            raise UserError(f"未知命令：{cmd}")
    except (UserError, OSError, ValueError) as exc:
        if options.as_json:
            err.write(json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n")
        else:
            err.write(f"错误：{exc}\n")
        return 2

    if options.as_json:
        out.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        out.write(_format_human(options.command, result) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
