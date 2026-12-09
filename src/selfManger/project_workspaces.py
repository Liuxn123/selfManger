"""Project lifecycle compatible with the user's projects.json v2 convention."""
from __future__ import annotations

import hashlib
import copy
import json
import os
import re
import shutil
import socket
import stat
import subprocess
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4
from urllib.parse import quote

from .domain import Cancelled, UserError
from .naming import temporary_path
from .runtime import TaskContext
from .project_prompts import AGENT_WORKFLOW, prompt_document
from .project_initialization import (validate_selection, initialization_files,
                                    MANAGEMENT_DIRECTORIES, load_project_defaults)
from .project_skill_copies import PROJECT_SKILL_ROOTS, prepare_skill_copies, copy_project_skills
from .project_shortcuts import ProjectShortcuts

STATES = {"candidate": "待开展", "active": "进行中", "paused": "暂停", "completed": "已完成", "archived": "已归档"}
MANAGEMENT_FILES = ("README.md", "AGENTS.md", "CLAUDE.md", "PLAN.md", "PROGRESS.md",
                    "agent/README.md", "agent/STATUS.md", "agent/TASKS.md",
                    "agent/PROJECT.md", "agent/MEMORY.md",
                    "agent/HANDOFF.md", "agent/MILESTONES.md", "agent/PROMPTS.md")
LEGACY_MANAGEMENT_FILES = ("agent/TASKS-AI.md", "agent/TASKS-MANUAL.md")
OPTIONAL_MANAGEMENT_FILES = {
    "CLAUDE.md", "PLAN.md", "PROGRESS.md",
    "agent/README.md", "agent/STATUS.md", "agent/TASKS.md", "agent/HANDOFF.md",
    "agent/PROJECT.md", "agent/MEMORY.md", "agent/MILESTONES.md", "agent/PROMPTS.md",
}
DEFAULT_VAULT_SUBDIRS = MANAGEMENT_DIRECTORIES


def today() -> str:
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def linked(path: Path) -> bool:
    try:
        return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except FileNotFoundError:
        return False


def optional_field(text: str, name: str) -> str | None:
    # Accept older STATUS files whose closing delimiter is immediately joined
    # to the following Markdown heading (for example `---# ...`).
    front = re.match(r"\A---\r?\n(.*?)\r?\n---(?=\r?\n|$|#)", text, re.S)
    values = re.findall(r"^" + re.escape(name) + r":[ \t]*(.*)$", front.group(1), re.M) if front else []
    if not front or len(values) > 1:
        raise UserError(f"管理文档缺少或重复字段：{name}")
    return values[0].strip().strip('\"\'') if values else None


def field(text: str, name: str) -> str:
    value = optional_field(text, name)
    if value is None:
        raise UserError(f"管理文档缺少或重复字段：{name}")
    return value


def replace_state(text: str, state: str) -> str:
    field(text, "status")
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?=\r?\n|$|#)", text, re.S)
    if not match:
        raise UserError("STATUS 缺少有效 frontmatter。")
    front, body = match.group(1), text[match.end():]
    front = re.sub(r"(?m)^status:.*$", "status: " + state, front)
    if re.search(r"(?m)^updated:", front):
        front = re.sub(r"(?m)^updated:.*$", "updated: " + today(), front)
    else:
        front = front.rstrip("\r\n") + "\nupdated: " + today()
    body = re.sub(r"(?m)^- 生命周期：.*$", "- 生命周期：" + state, body)
    if body and not body.startswith(("\n", "\r")):
        body = "\n" + body
    return "---\n" + front.rstrip("\r\n") + "\n---" + body


def lifecycle_state(text: str) -> str:
    """Read the project lifecycle from STATUS rather than inferring it from its folder."""
    return field(text, "status")


def replace_frontmatter_value(text: str, name: str, value: str | None) -> str:
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?=\r?\n|$|#)", text, re.S)
    if not match:
        raise UserError("STATUS 缺少有效 frontmatter。")
    front = match.group(1)
    pattern = r"(?m)^" + re.escape(name) + r":[^\r\n]*\r?\n?"
    front = re.sub(pattern, "", front)
    if value is not None:
        front = front.rstrip("\r\n") + f"\n{name}: {value}\n"
    body = text[match.end():]
    if body and not body.startswith(("\n", "\r")):
        body = "\n" + body
    return "---\n" + front.rstrip("\r\n") + "\n---" + body


class ProjectWorkspace:
    def __init__(self, root: Path):
        selected = Path(os.path.abspath(root.expanduser()))
        if linked(selected):
            raise UserError("请选择实际工作区根目录，不能使用目录联接入口。")
        self.root = selected.resolve()
        self.path("")
        self.registry_path = self.path("agent/projects.json")

    def path(self, relative: str, allow_link: bool = False) -> Path:
        part = Path(relative)
        if part.anchor or ".." in part.parts or re.search(r'[<>:"|?*\x00-\x1f]', relative):
            raise UserError("工作区路径越界。")
        result = self.root / part
        for parent in reversed(self.root.parents):
            if linked(parent):
                raise UserError("工作区父目录不能是联接或符号链接。")
        chain = [self.root]
        for component in part.parts:
            chain.append(chain[-1] / component)
        for candidate in chain:
            if linked(candidate) and not (allow_link and candidate == result):
                raise UserError("管理路径不能穿过联接或符号链接：" + str(candidate))
        return result

    @staticmethod
    def read(path: Path) -> str:
        if path.stat().st_size > 2_000_000:
            raise UserError("管理文件过大，请先检查内容。")
        return path.read_text(encoding="utf-8-sig")

    def registry(self) -> dict:
        if hasattr(self, "_read_registry"):
            return copy.deepcopy(self._read_registry)
        try:
            data = json.loads(self.read(self.registry_path))
        except (OSError, ValueError) as exc:
            raise UserError("未找到有效的 agent/projects.json；请选择工作区或初始化新的空工作区。") from exc
        if (not isinstance(data, dict) or data.get("schema_version") != 2
                or not isinstance(data.get("projects"), list) or not isinstance(data.get("issued_ids"), list)):
            raise UserError("需要 projects.json v2 登记表。")
        ids, paths, entries = set(), set(), set()
        issued = data["issued_ids"]
        if (any(not isinstance(i, str) for i in issued) or len(set(issued)) != len(issued)
                or any(not re.fullmatch(r"P-\d{4}-\d{3}", i) or i.endswith("000") for i in issued)):
            raise UserError("已发编号清单有重复或无效编号。")
        for item in data["projects"]:
            if not isinstance(item, dict):
                raise UserError("项目登记条目必须是对象。")
            identity, name, relative = item.get("id", ""), item.get("name", ""), item.get("path", "")
            if (not isinstance(identity, str) or not isinstance(name, str) or not isinstance(relative, str)
                    or not name or any(c in name for c in "\r\n|")
                    or not re.fullmatch(r"projects/[^/\\]+", relative)):
                raise UserError("项目名称或登记路径无效。")
            description = item.get("description", "")
            if not isinstance(description, str) or len(description) > 4000:
                raise UserError("项目介绍无效或超过 4000 个字符。")
            if item.get("legacy") is True:
                if identity != "L-" + name:
                    raise UserError("旧项目登记不一致。")
            else:
                folder_name = item.get("folder_name")
                if folder_name is not None and (not isinstance(folder_name, str)
                                                or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", folder_name)):
                    raise UserError("项目英文目录名不符合命名规范。")
                expected_folder = identity + "-" + (folder_name or name)
                if item.get("legacy") is not False or identity not in issued or Path(relative).name != expected_folder:
                    raise UserError("项目编号、名称与目录不一致。")
            entry = item.get("vault_entry")
            link_policy = item.get("link_policy")
            if not isinstance(link_policy, str) or link_policy not in {"junction", "symlink", "external", "plain-text"}:
                raise UserError("项目入口策略无效。")
            if entry is not None and (not isinstance(entry, str)
                                      or entry and not re.fullmatch(r"myself/03-项目/[^/\\]+", entry)):
                raise UserError("Obsidian 入口无效。")
            if identity in ids or relative in paths or entry and entry in entries:
                raise UserError("项目登记重复。")
            ids.add(identity); paths.add(relative)
            if entry:
                entries.add(entry)
                self.path(entry, allow_link=True)
            if item.get("vault_scope"):
                if item["vault_scope"] != "documents" or not entry:
                    raise UserError("项目文档入口范围无效。")
                self._document_subdirs(item)
            self.path(relative)
        return data

    def read_snapshot(self) -> ProjectWorkspace:
        """Validate the registry once for a single background read operation.

        File access still goes through path(), including its link/boundary checks.
        Never retain this snapshot between refreshes or use it for mutations.
        """
        snapshot = ProjectWorkspace(self.root)
        snapshot._read_registry = self.registry()
        return snapshot

    @contextmanager
    def lock(self, action: str):
        lock = self.path("agent/.manage.lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            stream = lock.open("x", encoding="utf-8")
        except FileExistsError as exc:
            raise UserError("工作区已有管理锁。请等待其他工具完成；残留锁需要核对进程后处理。") from exc
        with stream:
            json.dump({"pid": os.getpid(), "host": socket.gethostname(), "action": action, "root": str(self.root), "started_at": datetime.now(timezone.utc).isoformat()}, stream)
            stream.flush(); os.fsync(stream.fileno())
        try:
            yield
        finally:
            lock.unlink()

    def write(self, path: Path, text: str, expected: str | None = None):
        relative = path.relative_to(self.root).as_posix()
        self.path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        if expected is None:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            return
        if self.read(path) != expected:
            raise UserError("管理文件已被其他程序修改，停止覆盖：" + str(path))
        temporary = temporary_path(path, uuid4().hex)
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text); stream.flush(); os.fsync(stream.fileno())
        if self.read(path) != expected:
            temporary.unlink()
            raise UserError("管理文件在写入前发生变化，停止覆盖。")
        os.replace(temporary, path)

    def save_registry(self, data: dict, expected: str):
        data["updated"] = today()
        self.write(self.registry_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", expected)

    def initialize(self, context: TaskContext) -> dict:
        if self.root.exists() and any(self.root.iterdir()):
            raise UserError("初始化工作区需要一个新目录或空目录，不会重建已有工作区。")
        self.root.mkdir(parents=True, exist_ok=True)
        with self.lock("Initialize"):
            for area in ("projects", "myself/03-项目"):
                self.path(area).mkdir(parents=True, exist_ok=True)
            self.write(self.registry_path, json.dumps({"schema_version": 2, "updated": today(), "projects": [], "issued_ids": []}, indent=2) + "\n")
            self.write(self.path("AGENTS.md"), "# 工作区规则\n\n编号不复用；身份与路径以 agent/projects.json 为准。\n进度以项目 STATUS 为准，任务只维护 TASKS 指定的真源，日志追加到 HANDOFF。\n项目之间默认隔离，不读凭据；创建与移动先检查冲突。\n同步副本不能同时分配编号；同一时刻由一台电脑管理本工作区。\n")
            self.write(self.path("agent/templates/project-defaults.json"),
                       json.dumps(load_project_defaults(), ensure_ascii=False, indent=2) + "\n")
            self.update_indexes(self.registry())
        context.log("已初始化工作区管理结构；未创建 Git 仓库或定时任务。")
        return {"workspace": str(self.root), "initialized": True}

    def status_relative(self, item: dict) -> str:
        """Resolve lifecycle file: legacy agent/STATUS.md if present, else v2 PLAN.md."""
        if (self.path(item["path"] + "/agent/STATUS.md")).is_file():
            return "agent/STATUS.md"
        if (self.path(item["path"] + "/PLAN.md")).is_file():
            return "PLAN.md"
        return "agent/STATUS.md"

    def handoff_relative(self, item: dict) -> str:
        """Resolve progress/handoff log: legacy agent/HANDOFF.md if present, else v2 PROGRESS.md."""
        if (self.path(item["path"] + "/agent/HANDOFF.md")).is_file():
            return "agent/HANDOFF.md"
        if (self.path(item["path"] + "/PROGRESS.md")).is_file():
            return "PROGRESS.md"
        return "agent/HANDOFF.md"

    def milestones_relative(self, item: dict) -> str:
        """Resolve milestone document: legacy agent/MILESTONES.md if present, else v2 PLAN.md."""
        if (self.path(item["path"] + "/agent/MILESTONES.md")).is_file():
            return "agent/MILESTONES.md"
        if (self.path(item["path"] + "/PLAN.md")).is_file():
            return "PLAN.md"
        return "agent/MILESTONES.md"

    def is_v2_project(self, item: dict) -> bool:
        return (not self.path(item["path"] + "/agent/STATUS.md").is_file()
                and self.path(item["path"] + "/PLAN.md").is_file())

    def list_projects(self, context: TaskContext) -> dict:
        rows = []
        for project in self.registry()["projects"]:
            context.checkpoint()
            path = self.path(project["path"])
            try:
                status = self.read(self.path(project["path"] + "/" + self.status_relative(project)))
                state = field(status, "status")
                if state not in STATES or field(status, "project_id") != project["id"]:
                    raise UserError("状态与项目编号不一致。")
                error = ""
            except (OSError, UserError) as exc:
                state, error = "unknown", str(exc)
            rows.append({**project, "directory": str(path), "state": state, "error": error})
        return {"projects": rows, "workspace": str(self.root)}

    def sync_vault_entries(self, context: TaskContext, *, only_identity: str | None = None) -> dict:
        """Reconcile Obsidian visibility with valid project status documents."""
        hidden = 0
        restored = 0
        errors = []
        for item in self.registry()["projects"]:
            context.checkpoint()
            identity = item["id"]
            if only_identity is not None and identity != only_identity:
                continue
            has_link = item.get("vault_entry") and item.get("link_policy") in {"junction", "symlink"}
            project_path = self.path(item["path"])
            try:
                shortcuts = ProjectShortcuts(self, item)
                if not has_link and not shortcuts.has_entry():
                    continue
                status_path = self.path(item["path"] + "/" + self.status_relative(item))
                status = self.read(status_path)
                state = lifecycle_state(status)
                if state not in STATES or field(status, "project_id") != identity:
                    continue

                shortcut_path, _, _ = shortcuts.snapshot()
                present = state != "archived"
                shortcut_was_visible = shortcuts.is_visible(shortcut_path)
                move_shortcuts = shortcut_path is not None and shortcut_was_visible != present
                restore_entry = bool(has_link and item.get("vault_scope") == "documents"
                                     and self._document_entry_paths(item)[1].exists())
                sync_entry = bool(has_link and (not present or restore_entry))
                if not move_shortcuts and not sync_entry:
                    continue
                entry_before = self._vault_entry_link_state(item, project_path) if sync_entry else False
                index_outputs = self.lifecycle_index_outputs(identity, state)
                context.checkpoint()
                written_indexes: list[tuple[Path, str, str]] = []
                try:
                    for index_path, updated, original in index_outputs:
                        if updated != original:
                            self.write(index_path, updated, original)
                            written_indexes.append((index_path, updated, original))
                    if move_shortcuts:
                        shortcuts.set_visible(present)
                    if sync_entry:
                        self._set_vault_entry_link(item, project_path, present)
                except Exception as exc:
                    rollback_errors = []
                    try:
                        if move_shortcuts:
                            shortcuts.set_visible(shortcut_was_visible)
                    except (OSError, UserError) as rollback_exc:
                        rollback_errors.append("Obsidian 文件快捷方式回退失败：" + str(rollback_exc))
                    try:
                        if sync_entry:
                            self._set_vault_entry_link(item, project_path, entry_before)
                    except (OSError, UserError) as rollback_exc:
                        rollback_errors.append("Obsidian 入口回退失败：" + str(rollback_exc))
                    for index_path, updated, original in reversed(written_indexes):
                        try:
                            self.write(index_path, original, updated)
                        except (OSError, UserError) as rollback_exc:
                            rollback_errors.append("索引回退失败：" + str(rollback_exc))
                    if rollback_errors:
                        raise UserError("项目入口同步失败，自动回退需要检查：\n" + "\n".join(rollback_errors)) from exc
                    raise
                hidden += int(not present and (entry_before or move_shortcuts))
                restored += int(present and (restore_entry or move_shortcuts))
            except Cancelled:
                raise
            except (OSError, UserError) as exc:
                errors.append({"project_id": identity, "message": str(exc)})
        return {"hidden_count": hidden, "restored_count": restored, "errors": errors}

    def set_archived(self, identity: str, archived: bool, context: TaskContext) -> dict:
        """Switch lifecycle, indexes, and the validated Obsidian entries together."""
        with self.lock("ArchiveStatus" if archived else "ResumeStatus"):
            item = self.project(identity)
            project_path = self.path(item["path"])
            status_relative = self.status_relative(item)
            status_path = self.path(item["path"] + "/" + status_relative)
            try:
                before = self.read(status_path)
            except FileNotFoundError as exc:
                raise UserError(
                    "项目状态文件不存在，未执行归档或重新启用。请恢复项目工作区或修正登记路径：\n" + str(status_path)
                ) from exc
            except PermissionError as exc:
                raise UserError(
                    "没有权限读取项目状态文件，未执行归档或重新启用：\n" + str(status_path)
                ) from exc
            state = lifecycle_state(before)
            if field(before, "project_id") != identity or state not in STATES:
                raise UserError("项目状态或编号需要检查，未执行归档操作。")
            if archived:
                if state == "archived":
                    raise UserError("项目已经归档。")
                after = replace_state(before, "archived")
                after = replace_frontmatter_value(after, "archived_from", state)
            else:
                if state != "archived":
                    raise UserError("项目当前不是已归档状态。")
                prior = optional_field(before, "archived_from")
                if prior is None:
                    # Older archived records did not persist their former state.
                    prior = "active"
                if prior not in STATES or prior == "archived":
                    raise UserError("项目归档前状态无效，未执行恢复。")
                after = replace_frontmatter_value(before, "archived_from", None)
                after = replace_state(after, prior)
            entry_before = self._vault_entry_link_state(item, project_path)
            shortcuts = ProjectShortcuts(self, item)
            shortcut_path, _, shortcut_files = shortcuts.snapshot()
            status_linked = (status_relative in shortcut_files
                             and status_relative in shortcuts.attached(shortcut_path, [status_relative]))
            index_outputs = self.lifecycle_index_outputs(identity, "archived" if archived else prior)
            context.checkpoint()
            status_written = False
            status_link_updated = False
            written_indexes: list[tuple[Path, str, str]] = []
            try:
                self.write(status_path, after, before)
                status_written = True
                if status_linked:
                    shortcuts.relink_replaced_source(status_relative, before)
                    status_link_updated = True
                for index_path, updated, original in index_outputs:
                    self.write(index_path, updated, original)
                    written_indexes.append((index_path, updated, original))
                shortcuts.set_visible(not archived)
                self._set_vault_entry_link(item, project_path, not archived)
            except Exception as exc:
                rollback_errors = []
                try:
                    self._set_vault_entry_link(item, project_path, entry_before)
                except (OSError, UserError) as rollback_exc:
                    rollback_errors.append("Obsidian 入口回退失败：" + str(rollback_exc))
                if shortcut_path is not None:
                    try:
                        shortcuts.set_visible(shortcuts.is_visible(shortcut_path))
                    except (OSError, UserError) as rollback_exc:
                        rollback_errors.append("Obsidian 文件快捷方式回退失败：" + str(rollback_exc))
                for index_path, updated, original in reversed(written_indexes):
                    try:
                        self.write(index_path, original, updated)
                    except (OSError, UserError) as rollback_exc:
                        rollback_errors.append("索引回退失败：" + str(rollback_exc))
                if status_written:
                    try:
                        self.write(status_path, before, after)
                        if status_linked:
                            shortcuts.relink_replaced_source(status_relative, after if status_link_updated else before)
                    except (OSError, UserError) as rollback_exc:
                        rollback_errors.append("项目状态回退失败：" + str(rollback_exc))
                if rollback_errors:
                    raise UserError("状态切换失败，自动回退需要检查：\n" + "\n".join(rollback_errors)) from exc
                if isinstance(exc, UserError):
                    raise
                raise UserError("状态切换失败，项目状态与索引已尝试恢复：" + str(exc)) from exc
        return {"project_id": identity, "state": "archived" if archived else prior,
                "path": str(project_path), "moved": False,
                "vault_entry_hidden": bool(archived and (item.get("vault_entry") or shortcut_path))}

    def delete_project(self, identity: str, confirmation: str, context: TaskContext) -> dict:
        """Permanently delete one archived project after its exact name is confirmed."""
        with self.lock("DeleteProject"):
            observed = self.read(self.registry_path)
            data = self.registry()
            if self.read(self.registry_path) != observed:
                raise UserError("项目登记在读取时发生变化，请刷新后重试。")
            item = next((project for project in data["projects"] if project["id"] == identity), None)
            if item is None:
                raise UserError("项目登记已变化，请刷新列表。")
            if confirmation != item["name"]:
                raise UserError("输入的项目名称不匹配，未删除项目。")

            directory = self.path(item["path"])
            status_path = self.path(item["path"] + "/" + self.status_relative(item))
            try:
                status = self.read(status_path)
            except FileNotFoundError as exc:
                raise UserError("项目状态文件不存在，未删除项目：\n" + str(status_path)) from exc
            except PermissionError as exc:
                raise UserError("没有权限读取项目状态文件，未删除项目：\n" + str(status_path)) from exc
            if field(status, "project_id") != identity or lifecycle_state(status) not in STATES:
                raise UserError("项目状态或编号需要检查，未删除项目。")
            if lifecycle_state(status) != "archived":
                raise UserError("请先归档项目，再执行删除。")
            if not directory.is_dir():
                raise UserError("项目目录不存在，未删除登记：\n" + str(directory))
            if linked(directory):
                raise UserError("项目目录本身是联接或符号链接；为避免触及外部资料，已停止删除。")

            entry_path = None
            if item.get("vault_entry"):
                entry_path = self.path(item["vault_entry"], allow_link=True)
                if item.get("vault_scope") == "documents":
                    self._vault_entry_link_state(item, directory)
                    visible, hidden = self._document_entry_paths(item)
                    entry_path = visible if visible.exists() else hidden if hidden.exists() else None
                elif linked(entry_path):
                    self._vault_entry_link_state(item, directory)
                elif entry_path.exists():
                    raise UserError("登记的 Obsidian 入口不是目录联接，未删除项目：\n" + str(entry_path))
                else:
                    # Archived projects intentionally have no Vault link.
                    entry_path = None

            shortcuts = ProjectShortcuts(self, item)
            shortcut_path, shortcut_text, shortcut_files = shortcuts.snapshot()
            if shortcut_path in (shortcuts.visible, shortcuts.hidden):
                attached = shortcuts.attached(shortcut_path, shortcut_files)
                if any((shortcut_path / value).exists() for value in set(shortcut_files) - attached.keys()):
                    raise UserError("文件快捷方式中有独立版本，请先恢复项目并处理这些文件。")
            walk_errors: list[OSError] = []
            for current, subdirs, files in os.walk(directory, topdown=True, followlinks=False,
                                                   onerror=walk_errors.append):
                context.checkpoint()
                for name in subdirs + files:
                    nested = Path(current) / name
                    if linked(nested):
                        raise UserError("项目目录内含联接或符号链接，为避免删除外部资料已停止：\n" + str(nested))
            if walk_errors:
                raise UserError("无法完整检查项目目录，为避免部分删除已停止：\n" + str(walk_errors[0].filename))

            remaining_data = {
                **data,
                "projects": [project for project in data["projects"] if project["id"] != identity],
            }
            # Deletion only needs to remove this project's generated index rows.
            # Rebuilding the full indexes would make an unrelated malformed
            # STATUS.md block deletion for every otherwise valid archived project.
            index_outputs = self.delete_index_outputs(remaining_data, identity)
            context.checkpoint()
            token = uuid4().hex
            staged_directory = self.path("projects/.delete-" + token)
            if staged_directory.exists():
                raise UserError("删除暂存路径发生冲突，请稍后重试。")
            staged_entry = None
            if entry_path is not None:
                staged_entry = self.path(item["vault_entry"] + ".delete-" + token)
                if staged_entry.exists() or linked(staged_entry):
                    raise UserError("Obsidian 入口暂存路径发生冲突，请稍后重试。")

            moved_directory = False
            moved_entry = False
            registry_saved = False
            written_indexes: list[tuple[Path, str, str]] = []
            try:
                os.replace(directory, staged_directory)
                moved_directory = True
                if entry_path is not None and staged_entry is not None:
                    os.replace(entry_path, staged_entry)
                    moved_entry = True

                data = remaining_data
                self.save_registry(data, observed)
                registry_saved = True
                for index_path, after, before in index_outputs:
                    self.write(index_path, after, before)
                    written_indexes.append((index_path, after, before))
            except Exception as exc:
                rollback_errors = []
                if registry_saved:
                    try:
                        current_registry = self.read(self.registry_path)
                        self.write(self.registry_path, observed, current_registry)
                    except (OSError, UserError) as rollback_exc:
                        rollback_errors.append("登记表回退失败：" + str(rollback_exc))
                if moved_entry and staged_entry is not None and entry_path is not None:
                    try:
                        os.replace(staged_entry, entry_path)
                    except OSError as rollback_exc:
                        rollback_errors.append("Obsidian 入口回退失败：" + str(rollback_exc))
                if moved_directory:
                    try:
                        os.replace(staged_directory, directory)
                    except OSError as rollback_exc:
                        rollback_errors.append("项目目录回退失败：" + str(rollback_exc))
                for index_path, after, before in reversed(written_indexes):
                    try:
                        self.write(index_path, before, after)
                    except (OSError, UserError) as rollback_exc:
                        rollback_errors.append("索引回退失败：" + str(rollback_exc))
                if rollback_errors:
                    raise UserError("删除未完成，且自动回退需要检查：\n" + "\n".join(rollback_errors)
                                    + "\n暂存目录：" + str(staged_directory)) from exc
                if isinstance(exc, UserError):
                    raise
                raise UserError("删除未完成，项目目录、登记和索引已尝试恢复：" + str(exc)) from exc

            try:
                shutil.rmtree(staged_directory)
            except OSError as exc:
                raise UserError("项目已从登记和索引移除，但完整资料未能全部删除；请手动检查暂存目录：\n"
                                + str(staged_directory)) from exc
            if staged_entry is not None:
                try:
                    if item.get("vault_scope") == "documents":
                        self._remove_document_entry(staged_entry, item)
                    else:
                        os.rmdir(staged_entry)
                except OSError as exc:
                    raise UserError("项目目录已删除并从登记移除，但 Obsidian 入口未能清理；请手动检查：\n"
                                    + str(staged_entry)) from exc
            if shortcut_path is not None:
                try:
                    checked_path, current_text, _ = shortcuts.snapshot()
                    if checked_path != shortcut_path or current_text != shortcut_text:
                        raise UserError("快捷方式内容已变化。")
                    shortcuts.discard_deleted_project(shortcut_path, shortcut_files)
                except (OSError, UserError) as exc:
                    raise UserError("项目已删除，Obsidian 文件快捷方式需要手动检查：\n"
                                    + str(shortcut_path)) from exc

        context.log("已删除已归档项目目录和登记入口；永久保留已发项目编号。")
        return {"project_id": identity, "name": item["name"], "deleted": True,
                "issued_id_retained": True, "directory": str(directory),
                "vault_entry": str(entry_path) if entry_path is not None else ""}

    def record_project_use(self, identity: str) -> str:
        """Persist the most recent project selection in the workspace registry."""
        with self.lock("RecordProjectUse"):
            observed = self.read(self.registry_path)
            data = self.registry()
            item = next((project for project in data["projects"] if project["id"] == identity), None)
            if item is None:
                return ""
            used_at = datetime.now().astimezone().isoformat(timespec="seconds")
            item["last_used_at"] = used_at
            self.save_registry(data, observed)
            return used_at

    def document(self, identity: str, relative: str) -> dict:
        if relative not in MANAGEMENT_FILES:
            raise UserError("只允许打开项目管理文档。")
        item = self.project(identity)
        text = self.read(self.path(item["path"] + "/" + relative))
        return {"text": text, "path": str(self.path(item["path"] + "/" + relative))}

    def project_detail_files(self, identity: str, relatives: tuple[str, ...], context: TaskContext) -> dict:
        """Read the file-backed project detail data while preserving partial failures."""
        item = self.project(identity)
        v2 = self.is_v2_project(item)
        v2_alias = {
            "agent/STATUS.md": "PLAN.md",
            "agent/TASKS.md": "PLAN.md",
            "agent/HANDOFF.md": "PROGRESS.md",
            "agent/PROJECT.md": "AGENTS.md",
            "agent/MEMORY.md": "PROGRESS.md",
        }
        documents, errors = [], []
        for relative in relatives:
            context.checkpoint()
            effective = v2_alias.get(relative, relative) if v2 else relative
            try:
                if effective in OPTIONAL_MANAGEMENT_FILES:
                    optional_path = self.path(item["path"] + "/" + effective)
                    if not optional_path.exists():
                        documents.append({"text": "", "path": str(optional_path), "exists": False})
                        continue
                documents.append(self.document(identity, effective))
            except (UserError, OSError) as exc:
                documents.append({"text": "", "path": str(self.path(item["path"] + "/" + effective)),
                                  "error": str(exc)})
                errors.append(effective + "：" + str(exc))
        try:
            project_documents = self.project_documents(identity, context)
            project_documents_error = ""
        except (UserError, OSError) as exc:
            project_documents = {"documents": [], "directory": str(self.path(item["path"] + "/文档"))}
            project_documents_error = str(exc)
        try:
            notes = self.notes(identity, context)["notes"]
            notes_error = ""
        except (UserError, OSError) as exc:
            notes, notes_error = [], str(exc)
        try:
            milestones = self.milestones_document(identity)
        except (UserError, OSError) as exc:
            milestones = {"text": "", "path": str(self.path(item["path"] + "/" + self.milestones_relative(item))),
                          "exists": False, "error": str(exc)}
        return {"documents": documents, "errors": errors, "milestones": milestones,
                "is_v2": v2,
                "status_relative": self.status_relative(item),
                "handoff_relative": self.handoff_relative(item),
                "milestones_relative": self.milestones_relative(item),
                "project_documents": project_documents, "project_documents_error": project_documents_error,
                "notes": notes, "notes_error": notes_error}

    def project_documents(self, identity: str, context: TaskContext) -> dict:
        """List user-owned project material from the project's 文档 directory."""
        item = self.project(identity)
        folder = self.path(item["path"] + "/文档")
        rows = []
        if folder.exists():
            for path in sorted(folder.iterdir(), key=lambda entry: entry.name.casefold()):
                context.checkpoint()
                self.path(path.relative_to(self.root).as_posix())
                if path.is_file():
                    info = path.stat()
                    rows.append({"name": path.name, "relative": "文档/" + path.name,
                                 "size": info.st_size, "modified": datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M")})
        return {"documents": rows, "directory": str(folder)}

    def project_document(self, identity: str, relative: str) -> dict:
        if not relative.startswith("文档/") or len(Path(relative).parts) != 2:
            raise UserError("请选择项目文档目录中的文件。")
        item = self.project(identity)
        path = self.path(item["path"] + "/" + relative)
        if not path.is_file():
            raise UserError("项目文档不存在或不是普通文件。")
        info = path.stat()
        text_extensions = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".log", ".xml", ".html", ".css", ".js", ".py"}
        if path.suffix.lower() not in text_extensions:
            return {"text": "此文件类型不支持内置预览。可使用“打开文件”查看，或在 Obsidian 中编辑 Markdown 文件。",
                    "path": str(path), "previewable": False, "size": info.st_size}
        if info.st_size > 2_000_000:
            return {"text": "文件超过 2 MB，已跳过内置预览。可使用“打开文件”查看。", "path": str(path),
                    "previewable": False, "size": info.st_size}
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeError:
            return {"text": "文件不是 UTF-8 文本，已跳过内置预览。可使用“打开文件”查看。", "path": str(path),
                    "previewable": False, "size": info.st_size}
        return {"text": text, "path": str(path), "previewable": True, "markdown": path.suffix.lower() == ".md", "size": info.st_size}

    def ensure_project_documents_directory(self, identity: str, context: TaskContext) -> dict:
        with self.lock("OpenProjectDocuments"):
            item = self.project(identity)
            if lifecycle_state(self.read(self.path(item["path"] + "/" + self.status_relative(item)))) == "archived":
                raise UserError("已归档项目为只读，请先重新启用。")
            folder = self.path(item["path"] + "/文档")
            context.checkpoint()
            folder.mkdir(exist_ok=True)
        return {"project_id": identity, "path": str(folder)}

    def upload_project_document(self, identity: str, source: str | Path, context: TaskContext) -> dict:
        source_path = Path(source).expanduser()
        if linked(source_path):
            raise UserError("请选择普通文件，不能上传目录联接或符号链接。")
        try:
            source_path = source_path.resolve(strict=True)
        except OSError as exc:
            raise UserError("所选文件已不存在或无法读取。") from exc
        if not source_path.is_file():
            raise UserError("请选择一个文件。")
        if source_path.stat().st_size > 500 * 1024 * 1024:
            raise UserError("单个项目文档不能超过 500 MB。")
        with self.lock("UploadProjectDocument"):
            item = self.project(identity)
            if lifecycle_state(self.read(self.path(item["path"] + "/" + self.status_relative(item)))) == "archived":
                raise UserError("已归档项目为只读，请先重新启用。")
            folder = self.path(item["path"] + "/文档")
            folder.mkdir(exist_ok=True)
            target = self.path(item["path"] + "/文档/" + source_path.name)
            if target.resolve() == source_path:
                raise UserError("所选文件已经位于当前项目文档目录中。")
            created = False
            try:
                with source_path.open("rb") as incoming, target.open("xb") as copied:
                    created = True
                    while chunk := incoming.read(1024 * 1024):
                        context.checkpoint()
                        copied.write(chunk)
                shutil.copystat(source_path, target)
            except FileExistsError as exc:
                raise UserError("项目文档区已存在同名文件，没有覆盖原文件；请先为新文件改名。") from exc
            except Exception as exc:
                if created:
                    try:
                        target.unlink(missing_ok=True)
                    except OSError as cleanup_exc:
                        raise UserError(
                            "项目文件复制失败，且未能清理可能不完整的副本："
                            + str(target) + "（" + str(cleanup_exc) + "）"
                        ) from exc
                raise
        context.log("已将项目资料副本保存到文档目录；原文件未移动或修改。")
        return {"project_id": identity, "name": target.name, "relative": "文档/" + target.name,
                "path": str(target), "directory": str(folder)}

    def milestones_document(self, identity: str) -> dict:
        """Read the user-maintained milestone document when it exists."""
        item = self.project(identity)
        path = self.path(item["path"] + "/" + self.milestones_relative(item))
        if not path.exists():
            return {"text": "", "path": str(path), "exists": False}
        return {"text": self.read(path), "path": str(path), "exists": True}

    def set_milestone_status(self, identity: str, expected_text: str, line_number: int,
                             status_column: int, expected_status: str, completed: bool,
                             context: TaskContext) -> dict:
        """Toggle one milestone status without replacing concurrent Obsidian edits."""
        if not isinstance(line_number, int) or line_number < 1 or not isinstance(status_column, int) or status_column < 0:
            raise UserError("里程碑行位置无效，请刷新后重试。")
        if not isinstance(expected_text, str) or not isinstance(expected_status, str):
            raise UserError("里程碑内容无效，请刷新后重试。")
        new_status = "已完成" if completed else "待开始"
        context.checkpoint()
        with self.lock("SetMilestoneStatus"):
            item = self.project(identity)
            status_path = self.path(item["path"] + "/" + self.status_relative(item))
            project_state = field(self.read(status_path), "status")
            if project_state == "archived":
                raise UserError("已归档项目为只读，请先重新启用。")
            if project_state not in STATES:
                raise UserError("项目状态需要检查，未更新里程碑；请先刷新项目状态。")
            path = self.path(item["path"] + "/" + self.milestones_relative(item))
            if self.read(path) != expected_text:
                raise UserError("里程碑文档已被其他程序修改，请刷新后重试；文档未覆盖。")
            from .project_read_models import milestone_rows, replace_milestone_cell, split_milestone_line
            row = next((row for row in milestone_rows(expected_text)
                        if row["line_number"] == line_number), None)
            if not row or row["status_column"] != status_column or row["status"] != expected_status:
                raise UserError("里程碑状态已变化，请刷新后重试。")
            if row["acceptance_schema"]:
                if not row["status_editable"]:
                    raise UserError("草案或缺少验收证据的里程碑不能直接验收；请先核对规划并补充证据。")
                new_status = "已验收" if completed else "未开始"
            source = self._milestone_source(path, expected_text)
            lines = source.splitlines(keepends=True)
            parts = split_milestone_line(lines[line_number - 1])
            parts[status_column + 1] = replace_milestone_cell(parts[status_column + 1], new_status)
            lines[line_number - 1] = "|".join(parts)
            self.write(path, "".join(lines), expected_text)
        context.log("已更新里程碑完成状态；仅修改对应表格单元格。")
        return {"project_id": identity, "line_number": line_number, "status": new_status}

    @staticmethod
    def _milestone_source(path, expected_text):
        source = path.read_bytes().decode("utf-8")
        if source.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n") != expected_text:
            raise UserError("里程碑文档已被其他程序修改，请刷新后重试。")
        return source

    def edit_milestone(self, identity, expected_text, values, line_number, context: TaskContext):
        from .project_read_models import edit_milestone_table, milestone_tables

        with self.lock("EditMilestone"):
            item = self.require_active_project(identity)
            path = self.path(item["path"] + "/" + self.milestones_relative(item))
            if expected_text is None:
                if line_number is not None or path.exists():
                    raise UserError("里程碑文档已变化，请刷新后重试。")
                source = default_template("MILESTONES.md")
            else:
                if not path.exists():
                    raise UserError("里程碑文档已移走，请刷新后重试。")
                source = self._milestone_source(path, expected_text)
                if line_number is None and not milestone_tables(expected_text):
                    template = default_template("MILESTONES.md")
                    header = "\n".join(line for line in template.splitlines() if line.startswith("|"))
                    newline = "\r\n" if "\r\n" in source else "\n"
                    source += newline * 2 + header.replace("\n", newline) + newline
            updated = edit_milestone_table(source, values, line_number)
            context.checkpoint()
            self.write(path, updated, expected_text)
        return {"project_id": identity, "path": str(path)}

    def delete_milestone(self, identity, expected_text, line_number, context: TaskContext):
        from .project_read_models import delete_milestone_row

        with self.lock("DeleteMilestone"):
            item = self.require_active_project(identity)
            path = self.path(item["path"] + "/" + self.milestones_relative(item))
            if expected_text is None or not path.exists():
                raise UserError("里程碑文档已变化，请刷新后重试。")
            source = self._milestone_source(path, expected_text)
            updated = delete_milestone_row(source, line_number)
            context.checkpoint()
            self.write(path, updated, expected_text)
        return {"project_id": identity, "path": str(path)}

    def require_active_project(self, identity):
        item = self.project(identity)
        status = self.read(self.path(item["path"] + "/" + self.status_relative(item)))
        if field(status, "status") != "active" or field(status, "project_id") != identity:
            raise UserError("只有进行中的项目可以执行此操作，请先检查项目状态。")
        return item

    def project_skills(self, identity, context):
        item = self.project(identity)
        results = []
        for relative in PROJECT_SKILL_ROOTS:
            root = self.path(item["path"] + "/" + relative)
            if not root.is_dir():
                continue
            for folder in sorted(root.iterdir(), key=lambda path: path.name.casefold()):
                context.checkpoint()
                marker = folder / "SKILL.md"
                if not linked(folder) and folder.is_dir() and not linked(marker) and marker.is_file():
                    results.append({"name": folder.name, "relative": relative + "/" + folder.name})
        return results

    def add_project_skill(self, identity, entry, context):
        with self.lock("AddProjectSkill"):
            item = self.require_active_project(identity)
            project = self.path(item["path"])
            plans = prepare_skill_copies([entry], context)
            destinations = [self.path(item["path"] + "/" + relative)
                            for relative in plans[0]["destinations"]]
            for destination in destinations:
                if destination.exists() or (destination.parent.is_dir() and any(
                        sibling.name.casefold() == destination.name.casefold()
                        for sibling in destination.parent.iterdir())):
                    raise UserError("项目已存在同名 Skill：" + destination.name)
            staging = self.path(item["path"] + "/.sm-skill-" + uuid4().hex[:12])
            staging.mkdir()
            try:
                copy_project_skills(plans, self, staging, context)
                context.checkpoint()
                installed = []
                try:
                    for destination in destinations:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        if destination.exists() or linked(destination):
                            raise UserError("项目 Skill 目录在复制期间发生变化。")
                        staged = staging / destination.relative_to(project)
                        staged.rename(destination)
                        installed.append((destination, staged))
                except (OSError, UserError):
                    for destination, staged in reversed(installed):
                        try:
                            destination.rename(staged)
                        except OSError as rollback:
                            raise UserError("Skill 安装未完成，仍需检查目录：" + str(destination)) from rollback
                    raise
            finally:
                def retry_writable(remove, path, error):
                    if not isinstance(error[1], PermissionError) or not Path(path).is_file() or linked(Path(path)):
                        raise error[1]
                    os.chmod(path, stat.S_IWRITE)
                    remove(path)
                shutil.rmtree(self.path(staging.relative_to(self.root).as_posix()), onerror=retry_writable)
        return self.project_skills(identity, context)

    def remove_project_skill(self, identity, relative, context):
        """Move a selected copy out of native discovery without deleting its contents."""
        with self.lock("RemoveProjectSkill"):
            item = self.require_active_project(identity)
            if relative not in {entry["relative"] for entry in self.project_skills(identity, context)}:
                raise UserError("项目 Skill 已发生变化，请刷新后重试。")
            source = self.path(item["path"] + "/" + relative)
            removed = self.path(item["path"] + "/.selfManger/removed-skills/" + uuid4().hex)
            context.checkpoint()
            removed.mkdir(parents=True, exist_ok=False)
            target = removed / source.name
            source.rename(target)
        return {"path": str(target), "skills": self.project_skills(identity, context)}

    def create_milestones_document(self, identity: str, context: TaskContext) -> dict:
        """Create an empty milestone source without inventing milestone records."""
        with self.lock("CreateMilestonesDocument"):
            item = self.project(identity)
            if field(self.read(self.path(item["path"] + "/" + self.status_relative(item))), "status") == "archived":
                raise UserError("已归档项目为只读，请先重新启用。")
            path = self.path(item["path"] + "/" + self.milestones_relative(item))
            context.checkpoint()
            if not path.exists():
                self.write(path, default_template("MILESTONES.md").replace("{{NAME}}", item["name"]).replace("{{ID}}", identity).replace("{{DATE}}", today()))
        return {"project_id": identity, "path": str(path)}

    def notes(self, identity: str, context: TaskContext) -> dict:
        item = self.project(identity)
        folder = self.path(item["path"] + "/笔记")
        rows = []
        if folder.exists():
            for path in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
                context.checkpoint()
                if path.suffix.lower() == ".md":
                    self.path(path.relative_to(self.root).as_posix())
                    if path.is_file():
                        rows.append({"name": path.stem, "relative": "笔记/" + path.name,
                                     "modified": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")})
        return {"notes": rows}

    def ensure_notes_directory(self, identity: str, context: TaskContext) -> dict:
        """Create the standard project note folder when needed and return its path."""
        with self.lock("OpenProjectNotesDirectory"):
            item = self.project(identity)
            folder = self.path(item["path"] + "/笔记")
            context.checkpoint()
            folder.mkdir(exist_ok=True)
        return {"project_id": identity, "path": str(folder)}

    def note_document(self, identity: str, relative: str) -> dict:
        if not relative.startswith("笔记/") or len(Path(relative).parts) != 2 or not relative.lower().endswith(".md"):
            raise UserError("请选择项目笔记目录中的 Markdown 文件。")
        item = self.project(identity)
        path = self.path(item["path"] + "/" + relative)
        return {"text": self.read(path), "path": str(path)}

    def create_note(self, identity: str, title: str, context: TaskContext) -> dict:
        title = title.strip()
        if not title or len(title) > 80 or title in {".", ".."} or re.search(r'[<>:"/\\|?*\x00-\x1f]', title) or title.endswith((".", " ")) or title.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *("COM" + str(i) for i in range(1,10)), *("LPT" + str(i) for i in range(1,10))}:
            raise UserError("请填写有效笔记名称，不包含路径或文件名保留字符。")
        with self.lock("NewNote"):
            item = self.project(identity)
            if lifecycle_state(self.read(self.path(item["path"] + "/" + self.status_relative(item)))) == "archived":
                raise UserError("归档项目先重新启用，再新建笔记。")
            folder = self.path(item["path"] + "/笔记")
            path = self.path(item["path"] + "/笔记/" + title + ".md")
            if folder.exists() and any(p.name.casefold() == path.name.casefold() for p in folder.iterdir()):
                raise UserError("已有同名笔记，请在 Obsidian 中打开已有文件。")
            handoff_rel = self.handoff_relative(item)
            handoff = self.path(item["path"] + "/" + handoff_rel)
            before = self.read(handoff)
            context.checkpoint()
            folder.mkdir(exist_ok=True)
            if self.is_v2_project(item):
                nav = "[项目入口](../README.md) · [计划](../PLAN.md) · [进展](../PROGRESS.md)"
                note_link = f"笔记/{quote(path.name, safe='')}"
            else:
                nav = "[项目入口](../README.md) · [当前状态](../agent/STATUS.md) · [任务](../agent/TASKS.md) · [日志与交接](../agent/HANDOFF.md)"
                note_link = f"../笔记/{quote(path.name, safe='')}"
            text = f"---\ntitle: {json.dumps(title, ensure_ascii=False)}\ncreated: {today()}\nupdated: {today()}\nstatus: draft\ntype: project-note\nproject_id: {identity}\ntags: [project, note]\n---\n\n# {title}\n\n{nav}\n\n"
            self.write(path, text)
            try:
                # No note content is duplicated into the handoff or manager database.
                self.write(handoff, before.rstrip() + f"\n\n## {today()} — 创建项目笔记\n- 文件：[笔记]({note_link})。正文在原文件维护。\n", before)
            except (OSError, UserError) as exc:
                raise UserError("笔记已建立，但交接追加未完成。请保留原文件并刷新，不重复创建：" + str(path)) from exc
        return {"project_id": identity, "relative": "笔记/" + path.name, "path": str(path)}

    def save_note(self, identity: str, relative: str, text: str, original: str, context: TaskContext) -> dict:
        if len(text.encode("utf-8")) > 1_000_000:
            raise UserError("笔记超过 1 MB，请使用外部编辑器。")
        with self.lock("EditNote"):
            item = self.project(identity)
            if lifecycle_state(self.read(self.path(item["path"] + "/" + self.status_relative(item)))) == "archived":
                raise UserError("请先重新启用归档项目。")
            report = self.note_document(identity, relative)
            context.checkpoint()
            self.write(Path(report["path"]), text, original)
        return {"project_id": identity, "relative": relative, "saved": True}

    def refresh_indexes(self, context: TaskContext) -> dict:
        with self.lock("Index"):
            self.update_indexes(self.registry())
        context.log("已按登记表和 STATUS 刷新索引，保留人工说明。")
        return {"updated": True}

    def project(self, identity: str) -> dict:
        item = next((p for p in self.registry()["projects"] if p["id"] == identity), None)
        if item is None:
            raise UserError("项目登记已变化，请刷新列表。")
        return item

    def set_description(self, identity: str, description: str, context: TaskContext) -> dict:
        """Save the user's project introduction in projects.json, separate from STATUS."""
        if not isinstance(description, str) or len(description) > 4000:
            raise UserError("项目介绍不能超过 4000 个字符。")
        context.checkpoint()
        with self.lock("EditProjectDescription"):
            observed = self.read(self.registry_path)
            data = self.registry()
            item = next((project for project in data["projects"] if project["id"] == identity), None)
            if item is None:
                raise UserError("项目登记已变化，请刷新列表。")
            item["description"] = description.strip()
            self.save_registry(data, observed)
        context.log("已更新项目介绍；项目状态文档未修改。")
        return {"project_id": identity, "description": item["description"]}

    def set_project_info(self, identity: str, info: dict, context: TaskContext, description: str | None = None) -> dict:
        """Save overview fields and, when supplied, the introduction in one registry update."""
        if not isinstance(info, dict):
            raise UserError("项目信息格式无效。")
        if description is not None and (not isinstance(description, str) or len(description) > 4000):
            raise UserError("项目介绍不能超过 4000 个字符。")
        allowed = {"owner", "members", "start_date", "end_date", "priority", "repository", "tags", "cover_image"}
        if set(info) - allowed:
            raise UserError("项目信息包含不支持的字段。")
        context.checkpoint()
        with self.lock("EditProjectInfo"):
            observed = self.read(self.registry_path)
            data = self.registry()
            item = next((project for project in data["projects"] if project["id"] == identity), None)
            if item is None:
                raise UserError("项目登记已变化，请刷新列表。")
            if field(self.read(self.path(item["path"] + "/" + self.status_relative(item))), "status") == "archived":
                raise UserError("已归档项目为只读，请先重新启用。")
            members = info.get("members", [])
            if not isinstance(members, list) or len(members) > 20 or any(not isinstance(name, str) or len(name) > 100 for name in members):
                raise UserError("项目成员信息无效。")
            previous_info = item.get("project_info", {})
            if not isinstance(previous_info, dict):
                raise UserError("已有项目信息格式无效，请先检查登记表。")
            tags = info.get("tags", previous_info.get("tags", []))
            if not isinstance(tags, list) or len(tags) > 12 or any(not isinstance(tag, str) or not tag.strip() or len(tag) > 100 for tag in tags):
                raise UserError("项目标签信息无效。")
            for key in ("owner", "start_date", "end_date", "priority", "repository", "cover_image"):
                if not isinstance(info.get(key, ""), str) or len(info.get(key, "")) > 500:
                    raise UserError("项目信息字段无效或过长。")
            cover_image = info.get("cover_image", previous_info.get("cover_image", ""))
            if cover_image and (Path(cover_image).suffix.casefold() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}):
                raise UserError("项目封面请使用 PNG、JPG、WEBP 或 BMP 图片。")
            if info.get("priority", "") not in {"", "high", "medium", "low"}:
                raise UserError("项目优先级无效。")
            parsed_dates = []
            for key in ("start_date", "end_date"):
                value = info.get(key, "")
                if value:
                    try:
                        parsed_dates.append(datetime.strptime(value, "%Y-%m-%d").date())
                    except ValueError as exc:
                        raise UserError("项目日期请使用 YYYY-MM-DD 格式。") from exc
                else:
                    parsed_dates.append(None)
            if parsed_dates[0] and parsed_dates[1] and parsed_dates[0] > parsed_dates[1]:
                raise UserError("项目开始日期不能晚于结束日期。")
            item["project_info"] = {**previous_info, **info}
            if description is not None:
                item["description"] = description.strip()
            self.save_registry(data, observed)
        context.log("已更新项目介绍和概览信息；项目 Markdown 文档未修改。")
        return {"project_id": identity, "project_info": item["project_info"], "description": item.get("description", "")}

    def _link(self, entry: str, target: Path):
        path = self.path(entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() or linked(path):
            raise UserError("Obsidian 入口已经存在，停止创建。")
        if os.name == "nt":
            # Arguments travel as data; no interpolated shell command or cmd deletion.
            script = (
                "$parent = [WildcardPattern]::Escape([IO.Path]::GetDirectoryName($env:AM_PROJECT_LINK)); "
                "$name = [IO.Path]::GetFileName($env:AM_PROJECT_LINK); "
                "$target = [WildcardPattern]::Escape($env:AM_PROJECT_TARGET); "
                "New-Item -ItemType Junction -Path $parent -Name $name -Target $target -ErrorAction Stop | Out-Null"
            )
            result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], env={**os.environ, "AM_PROJECT_LINK": str(path), "AM_PROJECT_TARGET": str(target)}, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise UserError("未能建立 Obsidian 联接；请检查工作区和入口权限，保留创建现场。")
        else:
            path.symlink_to(target, target_is_directory=True)

    @staticmethod
    def _document_subdirs(item: dict) -> tuple[str, ...]:
        subdirs = item.get("vault_subdirs")
        if (not isinstance(subdirs, list) or not subdirs
                or any(not isinstance(name, str) or not name or name.startswith(".")
                       or name.endswith((".", " ")) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                       for name in subdirs)
                or len({name.casefold() for name in subdirs}) != len(subdirs)):
            raise UserError("项目文档子目录登记无效。")
        return tuple(subdirs)

    def _document_entry_paths(self, item: dict) -> tuple[Path, Path]:
        visible = self.path(item["vault_entry"])
        hidden_relative = Path(item["vault_entry"]).with_name("." + visible.name + ".archived")
        return visible, self.path(hidden_relative.as_posix())

    def _validate_document_entry(self, path: Path, item: dict, project_directory: Path) -> None:
        if linked(path) or not path.is_dir():
            raise UserError("Obsidian 文档入口不是普通目录：\n" + str(path))
        subdirs = self._document_subdirs(item)
        for name in subdirs:
            source = self.path(item["path"] + "/" + name)
            child = path / name
            if (not source.is_dir() or not linked(child) or not child.is_dir()
                    or child.resolve() != (project_directory / name).resolve()):
                raise UserError("Obsidian 文档子联接缺失或指向错误：\n" + str(child))
        for child in path.iterdir():
            if child.name in subdirs:
                continue
            if linked(child) or not child.is_file():
                raise UserError("文档入口含未登记目录或联接，已停止操作：\n" + str(child))
        if not (path / "README.md").is_file():
            raise UserError("Obsidian 文档入口缺少项目说明。")

    def _document_entry_readme(self, item: dict) -> str:
        name = item["name"]
        subdirs = self._document_subdirs(item)
        lines = ["---", "title: " + json.dumps(name + " 项目入口", ensure_ascii=False),
                 "created: " + today(), "type: project-navigation", "project_id: " + item["id"],
                 "tags: [project, navigation]", "---", "", "# " + name, ""]
        if "agent" in subdirs:
            lines.extend(["- [当前状态](agent/STATUS.md)", "- [Agent 协作任务](agent/TASKS.md)",
                          "- [里程碑](agent/MILESTONES.md)", ""])
        if "任务" in subdirs:
            lines.extend(["- [项目任务清单 SQLite 备份](任务/项目任务.md)", "",
                          "计划和待办以主 SQLite 为准；项目任务 Markdown 是应用生成的备份，不要手工编辑。", ""])
        lines.extend(["展开已接入的笔记、任务、文档和 agent 目录即可查看同一份项目文件。", "",
                      "[打开完整项目文件夹](" + (self.root / item["path"]).as_uri() + "/)", ""])
        return "\n".join(lines)

    def _create_document_entry(self, item: dict, project_directory: Path) -> None:
        visible, hidden = self._document_entry_paths(item)
        if visible.exists() or hidden.exists():
            raise UserError("Obsidian 文档入口已经存在，停止创建。")
        stage_relative = Path(item["vault_entry"]).with_name("." + visible.name + ".create-" + uuid4().hex)
        stage = self.path(stage_relative.as_posix())
        stage.mkdir()
        # Failed initialization stays hidden for inspection, never as a whole-project link.
        for name in self._document_subdirs(item):
            source = self.path(item["path"] + "/" + name)
            source.mkdir(exist_ok=True)
            self._link((stage_relative / name).as_posix(), source)
        self.write(stage / "README.md", self._document_entry_readme(item))
        self._validate_document_entry(stage, item, project_directory)
        os.replace(stage, visible)

    def _remove_document_entry(self, path: Path, item: dict) -> None:
        # This is a prevalidated, staged Vault entry, never the source project.
        if linked(path) or path.parent != self.path(item["vault_entry"]).parent:
            raise UserError("文档入口清理路径需要检查。")
        children = list(path.iterdir())
        subdirs = self._document_subdirs(item)
        for child in children:
            if child.name in subdirs:
                if not linked(child):
                    raise UserError("文档子联接已变化，保留入口供检查。")
            elif linked(child) or not child.is_file():
                raise UserError("文档入口内容已变化，保留入口供检查。")
        for child in children:
            if child.name in subdirs and os.name == "nt":
                child.rmdir()  # Detach only the junction; never recurse into its target.
            else:
                child.unlink()
        path.rmdir()

    def _vault_entry_link_state(self, item: dict, project_directory: Path) -> bool:
        """Validate the registered Vault entry and report whether its link exists."""
        relative = item.get("vault_entry")
        if not relative:
            return False
        if item.get("vault_scope") == "documents":
            visible, hidden = self._document_entry_paths(item)
            if visible.exists() and hidden.exists():
                raise UserError("可见与归档文档入口同时存在，已停止操作。")
            for entry in (visible, hidden):
                if entry.exists():
                    self._validate_document_entry(entry, item, project_directory)
            return visible.exists()
        path = self.path(relative, allow_link=True)
        if not linked(path):
            if path.exists():
                raise UserError("登记的 Obsidian 入口不是目录联接；为保护现有内容已停止：\n" + str(path))
            return False
        if not path.is_dir():
            raise UserError("登记的 Obsidian 入口不是有效目录联接：\n" + str(path))
        try:
            actual = path.resolve(strict=True)
            expected = project_directory.resolve(strict=True)
        except OSError as exc:
            raise UserError("无法核对 Obsidian 入口指向：\n" + str(path)) from exc
        if actual != expected:
            raise UserError("Obsidian 入口未指向当前项目目录；为保护其他资料已停止：\n" + str(path))
        return True

    def _set_vault_entry_link(self, item: dict, project_directory: Path, present: bool) -> None:
        """Create or remove only the registered junction/symlink, never its target."""
        relative = item.get("vault_entry")
        if not relative:
            return
        if item.get("vault_scope") == "documents":
            visible, hidden = self._document_entry_paths(item)
            exists = self._vault_entry_link_state(item, project_directory)
            if present and not exists:
                if hidden.exists():
                    os.replace(hidden, visible)
                else:
                    self._create_document_entry(item, project_directory)
            elif not present and exists:
                os.replace(visible, hidden)
            return
        path = self.path(relative, allow_link=True)
        exists = self._vault_entry_link_state(item, project_directory)
        if present and not exists:
            self._link(relative, project_directory)
        elif not present and exists:
            if os.name == "nt":
                path.rmdir()  # Removes the junction entry without touching its target.
            else:
                path.unlink()

    def create(self, name: str, goal: str, use_entry: bool, context: TaskContext, folder_name: str | None = None,
               initialization: dict | None = None) -> dict:
        if not name.strip() or len(name) > 80 or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((".", " ")) or name.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *("COM" + str(i) for i in range(1,10)), *("LPT" + str(i) for i in range(1,10))}:
            raise UserError("请使用有效项目名称，不包含路径或文件名保留字符。")
        standardized_folder_name = folder_name is not None
        if standardized_folder_name:
            folder_name = re.sub(r"[^a-z0-9]+", "-", folder_name.strip().lower()).strip("-")
            if not folder_name or len(folder_name) > 60:
                raise UserError("请填写 1–60 个字符的英文目录名，只使用英文字母和数字。")
        if not goal.strip() or len(goal) > 2000:
            raise UserError("请填写项目目标（不超过 2000 个字符）。")
        layout = load_project_defaults(self.root)
        selection = validate_selection(initialization, check_sources=True, layout=layout)
        skill_plans = prepare_skill_copies(selection["skills"], context)
        with self.lock("New"):
            observed = self.read(self.registry_path)
            data = self.registry()
            self.index_outputs(data)  # Validate managed sections before any creation.
            if any(p["name"].casefold() == name.casefold() or (standardized_folder_name and p.get("folder_name", p["name"]).casefold() == folder_name.casefold()) for p in data["projects"]):
                raise UserError("已有同名项目或英文目录名，请修改后再创建。")
            known = {p["path"] for p in data["projects"]}
            for area in ("projects",):
                for child in self.path(area).iterdir():
                    if child.is_dir() and child.relative_to(self.root).as_posix() not in known:
                        raise UserError("发现未登记项目目录，请先核对登记表，不自动重复初始化。")
            year = today()[:4]
            identifiers = list(data["issued_ids"])
            for area in ("projects", "myself/03-项目"):
                identifiers.extend(p.name for p in self.path(area).iterdir())
            numbers = [int(m.group(1)) for value in identifiers if (m := re.match("P-" + year + r"-(\d{3})(?:-|$)", value))]
            number = max(numbers, default=0) + 1
            if number > 999:
                raise UserError("本年度项目编号已满。")
            identity = f"P-{year}-{number:03d}"
            folder = identity + "-" + (folder_name if standardized_folder_name else name)
            relative, entry = "projects/" + folder, "myself/03-项目/" + folder if use_entry else None
            for candidate in (relative, "myself/03-项目/" + folder):
                if self.path(candidate).exists():
                    raise UserError("项目或入口目标已存在。")
            target = self.path(relative)
            initialization_rules, extra_files = initialization_files(
                selection, target, {"NAME": name, "ID": identity, "GOAL": goal, "DATE": today()},
                layout=layout)
            data["issued_ids"].append(identity)
            self.save_registry(data, observed)  # Reserve forever, even if following creation fails.
            observed = self.read(self.registry_path)
            target = self.path(relative)
            target.mkdir()
            for directory in (*layout["management_directories"], *selection["project_directories"]):
                self.path(relative + "/" + directory).mkdir(parents=True, exist_ok=True)
            for filename in ("AGENTS.md", "CLAUDE.md", "PLAN.md", "PROGRESS.md"):
                existing = self.path("agent/templates/" + filename)
                use_entry_template = filename in {"AGENTS.md", "CLAUDE.md"} and existing.is_file()
                text = self.read(existing) if use_entry_template else default_template(filename)
                if filename == "AGENTS.md" and not any(heading in text for heading in (
                        "## Boundaries", "## AI 任务接续与动态汇报", "## 项目协作约定")):
                    text = text.rstrip() + "\n\n" + AGENT_WORKFLOW
                for key, value in {"NAME": name, "DATE": today(), "ID": identity, "STATE": layout["initial_state"], "GOAL": goal,
                                   "PATH": str(target), "VAULT": str(self.root / entry) if entry else "无（只保留索引）",
                                   "WORKSPACE": str(self.root), "CREATED_DIRECTORIES": "、".join((*layout["management_directories"], *selection["project_directories"])),
                                   "DIRECTORY_DESCRIPTION": "管理目录：" + "、".join(layout["management_directories"]) + "；业务目录：" + ("、".join(selection["project_directories"]) or "无"),
                                   "COPIED_SKILLS": "、".join(entry["name"] for entry in selection["skills"]) or "无（仅内置 project-workflow）",
                                   "PROJECT_TYPE": selection["project_type"],
                                   "TECHNOLOGY_STACK": selection["technology_stack"]}.items():
                    text = text.replace("{{" + key + "}}", value)
                if not entry and filename == "PROGRESS.md":
                    text += "\n- 入口策略：仅索引；未建立 Obsidian 联接。\n"
                if filename == "AGENTS.md" and initialization_rules:
                    text = text.rstrip() + initialization_rules
                self.write(target / filename, text)
            for relative_file, content in extra_files.items():
                context.checkpoint()
                self.write(target / relative_file, content)
            copy_project_skills(skill_plans, self, target, context)
            self.write(target / "README.md", f"# {name}\n\n编号：{identity}\n\n[Agent 规则](AGENTS.md) · [计划与任务](PLAN.md) · [进展记录](PROGRESS.md)\n")
            item = {"id": identity, "name": name, "path": relative, "vault_entry": entry, "legacy": False, "link_policy": ("junction" if os.name == "nt" else "symlink") if entry else "plain-text"}
            if entry:
                item.update(vault_scope="documents", vault_subdirs=list(selection["vault_subdirs"]))
                self._create_document_entry(item, target)
            if standardized_folder_name:
                item["folder_name"] = folder_name
            data["projects"].append(item)
            self.save_registry(data, observed)
            self.update_indexes(data)
        context.log("已创建必要管理文件并更新索引；业务任务和备份尚未验证。")
        return {"project_id": identity, "directory": str(target), "state": layout["initial_state"]}

    def index_outputs(self, data: dict) -> list[tuple[Path, str, str | None]]:
        rows = {"projects": [], "archive": []}
        for item in data["projects"]:
            status = self.read(self.path(item["path"] + "/" + self.status_relative(item)))
            state = field(status, "status")
            if state not in STATES or field(status, "project_id") != item["id"]:
                raise UserError("项目状态字段不合规，停止更新索引。")
            entry = "[[" + item["vault_entry"][len("myself/"):] + "/README]]" if item.get("vault_entry") else "无"
            if state == "archived" and item.get("vault_entry"):
                entry = "已从 Vault 隐藏"
            entry_doc = "AGENTS.md" if self.is_v2_project(item) else "agent/README.md"
            context_link = "纯文本路径；不建 Vault 链接" if item["link_policy"] == "plain-text" else "[Agent 接续](" + (self.root / item["path"] / entry_doc).as_uri() + ")"
            rows["archive" if state == "archived" else "projects"].append(f"| {item['name']} | {item['id']} | {state} | {entry} | `{self.root / item['path']}` | {context_link} |")
        outputs = []
        for area, title in (("projects", "项目总览"), ("archive", "归档项目索引")):
            path = self.path("myself/03-项目/" + title + ".md")
            block = "<!-- agent-index:start -->\n<!-- 由 Manage-Projects.ps1 -Action Index 生成；身份取 projects.json，状态取 STATUS.md -->\n| 项目 | 管理编号 | 生命周期 | Vault 入口 | 完整资料真源 | 接续 |\n|---|---|---|---|---|---|\n" + "\n".join(rows[area]) + "\n<!-- agent-index:end -->"
            before = self.read(path) if path.exists() else None
            if before is not None:
                pattern = r"<!-- agent-index:start -->.*?<!-- agent-index:end -->"
                if len(re.findall(pattern, before, re.S)) != 1:
                    raise UserError("索引管理区块缺失或重复，不覆盖人工内容。")
                after = re.sub(pattern, lambda _: block, before, flags=re.S)
            else:
                after = f"---\ntitle: {title}\ncreated: {today()}\nstatus: active\ntype: project-index\ntags: [project, index]\n---\n\n# {title}\n\n{block}\n"
            outputs.append((path, after, before))
        architecture = self.path("myself/99-系统/搭建计划.md")
        if architecture.exists():
            before = self.read(architecture)
            pattern = r"<!-- agent-architecture:start -->.*?<!-- agent-architecture:end -->"
            if len(re.findall(pattern, before, re.S)) != 1:
                raise UserError("搭建计划缺少唯一自动路径区块，不覆盖人工内容。")
            block = "<!-- agent-architecture:start -->\n<!-- 由登记表生成当前路径映射，不在此手工编辑 -->\n| 编号 | 完整资料路径（工作区相对路径） | Vault 入口 | 策略 |\n|---|---|---|---|\n" + "\n".join(f"| {p['id']} | `{p['path']}` | `{p.get('vault_entry') or '无'}` | {p['link_policy']} |" for p in data["projects"]) + "\n<!-- agent-architecture:end -->"
            outputs.append((architecture, re.sub(pattern, lambda _: block, before, flags=re.S), before))
        return outputs

    def lifecycle_index_outputs(self, identity: str, state: str) -> list[tuple[Path, str, str]]:
        """Move one known project row between indexes without reading other STATUS files."""
        if state not in STATES:
            raise UserError("项目生命周期状态无效，未更新索引。")
        pattern = r"<!-- agent-index:start -->.*?<!-- agent-index:end -->"
        titles = ("项目总览", "归档项目索引")
        blocks: dict[str, tuple[Path, str, str, list[str]]] = {}
        locations: list[str] = []
        row_cells: list[str] = []
        for title in titles:
            path = self.path("myself/03-项目/" + title + ".md")
            if not path.is_file():
                raise UserError("管理索引文件缺失，未切换项目状态：\n" + str(path))
            before = self.read(path)
            matches = list(re.finditer(pattern, before, re.S))
            if len(matches) != 1:
                raise UserError("索引管理区块缺失或重复，未切换项目状态：\n" + str(path))
            match = matches[0]
            lines = match.group().splitlines()
            blocks[title] = (path, before, match.group(), lines)
            for line in lines:
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                if len(cells) >= 3 and cells[1] == identity:
                    locations.append(title)
                    row_cells = cells
        if len(locations) != 1 or len(row_cells) < 6:
            raise UserError(
                "项目索引中应有且仅有一条完整项目记录，实际找到 " + str(len(locations)) + " 条；未切换项目状态。"
            )

        destination = "归档项目索引" if state == "archived" else "项目总览"
        row_cells[2] = state
        item = self.project(identity)
        if state == "archived":
            row_cells[3] = "已从 Vault 隐藏" if item.get("vault_entry") else "无"
        else:
            row_cells[3] = ("[[" + item["vault_entry"][len("myself/"):] + "/README]]"
                            if item.get("vault_entry") else "无")
        updated_row = "| " + " | ".join(row_cells) + " |"
        source = locations[0]
        output = []
        for title in titles:
            path, before, old_block, lines = blocks[title]
            if title == source:
                lines = [line for line in lines if not (
                    len([cell.strip() for cell in line.strip().strip("|").split("|")]) >= 3
                    and [cell.strip() for cell in line.strip().strip("|").split("|")][1] == identity
                )]
                if source == destination:
                    lines.insert(-1, updated_row)
            if title == destination and source != destination:
                lines.insert(-1, updated_row)
            new_block = "\n".join(lines)
            after = before.replace(old_block, new_block, 1)
            output.append((path, after, before))
        return output

    def delete_index_outputs(self, after_data: dict, identity: str) -> list[tuple[Path, str, str]]:
        """Remove only the deleted project's rows, preserving other index entries."""
        outputs: list[tuple[Path, str, str]] = []
        removed_rows = 0
        pattern = r"<!-- agent-index:start -->.*?<!-- agent-index:end -->"
        for title in ("项目总览", "归档项目索引"):
            path = self.path("myself/03-项目/" + title + ".md")
            if not path.is_file():
                raise UserError("管理索引文件缺失，未删除项目：\n" + str(path))
            before = self.read(path)
            matches = list(re.finditer(pattern, before, re.S))
            if len(matches) != 1:
                raise UserError("索引管理区块缺失或重复，不删除项目：\n" + str(path))
            match = matches[0]
            lines = match.group().splitlines()
            kept = []
            for line in lines:
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                if len(cells) >= 3 and cells[1] == identity:
                    removed_rows += 1
                    continue
                kept.append(line)
            block = "\n".join(kept)
            after = before[:match.start()] + block + before[match.end():]
            outputs.append((path, after, before))
        if removed_rows != 1:
            raise UserError(
                "项目索引中应有且仅有一条目标项目记录，实际找到 " + str(removed_rows) + " 条；未删除项目。"
            )

        architecture = self.path("myself/99-系统/搭建计划.md")
        if architecture.exists():
            before = self.read(architecture)
            architecture_pattern = r"<!-- agent-architecture:start -->.*?<!-- agent-architecture:end -->"
            matches = list(re.finditer(architecture_pattern, before, re.S))
            if len(matches) != 1:
                raise UserError("搭建计划缺少唯一自动路径区块，不删除项目：\n" + str(architecture))
            block = (
                "<!-- agent-architecture:start -->\n"
                "<!-- 由登记表生成当前路径映射，不在此手工编辑 -->\n"
                "| 编号 | 完整资料路径（工作区相对路径） | Vault 入口 | 策略 |\n"
                "|---|---|---|---|\n"
                + "\n".join(
                    f"| {project['id']} | `{project['path']}` | `{project.get('vault_entry') or '无'}` | {project['link_policy']} |"
                    for project in after_data["projects"]
                )
                + "\n<!-- agent-architecture:end -->"
            )
            match = matches[0]
            after = before[:match.start()] + block + before[match.end():]
            outputs.append((architecture, after, before))
        return outputs

    def update_indexes(self, data: dict):
        for path, after, before in self.index_outputs(data):
            self.write(path, after, before)

    def append_log(self, identity: str, note: str, context: TaskContext) -> dict:
        if not note.strip() or len(note) > 20_000:
            raise UserError("请填写日志内容（不超过 20000 个字符）。")
        with self.lock("Log"):
            item = self.project(identity)
            if lifecycle_state(self.read(self.path(item["path"] + "/" + self.status_relative(item)))) == "archived":
                raise UserError("归档项目先重新启用；阅读历史不会修改归档。")
            path = self.path(item["path"] + "/" + self.handoff_relative(item))
            before = self.read(path)
            stamp = datetime.now().astimezone().isoformat(timespec="seconds")
            self.write(path, before.rstrip() + f"\n\n## {stamp} — 用户日志\n\n{note.strip()}\n", before)
        return {"project_id": identity, "saved": True, "path": str(path)}

    def save_document(self, identity: str, relative: str, text: str, original: str, context: TaskContext) -> dict:
        editable = {"AGENTS.md", "PLAN.md", "PROGRESS.md",
                    "agent/STATUS.md", "agent/TASKS.md", "agent/PROJECT.md", "agent/MEMORY.md"}
        if relative not in editable or len(text) > 100_000:
            raise UserError("只允许编辑项目规则、计划、进展、状态、任务入口、项目上下文和长期记忆，内容不超过 100000 字符。")
        with self.lock("Edit"):
            item = self.project(identity)
            status_rel = self.status_relative(item)
            if lifecycle_state(self.read(self.path(item["path"] + "/" + status_rel))) == "archived":
                raise UserError("请先重新启用归档项目。")
            if relative != "AGENTS.md" and field(text, "project_id") != identity:
                raise UserError("请保留文档中的 project_id。")
            if relative == status_rel and field(text, "status") not in set(STATES) - {"archived"}:
                raise UserError("归档请使用归档按钮；其他状态为 candidate/active/paused/completed。")
            self.index_outputs(self.registry())
            target = self.path(item["path"] + "/" + relative)
            if not target.exists() and relative in {"AGENTS.md", "PLAN.md", "PROGRESS.md", "agent/PROJECT.md", "agent/MEMORY.md"} and not original:
                self.write(target, text)
            else:
                self.write(target, text, original)
            self.update_indexes(self.registry())
        return {"project_id": identity, "saved": True}

    def ensure_agent_framework(self, identity: str, context: TaskContext) -> dict:
        """Add only missing portable context files; never replace existing project content."""
        with self.lock("Initialize"):
            item = self.project(identity)
            directory = self.path(item["path"])
            status_rel = self.status_relative(item)
            status_text = self.read(directory / status_rel)
            if lifecycle_state(status_text) == "archived":
                raise UserError("请先重新启用归档项目。")
            v2 = self.is_v2_project(item)
            targets = (("AGENTS.md", "CLAUDE.md", "PLAN.md", "PROGRESS.md")
                       if v2 else ("AGENTS.md", "CLAUDE.md", "agent/PROJECT.md", "agent/MEMORY.md"))
            created = []
            for relative in targets:
                context.checkpoint()
                target = directory / relative
                if target.exists():
                    continue
                template_name = relative.removeprefix("agent/")
                source = self.path("agent/templates/" + template_name)
                text = self.read(source) if source.is_file() else default_template(template_name)
                for key, value in {"ID": item["id"], "NAME": item["name"], "PATH": str(directory),
                                   "VAULT": str(self.root / item["vault_entry"]) if item.get("vault_entry") else "无（只保留索引）",
                                   "GOAL": "待补充", "DATE": today(), "STATE": field(status_text, "status") or "active",
                                   "PROJECT_TYPE": "待补", "TECHNOLOGY_STACK": "待补",
                                   "CREATED_DIRECTORIES": "待补", "COPIED_SKILLS": "无",
                                   "DIRECTORY_DESCRIPTION": "待补"}.items():
                    text = text.replace("{{" + key + "}}", value)
                if relative == "AGENTS.md" and not any(heading in text for heading in (
                        "## Boundaries", "## AI 任务接续与动态汇报", "## 项目协作约定")):
                    text = text.rstrip() + "\n\n" + AGENT_WORKFLOW
                self.write(target, text)
                created.append(relative)
            if v2:
                from .project_templates import BUILTIN_WORKFLOW_SKILL, BUILTIN_WORKFLOW_SKILL_NAME
                for skill_root in PROJECT_SKILL_ROOTS:
                    skill_file = directory / skill_root / BUILTIN_WORKFLOW_SKILL_NAME / "SKILL.md"
                    if not skill_file.exists():
                        self.write(skill_file, BUILTIN_WORKFLOW_SKILL)
                        created.append(f"{skill_root}/{BUILTIN_WORKFLOW_SKILL_NAME}/SKILL.md")
        return {"project_id": identity, "created": created}

    def manifest(self, source: Path, context: TaskContext) -> dict:
        records = {}
        for directory, subdirs, files in os.walk(source, followlinks=False):
            context.checkpoint()
            for name in subdirs + files:
                path = Path(directory) / name
                if linked(path):
                    raise UserError("项目含联接/符号链接，请先核对移动后的引用：" + str(path.relative_to(source)))
            records[Path(directory).relative_to(source).as_posix() + "/"] = "directory"
            for name in files:
                path = Path(directory) / name
                if not path.is_file():
                    raise UserError("项目含非常规文件，不能自动归档。")
                digest = hashlib.sha256()
                before = path.stat()
                with path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        context.checkpoint(); digest.update(chunk)
                after = path.stat()
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise UserError("项目仍在写入，请停止相关任务后重试。")
                records[path.relative_to(source).as_posix()] = digest.hexdigest()
        return records

    def plan_move(self, identity: str, resume: bool, context: TaskContext) -> dict:
        """Physical project relocation is intentionally not part of lifecycle actions."""
        raise UserError("项目归档只切换 STATUS 状态，不支持移动目录。")

    def move(self, plan: dict, reason: str, context: TaskContext) -> dict:
        """Keep legacy callers from moving a project directory."""
        raise UserError("项目归档只切换 STATUS 状态，不支持移动目录。")
def default_template(filename: str) -> str:
    from .project_prompts import CONVENTION_VERSION
    from .project_templates import DOCUMENT_BODIES

    if filename == "PROMPTS.md":
        return prompt_document()
    body = DOCUMENT_BODIES[filename]
    if filename in {"AGENTS.md", "CLAUDE.md"}:
        return body
    kind = "project-" + {"PROJECT.md": "context", "MEMORY.md": "memory",
                        "PLAN.md": "plan", "PROGRESS.md": "progress",
                        "README.md": "agent-index"}.get(filename, filename.removesuffix(".md").lower())
    state = "{{STATE}}" if filename in {"STATUS.md", "PLAN.md"} else "active"
    front = (f'---\ntitle: "{{{{NAME}}}} {filename}"\ncreated: {{{{DATE}}}}\nupdated: {{{{DATE}}}}\n'
             f'status: {state}\ntype: {kind}\nproject_id: {{{{ID}}}}\n'
             f'convention_version: {CONVENTION_VERSION}\n---\n\n')
    return front + body
