"""Store the selected Obsidian file shortcuts in one generated project note."""
from __future__ import annotations

import json
import os
from html import escape
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from .domain import UserError


MARKER = "<!-- selfManger project file shortcuts "


def source_relative(value: str) -> str:
    path = Path(value)
    if (not path.parts or path.anchor or ".." in path.parts or "\\" in value
            or path.as_posix() != value):
        raise UserError("请选择当前项目目录内的文件。")
    return value


class ProjectShortcuts:
    def __init__(self, workspace, item: dict):
        self.workspace = workspace
        self.item = item
        folder = "myself/03-项目/文件快捷方式"
        project_folder = Path(item["path"]).name
        self.visible = workspace.path(f"{folder}/{project_folder}.md")
        self.hidden = workspace.path(f"{folder}/.{project_folder}.archived")

    def _render(self, files: list[str], source_uri: str) -> str:
        header = json.dumps({"project": self.item["id"], "source": source_uri, "files": files},
                            ensure_ascii=True)
        links = []
        for relative in files:
            label = escape(relative).replace("[", "&#91;").replace("]", "&#93;")
            links.append(f"- [{label}]({source_uri}/{quote(relative, safe='/')})")
        return f"{MARKER}{header} -->\n\n# 文件快捷方式\n\n" + "\n".join(links) + "\n"

    def snapshot(self) -> tuple[Path | None, str | None, list[str]]:
        found = [path for path in (self.visible, self.hidden) if path.exists()]
        if not found:
            return None, None, []
        if len(found) != 1 or not found[0].is_file():
            raise UserError("Obsidian 文件快捷方式路径冲突，请检查：" + str(self.visible))
        path = found[0]
        text = self.workspace.read(path)
        first = text.split("\n", 1)[0]
        try:
            if not first.startswith(MARKER) or not first.endswith(" -->"):
                raise ValueError
            data = json.loads(first[len(MARKER):-4])
            files = data["files"]
            source_uri = data["source"]
            if (not isinstance(files, list) or not isinstance(source_uri, str)
                    or not source_uri.startswith("file://")
                    or any(not isinstance(value, str) or source_relative(value) != value for value in files)
                    or len(set(files)) != len(files)
                    or self._render(files, source_uri) != text):
                raise ValueError
        except (ValueError, KeyError, TypeError, UserError) as exc:
            raise UserError("Obsidian 文件快捷方式已被修改，请检查：" + str(path)) from exc
        return path, text, files

    def set_visible(self, present: bool) -> None:
        path, _, _ = self.snapshot()
        target = self.visible if present else self.hidden
        if path is not None and path != target:
            path.rename(target)

    def _create(self, text: str) -> None:
        stage = self.visible.with_name(".shortcut-" + uuid4().hex)
        try:
            self.workspace.write(stage, text)
            if os.name == "nt":
                stage.rename(self.visible)
            else:
                os.link(stage, self.visible)
        finally:
            stage.unlink(missing_ok=True)

    def save(self, files: list[str], original: str | None) -> dict:
        path, before, previous = self.snapshot()
        if before != original or path == self.hidden:
            raise UserError("Obsidian 文件快捷方式已变化，请重新打开后再保存。")
        files = sorted({source_relative(value) for value in files}, key=str.casefold)
        if len(files) > 500:
            raise UserError("每个项目最多添加 500 个文件快捷方式。")
        for relative in set(files) - set(previous):
            if not self.workspace.path(self.item["path"] + "/" + relative).is_file():
                raise UserError("项目文件已移动或不存在：" + relative)
        if files:
            source_uri = self.workspace.path(self.item["path"]).as_uri()
            updated = self._render(files, source_uri)
            if before is None:
                self._create(updated)
            elif updated != before:
                self.workspace.write(self.visible, updated, before)
        elif path is not None:
            if self.workspace.read(path) != before:
                raise UserError("Obsidian 文件快捷方式已变化，请重新打开后再保存。")
            path.unlink()
        return {"count": len(files), "path": str(self.visible)}
