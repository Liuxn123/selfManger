"""Controlled local service bridge exposing selfManger SQLite & project data to CLI and MCP."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from .action_center import ActionCenter, is_personal_action
from .domain import UserError
from .project_read_models import milestone_rows, milestone_snapshot, overview_snapshot
from .project_workspaces import ProjectWorkspace
from .runtime import TaskContext
from .storage import Store


def _parse_iso_day(value: str | None, *, default: date | None = None) -> date:
    if value is None or not str(value).strip():
        if default is not None:
            return default
        raise UserError("日期不能为空，请使用 YYYY-MM-DD 格式。")
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise UserError(f"日期格式无效（需要 YYYY-MM-DD）：{value}") from exc


def _compact_action(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "status": row["status"],
        "done": bool(row.get("done", row["status"] == "done")),
        "priority": row.get("priority", "medium"),
        "due_date": row.get("due_date"),
        "occurrence_day": row.get("occurrence_day", row.get("due_date")),
        "scheduled_time": row.get("scheduled_time", ""),
        "repeat": row.get("repeat", ""),
        "overdue": bool(row.get("overdue", False)),
        "project_id": row.get("project_id"),
        "goal_id": row.get("goal_id"),
        "plan_title": row.get("plan_title", ""),
        "personal": bool(row.get("personal", is_personal_action(row))),
        "notes": row.get("notes", ""),
    }


class AgentBridge:
    """Thin, safe facade over Store, ActionCenter, and ProjectWorkspace."""

    def __init__(self, store: Store, workspace_root: Path | None = None) -> None:
        self.store = store
        self.actions = ActionCenter(store)
        self._explicit_workspace = workspace_root.expanduser().resolve() if workspace_root else None

    def _workspace(self) -> ProjectWorkspace | None:
        root = self._explicit_workspace
        if root is None:
            configured = self.store.setting("project_workspace", "")
            if not configured:
                return None
            root = Path(configured).expanduser().resolve()
        workspace = ProjectWorkspace(root)
        if not workspace.registry_path.is_file():
            return None
        return workspace

    def _require_workspace(self) -> ProjectWorkspace:
        workspace = self._workspace()
        if workspace is None:
            raise UserError("尚未配置有效的项目工作区，请先在 selfManger 中选择工作区或传入 --workspace。")
        return workspace

    def _active_project_keys(self) -> set[tuple[str, str]]:
        try:
            workspace = self._workspace()
        except UserError:
            return set()
        if workspace is None:
            return set()
        try:
            listed = workspace.list_projects(TaskContext())["projects"]
        except UserError:
            return set()
        root_str = str(workspace.root)
        return {(root_str, item["id"]) for item in listed if item.get("state") != "archived"}

    def _find_project(self, project_id: str) -> tuple[ProjectWorkspace, dict[str, Any]]:
        clean_id = str(project_id or "").strip()
        if not clean_id:
            raise UserError("请提供项目编号（project_id）。")
        workspace = self._require_workspace()
        listed = workspace.list_projects(TaskContext())["projects"]
        for item in listed:
            if item["id"] == clean_id:
                return workspace, item
        raise UserError(f"未在当前工作区找到项目：{clean_id}")

    def list_today_actions(self, *, day: str | None = None, include_done: bool = True) -> dict[str, Any]:
        target_day = _parse_iso_day(day, default=date.today())
        rows = self.actions.actions(
            "today",
            day=target_day,
            workbench_projects=self._active_project_keys(),
        )
        done_count = sum(1 for row in rows if row["done"])
        total_count = len(rows)
        if not include_done:
            rows = [row for row in rows if not row["done"]]
        return {
            "day": target_day.isoformat(),
            "total": total_count,
            "done": done_count,
            "pending": total_count - done_count,
            "actions": [_compact_action(row) for row in rows],
        }

    def list_plans(self, *, status: str = "all") -> dict[str, Any]:
        clean_status = str(status or "all").strip().lower()
        if clean_status not in {"all", "planned", "active", "done", "archived"}:
            raise UserError("计划状态过滤值无效，应为 all/planned/active/done/archived。")
        plans = self.actions.plans()
        if clean_status != "all":
            plans = [plan for plan in plans if plan.get("status") == clean_status]
        return {
            "count": len(plans),
            "plans": [
                {
                    "id": plan["id"],
                    "title": plan["title"],
                    "status": plan["status"],
                    "due_date": plan.get("due_date"),
                    "start_date": plan.get("start_date"),
                    "progress": plan.get("progress", 0),
                    "project_id": plan.get("project_id"),
                    "notes": plan.get("notes", ""),
                }
                for plan in plans
            ],
        }

    def list_projects(self, *, include_archived: bool = False) -> dict[str, Any]:
        workspace = self._require_workspace()
        listed = workspace.list_projects(TaskContext())["projects"]
        items = []
        for project in listed:
            if not include_archived and project.get("state") == "archived":
                continue
            items.append({
                "id": project["id"],
                "name": project.get("name", ""),
                "state": project.get("state", "unknown"),
                "path": project.get("path", ""),
                "directory": project.get("directory", ""),
                "is_v2": workspace.is_v2_project(project),
                "error": project.get("error", ""),
            })
        return {
            "workspace": str(workspace.root),
            "count": len(items),
            "projects": items,
        }

    def get_project_overview(self, project_id: str) -> dict[str, Any]:
        workspace, project = self._find_project(project_id)
        status_rel = workspace.status_relative(project)
        handoff_rel = workspace.handoff_relative(project)
        milestones_rel = workspace.milestones_relative(project)
        status_path = workspace.path(project["path"] + "/" + status_rel)
        handoff_path = workspace.path(project["path"] + "/" + handoff_rel)
        milestones_path = workspace.path(project["path"] + "/" + milestones_rel)

        status_text = workspace.read(status_path) if status_path.is_file() else ""
        handoff_text = workspace.read(handoff_path) if handoff_path.is_file() else ""
        milestones_text = workspace.read(milestones_path) if milestones_path.is_file() else ""

        snapshot = overview_snapshot(status_text, handoff_text, [])
        parsed_milestones = milestone_rows(milestones_text) if milestones_text else []
        ms_summary = milestone_snapshot(parsed_milestones)
        tasks = self.actions.project_tasks(project["id"], str(workspace.root))
        done_tasks = sum(1 for task in tasks if task.get("done", task["status"] == "done"))
        active_tasks = sum(1 for task in tasks if task["status"] == "active")

        return {
            "id": project["id"],
            "name": project.get("name", ""),
            "state": project.get("state", "unknown"),
            "directory": project.get("directory", ""),
            "is_v2": workspace.is_v2_project(project),
            "updated": snapshot["updated"],
            "goals": snapshot["goals"],
            "progress": snapshot["progress"],
            "risks": snapshot["risks"],
            "recent_entries": snapshot["recent_entries"],
            "milestones": {
                "total": ms_summary["total"],
                "done": ms_summary["done"],
                "items": parsed_milestones,
            },
            "task_counts": {
                "total": len(tasks),
                "done": done_tasks,
                "active": active_tasks,
                "open": len(tasks) - done_tasks,
            },
        }

    def list_project_tasks(self, project_id: str, *, status: str = "all") -> dict[str, Any]:
        clean_status = str(status or "all").strip().lower()
        if clean_status not in {"all", "open", "done"}:
            raise UserError("任务状态过滤值无效，应为 all/open/done。")
        workspace, project = self._find_project(project_id)
        rows = self.actions.project_tasks(project["id"], str(workspace.root))
        if clean_status == "open":
            rows = [row for row in rows if not row.get("done", row["status"] == "done")]
        elif clean_status == "done":
            rows = [row for row in rows if row.get("done", row["status"] == "done")]
        return {
            "project_id": project["id"],
            "project_name": project.get("name", ""),
            "count": len(rows),
            "tasks": [_compact_action(row) for row in rows],
        }

    def create_action(
        self,
        title: str,
        *,
        due_date: str | None = None,
        priority: str = "medium",
        project_id: str | None = None,
        plan_id: str | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        project_root = None
        clean_project_id = str(project_id or "").strip() or None
        if clean_project_id:
            workspace, _ = self._find_project(clean_project_id)
            project_root = str(workspace.root)
        parsed_due = _parse_iso_day(due_date).isoformat() if due_date else None
        created = self.actions.save_action({
            "title": str(title or "").strip(),
            "kind": "task",
            "status": "planned",
            "priority": str(priority or "medium").strip().lower(),
            "due_date": parsed_due,
            "project_id": clean_project_id,
            "project_root": project_root,
            "goal_id": str(plan_id or "").strip() or None,
            "notes": str(notes or ""),
        })
        return {"action": _compact_action(created)}

    def create_project_task(
        self,
        project_id: str,
        title: str,
        *,
        due_date: str | None = None,
        priority: str = "medium",
        status: str = "planned",
        notes: str = "",
    ) -> dict[str, Any]:
        workspace, project = self._find_project(project_id)
        workspace.require_active_project(project["id"])
        parsed_due = _parse_iso_day(due_date).isoformat() if due_date else None
        created = self.actions.save_project_task({
            "title": str(title or "").strip(),
            "kind": "task",
            "status": str(status or "planned").strip().lower(),
            "priority": str(priority or "medium").strip().lower(),
            "due_date": parsed_due,
            "project_id": project["id"],
            "project_root": str(workspace.root),
            "notes": str(notes or ""),
        })
        backup = self.actions.sync_project_task_backup(workspace, project["id"])
        return {"task": _compact_action(created), "backup": backup}

    def set_task_status(
        self,
        task_id: str,
        status: str,
        *,
        day: str | None = None,
    ) -> dict[str, Any]:
        clean_id = str(task_id or "").strip()
        clean_status = str(status or "").strip().lower()
        if not clean_id:
            raise UserError("请提供任务编号（task_id）。")
        record = self.store.planned_task(clean_id)
        if not record:
            raise UserError(f"未找到任务：{clean_id}")
        target_day = _parse_iso_day(day, default=date.today()).isoformat()
        updated = self.actions.set_project_task_status(
            clean_id,
            clean_status,
            expected=record,
            day=target_day,
        )
        backup = None
        if not is_personal_action(record) and record.get("project_id") and record.get("project_root"):
            try:
                workspace = ProjectWorkspace(Path(record["project_root"]))
                if workspace.registry_path.is_file():
                    backup = self.actions.sync_project_task_backup(workspace, record["project_id"])
            except UserError as exc:
                backup = {"state": "conflict", "error": str(exc)}
        return {"task": _compact_action(updated), "backup": backup}

    def save_review_draft(
        self,
        period_type: str,
        title: str,
        body: str,
        *,
        day: str | None = None,
    ) -> dict[str, Any]:
        clean_type = str(period_type or "").strip().lower()
        if clean_type not in {"weekly", "monthly"}:
            raise UserError("复盘周期必须是 weekly 或 monthly。")
        target_day = _parse_iso_day(day, default=date.today())
        weekly_period, monthly_period = ActionCenter.review_periods(target_day)
        start_day, end_day, period_key = weekly_period if clean_type == "weekly" else monthly_period
        existing = next((item for item in self.actions.reviews() if item["period_key"] == period_key), None)
        values: dict[str, Any] = {
            "period_type": clean_type,
            "period_key": period_key,
            "title": str(title or "").strip(),
            "start_date": start_day.isoformat(),
            "end_date": end_day.isoformat(),
            "body": str(body or ""),
        }
        identity = None
        if existing:
            identity = existing["id"]
            values["_expected"] = existing
            values["created_at"] = existing.get("created_at")
        saved = self.actions.save_review(values, identity)
        return {
            "updated_existing": bool(existing),
            "review": {
                "id": saved["id"],
                "period_key": saved["period_key"],
                "period_type": saved["period_type"],
                "title": saved["title"],
                "start_date": saved["start_date"],
                "end_date": saved["end_date"],
                "body": saved["body"],
                "updated_at": saved["updated_at"],
            },
        }
