"""Expose selected original project files as hard links in the Vault."""
from __future__ import annotations

import json
import os
from html import escape
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from .domain import UserError


MARKER = "<!-- selfManger project file shortcuts "
MANIFEST = ".selfmanger-shortcuts.json"


def source_relative(value: str) -> str:
    path = Path(value)
    if (not path.parts or path.anchor or ".." in path.parts or "\\" in value
            or path.as_posix() != value or path.parts[0].casefold() == MANIFEST):
        raise UserError("请选择当前项目目录内的文件。")
    return value


class ProjectShortcuts:
    def __init__(self, workspace, item: dict):
        self.workspace = workspace
        self.item = item
        folder = "myself/03-项目/文件快捷方式"
        name = Path(item["path"]).name
        self.visible = workspace.path(f"{folder}/{name}")
        self.hidden = workspace.path(f"{folder}/.{name}.links-archived")
        self.legacy_visible = workspace.path(f"{folder}/{name}.md")
        self.legacy_hidden = workspace.path(f"{folder}/.{name}.archived")

    def _checked(self, path: Path) -> Path:
        return self.workspace.path(path.relative_to(self.workspace.root).as_posix())

    def _source(self, relative: str) -> Path:
        return self.workspace.path(self.item["path"] + "/" + source_relative(relative))

    def _manifest(self, files: list[str]) -> str:
        return json.dumps({"project": self.item["id"], "files": files}, ensure_ascii=True) + "\n"

    def _legacy_text(self, files: list[str], source_uri: str) -> str:
        header = json.dumps({"project": self.item["id"], "source": source_uri, "files": files},
                            ensure_ascii=True)
        links = []
        for relative in files:
            label = escape(relative).replace("[", "&#91;").replace("]", "&#93;")
            links.append(f"- [{label}]({source_uri}/{quote(relative, safe='/')})")
        return f"{MARKER}{header} -->\n\n# 文件快捷方式\n\n" + "\n".join(links) + "\n"

    def _tree(self, path: Path, files: list[str]) -> dict[Path, set[str]]:
        tree = {path: {MANIFEST}}
        for relative in files:
            directory = path
            for part in Path(relative).parts:
                tree.setdefault(directory, set()).add(part)
                directory /= part
        return tree

    def _validate_tree(self, path: Path, files: list[str]) -> None:
        for directory, expected in self._tree(path, files).items():
            directory = self._checked(directory)
            if directory.exists() and (not directory.is_dir() or {child.name for child in directory.iterdir()} - expected):
                raise UserError("快捷方式目录含其他资料或目录已变化，请检查：" + str(directory))
        for relative in files:
            leaf = self._checked(path / relative)
            if leaf.exists() and not leaf.is_file():
                raise UserError("快捷方式路径已被其他项目占用：" + str(leaf))

    def snapshot(self) -> tuple[Path | None, str | None, list[str]]:
        found = [path for path in (self.visible, self.hidden, self.legacy_visible, self.legacy_hidden)
                 if self._checked(path).exists()]
        if not found:
            return None, None, []
        if len(found) != 1:
            raise UserError("Obsidian 文件快捷方式路径冲突，请检查：" + str(self.visible))
        path = found[0]
        native = path in (self.visible, self.hidden)
        if (native and not path.is_dir()) or (not native and not path.is_file()):
            raise UserError("Obsidian 文件快捷方式路径冲突，请检查：" + str(path))
        try:
            if native:
                text = self.workspace.read(self._checked(path / MANIFEST))
                data = json.loads(text)
            else:
                text = self.workspace.read(path)
                first = text.split("\n", 1)[0]
                if not first.startswith(MARKER) or not first.endswith(" -->"):
                    raise ValueError
                data = json.loads(first[len(MARKER):-4])
            files = data["files"]
            if (not isinstance(files, list)
                    or any(not isinstance(value, str) or source_relative(value) != value for value in files)
                    or len({value.casefold() for value in files}) != len(files)):
                raise ValueError
            expected = self._manifest(files) if native else self._legacy_text(files, data["source"])
            if text != expected:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, UserError) as exc:
            raise UserError("Obsidian 文件快捷方式记录已变化，请检查：" + str(path)) from exc
        if native:
            self._validate_tree(path, files)
        return path, text, files

    def is_visible(self, path: Path | None) -> bool:
        return path in (self.visible, self.legacy_visible)

    def has_entry(self) -> bool:
        return any(path.exists() for path in (self.visible, self.hidden, self.legacy_visible, self.legacy_hidden))

    def has_sources(self, files: list[str]) -> bool:
        return all(self._source(relative).is_file() for relative in files)

    def set_visible(self, present: bool) -> None:
        path, _, _ = self.snapshot()
        if path is None or self.is_visible(path) == present:
            return
        if path in (self.visible, self.hidden):
            path.rename(self.visible if present else self.hidden)
        else:
            path.rename(self.legacy_visible if present else self.legacy_hidden)

    def attached(self, path: Path, files: list[str]) -> dict[str, Path]:
        attached = {}
        if path in (self.visible, self.hidden):
            for relative in files:
                alias = self._checked(path / relative)
                original = self._source(relative)
                if alias.is_file() and original.is_file() and alias.samefile(original):
                    attached[relative] = alias
        return attached

    def relink_replaced_source(self, relative: str, expected_alias_text: str) -> None:
        """Refresh a known link after the app atomically rewrites the source."""
        path, _, files = self.snapshot()
        if path not in (self.visible, self.hidden) or relative not in files:
            raise UserError("文件快捷方式在状态切换期间发生变化。")
        alias = self._checked(path / relative)
        source = self._source(relative)
        if self.workspace.read(alias) != expected_alias_text:
            raise UserError("快捷方式已独立修改，请检查：" + str(alias))
        temporary = self._checked(path.parent / (".shortcut-file-" + uuid4().hex))
        try:
            temporary.hardlink_to(source)
            if self.workspace.read(alias) != expected_alias_text:
                raise UserError("快捷方式已独立修改，请检查：" + str(alias))
            os.replace(temporary, alias)
        finally:
            temporary.unlink(missing_ok=True)

    def _discard(self, path: Path, files: list[str]) -> None:
        tree = self._tree(path, files)
        for relative in [*files, MANIFEST]:
            self._checked(path / relative).unlink(missing_ok=True)
        for directory in reversed(tree):
            directory = self._checked(directory)
            if directory.exists():
                directory.rmdir()

    def discard_deleted_project(self, path: Path, files: list[str]) -> None:
        if path in (self.legacy_visible, self.legacy_hidden):
            path.unlink()
        else:
            self._discard(path, files)

    def save(self, files: list[str], original: str | None) -> dict:
        path, before, previous = self.snapshot()
        if before != original or path is not None and not self.is_visible(path):
            raise UserError("Obsidian 文件快捷方式已变化，请重新打开后再保存。")
        files = sorted({source_relative(value) for value in files}, key=str.casefold)
        if len(files) > 500 or len({value.casefold() for value in files}) != len(files):
            raise UserError("请选择最多 500 个路径各不相同的项目文件。")
        native = path == self.visible
        attached = self.attached(path, previous) if native else {}
        detached = native and any((path / value).exists() for value in set(previous) - attached.keys())
        token = uuid4().hex
        stage = self._checked(self.visible.with_name(".shortcut-new-" + token))
        parked = self._checked(self.visible.with_name(".shortcut-previous-" + token))
        staged_files = []
        try:
            if files:
                stage.mkdir(parents=True)
                for relative in files:
                    source = self._source(relative)
                    if not source.is_file():
                        raise UserError("项目文件已移动或不存在：" + relative)
                    alias = self._checked(stage / relative)
                    staged_files.append(relative)
                    alias.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        alias.hardlink_to(source)
                    except OSError as exc:
                        raise UserError("无法为文件建立硬链接。请检查原文件、Vault 的写权限及是否位于同一磁盘：\n"
                                        + relative) from exc
                self.workspace.write(stage / MANIFEST, self._manifest(files))
            if self.snapshot() != (path, before, previous):
                raise UserError("Obsidian 文件快捷方式已变化，请重新打开后再保存。")
            if path is not None:
                path.rename(parked)
            try:
                if files:
                    stage.rename(self.visible)
            except OSError:
                if path is not None:
                    parked.rename(path)
                raise
        finally:
            if stage.is_dir():
                self._discard(stage, staged_files)
        if path is not None:
            if native:
                # A source replacement can detach a hard link. Keep that version if it is the last copy.
                detached = detached or any(
                    (parked / value).exists() and not (
                        self._source(value).is_file() and (parked / value).samefile(self._source(value)))
                    for value in previous
                )
                if not detached:
                    self._discard(parked, previous)
            else:
                parked.unlink()
        return {"count": len(files), "path": str(self.visible), "recovery": str(parked) if detached else ""}
