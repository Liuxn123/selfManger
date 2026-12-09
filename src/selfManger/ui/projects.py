from __future__ import annotations

import hashlib
import copy
import os
import re
import json
import sqlite3
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, QFileSystemWatcher, QTimer, QSize
from PySide6.QtGui import QDesktopServices, QTextOption
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QLabel, QPushButton,
    QComboBox, QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QSplitter, QTextBrowser, QDialog, QDialogButtonBox, QFormLayout, QTextEdit, QCheckBox,
    QFileDialog, QMessageBox, QInputDialog, QListWidget, QListWidgetItem, QToolButton,
    QFrame, QSizePolicy, QScrollArea, QApplication, QMenu, QStackedWidget)

from ..domain import Resource, UserError
from ..action_center import ActionCenter, is_personal_action
from ..project_workspaces import ProjectWorkspace, STATES, today
from ..project_initialization import PROJECT_TYPE_PROFILES, template_file_destinations
from ..project_prompts import ACCEPTANCE_SHORTCUT, CODE_DIRECTORY, REVIEW_SHORTCUT, project_prompt
from ..obsidian import project_file_shortcuts, project_uri, save_project_file_shortcuts
from ..project_shortcuts import shortcut_selection
from ..project_details import ProjectDetailReader
from ..project_read_models import (LEGACY_MILESTONE_STATES, MILESTONE_STATES, dated_handoff_entries,
                                   milestone_rows, milestone_snapshot, milestone_tables)
from ..workbench import project_context
from ..project_git import validate_project_repository_url
from .components import FlowLayout, nav_icon
from .design import markdown_stylesheet, render_styled_markdown, tokens
from .tasks import ReadWorker
from .project_initialization import ProjectInitializationPanel
from .project_skills import ProjectSkillsDialog
from .today_widgets import ROW_DATA, label
from .project_widgets import ProjectCardDelegate, ProjectHero, ProjectOverview
from .task_dialog import UnifiedTaskDialog
from .plan_module_widgets import ProjectTaskStatusDialog
from .presentation import markdown_preserving_linebreaks




def _configure_markdown_browser(view: QTextBrowser) -> None:
    view.setProperty("styledMarkdown", True)
    view.document().setDocumentMargin(16)
    view.document().setDefaultStyleSheet(markdown_stylesheet())


def _set_styled_markdown(view: QTextBrowser, text: str) -> None:
    render_styled_markdown(view, text)


class ProjectLogView(QWidget):
    """Present dated entries while keeping HANDOFF as the single source."""
    def __init__(self, view):
        super().__init__()
        self.view, self.text, self.entries = view, "", []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        row = QHBoxLayout()
        self.selector = QComboBox()
        self.selector.currentIndexChanged.connect(self.render)
        row.addWidget(self.selector, 1)
        self.all = QCheckBox("查看完整交接原文")
        self.all.toggled.connect(self.render)
        row.addWidget(self.all)
        layout.addLayout(row)
        layout.addWidget(view, 1)

    def set_text(self, text):
        self.text = text
        self.entries = [(title, f"## {title}\n\n{body}") for title, body in dated_handoff_entries(text)]
        self.entries.reverse()
        self.selector.blockSignals(True)
        self.selector.clear()
        for title, _ in self.entries:
            self.selector.addItem(title)
        self.selector.blockSignals(False)
        self.render()

    def render(self, *_):
        row = self.selector.currentIndex()
        if self.all.isChecked():
            _set_styled_markdown(self.view, self.text)
        elif 0 <= row < len(self.entries):
            _set_styled_markdown(self.view, self.entries[row][1])
        else:
            self.view.setProperty("_markdownSource", None)
            self.view.setPlainText("还没有按日期记录的日志。可在 Obsidian 中打开 HANDOFF.md，直接编写日志与交接内容。")


class ProjectPromptDialog(QDialog):
    def __init__(self, parent, item):
        super().__init__(parent)
        self.setWindowTitle("项目 AI 提示词")
        self.resize(720, 600)
        layout = QVBoxLayout(self)
        hint = QLabel("复制极简接手提示词即可继续。需求留空时按 PLAN.md（或旧项目 TASKS.md）顺序推进；草案阶段先核对规划。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        shortcuts_row = QHBoxLayout()
        shortcuts_row.addWidget(QLabel("快捷指令"))
        for caption, template in (("项目盘点与重规划", REVIEW_SHORTCUT), ("阶段验收", ACCEPTANCE_SHORTCUT)):
            btn = QPushButton(caption)
            btn.clicked.connect(lambda _checked=False, text=template: self.apply_shortcut(text))
            shortcuts_row.addWidget(btn)
        shortcuts_row.addStretch()
        layout.addLayout(shortcuts_row)
        self.request = QTextEdit()
        self.request.setAcceptRichText(False)
        self.request.setPlaceholderText("填写本轮需求（可选）")
        self.request.setAccessibleName("本轮需求")
        self.request.setMaximumHeight(90)
        self.request.textChanged.connect(self.refresh_prompt)
        layout.addWidget(self.request)
        references = QHBoxLayout()
        references.addWidget(QLabel("补充参考"))
        self.references = {}
        for caption, path in (("进展记录", "PROGRESS.md"), ("任务快照", "任务/项目任务.md")):
            control = QCheckBox(caption)
            control.setToolTip(path)
            control.toggled.connect(self.refresh_prompt)
            self.references[path] = control
            references.addWidget(control)
        references.addStretch()
        layout.addLayout(references)
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        layout.addWidget(self.preview, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        self.copy_button = buttons.addButton("复制提示词", QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_button.setProperty("primary", True)
        self.copy_button.clicked.connect(self.copy_prompt)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.item = item
        self.refresh_prompt()
        self.request.setFocus()

    def refresh_prompt(self, *_):
        self.preview.setPlainText(project_prompt(
            self.item["name"], self.item["id"], self.item["directory"], self.request.toPlainText(),
            [path for path, control in self.references.items() if control.isChecked()]))
        self.copy_button.setText("复制提示词")

    def apply_shortcut(self, text: str):
        self.request.setPlainText(text.strip())
        self.request.setFocus()

    def copy_prompt(self):
        QApplication.clipboard().setText(self.preview.toPlainText())
        self.copy_button.setText("已复制")


class ProjectDialog(QDialog):
    def __init__(self, parent, legacy=None):
        super().__init__(parent)
        self.setWindowTitle("新建项目")
        self.resize(720, 490)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setVerticalSpacing(9)
        self.name = QLineEdit()
        self.name.setPlaceholderText("例如：个人工作台")
        self.folder_name = QLineEdit()
        self.folder_name.setPlaceholderText("例如：personal-workbench")
        self.translate_button = QPushButton("生成英文名")
        self.translate_button.setToolTip("点击后会将项目名称发送至 Google 翻译；也可以直接手动填写英文名。")
        english_row = QHBoxLayout()
        english_row.addWidget(self.folder_name, 1)
        english_row.addWidget(self.translate_button)
        self.folder_hint = QLabel()
        self.folder_hint.setWordWrap(True)
        self.folder_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.folder_hint.setObjectName("TodayMuted")
        self.generated_slug = ""
        self.translation_worker = None
        self.goal = QTextEdit()
        self.goal.setPlaceholderText("这个项目希望完成什么？")
        self.entry = QCheckBox("在 Obsidian 接入笔记、文档和项目任务")
        self.entry.setChecked(True)
        self.entry.setToolTip("仅接入笔记、文档和 agent 管理文档；源码、依赖、数据和构建产物保留在项目目录。")
        self.code_hint = QLabel(f"源码、依赖与运行环境统一放在 {CODE_DIRECTORY}/ 子目录。")
        self.code_hint.setObjectName("TodayMuted")
        self.code_hint.setWordWrap(True)
        if legacy:
            self.setWindowTitle("从旧归档继续 · 新建编号项目")
            note = QLabel("新项目使用独立编号，原归档资料保留原位。")
            note.setWordWrap(True)
            layout.addWidget(note)
            self.name.setText(legacy["name"] + "-接续")
            self.folder_name.setText(re.sub(r"[^a-z0-9]+", "-", legacy["name"].lower()).strip("-") + "-continuation")
            self.goal.setPlainText("接续旧项目 " + legacy["name"] + "（" + legacy["id"] + "）。\n原归档资料：" + legacy["directory"] + "\n下一步：核对原项目状态、业务代码位置和本次目标。")
        form.addRow("项目名称", self.name)
        form.addRow("英文目录名", english_row)
        form.addRow("", self.folder_hint)
        form.addRow("项目目标", self.goal)
        form.addRow("", self.entry)
        basic_page = QWidget()
        basic_layout = QVBoxLayout(basic_page)
        basic_layout.addLayout(form)
        self.goal.setAcceptRichText(False)
        self.goal.setMaximumHeight(116)
        basic_layout.addStretch()
        application_window = parent.window
        if callable(application_window):
            application_window = application_window()
        self.initialization_panel = ProjectInitializationPanel(
            self, application_window, self.initialization_preview_context)
        form.insertRow(3, "项目类型", self.initialization_panel.project_type)
        form.insertRow(4, "", self.code_hint)
        self.initialization_panel.insertTab(0, basic_page, "项目信息")
        for i in range(self.initialization_panel.count()):
            self.initialization_panel.setTabText(i, f"{i + 1}. " + self.initialization_panel.tabText(i))
        self.initialization_panel.setCurrentIndex(0)
        layout.addWidget(self.initialization_panel, 1)
        self.initialization_selection = None
        self.finished.connect(self.initialization_panel.cancel_reads)
        footer = QHBoxLayout()
        self.step_label = QLabel()
        footer.addWidget(self.step_label, 1)
        self.back_button = QPushButton("上一步")
        self.back_button.clicked.connect(lambda: self.initialization_panel.setCurrentIndex(self.initialization_panel.currentIndex() - 1))
        footer.addWidget(self.back_button)
        self.next_button = QPushButton("下一步")
        self.next_button.setProperty("primary", True)
        self.next_button.clicked.connect(self.next_step)
        footer.addWidget(self.next_button)
        self.create_button = QPushButton("创建项目")
        self.create_button.setProperty("primary", True)
        self.create_button.clicked.connect(self.confirm)
        footer.addWidget(self.create_button)
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        footer.addWidget(cancel_button)
        self.translate_button.clicked.connect(self.translate_name)
        self.name.textChanged.connect(self.suggest_directory_name)
        self.folder_name.textChanged.connect(self.update_basic_hints)
        self.initialization_panel.project_type.currentIndexChanged.connect(self.update_basic_hints)
        self.initialization_panel.currentChanged.connect(self.update_step)
        layout.addLayout(footer)
        self.update_basic_hints()
        self.update_step()

    @staticmethod
    def folder_slug(value: str) -> str:
        return re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()

    def suggest_directory_name(self, name: str):
        if self.folder_name.text() in ("", self.generated_slug):
            self.generated_slug = self.folder_slug(name)[:60].rstrip("-") if name.isascii() else ""
            self.folder_name.setText(self.generated_slug)
        self.update_basic_hints()

    def update_basic_hints(self, *_):
        slug = self.folder_slug(self.folder_name.text())
        self.folder_hint.setText(f"保存到 projects/P-{today()[:4]}-编号-{slug}/" if slug else
                                 "可手动填写英文目录名，或点击生成英文名。")
        profile = PROJECT_TYPE_PROFILES.get(self.initialization_panel.project_type.currentText())
        self.code_hint.setVisible(profile in {"code", "data"})

    def update_step(self, *_):
        index = self.initialization_panel.currentIndex()
        last = index == self.initialization_panel.count() - 1
        basic = index == 0
        self.initialization_panel.tabBar().setVisible(not basic)
        self.step_label.setText("" if basic else f"高级配置 {index} / {self.initialization_panel.count() - 1}")
        self.back_button.setVisible(not basic)
        self.next_button.setVisible(not last)
        self.next_button.setText("高级配置 →" if basic else "下一步")
        self.next_button.setProperty("primary", not basic)
        self.next_button.style().unpolish(self.next_button)
        self.next_button.style().polish(self.next_button)
        self.next_button.setDefault(not basic and not last)
        self.create_button.setVisible(basic or last)
        self.create_button.setToolTip("使用所选项目类型和默认开发规范。" if basic else "")
        self.create_button.setDefault(basic or last)

    def next_step(self):
        if self.initialization_panel.currentIndex() == 0 and not self.validate_basics():
            return
        try:
            self.initialization_panel.selection()
        except UserError as exc:
            QMessageBox.warning(self, "请检查所选内容", str(exc))
            return
        self.initialization_panel.setCurrentIndex(self.initialization_panel.currentIndex() + 1)

    @staticmethod
    def _translate_name(cancel, name):
        if cancel.is_set():
            return None
        query = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": "en", "dt": "t", "q": name})
        request = urllib.request.Request(
            "https://translate.googleapis.com/translate_a/single?" + query,
            headers={"User-Agent": "selfManger/0.8"},
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                payload = json.loads(response.read(256_000).decode("utf-8"))
            result = "".join(part[0] for part in payload[0] if part and isinstance(part[0], str)).strip()
            return result or None
        except Exception:
            return None

    def translate_name(self):
        name = self.name.text().strip()
        if not name:
            QMessageBox.information(self, "填写项目名称", "先填写项目中文名称，再点击翻译。")
            return
        self.translate_button.setEnabled(False)
        self.translate_button.setText("翻译中…")
        worker = ReadWorker(lambda cancel: self._translate_name(cancel, name))
        self.translation_worker = worker
        self.translation_inputs = (name, self.folder_name.text())
        worker.signals.finished.connect(self._translation_finished)
        self.initialization_panel.window.pool.start(worker)

    def _translation_finished(self, translated):
        self.translate_button.setEnabled(True)
        self.translate_button.setText("生成英文名")
        self.translation_worker = None
        if self.translation_inputs != (self.name.text().strip(), self.folder_name.text()):
            return
        if not translated:
            QMessageBox.warning(self, "翻译未完成", "在线翻译暂时不可用。你可以手动填写英文目录名后继续。")
            return
        self.generated_slug = self.folder_slug(translated)[:60].rstrip("-")
        self.folder_name.setText(self.generated_slug)

    def validate_basics(self):
        if not self.name.text().strip() or not self.folder_name.text().strip() or not self.goal.toPlainText().strip():
            QMessageBox.information(self, "补充项目信息", "请填写项目名称、英文目录名和项目目标。")
            return False
        slug = self.folder_slug(self.folder_name.text())
        if not slug or len(slug) > 60:
            QMessageBox.information(self, "英文目录名无效", "目录名需为 1–60 个英文或数字字符；空格和标点会转换为连字符。")
            return False
        self.folder_name.setText(slug)
        return True

    def confirm(self):
        index = self.initialization_panel.currentIndex()
        if index not in (0, self.initialization_panel.count() - 1):
            self.next_step()
            return
        if not self.validate_basics():
            self.initialization_panel.setCurrentIndex(0)
            return
        try:
            self.initialization_selection = self.initialization_panel.selection(defaults=index == 0)
            template_file_destinations(self.initialization_selection, self.initialization_panel.project_layout)
        except UserError as exc:
            QMessageBox.warning(self, "初始化选项需要检查", str(exc))
            return
        self.accept()

    def initialization_preview_context(self):
        project_root = self.initialization_panel.window.service.project_workspace_root()
        if project_root is None:
            raise UserError("请先选择项目工作区，再预览创建内容。")
        folder = self.folder_slug(self.folder_name.text()) or "project-folder"
        identity = "P-" + today()[:4] + "-待分配"
        return Path(project_root) / "projects" / (identity + "-" + folder), {
            "NAME": self.name.text().strip() or "项目名称", "GOAL": self.goal.toPlainText().strip() or "待补充",
            "ID": identity, "DATE": today(), "VAULT_ENABLED": self.entry.isChecked()}


class ProjectShortcutsDialog(QDialog):
    def __init__(self, parent, report: dict):
        super().__init__(parent)
        self.setWindowTitle(report["name"] + " · Obsidian 快捷方式")
        self.resize(650, 490)
        self.directory = Path(report["directory"])
        self.links = report["links"]
        self.original_files = set(report["files"])
        self.needs_repair = self.original_files - self.links.keys()
        layout = QVBoxLayout(self)
        folder = Path(report["path"]).name
        hint = QLabel(f"在 Obsidian 文件树展开「03-项目 / 文件快捷方式 / {folder}」。")
        hint.setTextFormat(Qt.TextFormat.PlainText)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        if report["existing"]:
            layout.addWidget(QLabel("项目入口中的已有联接"))
            existing = QListWidget()
            for entry in report["existing"]:
                row = QListWidgetItem(entry["name"])
                row.setData(Qt.ItemDataRole.UserRole, entry["path"])
                row.setToolTip(entry["path"])
                existing.addItem(row)
            existing.setMaximumHeight(min(existing.sizeHintForRow(0) * existing.count() + 8, 200))
            existing.itemDoubleClicked.connect(
                lambda row: self.open_folder(row.data(Qt.ItemDataRole.UserRole)))
            layout.addWidget(existing)
        layout.addWidget(QLabel("自选快捷方式"))
        actions = QHBoxLayout()
        add = QPushButton("选择文件…")
        add.clicked.connect(self.add_files)
        actions.addWidget(add)
        self.add_folder_button = QPushButton("选择文件夹…")
        self.add_folder_button.clicked.connect(self.add_folder)
        actions.addWidget(self.add_folder_button)
        self.remove_button = QPushButton("移除所选快捷方式")
        self.remove_button.clicked.connect(self.remove_selected)
        actions.addWidget(self.remove_button)
        actions.addStretch()
        self.open_button = QPushButton("在 Obsidian 中打开")
        self.open_button.clicked.connect(self.open_selected)
        actions.addWidget(self.open_button)
        layout.addLayout(actions)
        self.listing = QListWidget()
        self.listing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.listing, 1)
        self.listing.addItems(report["files"])
        for index in range(self.listing.count()):
            row = self.listing.item(index)
            if row.text() in self.needs_repair:
                row.setToolTip("联接已断开（原文件可能已被外部编辑器替换），点击“保存”可重新联接。")
        self.listing.itemDoubleClicked.connect(lambda _: self.open_selected())
        self.empty_hint = QLabel("尚未添加自选快捷方式。")
        layout.addWidget(self.empty_hint)
        if self.needs_repair:
            warning = QLabel(
                f"有 {len(self.needs_repair)} 项联接已断开（如原文件被外部编辑器替换）。"
                "点击“保存”可重新联接现有原文件，并保留独立版本。")
            warning.setWordWrap(True)
            layout.addWidget(warning)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setText("保存")
        save.setProperty("primary", True)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.listing.itemSelectionChanged.connect(self.update_actions)
        if self.links:
            self.listing.setCurrentRow(next(i for i, value in enumerate(report["files"]) if value in self.links))
        self.update_actions()

    def files(self) -> list[str]:
        return [self.listing.item(index).text() for index in range(self.listing.count())]

    def update_actions(self):
        selected = self.listing.selectedItems()
        self.empty_hint.setVisible(not self.listing.count())
        self.remove_button.setEnabled(bool(selected))
        is_folder = len(selected) == 1 and selected[0].text().endswith("/")
        self.open_button.setText("打开文件夹" if is_folder else "在 Obsidian 中打开")
        self.open_button.setEnabled(len(selected) == 1 and selected[0].text() in self.links)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(
            bool(self.needs_repair) or set(self.files()) != self.original_files)

    def open_selected(self):
        selected = self.listing.selectedItems()
        if len(selected) == 1 and selected[0].text() in self.links:
            name = selected[0].text()
            if name.endswith("/"):
                self.open_folder(self.links[name]["path"])
            else:
                self.parent().launch_obsidian(self.links[name])

    def open_folder(self, path: str):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.warning(self, "无法打开文件夹", path)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择项目文件", str(self.directory))
        self.add_paths(paths)

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择项目文件夹", str(self.directory))
        if path:
            self.add_paths([path], suffix="/")

    def add_paths(self, paths: list[str], suffix: str = ""):
        if not paths:
            return
        try:
            selected = [Path(path).relative_to(self.directory).as_posix() + suffix for path in paths]
            updated = shortcut_selection([*self.files(), *selected])
        except (UserError, ValueError):
            QMessageBox.warning(self, "请选择项目内容", "请选择当前项目内的文件或子文件夹。")
            return
        self.listing.clear()
        self.listing.addItems(updated)
        self.update_actions()

    def remove_selected(self):
        for item in self.listing.selectedItems():
            self.listing.takeItem(self.listing.row(item))
        self.update_actions()


class ProjectInfoDialog(QDialog):
    """Edit optional project metadata without changing the Markdown source files."""
    def __init__(self, parent, info=None, description=""):
        super().__init__(parent)
        info = info if isinstance(info, dict) else {}
        self.setWindowTitle("编辑项目信息")
        self.resize(680, 680)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("在这里统一编辑项目介绍、封面和登记信息。内容保存在本机项目登记中。"))
        layout.addWidget(QLabel("项目介绍"))
        self.description = QTextEdit(self)
        self.description.setPlaceholderText("写下项目背景、目标、范围或其他希望长期展示的说明…")
        self.description.setPlainText(description)
        self.description.setMaximumHeight(120)
        self.description.textChanged.connect(self.update_description_length)
        layout.addWidget(self.description)
        self.description_length = QLabel(self)
        layout.addWidget(self.description_length, 0, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(QLabel("项目登记信息"))
        form = QFormLayout()
        self.owner = QLineEdit(str(info.get("owner", "")))
        member_values = info.get("members", [])
        self.members = QLineEdit("、".join(name for name in member_values if isinstance(name, str)) if isinstance(member_values, list) else "")
        self.members.setPlaceholderText("多人用中文顿号或逗号分隔")
        self.start_date = QLineEdit(str(info.get("start_date", "")))
        self.start_date.setPlaceholderText("YYYY-MM-DD")
        self.end_date = QLineEdit(str(info.get("end_date", "")))
        self.end_date.setPlaceholderText("YYYY-MM-DD")
        self.priority = QComboBox()
        self.priority.addItem("未设置", "")
        for title, value in (("高", "high"), ("中", "medium"), ("低", "low")):
            self.priority.addItem(title, value)
        index = self.priority.findData(info.get("priority", ""))
        self.priority.setCurrentIndex(max(0, index))
        self.repository = QLineEdit(str(info.get("repository", "")))
        self.repository.setPlaceholderText("https://github.com/owner/repo")
        tag_values = info.get("tags", [])
        self.tags = QLineEdit("、".join(tag for tag in tag_values if isinstance(tag, str)) if isinstance(tag_values, list) else "")
        self.tags.setPlaceholderText("用顿号分隔，例如：个人项目、效率工具、Python")
        self.cover_image = QLineEdit(str(info.get("cover_image", "")))
        self.cover_image.setPlaceholderText("可选：选择本地封面图片")
        cover_row = QHBoxLayout()
        cover_row.addWidget(self.cover_image, 1)
        cover_button = QPushButton("选择图片…")
        cover_button.clicked.connect(self.choose_cover)
        cover_row.addWidget(cover_button)
        form.addRow("项目负责人", self.owner)
        form.addRow("项目成员", self.members)
        form.addRow("开始日期", self.start_date)
        form.addRow("结束日期", self.end_date)
        form.addRow("优先级", self.priority)
        form.addRow("代码仓库", self.repository)
        form.addRow("项目标签", self.tags)
        form.addRow("项目封面", cover_row)
        layout.addLayout(form, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        save_button.setText("保存")
        save_button.setProperty("primary", True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.confirm)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.update_description_length()

    def update_description_length(self):
        length = len(self.description.toPlainText())
        self.description_length.setText(f"{length} / 4000")
        self.description_length.setStyleSheet("color: #d9485f;" if length > 4000 else "")

    def choose_cover(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择项目封面", "", "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self.cover_image.setText(path)

    def confirm(self):
        if len(self.description.toPlainText()) > 4000:
            QMessageBox.information(self, "项目介绍过长", "请将项目介绍控制在 4000 个字符以内。")
            return
        start, end = self.start_date.text().strip(), self.end_date.text().strip()
        parsed = []
        for value, title in ((start, "开始日期"), (end, "结束日期")):
            if value:
                try:
                    parsed.append(date.fromisoformat(value))
                except ValueError:
                    QMessageBox.information(self, "日期格式不正确", f"{title}请使用 YYYY-MM-DD 格式。")
                    return
            else:
                parsed.append(None)
        if parsed[0] and parsed[1] and parsed[0] > parsed[1]:
            QMessageBox.information(self, "日期范围不正确", "开始日期不能晚于结束日期。")
            return
        repository = self.repository.text().strip()
        if repository and not validate_project_repository_url(repository):
            QMessageBox.information(self, "仓库地址不正确", "请填写不含凭据的 HTTPS/SSH 仓库地址。")
            return
        self.values = {
            "owner": self.owner.text().strip(),
            "members": [name.strip() for name in re.split(r"[、,，;；]", self.members.text()) if name.strip()][:20],
            "start_date": start,
            "end_date": end,
            "priority": self.priority.currentData(),
            "repository": repository,
            "tags": [tag.strip().lstrip("#") for tag in re.split(r"[、,，;；]", self.tags.text()) if tag.strip()][:12],
            "cover_image": self.cover_image.text().strip(),
        }
        if len(self.values["owner"]) > 100 or any(len(name) > 100 for name in self.values["members"] + self.values["tags"]):
            QMessageBox.information(self, "内容过长", "负责人和成员名称请控制在 100 个字符以内。")
            return
        cover_path = self.values["cover_image"]
        if cover_path and (not Path(cover_path).is_file() or not cover_path.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp"))):
            QMessageBox.information(self, "封面图片无效", "请选择存在的 PNG、JPG、WEBP 或 BMP 图片文件。")
            return
        self.accept()


class DeleteProjectDialog(QDialog):
    def __init__(self, parent, item, references=None):
        super().__init__(parent)
        self.setWindowTitle("删除已归档项目")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        warning = QLabel(
            "此操作会永久删除项目完整目录，以及登记的 Obsidian 目录联接；无法在管家中撤销。",
            self,
        )
        warning.setWordWrap(True)
        layout.addWidget(warning)
        details = QLabel(
            f"项目：{item['name']}\n编号：{item['id']}\n目录：{item['directory']}\n\n"
            "已发编号会保留；统一任务、计划和资源记录不会随项目目录删除。",
            self,
        )
        details.setWordWrap(True)
        layout.addWidget(details)
        self.unlink_records = QCheckBox("同时解除数据库中该项目的任务与计划关联（不删除记录本身）", self)
        self.unlink_records.setChecked(False)
        if references is not None:
            reference_label = QLabel(
                f"当前数据库关联：{references[0]} 条任务、{references[1]} 条计划。"
                "这些记录不会删除，删除后可能指向不存在的项目。"
                "请另行检查知识库、备份和其他外部引用。", self)
            reference_label.setWordWrap(True)
            layout.addWidget(reference_label)
            if references[0] > 0 or references[1] > 0:
                layout.addWidget(self.unlink_records)
            else:
                self.unlink_records.hide()
        else:
            self.unlink_records.hide()
        layout.addWidget(QLabel(f"请输入项目名称以确认：{item['name']}", self))

        self.confirmation = QLineEdit(self)
        self.confirmation.setAccessibleName("输入项目名称确认删除")
        self.confirmation.setPlaceholderText("准确输入项目名称")
        layout.addWidget(self.confirmation)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok,
            self,
        )
        self.delete_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.delete_button.setText("永久删除")
        self.delete_button.setProperty("danger", True)
        self.delete_button.setEnabled(False)
        self.confirmation.textChanged.connect(
            lambda text: self.delete_button.setEnabled(text == item["name"])
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)


class ProjectPage(QWidget):
    def __init__(self, window, backup_page):
        super().__init__()
        self.window = window
        self.backup_page = backup_page
        self.rows = []
        self.document_version = 0
        self.project_detail_task_id = ""
        self.project_detail_cache = {}
        self.pending_project_detail_start = None
        self.project_detail_timer = QTimer(self)
        self.project_detail_timer.setSingleShot(True)
        self.project_detail_timer.setInterval(140)
        self.project_detail_timer.timeout.connect(self._start_pending_project_details)
        self.file_preview_version = 0
        self.move_task = ""
        self.move_watchers = []
        self.move_selection = None
        self.project_document_upload_jobs = set()
        self.milestone_status_jobs = {}
        window.task_completed.connect(self.move_finished)
        window.task_completed.connect(self.project_document_upload_finished)
        window.task_completed.connect(self.milestone_status_finished)
        self.preferred_project = ""
        self.last_used_project_id = ""
        self.status_text, self.task_text = "", ""
        self.document_errors = {}
        self.overview_tasks = {}
        self.project_details = {}
        self.closed = False
        self.milestones_document = None
        self.setObjectName("ProjectPage")
        self._build_project_sidebar()
        self._build_project_detail()
        self._build_project_hero()
        self._build_project_tabs()
        self._finish_project_page()

    def _build_project_sidebar(self):
        layout = QHBoxLayout(self)
        self.page_layout = layout
        layout.setContentsMargins(10, 12, 14, 12)
        layout.setSpacing(12)
        self.project_list = QFrame()
        self.project_list.setObjectName("ProjectSidebar")
        self.project_list.setFixedWidth(244)
        left = QVBoxLayout(self.project_list)
        left.setContentsMargins(12, 12, 12, 12)
        left.setSpacing(10)
        heading = QHBoxLayout()
        heading.setSpacing(9)
        title_icon = QLabel()
        title_icon.setObjectName("ProjectListIcon")
        title_icon.setPixmap(nav_icon(3, "#2675ee").pixmap(24, 24))
        title_icon.setFixedSize(40, 40)
        title_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(title_icon)
        title_group = QVBoxLayout()
        title_group.setSpacing(0)
        title_group.addWidget(label("项目", "Title"))
        heading.addLayout(title_group, 1)
        self.new_button = QPushButton("选择工作区")
        self.new_button.setProperty("primary", True)
        self.new_button.setIcon(nav_icon(9, "#ffffff"))
        self.new_button.clicked.connect(self.create_project)
        heading.addWidget(self.new_button)
        left.addLayout(heading)
        subtitle = label("管理你的所有项目，跟踪进度，沉淀成果。", "Subtitle")
        subtitle.setWordWrap(True)
        subtitle.hide()
        subtitle.setParent(self.project_list)
        toolbar = QHBoxLayout()
        self.root_label = QLabel(self)
        self.root_label.hide()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索项目名称或编号…")
        self.search.textChanged.connect(self.render)
        toolbar.addWidget(self.search, 1)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setToolTip("刷新项目登记与状态")
        # The global button style adds 15 px horizontal padding on each side;
        # 48 px clipped the two-character label in the project search row.
        self.refresh_button.setFixedWidth(68)
        self.refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_button)
        left.addLayout(toolbar)
        self.filter = QComboBox()
        for title, value in (("进行中", "current"), ("已归档", "archived")):
            self.filter.addItem(title, value)
        self.filter.currentIndexChanged.connect(self._legacy_filter_changed)
        self.filter.hide()
        self.filter_chips = {}
        filter_row = FlowLayout()
        filter_row.setSpacing(5)
        for key, text in (("active", "进行中"), ("archived", "已归档")):
            chip = QToolButton()
            chip.setObjectName("ProjectFilterChip")
            chip.setText(text)
            chip.setProperty("caption", text)
            chip.setCheckable(True)
            chip.clicked.connect(lambda checked=False, value=key: self.set_state_filter(value))
            filter_row.addWidget(chip)
            self.filter_chips[key] = chip
        self.state_filter = "active"
        self.filter_chips["active"].setChecked(True)
        left.addLayout(filter_row)

        self.myself_status = QLabel(self)
        self.myself_status.hide()
        self.list_title = label("项目列表 · 0", "TodaySectionTitle")
        left.addWidget(self.list_title)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("ProjectCards")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().hide()
        self.table.setColumnHidden(1, True)
        self.table.setColumnHidden(2, True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setShowGrid(False)
        self.table.setItemDelegateForColumn(0, ProjectCardDelegate(self.table))
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().setDefaultSectionSize(74)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        left.addWidget(self.table, 1)
        self.message = QLabel("请选择已有工作区，或选择一个空文件夹初始化。")
        self.message.setObjectName("Subtitle")
        self.message.setWordWrap(True)
        left.addWidget(self.message)

    def _build_project_detail(self):
        detail = QWidget()
        self.project_detail_content = detail
        detail.setObjectName("ProjectDetail")
        detail.setMinimumWidth(0)
        details = QVBoxLayout(detail)
        self.project_detail_layout = details
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(9)

    def _build_project_hero(self):
        hero = ProjectHero()
        self.hero = hero
        hero.setObjectName("ProjectHero")
        hero.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(26, 20, 26, 16)
        hero_layout.setSpacing(12)
        hero_heading = QHBoxLayout()
        hero_heading.setSpacing(14)
        self.project_icon = QLabel()
        self.project_icon.setObjectName("ProjectIcon")
        self.project_icon.setPixmap(nav_icon(3, "#ffffff").pixmap(24, 24))
        self.project_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.project_icon.setFixedSize(46, 46)
        hero_heading.addWidget(self.project_icon)
        hero_text = QVBoxLayout()
        hero_text.setSpacing(3)
        self.project_name = label("选择一个项目", "ProjectName")
        self.project_name.setWordWrap(True)
        self.project_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.project_identity = label("项目的状态、任务、记录都在这里", "TodayMuted")
        self.project_identity.setWordWrap(True)
        hero_text.addWidget(self.project_name)
        hero_text.addWidget(self.project_identity)
        hero_heading.addLayout(hero_text, 1)
        self.edit_project_info_button = QPushButton("编辑信息")
        self.edit_project_info_button.setObjectName("ProjectHeaderLink")
        self.edit_project_info_button.clicked.connect(self.edit_project_info)
        hero_heading.addWidget(self.edit_project_info_button, 0, Qt.AlignmentFlag.AlignTop)
        hero_layout.addLayout(hero_heading)
        self.project_readonly_hint = label("", "TodayMuted")
        self.project_readonly_hint.setWordWrap(True)
        hero_layout.addWidget(self.project_readonly_hint)
        self.project_meta = label("", "TodayMuted")
        self.project_meta.setWordWrap(True)
        self.project_meta.hide()
        hero_layout.addWidget(self.project_meta)
        self.project_prompt_button = QPushButton("AI 提示词")
        self.project_prompt_button.setProperty("primary", True)
        self.project_prompt_button.setIcon(nav_icon(14, "#ffffff"))
        self.project_prompt_button.clicked.connect(self.show_project_prompt)
        self.open_project_button = QPushButton("打开项目文件夹", hero)
        self.open_project_button.clicked.connect(self.open_project)
        self.obsidian_button = QPushButton("在 Obsidian 中编辑", hero)
        self.obsidian_button.clicked.connect(self.open_in_obsidian)
        self.obsidian_shortcuts_button = QPushButton("文件快捷方式", hero)
        self.obsidian_shortcuts_button.setToolTip("查看已有联接，管理文件和文件夹快捷方式")
        self.obsidian_shortcuts_button.clicked.connect(self.manage_obsidian_shortcuts)
        self.archive_button = QPushButton("归档项目", hero)
        self.archive_button.clicked.connect(self.move_project)
        self.delete_project_button = QPushButton("删除项目", hero)
        self.delete_project_button.clicked.connect(self.delete_project)
        obsidian_actions = QWidget(hero)
        obsidian_row = QHBoxLayout(obsidian_actions)
        obsidian_row.setContentsMargins(0, 0, 0, 0)
        obsidian_row.setSpacing(8)
        obsidian_row.addWidget(self.obsidian_button)
        obsidian_row.addWidget(self.obsidian_shortcuts_button)
        for button in (self.open_project_button, self.obsidian_button, self.obsidian_shortcuts_button,
                       self.archive_button, self.delete_project_button):
            button.setObjectName("ProjectHeaderLink")
        hero_actions = FlowLayout()
        for action in (self.project_prompt_button, self.open_project_button, obsidian_actions,
                       self.archive_button, self.delete_project_button):
            hero_actions.addWidget(action)
        hero_layout.addLayout(hero_actions)
        self.project_detail_layout.addWidget(hero)

    def _build_project_tabs(self):
        self.documents = QTabWidget()
        self.documents.setObjectName("ProjectTabs")
        self.documents.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.documents.tabBar().setUsesScrollButtons(True)
        self.views = []
        self.document_paths = ["agent/STATUS.md", "agent/TASKS.md", "agent/HANDOFF.md",
                               "agent/PROJECT.md", "agent/MEMORY.md"]
        self.project_context_originals = {}
        self.project_context_save_buttons = {}
        for index, name in enumerate(("当前状态", "任务入口", "日志与交接", "项目上下文", "长期记忆")):
            view = QTextEdit() if index >= 3 else QTextBrowser()
            if isinstance(view, QTextBrowser):
                view.setOpenExternalLinks(True)
                view.setObjectName("ProjectMarkdownPreview")
                _configure_markdown_browser(view)
            view.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
            text_option = QTextOption()
            text_option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            view.document().setDefaultTextOption(text_option)
            self.views.append(view)

        self.overview = ProjectOverview(
            open_tasks=lambda: self.documents.setCurrentWidget(self.task_page),
            open_activity=self.show_project_activity,
            open_materials=lambda: self.documents.setCurrentWidget(self.project_material_page),
            open_document=self.open_project_document,
            open_milestone_document=lambda: self.open_project_document(
                self.workspace().milestones_relative(self.selected()) if self.selected() and self.workspace() else "PLAN.md"
            ),
            edit_milestone=self.edit_milestone,
            toggle_milestone=self.set_milestone_status,
            change_task=self.change_overview_task,
            edit_task=self.edit_overview_task,
        )
        self.documents.addTab(self.overview, "概览")
        self._build_task_page()
        self._build_materials_page()
        self._build_agent_documents()
        self.documents.setMinimumWidth(0)
        self.documents.setMinimumHeight(400)
        self.overview.layout().setContentsMargins(24, 0, 24, 24)
        self.documents.currentChanged.connect(self.on_project_tab_changed)
        self.agent_document_choice.currentIndexChanged.connect(self.update_selection_actions)
        self.project_detail_layout.addWidget(self.documents, 1)

    def _finish_project_page(self):
        detail_scroll = QScrollArea()
        detail_scroll.setObjectName("ProjectDetailScroll")
        detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setWidget(self.project_detail_content)
        detail_scroll.setMinimumWidth(0)
        self.page_layout.addWidget(self.project_list)
        self.page_layout.addWidget(detail_scroll, 1)
        self.backup_page.setParent(self)
        self.backup_page.hide()
        self.refresh_myself()
        self.project_rows = []
        self.render()
        self.new_button.setEnabled(bool(self.root()))
        if not self.root():
            self.refresh()
        # Load project files when this page is opened, rather than at startup.


    def _build_task_page(self):
        self.saving = False
        self.task_page = QWidget()
        task_layout = QVBoxLayout(self.task_page)
        task_layout.setContentsMargins(16, 14, 16, 14)
        task_layout.setSpacing(12)
        task_toolbar = QHBoxLayout()
        self.project_task_backup_label = QLabel("Markdown 任务备份状态将在项目读取后显示。")
        self.project_task_backup_label.setObjectName("Subtitle")
        task_toolbar.addWidget(self.project_task_backup_label, 1)
        self.refresh_project_task_backup_button = QPushButton("生成/更新 Markdown 备份")
        self.refresh_project_task_backup_button.clicked.connect(self.refresh_project_task_backup)
        task_toolbar.addWidget(self.refresh_project_task_backup_button)
        self.refresh_project_task_backup_button.hide()
        self.project_task_backup_label.hide()
        task_layout.addLayout(task_toolbar)
        heading = QHBoxLayout()
        self.quick_task = QLineEdit()
        self.quick_task.setPlaceholderText("输入任务名称，按 Enter 添加")
        self.quick_task.setAccessibleName("快速添加项目任务")
        self.quick_task.returnPressed.connect(self.quick_create_task)
        heading.addWidget(self.quick_task, 1)
        self.task_add_button = QPushButton("详细新建")
        self.task_add_button.clicked.connect(self.create_shared_task)
        heading.addWidget(self.task_add_button)
        task_layout.addLayout(heading)
        filter_row = QHBoxLayout()
        self.task_search = QLineEdit()
        self.task_search.setPlaceholderText("筛选任务…")
        self.task_search.setAccessibleName("筛选项目任务")
        self.task_search.textChanged.connect(self.apply_project_task_filters)
        filter_row.addWidget(self.task_search, 1)
        self.task_filter = QComboBox()
        self.task_filter.setAccessibleName("任务筛选范围")
        for caption, mode in (("全部任务", "all"), ("仅进行中", "active"), ("今日排期", "today")):
            self.task_filter.addItem(caption, mode)
        self.task_filter.currentIndexChanged.connect(self.apply_project_task_filters)
        filter_row.addWidget(self.task_filter)
        task_layout.addLayout(filter_row)
        self.current_project_tasks = []
        self.current_task_project = None
        task_list = QListWidget()
        task_list.setObjectName("ProjectTaskList")
        task_list.setWordWrap(True)
        task_list.setSpacing(4)
        task_list.itemDoubleClicked.connect(lambda _item: self.edit_shared_task())
        task_list.currentItemChanged.connect(self.highlight_task_card)
        task_layout.addWidget(task_list, 1)
        self.task_lists = {"tasks": task_list}

        self.documents.addTab(self.task_page, "任务")

    def highlight_task_card(self, current, previous):
        task_list = self.task_lists["tasks"]
        for item, selected in ((previous, False), (current, True)):
            card = task_list.itemWidget(item) if item else None
            if card:
                card.setProperty("selected", selected)
                card.style().unpolish(card)
                card.style().polish(card)

    def _build_agent_documents(self):
        self.agent_page = QWidget()
        layout = QVBoxLayout(self.agent_page)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        toolbar = FlowLayout()
        self.agent_document_choice = QComboBox()
        self.agent_document_choice.setAccessibleName("Agent 协作文档")
        toolbar.addWidget(self.agent_document_choice)
        self.skills_button = QPushButton("管理项目 Skills")
        self.skills_button.clicked.connect(self.show_project_skills)
        toolbar.addWidget(self.skills_button)
        self.ensure_agent_framework_button = QPushButton("补齐入口文件")
        self.ensure_agent_framework_button.clicked.connect(self.ensure_agent_framework)
        toolbar.addWidget(self.ensure_agent_framework_button)
        layout.addLayout(toolbar)
        self.project_docs = QStackedWidget()
        self.log_view = ProjectLogView(self.views[2])
        self.summary_view = QTextBrowser()
        self.summary_view.setObjectName("ProjectMarkdownPreview")
        self.summary_view.setOpenExternalLinks(True)
        _configure_markdown_browser(self.summary_view)
        for title, widget, relative in (
                ("当前状态", self.views[0], self.document_paths[0]),
                ("日志与交接", self.log_view, self.document_paths[2]),
                ("Agent 任务", self.views[1], self.document_paths[1]),
                ("项目上下文", self._context_editor_page(3, self.document_paths[3]), self.document_paths[3]),
                ("长期记忆", self._context_editor_page(4, self.document_paths[4]), self.document_paths[4]),
                ("阶段总结", self.summary_view, self.document_paths[2])):
            self.agent_document_choice.addItem(title, relative)
            self.project_docs.addWidget(widget)
        self.agent_document_choice.currentIndexChanged.connect(self.project_docs.setCurrentIndex)
        layout.addWidget(self.project_docs, 1)
        self.documents.addTab(self.agent_page, "Agent 协作")

    def show_project_skills(self):
        project = self.selected()
        if project and project["state"] == "active":
            dialog = ProjectSkillsDialog(self, self.workspace(), project)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()

    def _context_editor_page(self, index, relative):
        page = QWidget()
        layout = QVBoxLayout(page)
        hint = QLabel("只记录稳定项目背景或经过验证的长期经验；当前进度写在 STATUS，逐次交接写在 HANDOFF。保存会检查文件是否被外部修改。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        toolbar = QHBoxLayout()
        status_label = QLabel("")
        status_label.setObjectName("Subtitle")
        toolbar.addWidget(status_label, 1)
        button = QPushButton("保存")
        button.setProperty("primary", True)
        button.clicked.connect(lambda: self.save_project_context(relative, self.views[index]))
        self.project_context_save_buttons[relative] = button
        if not hasattr(self, "project_context_status_labels"):
            self.project_context_status_labels = {}
        self.project_context_status_labels[relative] = status_label
        self.views[index].textChanged.connect(lambda rel=relative, ed=self.views[index]: self._update_context_dirty(rel, ed))
        toolbar.addWidget(button)
        layout.addLayout(toolbar)
        layout.addWidget(self.views[index], 1)
        return page

    def _update_context_dirty(self, relative, editor):
        button = self.project_context_save_buttons.get(relative)
        status_label = getattr(self, "project_context_status_labels", {}).get(relative)
        if not button:
            return
        dirty = (relative in self.project_context_originals
                 and not editor.isReadOnly()
                 and editor.toPlainText() != self.project_context_originals[relative])
        button.setText("保存 *" if dirty else "保存")
        if status_label:
            status_label.setText("有未保存修改（切换项目前请先保存）" if dirty else "")

    def has_unsaved_project_context(self) -> list[str]:
        dirty = []
        for idx, relative in ((3, "agent/PROJECT.md"), (4, "agent/MEMORY.md")):
            if (relative in self.project_context_originals
                    and idx < len(self.views)
                    and not self.views[idx].isReadOnly()
                    and self.views[idx].toPlainText() != self.project_context_originals[relative]):
                dirty.append(relative)
        return dirty

    def save_project_context(self, relative, editor):
        item = self.selected()
        if not item or item.get("state") != "active" or editor.isReadOnly():
            return
        original = self.project_context_originals.get(relative, "")
        workspace = self.workspace()
        target_relative = relative
        if workspace.is_v2_project(item):
            target_relative = {"agent/PROJECT.md": "AGENTS.md", "agent/MEMORY.md": "PROGRESS.md"}.get(relative, relative)
        text = editor.toPlainText()
        def saved(_result):
            if self.selected() and self.selected()["id"] == item["id"]:
                self.project_context_originals[relative] = text
                self._update_context_dirty(relative, editor)
                self.project_detail_cache.pop((str(workspace.root), item["id"]), None)
            QMessageBox.information(self, "已保存", "项目 Agent 上下文已保存。")
        self.submit("保存项目 Agent 上下文",
                    lambda context: workspace.save_document(item["id"], target_relative, text, original, context),
                    saved, persist_result=False)

    def ensure_agent_framework(self):
        item = self.selected()
        if not item:
            return
        self.submit("补齐项目 Agent 入口",
                    lambda context: self.workspace().ensure_agent_framework(item["id"], context),
                    lambda result: (QMessageBox.information(self, "入口文件已检查",
                        "新建：" + ("、".join(result["created"]) if result["created"] else "无缺失文件")), self.selection_changed()),
                    persist_result=False)

    def _build_materials_page(self):
        self.project_material_page = QWidget()
        layout = QVBoxLayout(self.project_material_page)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        filters = QHBoxLayout()
        self.file_search = QLineEdit()
        self.file_search.setPlaceholderText("搜索笔记与资料…")
        self.file_search.textChanged.connect(self.filter_project_files)
        filters.addWidget(self.file_search, 1)
        self.file_kind = QComboBox()
        for caption, kind in (("全部文件", ""), ("笔记", "笔记"), ("资料", "文档")):
            self.file_kind.addItem(caption, kind)
        self.file_kind.currentIndexChanged.connect(self.filter_project_files)
        filters.addWidget(self.file_kind)
        self.refresh_project_files_button = QPushButton("刷新")
        self.refresh_project_files_button.clicked.connect(self.refresh_project_files)
        filters.addWidget(self.refresh_project_files_button)
        layout.addLayout(filters)

        tools = FlowLayout()
        self.upload_project_material_button = QPushButton("上传资料")
        self.upload_project_material_button.clicked.connect(self.upload_project_document)
        self.new_note_button = QPushButton("新建笔记")
        self.new_note_button.clicked.connect(self.new_project_note)
        self.inline_note_button = QPushButton("在管家中编辑")
        self.inline_note_button.clicked.connect(self.edit_project_note)
        self.open_project_file_button = QPushButton("打开所选文件")
        self.open_project_file_button.clicked.connect(self.open_selected_project_file)
        self.file_folders_button = QToolButton()
        self.file_folders_button.setText("打开目录")
        self.file_folders_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        folders = QMenu(self.file_folders_button)
        folders.addAction("笔记目录", self.open_notes_directory)
        folders.addAction("资料目录", self.open_project_documents_directory)
        self.file_folders_button.setMenu(folders)
        for button in (self.new_note_button, self.upload_project_material_button, self.inline_note_button,
                       self.open_project_file_button, self.file_folders_button):
            tools.addWidget(button)
        layout.addLayout(tools)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.project_files = QListWidget()
        self.project_files.setObjectName("ProjectNotesList")
        self.project_files.setMinimumWidth(180)
        self.project_files.currentItemChanged.connect(self.preview_project_file)
        self.project_files.itemDoubleClicked.connect(lambda _item: self.open_selected_project_file())
        splitter.addWidget(self.project_files)
        self.project_file_preview = QTextBrowser()
        self.project_file_preview.setObjectName("ProjectMarkdownPreview")
        self.project_file_preview.setOpenExternalLinks(True)
        _configure_markdown_browser(self.project_file_preview)
        splitter.addWidget(self.project_file_preview)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)
        self.file_error = ""
        self.documents.addTab(self.project_material_page, "笔记与资料")

    def selected_project_file(self):
        row = self.project_files.currentItem()
        return row.data(Qt.ItemDataRole.UserRole) if row and not row.isHidden() else ""

    def populate_project_files(self, entries, errors):
        preferred = getattr(self, "preferred_note", "") or self.selected_project_file()
        self.file_error = "；".join(error for error in errors if error)
        self.project_files.blockSignals(True)
        self.project_files.clear()
        preferred_row = None
        t = tokens()
        for entry in entries:
            relative = entry["relative"]
            row = QListWidgetItem(entry["name"])
            row.setData(Qt.ItemDataRole.UserRole, relative)
            row.setToolTip(relative)
            is_note = relative.startswith("笔记/")
            row.setIcon(nav_icon(6 if is_note else 9, t["accent"] if is_note else t["secondary"]))
            self.project_files.addItem(row)
            if relative == preferred:
                preferred_row = row
        self.project_files.blockSignals(False)
        if preferred_row:
            self.preferred_note = ""
            self.project_files.setCurrentItem(preferred_row)
        self.filter_project_files()

    def filter_project_files(self, *_):
        if not hasattr(self, "project_files"):
            return
        kind = self.file_kind.currentData()
        query = self.file_search.text().strip().casefold()
        first = None
        for index in range(self.project_files.count()):
            row = self.project_files.item(index)
            relative = row.data(Qt.ItemDataRole.UserRole)
            visible = (not kind or relative.startswith(kind + "/")) and query in relative.casefold()
            row.setHidden(not visible)
            if visible and first is None:
                first = row
        if not self.selected_project_file():
            self.project_files.setCurrentItem(first)
        if not first:
            self.project_file_preview.setProperty("_markdownSource", None)
            self.project_file_preview.setPlainText(self.file_error or "没有符合条件的笔记或资料。")
        self.update_selection_actions()

    def refresh_project_files(self):
        if self.selected():
            self.selection_changed()
            self.project_detail_timer.stop()
            self._start_pending_project_details()

    def preview_project_file(self, current, _previous=None):
        self.file_preview_version += 1
        version = self.file_preview_version
        self.update_selection_actions()
        project = self.selected()
        if not project or not current or getattr(self, "note_editor_open", False):
            return
        relative = current.data(Qt.ItemDataRole.UserRole)
        workspace = self.workspace()
        is_note = relative.startswith("笔记/")
        read = workspace.note_document if is_note else workspace.project_document
        self.project_file_preview.setProperty("_markdownSource", None)
        self.project_file_preview.setPlainText("正在读取预览…")

        def show(report):
            if self.closed or version != self.file_preview_version or self.selected_project_file() != relative:
                return
            if is_note or report.get("markdown"):
                parent = str(Path(report["path"]).parent) + os.sep
                self.project_file_preview.document().setBaseUrl(QUrl.fromLocalFile(parent))
                _set_styled_markdown(self.project_file_preview, markdown_preserving_linebreaks(report["text"]))
            else:
                self.project_file_preview.setProperty("_markdownSource", None)
                self.project_file_preview.setPlainText(report["text"])

        self.window.submit(None, "预览项目文件", lambda _context: read(project["id"], relative),
                           show, persist_result=False)

    def open_project_document(self, relative):
        project = self.selected()
        if not project:
            return
        workspace = self.workspace()
        if relative.startswith("文档/"):
            path = workspace.path(project["path"] + "/" + relative)
            if path.suffix.lower() == ".md":
                self.submit("定位 Obsidian 项目资料", lambda context: project_uri(workspace, project["id"], relative),
                            self.launch_obsidian, persist_result=False)
            elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                QMessageBox.warning(self, "无法打开文件", "没有可用于打开此文件的应用程序：\n" + str(path))
            return
        self.submit("定位 Obsidian Agent 文档", lambda context: project_uri(workspace, project["id"], relative),
                    self.launch_obsidian, persist_result=False)

    def show_project_prompt(self):
        item = self.selected()
        if item and item.get("state") not in {"archived", "unknown"}:
            ProjectPromptDialog(self, item).exec()

    def upload_project_document(self):
        project = self.selected()
        if not project:
            return
        if project.get("state") == "archived":
            QMessageBox.information(self, "项目已归档", "请先重新启用项目，再添加项目资料。")
            return
        sources, _ = QFileDialog.getOpenFileNames(self, "上传项目资料（可多选）", "", "所有文件 (*)")
        if not sources:
            return
        workspace = self.workspace()
        def completed(report):
            self.selection_changed()
            uploaded = report.get("uploaded", [])
            failed = report.get("failed", [])
            lines = [f"已复制 {len(uploaded)} / {len(sources)} 个文件到项目文档目录。", "原文件未移动或修改。"]
            if failed:
                lines.append("\n未复制的文件：")
                lines.extend(f"• {entry['name']}：{entry['error']}" for entry in failed[:8])
                if len(failed) > 8:
                    lines.append(f"另有 {len(failed) - 8} 个文件未复制。")
            QMessageBox.information(self, "项目资料上传结果", "\n".join(lines))

        def copy_selected(context):
            report = {"uploaded": [], "failed": []}
            for source in sources:
                context.checkpoint()
                try:
                    report["uploaded"].append(workspace.upload_project_document(project["id"], source, context))
                except (UserError, OSError) as exc:
                    report["failed"].append({"name": Path(source).name, "error": str(exc)})
            return report

        job_id = self.submit(f"复制 {len(sources)} 个项目资料文件",
                             copy_selected, completed, persist_result=False)
        if job_id:
            self.project_document_upload_jobs.add(job_id)
            self.update_selection_actions()

    def project_document_upload_finished(self, job_id, state):
        if job_id not in self.project_document_upload_jobs:
            return
        self.project_document_upload_jobs.discard(job_id)
        if state != "success":
            self.selection_changed()
        self.update_selection_actions()

    def set_milestone_status(self, milestone, completed, expected_text):
        project = self.selected()
        document = self.milestones_document
        if (not project or project.get("state") != "active" or not milestone.get("status_editable")
                or not document or document.get("text") != expected_text):
            return False
        workspace = self.workspace()
        identity = project["id"]
        job_id = self.submit(
            "更新里程碑状态",
            lambda context: workspace.set_milestone_status(
                identity, expected_text, milestone["line_number"], milestone["status_column"],
                milestone["status"], completed, context),
            persist_result=False,
        )
        if not job_id:
            return False
        self.milestone_status_jobs[job_id] = identity
        return True

    def milestone_status_finished(self, job_id, state):
        identity = self.milestone_status_jobs.pop(job_id, None)
        if not identity:
            return
        root = self.root()
        if root:
            self.project_detail_cache.pop((str(root.resolve()), identity), None)
        if self.selected() and self.selected()["id"] == identity:
            if state == "success":
                self.refresh()
            else:
                self.selection_changed()

    def open_project_documents_directory(self):
        project = self.selected()
        if not project:
            return
        workspace = self.workspace()
        def opened(report):
            path = report["path"]
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
                QMessageBox.warning(self, "无法打开目录", "项目资料目录：\n" + path)
        self.submit("打开项目资料目录",
                    lambda context: workspace.ensure_project_documents_directory(project["id"], context), opened,
                    persist_result=False)

    def open_selected_project_file(self):
        relative = self.selected_project_file()
        if relative:
            self.open_project_document(relative)

    def show_project_activity(self):
        self.documents.setCurrentWidget(self.agent_page)
        self.agent_document_choice.setCurrentIndex(self.project_docs.indexOf(self.log_view))

    def update_project_task_backup_status(self, status):
        if not hasattr(self, "project_task_backup_label"):
            return
        state = (status or {}).get("state", "missing")
        descriptions = {"current": "项目任务 Markdown 备份与 SQLite 一致。",
                        "stale": "项目任务 Markdown 备份落后于 SQLite。",
                        "missing": "项目任务 Markdown 备份尚未生成。",
                        "unavailable": "暂时无法读取 SQLite 项目任务备份状态。",
                        "conflict": "Markdown 备份文件有手工修改或格式冲突，未覆盖。"}
        self.project_task_backup_label.setText(descriptions.get(state, "项目任务 Markdown 备份状态待检查。"))
        show_warning = state in {"conflict", "stale", "unavailable"}
        self.project_task_backup_label.setVisible(show_warning)
        if hasattr(self, "refresh_project_task_backup_button"):
            self.refresh_project_task_backup_button.setVisible(state == "stale")

    def _write_project_task_backup(self, identity, context, workspace=None):
        return ActionCenter(self.window.store).sync_project_task_backup(
            workspace or self.workspace(), identity, context)

    def _sync_project_task_backup(self, identity):
        """Regenerate the SQLite snapshot after a successful project-owned task write."""
        report = self._write_project_task_backup(identity, None)
        selected = self.selected()
        if selected and selected.get("id") == identity:
            self.update_project_task_backup_status(report)
        return report

    def refresh_project_task_backup(self):
        project = self.selected()
        if not project or project.get("state") != "active":
            return
        identity = project["id"]
        workspace = self.workspace()
        self.window.submit(None, "生成项目任务 Markdown 备份",
                           lambda context: self._write_project_task_backup(identity, context, workspace),
                           lambda report: self.update_project_task_backup_status(report),
                           persist_result=False)

    def populate_shared_project_task_lists(self, project, *, tasks=None, backup_status=None):
        if tasks is None:
            tasks = self.linked_project_tasks(project)
        self.current_project_tasks = list(tasks)
        self.current_task_project = project
        self.update_project_task_backup_status(backup_status)
        self.apply_project_task_filters()

    def apply_project_task_filters(self, *_):
        project = getattr(self, "current_task_project", None) or self.selected()
        tasks = list(getattr(self, "current_project_tasks", []))
        query = self.task_search.text().strip().casefold() if hasattr(self, "task_search") else ""
        mode = self.task_filter.currentData() if hasattr(self, "task_filter") else "all"
        today_key = date.today().isoformat()
        if query:
            tasks = [task for task in tasks
                     if query in (task.get("title", "") + " " + task.get("notes", "")).casefold()]
        if mode == "active":
            tasks = [task for task in tasks if not task.get("done", task["status"] == "done") and task.get("status") == "active"]
        elif mode == "today":
            tasks = [task for task in tasks if (task.get("occurrence_day") or task.get("due_date")) == today_key]
        for task_list in self.task_lists.values():
            current_item = task_list.currentItem()
            current_data = current_item.data(Qt.ItemDataRole.UserRole) if current_item else None
            selected_id = current_data.get("id") if isinstance(current_data, dict) else ""
            task_list.blockSignals(True)
            task_list.clear()
            pending = [task for task in tasks if not task.get("done", task["status"] == "done")]
            completed = [task for task in tasks if task.get("done", task["status"] == "done")]
            can_edit = bool(project and project.get("state") == "active")
            restored = None
            for title, group, empty_text in (("未完成", pending, "暂无未完成任务"),
                                             ("已完成", completed, "暂无已完成任务")):
                heading = QListWidgetItem(f"{title}（{len(group)}）")
                heading.setFlags(Qt.ItemFlag.ItemIsEnabled)
                heading.setSizeHint(QSize(0, 38))
                heading_font = heading.font()
                heading_font.setBold(True)
                heading.setFont(heading_font)
                task_list.addItem(heading)
                if not group:
                    empty = QListWidgetItem(empty_text)
                    empty.setFlags(Qt.ItemFlag.NoItemFlags)
                    task_list.addItem(empty)
                for task in group:
                    self._append_project_task_row(task_list, task, project, can_edit)
                    if selected_id and task.get("id") == selected_id:
                        restored = task_list.item(task_list.count() - 1)
            if restored is not None:
                task_list.setCurrentItem(restored)
            task_list.blockSignals(False)

    def _append_project_task_row(self, task_list, task, project, can_edit):
        status = "done" if task.get("done") else task["status"]
        state = {"planned": "未开始", "active": "进行中", "done": "已完成"}.get(status, status)
        due = task.get("occurrence_day") or task.get("due_date") or "未设置日期"
        state_prefix = "✓ " if status == "done" else "● " if status == "active" else "○ "
        row = QListWidgetItem(f"{task['title']}\n{state_prefix}{state} · {due}")
        row.setData(Qt.ItemDataRole.UserRole, task)
        row.setSizeHint(QSize(0, 56))
        row.setToolTip("任务\n" + task["title"] + ("\n" + task.get("notes", "") if task.get("notes") else ""))
        task_list.addItem(row)
        card = self._create_task_row_widget(task_list, row, task, project, can_edit)
        task_list.setItemWidget(row, card)

    def _create_task_row_widget(self, task_list, item, task, project, can_edit):
        card = QFrame()
        card.setObjectName("ProjectTaskItemCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        t = tokens()
        status = "done" if task.get("done") else task["status"]
        icon_num = 9 if status == "done" else 15 if status == "active" else 13
        icon_color = t["success"] if status == "done" else t["accent"] if status == "active" else t["muted"]
        icon_label = QLabel()
        icon_label.setPixmap(nav_icon(icon_num, icon_color).pixmap(18, 18))
        icon_label.setFixedSize(20, 20)
        layout.addWidget(icon_label, alignment=Qt.AlignmentFlag.AlignVCenter)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)
        info_layout.setContentsMargins(0, 0, 0, 0)

        title_label = QLabel(task.get("title", "（无标题）"))
        title_label.setObjectName("ProjectTaskItemTitle")
        title_label.setTextFormat(Qt.TextFormat.PlainText)
        title_label.setWordWrap(False)
        title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_label.setToolTip(task["title"])
        info_layout.addWidget(title_label)

        state_label_str = {"planned": "未开始", "active": "进行中", "done": "已完成"}.get(status, status)
        due_str = task.get("occurrence_day") or task.get("due_date") or "未设置日期"
        is_today_scheduled = (task.get("occurrence_day") or task.get("due_date")) == date.today().isoformat() and status != "done"
        meta_text = f"{state_label_str} · 今日（{due_str}）" if is_today_scheduled else f"{state_label_str} · {due_str}"
        meta_label = QLabel(meta_text)
        meta_label.setObjectName("ProjectTaskItemMeta")
        info_layout.addWidget(meta_label)

        layout.addLayout(info_layout, 1)

        status_btn = QToolButton()
        status_btn.setObjectName("ProjectTaskItemStatusBtn")
        status_btn.setProperty("taskStatus", status)
        status_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        status_btn.setCursor(Qt.CursorShape.PointingHandCursor if can_edit else Qt.CursorShape.ArrowCursor)
        status_btn.setEnabled(can_edit)

        status_display = "已完成" if status == "done" else "进行中" if status == "active" else "未开始"
        status_btn.setText(status_display)

        if can_edit:
            menu = QMenu(status_btn)
            menu.setObjectName("ProjectTaskStatusMenu")
            is_repeat = bool(task.get("repeat"))

            options = [
                ("○ 待打卡", "planned", 13, t["muted"]),
                ("✓ 本日已完成", "done", 9, t["success"]),
            ] if is_repeat else [
                ("○ 未开始", "planned", 13, t["muted"]),
                ("● 进行中", "active", 15, t["accent"]),
                ("✓ 已完成", "done", 9, t["success"]),
            ]

            for label_text, val, ic_num, ic_col in options:
                act = menu.addAction(label_text)
                act.setIcon(nav_icon(ic_num, ic_col))
                act.triggered.connect(lambda _checked=False, v=val, tsk=dict(task): self.set_shared_task_status(tsk, v))

            if not is_repeat and status != "done":
                if task.get("due_date") == date.today().isoformat():
                    remove_today = menu.addAction("移出今日")
                    remove_today.triggered.connect(lambda _checked=False, tsk=dict(task): self.unschedule_task(tsk))
                else:
                    today_action = menu.addAction("加入今日")
                    today_action.triggered.connect(lambda _checked=False, tsk=dict(task): self.schedule_task_today(tsk))
            menu.addSeparator()
            menu.addAction("编辑任务…", lambda: self.edit_shared_task(task))
            menu.addAction("编辑状态及备注…", lambda: self.open_shared_task_status_dialog(task))
            menu.addAction("删除任务…", lambda: self.delete_shared_task(task))

            status_btn.setMenu(menu)
            status_btn.pressed.connect(lambda: task_list.setCurrentItem(item))
        else:
            status_btn.setToolTip("项目已归档，状态只读" if project and project.get("state") == "archived" else "")

        layout.addWidget(status_btn, alignment=Qt.AlignmentFlag.AlignVCenter)

        def on_mouse_press(event):
            task_list.setCurrentItem(item)
            QFrame.mousePressEvent(card, event)

        def on_double_click(event):
            task_list.setCurrentItem(item)
            self.edit_shared_task()

        card.mousePressEvent = on_mouse_press
        card.mouseDoubleClickEvent = on_double_click

        return card

    def set_shared_task_status(self, task, new_status):
        if self.saving:
            return
        project = self.selected()
        if not self.task_matches_selection(task, project) or project.get("state") != "active":
            return
        current_status = "done" if task.get("done") else task.get("status")
        if new_status == current_status:
            return
        self.mutate_project_task(project, "编辑项目任务状态", lambda center: center.set_project_task_status(
            task["id"], new_status, expected=task, day=task.get("occurrence_day")))

    def open_shared_task_status_dialog(self, task):
        project = self.selected()
        if task and project and project.get("state") == "active" and not self.saving:
            dialog = ProjectTaskStatusDialog(self, {**task, "done": task.get("done", task["status"] == "done")})
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()

    def selected_shared_task(self):
        row = self.task_lists["tasks"].currentItem()
        task = row.data(Qt.ItemDataRole.UserRole) if row else None
        project, root = self.selected(), self.root()
        return task if self.task_matches_selection(task, project, root) else None

    def task_matches_selection(self, task, project, root=None):
        root = root or self.root()
        return bool(task and project and root and task.get("project_id") == project["id"]
                    and task.get("project_root") and Path(task["project_root"]).resolve() == root.resolve())

    def edit_shared_task_status(self):
        task = self.selected_shared_task()
        if task:
            self.open_shared_task_status_dialog(task)

    def change_project_task_status(self, row, combo, *, on_saved=None, on_released=None):
        if self.saving:
            return
        status = combo.currentData()
        self.saving = True
        workspace = self.workspace()
        def operation(context):
            context.checkpoint()
            result = ActionCenter(self.window.store).set_project_task_status(row["id"], status, expected=row, day=row.get("occurrence_day"))
            backup = self._write_project_task_backup(row["project_id"], context, workspace)
            return result, backup
        def saved(outcome):
            _result, backup = outcome
            selected = self.selected()
            if selected and selected.get("id") == row["project_id"]:
                self.update_project_task_backup_status(backup)
            if on_saved:
                on_saved()
            self.refresh_project_task_views()
        identity = self.window.submit(None, "编辑项目任务状态", operation, saved, persist_result=False)
        def released(finished, *_):
            if finished != identity:
                return
            self.window.task_completed.disconnect(released)
            self.saving = False
            if on_released:
                on_released()
        self.window.task_completed.connect(released)

    def delete_shared_task(self, task=None):
        task = task or self.selected_shared_task()
        project = self.selected()
        if not self.task_matches_selection(task, project) or project.get("state") != "active":
            return
        if QMessageBox.question(self, "删除任务", f"删除“{task['title']}”？\n删除记录会保留；旧任务文档作为历史资料保留原样。") != QMessageBox.StandardButton.Yes:
            return
        workspace = self.workspace()
        def operation(context):
            context.checkpoint()
            report = ActionCenter(self.window.store).delete_project_task(task["id"], expected=task)
            backup = self._write_project_task_backup(project["id"], context, workspace)
            return report, backup
        def saved(outcome):
            report, backup = outcome
            selected = self.selected()
            if selected and selected.get("id") == project["id"]:
                self.update_project_task_backup_status(backup)
            self.refresh_project_task_views()
            if report.get("warning"):
                QMessageBox.warning(self, "任务已删除", report["warning"])
        self.window.submit(None, "删除项目任务", operation, saved, persist_result=False)

    def edit_shared_task(self, task=None):
        project = self.selected()
        task = task or self.selected_shared_task()
        if not self.task_matches_selection(task, project) or project.get("state") != "active":
            return
        if is_personal_action(task):
            from .action_page import ItemEditor, ItemDialog
            planning = self.window.planning_page
            dialog = ItemDialog(planning)
            dialog.setWindowTitle("编辑任务")
            dialog.resize(540, 640)
            layout = QVBoxLayout(dialog)
            planning.rules = planning.service.rules()
            editor = ItemEditor(planning, record=self.window.service.planned_task(task["id"]))
            layout.addWidget(editor)
            editor.cancel.clicked.connect(dialog.reject)
            editor.save.clicked.connect(lambda: planning.save_editor(editor, on_saved=lambda _result: dialog.accept()))
            dialog.exec()
            self.refresh_project_task_views()
            return
        self.open_project_task_dialog(task)

    def open_project_task_dialog(self, task):
        due_date = date.fromisoformat(task["due_date"]) if task.get("due_date") else None
        dialog = UnifiedTaskDialog(self.window, kind=task.get("kind", "task"), due_date=due_date,
                                   project_id=task.get("project_id", ""), title=task.get("title", ""), record=task)
        dialog.project.setEnabled(False)
        dialog.save_handler = lambda: self.save_shared_task_dialog(dialog, task)
        dialog.exec()

    def save_shared_task_dialog(self, dialog, task=None):
        if dialog.saving:
            return
        values = dialog.values()
        project = self.selected()
        if not task and (not project or project.get("state") != "active"):
            return
        project_identity = task["project_id"] if task else project["id"]
        dialog.saving = True
        dialog.setEnabled(False)
        dialog.save_error.hide()
        workspace = self.workspace()
        def operation(context):
            context.checkpoint()
            workspace.require_active_project(project_identity)
            if task and task["project_root"] != str(workspace.root):
                raise UserError("项目工作区已变化，请关闭编辑器后重新打开。")
            result = ActionCenter(self.window.store).save_project_task(
                {**values, "project_id": project_identity, "project_root": str(workspace.root),
                 "scheduled_time": task.get("scheduled_time", "") if task else ""},
                task["id"] if task else None, expected=task)
            backup = self._write_project_task_backup(project_identity, context, workspace)
            return result, backup
        def saved(outcome):
            _result, backup = outcome
            selected = self.selected()
            if selected and selected.get("id") == project_identity:
                self.update_project_task_backup_status(backup)
            dialog.accept()
            self.refresh_project_task_views()
        identity = self.window.submit(None, "编辑项目任务" if task else "新建项目任务", operation, saved, persist_result=False)
        def released(finished, *_):
            if finished != identity:
                return
            self.window.task_completed.disconnect(released)
            dialog.saving = False
            dialog.setEnabled(True)
            if dialog.result() != QDialog.DialogCode.Accepted:
                dialog.save_error.show()
        self.window.task_completed.connect(released)

    def refresh_project_task_views(self):
        self.refresh()
        self.window.today_page.refresh()
        self.window.planning_page.refresh()

    def on_project_tab_changed(self, index):
        self.update_selection_actions()

    def quick_create_task(self):
        title = self.quick_task.text().strip()
        project = self.selected()
        if not title or not project or project.get("state") != "active" or self.saving:
            return
        workspace = self.workspace()
        values = {"title": title, "project_id": project["id"], "project_root": str(workspace.root)}
        def saved():
            if self.quick_task.text().strip() == title:
                self.quick_task.clear()
        self.mutate_project_task(project, "添加项目任务", lambda center: center.save_project_task(values), saved)

    def schedule_task_today(self, task):
        project = self.selected()
        if not self.task_matches_selection(task, project) or project.get("state") != "active" or self.saving:
            return
        self.mutate_project_task(project, "安排项目任务到今天",
                                 lambda center: center.schedule_project_task_today(task))

    def unschedule_task(self, task):
        project = self.selected()
        if not self.task_matches_selection(task, project) or project.get("state") != "active" or self.saving:
            return
        self.mutate_project_task(project, "移出今日排期",
                                 lambda center: center.unschedule_project_task(task))

    def refresh_theme_icons(self):
        t = tokens()
        if hasattr(self, "table"):
            self.table.viewport().update()
        if hasattr(self, "project_files"):
            for index in range(self.project_files.count()):
                row = self.project_files.item(index)
                relative = row.data(Qt.ItemDataRole.UserRole) or ""
                is_note = relative.startswith("笔记/")
                row.setIcon(nav_icon(6 if is_note else 9, t["accent"] if is_note else t["secondary"]))
        if hasattr(self, "current_project_tasks") and self.current_task_project is not None:
            self.apply_project_task_filters()
        if hasattr(self, "hero"):
            self.hero.update()

    def mutate_project_task(self, project, title, mutation, on_saved=None):
        workspace = self.workspace()
        identity = project["id"]
        self.saving = True
        def operation(context):
            context.checkpoint()
            workspace.require_active_project(identity)
            center = ActionCenter(self.window.store)
            mutation(center)
            return center.sync_project_task_backup(workspace, identity, context)
        def saved(backup):
            if self.selected() and self.selected()["id"] == identity:
                self.update_project_task_backup_status(backup)
            self.project_detail_cache.pop((str(workspace.root), identity), None)
            if on_saved:
                on_saved()
            self.refresh_project_task_views()
        job = self.window.submit(None, title, operation, saved, persist_result=False)
        if not job:
            self.saving = False
            return

        def released(finished, *_):
            if finished == job:
                self.window.task_completed.disconnect(released)
                self.saving = False
        self.window.task_completed.connect(released)

    def create_shared_task(self):
        project = self.selected()
        if not project:
            QMessageBox.information(self, "选择项目", "先选择一个项目，再为它创建关联任务。")
            return
        if project.get("state") != "active":
            return
        dialog = UnifiedTaskDialog(self.window, project_id=project["id"])
        dialog.project.setEnabled(False)
        dialog.save_handler = lambda: self.save_shared_task_dialog(dialog)
        dialog.exec()

    def overview_task(self, identity):
        task = self.overview_tasks.get(identity)
        return task if self.task_matches_selection(task, self.selected()) else None

    def edit_overview_task(self, identity):
        task = self.overview_task(identity)
        if task:
            self.edit_shared_task(task)

    def change_overview_task(self, identity, status):
        task = self.overview_task(identity)
        if task:
            self.set_shared_task_status(task, status)

    def toggle_shared_task(self, identity, done):
        self.change_overview_task(identity, "done" if done else "planned")

    def linked_project_tasks(self, project, *, root=None):
        """Project context and the personal center display the same action identities."""
        root = str(Path(root).expanduser().resolve()) if root is not None else str(self.workspace().root.resolve())
        return ActionCenter(self.window.store).project_tasks(project["id"], root)

    def edit_project_info(self):
        item = self.selected()
        if not item or item["state"] == "archived":
            return
        dialog = ProjectInfoDialog(self, item.get("project_info", {}), item.get("description", ""))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        identity = item["id"]

        def saved(_):
            self.preferred_project = identity
            self.refresh()

        self.submit("保存项目信息",
                    lambda context: self.workspace().set_project_info(
                        identity, dialog.values, context, description=dialog.description.toPlainText()
                    ),
                    saved, persist_result=False)

    def myself_resource(self):
        return next((r for r in self.window.service.resources() if r.kind in {"project", "vault"} and Path(r.options.get("path", "")).name.casefold() == "myself"), None)

    def refresh_myself(self):
        resource = self.myself_resource()
        self.myself_status.setText("myself Vault：" + ("已登记" if resource else "未登记"))

    def myself_action(self, action):
        resource = self.myself_resource()
        if not resource:
            self.window.add_resource("vault")
        elif action == "edit":
            self.window.edit_resource(resource)
        else:
            self.window.perform(resource, action)

    def show_backup_resource(self, resource):
        self.window.open_safety_resource(resource)

    def root(self) -> Path | None:
        value = self.window.service.project_workspace_root()
        return Path(value) if value else None

    def workspace(self) -> ProjectWorkspace:
        root = self.root()
        if not root:
            raise UserError("请先选择项目工作区。")
        return ProjectWorkspace(root)

    def owner(self) -> Resource | None:
        root = self.root()
        return Resource("项目工作区", "project", {"path": str(root)}, hashlib.sha256(str(root).encode()).hexdigest()) if root else None

    def submit(self, title, operation, callback=None, persist_result=True, *, record_history=True):
        owner = self.owner()
        if owner is None:
            QMessageBox.information(self, "选择工作区", "先选择保存 projects 和 agent 的工作区根目录。")
            return
        def locked(context):
            with self.window.service.locks.acquire(self.window.service.lock_keys(owner)):
                return operation(context)
        return self.window.submit(owner, title, locked, callback, persist_result=persist_result, record_history=record_history)

    def choose_workspace(self):
        if self.owner() and self.window.is_busy(self.owner().id):
            QMessageBox.information(self, "任务运行中", "请等待本工作区任务结束后切换。")
            return
        selected = QFileDialog.getExistingDirectory(self, "选择项目工作区根目录", str(self.root() or Path.home()))
        if not selected:
            return
        root = Path(selected)
        try:
            workspace = ProjectWorkspace(root)
            if not workspace.registry_path.exists():
                if any(root.iterdir()):
                    raise UserError("这不是规范工作区，也不是空目录。请选择含 agent/projects.json 的根目录，或新建空文件夹。")
                if QMessageBox.question(self, "初始化工作区", "在这个空目录建立 projects、agent 和 Obsidian 项目索引？") != QMessageBox.StandardButton.Yes:
                    return
                self.window.service.set_project_workspace_root(root)
                self.submit("初始化项目工作区", workspace.initialize, lambda report: self.refresh())
            else:
                workspace.registry()
                self.window.service.set_project_workspace_root(root)
                self.refresh()
        except (OSError, UserError) as exc:
            QMessageBox.warning(self, "无法使用工作区", str(exc))

    def refresh(self):
        if self.closed or self.move_watchers:
            return
        root = self.root()
        self.root_label.setText("工作区：" + str(root) if root else "未选择项目工作区")
        self.new_button.setText("新建项目" if root else "选择工作区")
        self.new_button.setEnabled(True)
        if not root:
            self.project_rows = []
            self.render()
            self.project_name.setText("先选择项目工作区")
            self.message.setText("当前数据位置：" + str(self.window.store.root) + " · 尚未选择工作区，原有项目文件不会被删除。")
            return
        if self.owner() and self.window.is_busy(self.owner().id):
            self.message.setText("项目任务正在运行；完成后可点击“刷新”更新列表。")
            return
        def loaded(report):
            vault_sync = report.get("vault_sync", {})
            milestone_progress = report.get("milestone_progress", {})
            self.project_rows = []
            for project in report["projects"]:
                item = dict(project)
                item["progress"] = milestone_progress.get(item["id"])
                info = item.get("project_info", {})
                if not isinstance(info, dict):
                    info = {}
                item["summary"] = item.get("description", "").strip() or ("已归档" if item.get("state") == "archived" else "进行中")
                start, end = info.get("start_date", ""), info.get("end_date", "")
                item["date_label"] = (str(start) + " – " + str(end)).strip(" –")
                self.project_rows.append(item)
            self.render()
            message = f"{len(self.project_rows)} 个项目 · 本地工作区"
            self.message.setToolTip("Obsidian 与管家使用同一份文件；外部修改后点击刷新同步。归档不等于备份。")
            if vault_sync.get("hidden_count"):
                message += f" 已从 Obsidian 隐藏 {vault_sync['hidden_count']} 个归档项目入口。"
            if vault_sync.get("restored_count"):
                message += f" 已恢复 {vault_sync['restored_count']} 个 Obsidian 项目入口。"
            errors = vault_sync.get("errors", [])
            if errors:
                details = "；".join(f"{entry['project_id']}：{entry['message']}" for entry in errors[:3])
                message += f" {len(errors)} 个项目入口未完成同步：{details}"
                if len(errors) > 3:
                    message += "；…"
            self.message.setText(message)
        def load_projects(context):
            workspace = self.workspace()
            with workspace.lock("SyncVaultEntries"):
                vault_sync = workspace.sync_vault_entries(context)
            workspace = workspace.read_snapshot()
            report = workspace.list_projects(context)
            milestone_progress = {}
            pending = {}
            next_tasks = {}
            for task in self.window.store.planned_tasks(project_root=str(workspace.root)):
                if task["status"] != "done":
                    identity = task.get("project_id")
                    pending[identity] = pending.get(identity, 0) + 1
                    previous = next_tasks.get(identity)
                    if previous is None or (previous["status"] != "active" and task["status"] == "active"):
                        next_tasks[identity] = task
            for project in report["projects"]:
                context.checkpoint()
                identity = project["id"]
                project["pending_tasks"] = pending.get(identity, 0)
                project["next_task"] = next_tasks.get(identity, {}).get("title", "")
                if project["state"] == "active":
                    try:
                        status = workspace.document(identity, workspace.status_relative(project))
                        phase = project_context(status["text"], project["state"])["phase"]
                        if phase != "进行中":
                            project["phase"] = phase
                    except (OSError, UserError):
                        pass
                try:
                    document = workspace.milestones_document(project["id"])
                    milestones = milestone_rows(document["text"]) if document.get("exists") else []
                    milestone_progress[project["id"]] = milestone_snapshot(milestones)["progress"]
                except (OSError, UserError):
                    milestone_progress[project["id"]] = None
            report["vault_sync"] = vault_sync
            report["milestone_progress"] = milestone_progress
            return report
        self.submit("同步归档项目入口并读取登记", load_projects, loaded, persist_result=False, record_history=False)

    def selected(self):
        index = self.table.currentRow()
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def _legacy_filter_changed(self, index):
        mode = self.filter.itemData(index)
        self.state_filter = "archived" if mode == "archived" else "active"
        self._sync_filter_chips()
        self.render()

    def _sync_filter_chips(self):
        for key, button in self.filter_chips.items():
            button.setChecked(key == self.state_filter)

    def set_state_filter(self, value):
        self.state_filter = "archived" if value == "archived" else "active"
        self._sync_filter_chips()
        # Keep the index in sync for archive overview and lifecycle actions.
        index = 1 if self.state_filter == "archived" else 0
        self.filter.blockSignals(True)
        self.filter.setCurrentIndex(index)
        self.filter.blockSignals(False)
        self.render()

    def render(self):
        selected = self.selected()
        query = self.search.text().strip().casefold()
        counts = {"active": 0, "archived": 0}
        for project in self.project_rows:
            state = project.get("state", "unknown")
            counts["archived" if state == "archived" else "active"] += 1
        for key, button in self.filter_chips.items():
            button.setText(f'{button.property("caption")} {counts[key]}')
        self.rows = [p for p in self.project_rows
                     if query in (p["id"] + " " + p["name"]).casefold()
                     and ((p.get("state")) == "archived"
                          if self.state_filter == "archived" else
                          (p.get("state")) != "archived")]
        if self.state_filter != "archived":
            self.rows.sort(key=lambda project: project.get("last_used_at", ""), reverse=True)
        self.list_title.setText(f"项目列表 · {len(self.rows)}")
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for row, item in enumerate(self.rows):
            state_label = STATES.get(item["state"], "状态待检查")
            if item["state"] == "active":
                state_label = item.get("phase") or f"{item.get('pending_tasks', 0)} 项待办"
            tip = [item["name"], item["id"] + " · " + state_label, item.get("error") or item["directory"]]
            if item["state"] == "active" and item.get("next_task"):
                tip.insert(2, "下一项：" + item["next_task"])
            for column, value in enumerate((item["id"], item["name"], state_label)):
                cell = QTableWidgetItem(value)
                cell.setToolTip("\n".join(tip))
                cell.setData(ROW_DATA, {**item, "position": row, "state_label": state_label})
                self.table.setItem(row, column, cell)
        if self.rows:
            identity = self.preferred_project or (selected["id"] if selected else "")
            self.table.selectRow(next((i for i, p in enumerate(self.rows) if p["id"] == identity), 0))
            self.preferred_project = ""
        self.table.blockSignals(False)
        self.selection_changed()

    def update_selection_actions(self, *_):
        item = self.selected()
        enabled = bool(item) and not self.move_watchers
        archived = bool(item and item["state"] == "archived")
        state_valid = bool(item and item.get("state") != "unknown")
        self.edit_project_info_button.setEnabled(enabled and not archived)
        self.edit_project_info_button.setVisible(not archived)
        self.project_readonly_hint.setVisible(archived or bool(item and not state_valid))
        self.project_readonly_hint.setText(
            "此项目已归档，当前为只读浏览。要编辑信息、新建任务或添加资料，请点击“重新启用”。"
            if archived else "项目状态待检查，请检查项目目录与 STATUS.md 后刷新。")
        self.project_prompt_button.setEnabled(enabled and not archived and state_valid)
        self.ensure_agent_framework_button.setEnabled(enabled and item.get("state") == "active")
        self.skills_button.setEnabled(enabled and item.get("state") == "active")
        for relative, context_view in zip(self.document_paths[3:], self.views[3:]):
            writable = enabled and item.get("state") == "active" and relative in self.project_context_originals
            context_view.setReadOnly(not writable)
            self.project_context_save_buttons[relative].setEnabled(writable)
        current_tab = self.documents.currentWidget()
        has_obsidian_document = current_tab in (self.overview, self.task_page, self.agent_page)
        if current_tab is self.project_material_page:
            has_obsidian_document = self.selected_project_file().lower().endswith(".md")
        if item and current_tab is self.task_page and item.get("vault_scope") == "documents":
            has_obsidian_document = has_obsidian_document and "任务" in item.get("vault_subdirs", [])
        self.obsidian_button.setEnabled(enabled and not archived and has_obsidian_document)
        self.obsidian_button.setText("在 Obsidian 中编辑")
        self.obsidian_button.setToolTip("打开当前标签对应的项目原文；任务标签打开任务索引")
        self.obsidian_shortcuts_button.setEnabled(enabled and state_valid and not archived)
        self.task_add_button.setEnabled(enabled and item.get("state") == "active")
        self.quick_task.setEnabled(enabled and item.get("state") == "active")
        self.refresh_project_task_backup_button.setEnabled(enabled and not archived)
        mutable = enabled and not archived and state_valid
        self.refresh_project_files_button.setEnabled(enabled)
        self.file_folders_button.setEnabled(enabled)
        self.new_note_button.setEnabled(mutable)
        relative = self.selected_project_file()
        self.inline_note_button.setEnabled(mutable and relative.startswith("笔记/"))
        self.open_project_file_button.setEnabled(enabled and bool(relative))
        self.open_project_file_button.setText("在 Obsidian 中编辑" if relative.lower().endswith(".md") else "打开所选文件")
        self.upload_project_material_button.setEnabled(mutable and not self.project_document_upload_jobs)
        self.open_project_button.setEnabled(enabled)
        self.archive_button.setEnabled(enabled and state_valid)
        self.archive_button.setText("重新启用" if archived else "归档项目")
        self.delete_project_button.setEnabled(enabled and state_valid and archived)
        self.delete_project_button.setVisible(archived)
        self.archive_button.setToolTip(
            "只有有效的项目 STATUS.md 才能归档或重新启用。" +
            ("\n" + str(item.get("error", "请修复项目目录或登记路径后刷新。"))
             if item and not state_valid else "")
        )

    def selection_changed(self):
        if self.move_watchers:
            return
        self.project_detail_timer.stop()
        self.pending_project_detail_start = None
        if self.project_detail_task_id:
            running = self.window.jobs.get(self.project_detail_task_id)
            if running:
                running[0].context.cancel.set()
            self.project_detail_task_id = ""
        item = self.selected()
        cache_key = (str(self.root().resolve()), item["id"]) if item and self.root() else None
        cached_report = copy.deepcopy(self.project_detail_cache.get(cache_key)) if cache_key else None
        if cache_key and cached_report is not None:
            self.project_detail_cache.pop(cache_key, None)
            self.project_detail_cache[cache_key] = copy.deepcopy(cached_report)
        if cached_report is None:
            self.status_text, self.task_text = "", ""
            self.overview_tasks = {}
            self.document_errors = {}
            self.milestones_document = None
            self.project_details = {}
            self.project_context_originals.clear()
        self.update_selection_actions()
        self.document_version += 1
        version = self.document_version
        self.file_preview_version += 1
        if cached_report is None:
            self.project_files.clear()
            self.project_file_preview.setProperty("_markdownSource", None)
            self.project_file_preview.setPlainText("正在读取项目文件…" if item else "请先选择项目。")
            self.overview.set_data(
                {"checklist": {"tasks": [], "total": 0, "done": 0, "in_progress": 0, "pending": 0}},
                {}, {}, [])
            for view in self.views:
                view.setPlainText("选择项目查看管理资料。" if not item else "读取中…")
            self.project_name.setText(item["name"] if item else "选择一个项目")
            state_label = ("已归档" if item and item["state"] == "archived" else
                           "状态待检查" if item and item["state"] == "unknown" else "进行中")
            self.project_identity.setText(item["id"] + " · " + state_label if item else "从左侧选择，或新建项目")
            self.project_meta.clear()
            self.project_meta.hide()
            self.hero.set_cover("")
            self.hero.fit()
        if not item:
            self.status_text, self.task_text = "", ""
            for task_list in self.task_lists.values():
                task_list.clear()
            self.summary_view.clear()
            return
        root, identity = self.root(), item["id"]
        record_use = item.get("state") != "archived" and identity != self.last_used_project_id
        def read(context):
            return ProjectDetailReader(self.window.store, root).read(
                identity, item["state"], tuple(self.document_paths), context, record_use=record_use
            )
        displayed_report = None
        def show(report):
            nonlocal displayed_report
            if self.closed or version != self.document_version:
                return
            if displayed_report == report:
                return
            displayed_report = report
            self.project_detail_cache[cache_key] = copy.deepcopy(report)
            while len(self.project_detail_cache) > 6:
                self.project_detail_cache.pop(next(iter(self.project_detail_cache)))
            self.project_name.setText(item["name"])
            self.document_errors = {i: d["error"] for i, d in enumerate(report["documents"]) if d.get("error")}
            milestone_doc = report["milestones"]
            self.milestones_document = milestone_doc
            self.status_text, self.task_text = report["documents"][0]["text"], report["documents"][1]["text"]
            self.project_details = report["details"]
            if 0 in self.document_errors:
                self.status_text = ""
            if report["used_at"]:
                self.last_used_project_id = identity
                for project in self.project_rows:
                    if project["id"] == identity:
                        project["last_used_at"] = report["used_at"]
                        break
            material_rows = sorted([*report["notes"], *report["project_documents"].get("documents", [])],
                                   key=lambda entry: (entry.get("modified", ""), entry["name"].casefold()),
                                   reverse=True)
            self.populate_project_files(material_rows, (report.get("notes_error"), report.get("project_documents_error")))
            blocks = report["summaries"]
            _set_styled_markdown(self.summary_view, "\n\n---\n\n".join(reversed(blocks)) if blocks else "还没有阶段总结。可在 Obsidian 中打开 HANDOFF.md 并自行补充。")
            snapshot = report["snapshot"]
            self.overview_tasks = {task["id"]: task for task in report["linked_tasks"]}
            self.populate_shared_project_task_lists(item, tasks=report["linked_tasks"],
                                                    backup_status=report.get("project_task_backup"))
            phase = self.project_details["phase"]
            lifecycle = ("已归档" if item["state"] == "archived" else
                         "状态待检查" if item["state"] == "unknown" else "进行中")
            self.project_identity.setText(item["id"] + " · " + lifecycle)
            project_info = item.get("project_info", {})
            if not isinstance(project_info, dict):
                project_info = {}
            self.hero.set_cover(project_info.get("cover_image", ""))
            self.project_meta.setText("部分资料需要检查：" + "；".join(report["errors"]) if report["errors"] else "")
            self.project_meta.setVisible(bool(report["errors"]))
            self.hero.fit()
            self.update_selection_actions()
            self.overview.set_data(snapshot, {**item, "phase": phase}, project_info,
                                   self.project_details.get("agents", []),
                                   report["milestone_rows"], milestone_doc.get("exists", False),
                                   material_rows, milestone_doc.get("text", ""))
            self.update_selection_actions()
            self.project_context_originals.clear()
            for index, (view, document) in enumerate(zip(self.views, report["documents"])):
                view.document().setBaseUrl(QUrl.fromLocalFile(str(Path(document["path"]).parent) + os.sep))
                if index in self.document_errors:
                    view.setProperty("_markdownSource", None)
                    view.setPlainText("这份文档暂时无法读取：" + self.document_errors[index] + "\n请打开项目文件夹检查；其他资料仍可查看。原文件未改动。")
                elif index == 2:
                    self.log_view.set_text(document["text"])
                elif index >= 3:
                    self.project_context_originals[self.document_paths[index]] = document["text"]
                    view.setPlainText(document["text"])
                    self._update_context_dirty(self.document_paths[index], view)
                else:
                    _set_styled_markdown(view, document["text"])
            self.update_selection_actions()
        # A dedicated read does not compete with the selected lifecycle task's resource identity.
        def start_loading():
            current = self.selected()
            if not current or current["id"] != identity or version != self.document_version:
                return ""
            return self.window.submit(None, "读取项目管理文档", read, show, persist_result=False, record_history=False)

        self.pending_project_detail_start = start_loading
        if cached_report is not None:
            show(cached_report)
        self.project_detail_timer.start()

    def _start_pending_project_details(self):
        start = self.pending_project_detail_start
        self.pending_project_detail_start = None
        if start and not self.closed:
            self.project_detail_task_id = start()

    def stop_updates(self):
        self.closed = True
        self.project_detail_timer.stop()
        self.pending_project_detail_start = None
        if self.project_detail_task_id:
            running = self.window.jobs.get(self.project_detail_task_id)
            if running:
                running[0].context.cancel.set()

    def new_project_note(self):
        item = self.selected()
        if not item:
            return
        title, ok = QInputDialog.getText(self, "新建笔记", "笔记名称")
        if not ok or not title.strip():
            return
        workspace, identity = self.workspace(), item["id"]
        def created(report):
            if not self.selected() or self.selected()["id"] != identity:
                return
            self.preferred_note = report["relative"]
            self.file_kind.setCurrentIndex(0)
            self.file_search.clear()
            self.edit_project_note(relative=report["relative"], identity=identity)
        self.submit("新建项目笔记", lambda context: workspace.create_note(identity, title, context),
                    created, persist_result=False)

    def edit_project_note(self, _checked=False, *, relative=None, identity=None):
        item = self.selected()
        if not item or (identity and item["id"] != identity):
            return
        relative = relative or self.selected_project_file()
        if not relative:
            return
        identity, workspace = item["id"], self.workspace()
        def edit(report):
            current = self.selected()
            if self.closed or not current or current["id"] != identity:
                return
            self.note_editor_open = True
            dialog = QDialog(self)
            dialog.setWindowTitle("编辑笔记 · " + Path(relative).stem)
            dialog.resize(780, 600)
            layout = QVBoxLayout(dialog)
            editor = QTextEdit()
            editor.setAcceptRichText(False)
            editor.setPlainText(report["text"])
            layout.addWidget(editor, 1)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
            buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
            pending = {"id": ""}
            def finished(task_id, _state):
                if task_id == pending["id"]:
                    pending["id"] = ""
                    buttons.setEnabled(True)
                    editor.setReadOnly(False)
            self.window.task_completed.connect(finished)
            def save():
                text = editor.toPlainText()
                # Keep the editor open, including its draft, if conflict checks fail.
                buttons.setEnabled(False)
                editor.setReadOnly(True)
                def saved(_result):
                    dialog.accept()
                    self.preferred_note = relative
                pending["id"] = self.submit("保存项目笔记", lambda context: workspace.save_note(identity, relative, text, report["text"], context),
                                      saved, persist_result=False)
                if not pending["id"]:
                    buttons.setEnabled(True)
                    editor.setReadOnly(False)
            buttons.accepted.connect(save)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            try:
                dialog.exec()
            finally:
                self.note_editor_open = False
                self.window.task_completed.disconnect(finished)
                self.refresh_project_files()
        self.submit("读取笔记原文", lambda _: workspace.note_document(identity, relative), edit, persist_result=False)

    def open_notes_directory(self):
        item = self.selected()
        if not item:
            return
        workspace = self.workspace()
        def opened(report):
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(report["path"])):
                QMessageBox.warning(self, "无法打开笔记目录", "项目笔记目录：\n" + report["path"])
        self.submit("打开项目笔记目录",
                    lambda context: workspace.ensure_notes_directory(item["id"], context),
                    opened, persist_result=False)

    def launch_obsidian(self, report):
        if not QDesktopServices.openUrl(QUrl(report["uri"])):
            QMessageBox.warning(self, "未能打开 Obsidian", "请安装并运行 Obsidian 一次以注册 obsidian:// 接口。原文件仍在：\n" + report["path"])

    def open_in_obsidian(self):
        item = self.selected()
        if not item:
            return
        workspace = self.workspace()
        item = self.selected()
        current_tab = self.documents.currentWidget()
        if current_tab is self.task_page:
            relative = "任务/项目任务.md"
        elif current_tab is self.agent_page:
            relative = self.agent_document_choice.currentData()
            if workspace and item and workspace.is_v2_project(item):
                relative = {
                    "agent/STATUS.md": "PLAN.md",
                    "agent/TASKS.md": "PLAN.md",
                    "agent/HANDOFF.md": "PROGRESS.md",
                    "agent/PROJECT.md": "AGENTS.md",
                    "agent/MEMORY.md": "PROGRESS.md",
                }.get(relative, relative)
        elif current_tab is self.project_material_page:
            relative = self.selected_project_file()
            if not relative.lower().endswith(".md"):
                return
        else:
            relative = workspace.status_relative(item) if workspace and item else "PLAN.md"
        self.open_project_document(relative)

    def manage_obsidian_shortcuts(self):
        item = self.selected()
        if not item:
            return
        workspace = self.workspace()
        identity = item["id"]

        def loaded(report):
            current = self.selected()
            if not current or current["id"] != identity or self.workspace().root != workspace.root:
                return
            dialog = ProjectShortcutsDialog(self, report)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            files = dialog.files()
            self.submit("保存 Obsidian 文件快捷方式",
                        lambda context: save_project_file_shortcuts(workspace, identity, files, report["original"]),
                        saved,
                        persist_result=False)

        def saved(result):
            self.message.setText(f"「{item['name']}」已保存 {result['count']} 个 Obsidian 快捷方式。")
            if result["recovery"]:
                QMessageBox.information(self, "已保留文件版本",
                                        "独立版本保存在以下目录：\n" + result["recovery"])

        self.submit("读取 Obsidian 文件快捷方式",
                    lambda context: project_file_shortcuts(workspace, identity),
                    loaded, persist_result=False, record_history=False)

    def edit_milestone(self, milestone=None):
        project = self.selected()
        document = self.milestones_document
        if not project or project.get("state") != "active" or document is None or document.get("error"):
            return
        expected = document["text"] if document["exists"] else None
        tables = milestone_tables(expected) if expected is not None else []
        if milestone:
            table = next((table for table in tables if milestone in table["rows"]), None)
        elif not tables:
            table = {"columns": dict.fromkeys(("id", "name", "criteria", "date", "status", "evidence"))}
        else:
            table = tables[0] if len(tables) == 1 else None
        if not table:
            QMessageBox.information(self, "检查里程碑文档", "需要一张可识别的里程碑表格。请在 Obsidian 中检查文档。")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("编辑里程碑" if milestone else "添加里程碑")
        dialog.resize(560, 370)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)
        inputs = {}
        values = milestone or {}
        columns = table["columns"]
        acceptance = "evidence" in columns
        for key, title in (("id", "编号"), ("name", "阶段成果"), ("criteria", "验收条件"),
                           ("date", "目标日期"), ("status", "状态"), ("evidence", "验收证据")):
            if key not in columns:
                continue
            if key == "status":
                control = QComboBox()
                states = MILESTONE_STATES if acceptance else LEGACY_MILESTONE_STATES
                control.addItems(states)
                if milestone and values[key] not in states:
                    control.addItem(values[key])
                control.setCurrentText(values.get(key, states[0]))
            else:
                control = QLineEdit(values.get(key, ""))
                if key == "id" and not milestone:
                    control.setPlaceholderText("留空自动分配")
                elif key == "id" and values.get("id"):
                    control.setReadOnly(True)
                elif key == "date":
                    control.setPlaceholderText("YYYY-MM-DD（可选）")
            inputs[key] = control
            form.addRow(title, control)
        inputs["name"].setFocus()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("primary", True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        delete_button = None
        if milestone and values.get("line_number"):
            delete_button = buttons.addButton("删除里程碑", QDialogButtonBox.ButtonRole.DestructiveRole)
            delete_button.setProperty("danger", True)
        layout.addWidget(buttons)
        workspace = self.workspace()
        pending = ""

        def saved(_report):
            dialog.accept()

        def finished(job_id, _state):
            nonlocal pending
            if job_id == pending:
                pending = ""
                buttons.setEnabled(True)

        def save():
            nonlocal pending
            fields = {key: control.currentText() if isinstance(control, QComboBox) else control.text()
                      for key, control in inputs.items()}
            if not fields["name"].strip():
                QMessageBox.information(dialog, "填写里程碑", "请输入阶段成果。")
                return
            pending = self.submit("保存里程碑", lambda context: workspace.edit_milestone(
                project["id"], expected, fields, values.get("line_number"), context), saved, persist_result=False)
            if pending:
                buttons.setEnabled(False)
                self.milestone_status_jobs[pending] = project["id"]

        def remove():
            nonlocal pending
            if QMessageBox.question(
                dialog, "删除里程碑",
                f"确定删除里程碑“{values.get('name', '')}”？\n将从 agent/MILESTONES.md 移除这一行。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) != QMessageBox.StandardButton.Yes:
                return
            pending = self.submit("删除里程碑", lambda context: workspace.delete_milestone(
                project["id"], expected, values["line_number"], context), saved, persist_result=False)
            if pending:
                buttons.setEnabled(False)
                self.milestone_status_jobs[pending] = project["id"]

        if delete_button is not None:
            delete_button.clicked.connect(remove)
        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        self.window.task_completed.connect(finished)
        try:
            dialog.exec()
        finally:
            self.window.task_completed.disconnect(finished)
            dialog.deleteLater()

    def create_project(self, legacy=None):
        if not self.root():
            self.choose_workspace()
            return
        dialog = ProjectDialog(self, legacy if isinstance(legacy, dict) else None)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, goal, entry = dialog.name.text().strip(), dialog.goal.toPlainText().strip(), dialog.entry.isChecked()
        folder_name = dialog.folder_name.text().strip()
        workspace = self.workspace()
        def completed(report):
            self.search.clear()
            self.set_state_filter("active")
            self.preferred_project = report["project_id"]
            self.refresh()
            ProjectPromptDialog(self, {"id": report["project_id"], "name": name,
                                       "directory": report["directory"]}).exec()
        initialization = dialog.initialization_selection
        self.submit("创建项目", lambda context: workspace.create(name, goal, entry, context, folder_name,
                                                                    initialization), completed)

    def open_project(self):
        item = self.selected()
        if item:
            self.window.open_path(Path(item["directory"]))

    def move_project(self):
        item = self.selected()
        if not item:
            return
        if item.get("state") == "unknown":
            detail = item.get("error") or (str(Path(item["directory"]) / "agent/STATUS.md"))
            QMessageBox.warning(
                self, "无法归档项目",
                "项目状态文档无法读取，未执行归档。请恢复项目工作区或修正登记路径后刷新。\n\n" + str(detail),
            )
            return
        workspace = self.workspace()
        resume = item["state"] == "archived"
        action = "重新启用" if resume else "归档"
        effect = ("恢复 Obsidian 项目入口和文件快捷方式" if resume
                  else "在 Obsidian 中隐藏项目入口和文件快捷方式")
        message = f"{action}“{item['name']}”吗？\n\n将更新 STATUS.md 并{effect}。真实项目文件夹、编号和登记路径保留。"
        if QMessageBox.question(self, action + "项目", message,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        def completed(_report):
            if resume:
                self.last_used_project_id = ""
            self.set_state_filter("active" if resume else "archived")
            self.preferred_project = item["id"]
            self.refresh()
            self.window.today_page.refresh()
        self.submit(action + "项目", lambda context: workspace.set_archived(item["id"], not resume, context), completed)

    def delete_project(self):
        item = self.selected()
        if not item:
            return
        if item.get("state") == "unknown":
            detail = item.get("error") or (str(Path(item["directory"]) / "agent/STATUS.md"))
            QMessageBox.warning(
                self, "无法删除项目",
                "项目状态文档无法读取，未执行删除。请恢复项目工作区或修正登记路径后刷新。\n\n" + str(detail),
            )
            return
        if item["state"] != "archived":
            QMessageBox.information(self, "请先归档项目", "为避免误删正在使用的项目，请先归档，再执行删除。")
            return
        task_count, plan_count = ActionCenter(self.window.store).project_linked_record_counts(
            item["id"], str(self.root()))
        dialog = DeleteProjectDialog(self, item, (task_count, plan_count))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        confirmation = dialog.confirmation.text()
        unlink_records = dialog.unlink_records.isChecked()
        workspace = self.workspace()
        owner = self.owner()
        if owner and self.window.is_busy(owner.id):
            QMessageBox.information(self, "项目操作进行中", "请等待当前工作区操作完成后再删除。")
            return

        self.pause_move_watches()
        def perform_delete(context):
            report = workspace.delete_project(item["id"], confirmation, context)
            if unlink_records:
                report["unlinked"] = ActionCenter(self.window.store).unlink_project_records(
                    item["id"], str(workspace.root))
            return report
        def completed(report):
            if self.closed:
                return
            unlinked = report.get("unlinked")
            extra = (f"已解除 {unlinked['tasks']} 条任务与 {unlinked['plans']} 条计划的项目关联（记录本身保留）。"
                     if unlinked else "统一任务、计划和资源记录未删除。")
            QMessageBox.information(
                self, "项目已删除",
                f"“{report['name']}”（{report['project_id']}）已从项目登记中移除。\n"
                "项目目录和已登记的 Obsidian 入口已删除；编号仍保留。\n" + extra,
            )
            self.window.planning_page.refresh()
        task_id = self.submit(
            "删除项目",
            perform_delete,
            completed,
        )
        if task_id:
            self.move_task = task_id
            self.move_selection = None
        else:
            self.restore_move_watches()

    def pause_move_watches(self):
        # Windows directory notification handles prevent rename. Today also
        # watches project STATUS files, including while its page is hidden.
        self.document_version += 1
        for watcher in self.window.findChildren(QFileSystemWatcher):
            paths = watcher.files() + watcher.directories()
            self.move_watchers.append((watcher, paths, watcher.signalsBlocked()))
            watcher.setProperty("projectMovePaused", True)
            watcher.blockSignals(True)
            if paths:
                watcher.removePaths(paths)
        self.update_selection_actions()

    def restore_move_watches(self):
        for watcher, paths, blocked in self.move_watchers:
            watcher.setProperty("projectMovePaused", False)
            available = [p for p in paths if Path(p).exists()]
            if available:
                watcher.addPaths(available)
            watcher.blockSignals(blocked)
        self.move_watchers = []
        self.move_task = ""
        self.update_selection_actions()

    def move_finished(self, identity, state):
        if identity != self.move_task:
            return
        selection = self.move_selection
        self.move_selection = None
        self.restore_move_watches()
        if self.closed:
            return
        if state == "success" and selection:
            self.set_state_filter("active" if selection[1] else "archived")
            self.preferred_project = selection[0]
        self.refresh()
        self.window.today_page.refresh()
