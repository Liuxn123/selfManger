"""One-way, integrity-checked Markdown snapshots of SQLite project tasks."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import hashlib
import json
import re
import sqlite3

from .action_center import ActionCenter, is_personal_action
from .domain import UserError


START = "<!-- selfManger:project-task-backup:start -->"
END = "<!-- selfManger:project-task-backup:end -->"
_FIELDS = ("id", "title", "source", "status", "due_date", "priority", "kind",
           "goal_id", "notes", "completion_note")


def _project_owned_tasks(store, workspace, identity: str) -> list[dict]:
    rows = ActionCenter(store).project_tasks(identity, str(workspace.root))
    return sorted((dict(row) for row in rows if not is_personal_action(row)),
                  key=lambda row: (row.get("source", ""), row.get("title", "").casefold(), row.get("id", "")))


def _database_digest(identity: str, rows: list[dict]) -> str:
    payload = [{key: row.get(key) for key in _FIELDS} for row in rows]
    encoded = json.dumps([identity, payload], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _cell(value) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>") or "-"


def _body(rows: list[dict], generated_at: str) -> str:
    lines = [f"快照生成时间：{generated_at}", "", "此文件由主 SQLite 单向生成，仅用于项目内查看和备份。请在 selfManger 中编辑任务；个人计划与待办不复制到这里。", "",
             "| ID | 任务 | 来源 | 状态 | 日期 | 优先级 | 类型 | 目标 ID | 备注 | 完成记录 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for row in rows:
        values = [row.get("id"), row.get("title"), "AI" if row.get("source") == "ai" else "项目",
                  row.get("status"), row.get("due_date"), row.get("priority"), row.get("kind"),
                  row.get("goal_id"), row.get("notes"), row.get("completion_note")]
        lines.append("| " + " | ".join(_cell(value) for value in values) + " |")
    if not rows:
        lines.append("\n当前没有项目任务。")
    return "\n".join(lines) + "\n"


def render_project_task_backup(identity: str, project_name: str, rows: list[dict], *,
                               generated_at: str | None = None) -> str:
    """Render a deterministic, bounded-to-project snapshot with a protected block."""
    generated_at = generated_at or datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
    rows = sorted((dict(row) for row in rows if not row.get("personal")),
                  key=lambda row: (row.get("source", ""), row.get("title", "").casefold(), row.get("id", "")))
    digest = _database_digest(identity, rows)
    body = _body(rows, generated_at)
    body_digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    section = (START + "\n<!-- selfManger:payload-sha256:" + body_digest + " -->\n"
               + "<!-- selfManger:sqlite-sha256:" + digest + " -->\n" + body + END)
    return ("---\ntitle: " + json.dumps(project_name + " 项目任务备份", ensure_ascii=False)
            + "\ntype: project-task-snapshot\nproject_id: " + identity
            + "\ntags: [project, task-backup]\n---\n\n# " + project_name + " · 项目任务备份\n\n"
            + "来源：selfManger 主 SQLite。手工修改本文件不会更新应用任务。\n\n"
            + section + "\n")


def _section(text: str):
    if text.count(START) != 1 or text.count(END) != 1:
        raise UserError("项目任务备份标记缺失或重复；为保护文件，未覆盖。")
    start = text.index(START)
    end = text.index(END)
    if end < start:
        raise UserError("项目任务备份标记顺序无效；为保护文件，未覆盖。")
    inner = text[start + len(START):end]
    if not inner.startswith("\n"):
        raise UserError("项目任务备份标记区格式无效；为保护文件，未覆盖。")
    lines = inner[1:].split("\n", 2)
    if len(lines) != 3:
        raise UserError("项目任务备份内容不完整；为保护文件，未覆盖。")
    payload_match = re.fullmatch(r"<!-- selfManger:payload-sha256:([0-9a-f]{64}) -->", lines[0])
    sqlite_match = re.fullmatch(r"<!-- selfManger:sqlite-sha256:([0-9a-f]{64}) -->", lines[1])
    body = lines[2]
    if (not payload_match or not sqlite_match
            or hashlib.sha256(body.encode("utf-8")).hexdigest() != payload_match.group(1)):
        raise UserError("项目任务备份区被手工修改或已损坏；原文保留，未覆盖。")
    return start, end + len(END), sqlite_match.group(1)


def project_task_backup_status(store, workspace, identity: str) -> dict:
    project = workspace.project(identity)
    try:
        rows = _project_owned_tasks(store, workspace, identity)
    except (OSError, sqlite3.Error, UserError, RuntimeError) as exc:
        return {"state": "unavailable", "path": str(workspace.path(project["path"] + "/任务/项目任务.md")),
                "task_count": None, "error": str(exc)}
    digest = _database_digest(identity, rows)
    path = workspace.path(project["path"] + "/任务/项目任务.md")
    if not path.exists():
        return {"state": "missing", "path": str(path), "task_count": len(rows)}
    try:
        text = workspace.read(path)
        _start, _end, saved_digest = _section(text)
    except (OSError, UserError) as exc:
        return {"state": "conflict", "path": str(path), "task_count": len(rows), "error": str(exc)}
    return {"state": "current" if saved_digest == digest else "stale",
            "path": str(path), "task_count": len(rows)}


def write_project_task_backup(store, workspace, identity: str, context=None) -> dict:
    """Update only the selfManger-owned region; refuse edited or unmarked files."""
    with workspace.lock("ProjectTaskBackup"):
        project = workspace.project(identity)
        rows = _project_owned_tasks(store, workspace, identity)
        if context:
            context.checkpoint()
        path = workspace.path(project["path"] + "/任务/项目任务.md")
        path.parent.mkdir(parents=True, exist_ok=True)
        updated = render_project_task_backup(identity, project["name"], rows)
        if not path.exists():
            workspace.write(path, updated)
        else:
            before = workspace.read(path)
            start, end, _saved_digest = _section(before)
            start_new, end_new, _ = _section(updated)
            replacement = updated[start_new:end_new]
            after = before[:start] + replacement + before[end:]
            workspace.write(path, after, before)
        return {"project_id": identity, "path": str(path), "task_count": len(rows), "sqlite_sha256": _database_digest(identity, rows)}
