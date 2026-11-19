"""Manage native Skill copies for a registered project."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                              QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from ..agent_skills import discover_local_skills
from .tasks import ReadWorker


class ProjectSkillsDialog(QDialog):
    def __init__(self, page, workspace, project):
        super().__init__(page)
        self.page, self.workspace, self.identity = page, workspace, project["id"]
        self.pending = ""
        self.worker = None
        self.closed = False
        self.setWindowTitle("项目 Skills · " + project["name"])
        self.resize(720, 470)
        layout = QVBoxLayout(self)
        columns = QHBoxLayout()
        layout.addLayout(columns, 1)
        self.installed, installed_tools = self._column(columns, "项目内 Skills")
        self.remove_button = QPushButton("移除所选副本")
        self.remove_button.clicked.connect(self.remove_skill)
        installed_tools.addWidget(self.remove_button)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索本机 Skills…")
        self.search.textChanged.connect(self.filter_available)
        self.available, source_tools = self._column(columns, "本机 Skills", header_widget=self.search)
        self.manual_sources = []
        choose = QPushButton("选择目录…")
        choose.clicked.connect(self.choose_skill)
        source_tools.addWidget(choose)
        self.add_button = QPushButton("安装到项目")
        self.add_button.setProperty("primary", True)
        self.add_button.clicked.connect(self.add_skill)
        source_tools.addWidget(self.add_button)
        self.feedback = QLabel("安装到项目的 .agents/skills 与 .claude/skills。")
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        footer = QHBoxLayout()
        scan = QPushButton("重新扫描本机")
        scan.clicked.connect(self.scan)
        footer.addWidget(scan)
        footer.addStretch()
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        layout.addLayout(footer)
        self.available.currentItemChanged.connect(self.update_buttons)
        self.installed.currentItemChanged.connect(self.update_buttons)
        self.page.window.task_completed.connect(self.job_finished)
        self.finished.connect(self.finish)
        self.submit("读取项目 Skills", lambda context: workspace.project_skills(self.identity, context),
                    self.show_installed)
        self.scan()

    def _column(self, columns, title, *, header_widget=None):
        column = QVBoxLayout()
        columns.addLayout(column, 1)
        column.addWidget(QLabel(title))
        if header_widget is not None:
            column.addWidget(header_widget)
        listing = QListWidget()
        column.addWidget(listing, 1)
        tools = QHBoxLayout()
        column.addLayout(tools)
        return listing, tools

    def filter_available(self, *_):
        query = self.search.text().strip().casefold()
        for i in range(self.available.count()):
            item = self.available.item(i)
            item.setHidden(bool(query and query not in (item.text() + " " + item.toolTip()).casefold()))

    def update_buttons(self, *_):
        self.add_button.setEnabled(not self.pending and self.available.currentItem() is not None)
        self.remove_button.setEnabled(not self.pending and self.installed.currentItem() is not None)

    def submit(self, title, operation, callback):
        def complete(report):
            if not self.closed:
                callback(report)
        self.pending = self.page.window.submit(None, title, operation, complete,
                                               persist_result=False, record_history=False) or ""
        self.update_buttons()

    def job_finished(self, identity, state):
        if identity == self.pending:
            self.pending = ""
            self.update_buttons()

    def finish(self, *_):
        self.closed = True
        if self.worker:
            self.worker.cancel.set()

    def show_installed(self, entries):
        self.installed.clear()
        for entry in entries:
            item = QListWidgetItem(entry["relative"])
            item.setToolTip(entry["relative"])
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.installed.addItem(item)
        self.update_buttons()

    def scan(self):
        if self.worker:
            return
        self.worker = ReadWorker(discover_local_skills)
        self.worker.signals.finished.connect(self.show_discovered)
        self.page.window.pool.start(self.worker)

    def show_discovered(self, report):
        self.worker = None
        if self.closed:
            return
        if report is None:
            self.feedback.setText("无法扫描本机 Skills，可以手动选择目录。")
            return
        self.available.clear()
        for entry in [*report["items"], *self.manual_sources]:
            self.add_source(entry)
        self.filter_available()
        self.feedback.setText("；".join(report["errors"]) or
                              f"发现 {len(report['items'])} 个本机 Skill。可选择目录添加其他来源。")

    def add_source(self, entry, *, select=False):
        for i in range(self.available.count()):
            existing = self.available.item(i)
            if existing.toolTip() == entry["path"]:
                if select:
                    self.available.setCurrentItem(existing)
                return
        item = QListWidgetItem(entry["name"] + " · " + entry["agent"])
        item.setToolTip(entry["path"])
        item.setData(Qt.ItemDataRole.UserRole, entry)
        self.available.addItem(item)
        query = self.search.text().strip().casefold()
        item.setHidden(bool(query and query not in (item.text() + " " + item.toolTip()).casefold()))
        if select:
            self.available.setCurrentItem(item)

    def choose_skill(self):
        path = QFileDialog.getExistingDirectory(self, "选择包含 SKILL.md 的目录")
        if path:
            if not (Path(path) / "SKILL.md").is_file():
                QMessageBox.information(self, "Skill 不可用", "请选择包含 SKILL.md 的已有 Skill 目录。")
                return
            entry = {"name": Path(path).name, "path": path, "agent": "手动指定"}
            if not any(existing["path"] == path for existing in self.manual_sources):
                self.manual_sources.append(entry)
            self.add_source(entry, select=True)

    def add_skill(self):
        selected = self.available.currentItem()
        if not selected or self.pending:
            return
        entry = selected.data(Qt.ItemDataRole.UserRole)
        self.submit("安装项目 Skill", lambda context: self.workspace.add_project_skill(
            self.identity, entry, context), self.show_installed)

    def remove_skill(self):
        selected = self.installed.currentItem()
        if not selected or self.pending:
            return
        relative = selected.data(Qt.ItemDataRole.UserRole)["relative"]
        if QMessageBox.question(self, "移除项目 Skill",
                                f"移出 {relative}？\n副本会保存在项目的 .selfManger/removed-skills 中。"
                                ) != QMessageBox.StandardButton.Yes:
            return
        def removed(report):
            self.show_installed(report["skills"])
            self.feedback.setText("副本已移至 " + report["path"])
        self.submit("移除项目 Skill", lambda context: self.workspace.remove_project_skill(
            self.identity, relative, context), removed)
