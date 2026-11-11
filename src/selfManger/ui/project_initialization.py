"""Visual selections for the existing project creation dialog."""
from __future__ import annotations

import copy
from html import escape
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QTabWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QComboBox, QPushButton, QTextEdit, QListWidget, QListWidgetItem, QFileDialog, QCheckBox,
    QMessageBox, QTextBrowser, QLineEdit)

from ..agent_skills import discover_skills
from ..domain import UserError
from ..project_initialization import (BUILTIN_TEMPLATES, validate_selection, validate_template,
                                      load_template, load_rules, save_template,
                                      load_project_defaults, PROJECT_DIRECTORY_PROFILES,
                                      PROJECT_TYPE_PROFILES)
from .tasks import ReadWorker


class ProjectInitializationPanel(QTabWidget):
    def __init__(self, parent, window, preview_context):
        super().__init__(parent)
        self.window = window
        self.preview_context = preview_context
        self.project_layout = load_project_defaults(window.service.project_workspace_root())
        self.workers = {}
        self.resource_items = {}
        self.templates = copy.deepcopy(list(BUILTIN_TEMPLATES))
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        self.template_choice = QComboBox()
        for template in self.templates:
            self.template_choice.addItem(template["name"])
        toolbar.addWidget(self.template_choice, 1)
        self.import_button = QPushButton("导入 JSON 模板")
        self.import_button.clicked.connect(self.import_template)
        toolbar.addWidget(self.import_button)
        export = QPushButton("另存为模板")
        export.clicked.connect(self.export_template)
        toolbar.addWidget(export)
        layout.addLayout(toolbar)
        profile = QHBoxLayout()
        profile.addWidget(QLabel("项目类型"))
        self.project_type = QComboBox()
        self.project_type.addItems(["通用项目", "Python", "Web", "桌面应用", "数据分析", "研究/报告", "内容/设计", "其他"])
        profile.addWidget(self.project_type)
        profile.addWidget(QLabel("技术栈"))
        self.technology_stack = QLineEdit()
        self.technology_stack.setPlaceholderText("例如：Python 3.12、PySide6、SQLite")
        self.technology_stack.setText("待补")
        profile.addWidget(self.technology_stack, 1)
        layout.addLayout(profile)
        self.structure_hint = QLabel()
        self.structure_hint.setWordWrap(True)
        layout.addWidget(self.structure_hint)
        layout.addWidget(QLabel("接入 Obsidian 项目入口的管理目录（快捷联接，不复制内容）"))
        self.vault_directory_checks = {}
        check_row = QHBoxLayout()
        for name in self.project_layout["management_directories"]:
            label_text = {"agent": "Agent 文档", "任务": "任务备份", "文档": "项目文档"}.get(name, name)
            checkbox = QCheckBox(label_text)
            checkbox.setChecked(name in self.project_layout["vault_subdirs"])
            checkbox.setEnabled(name != "agent")
            checkbox.setToolTip("agent 是项目入口必需目录。" if name == "agent" else
                                "仅创建目录联接，不复制文件；源码、数据、依赖和构建产物不接入 Obsidian。")
            self.vault_directory_checks[name] = checkbox
            check_row.addWidget(checkbox)
        check_row.addStretch(1)
        layout.addLayout(check_row)
        hint = QLabel("按需补充项目约定，创建后写入 AGENTS.md。默认规范可直接使用。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        rules_toolbar = QHBoxLayout()
        rules_toolbar.addWidget(QLabel("项目开发规范"), 1)
        self.import_rules_button = QPushButton("导入规范…")
        self.import_rules_button.clicked.connect(self.import_rules)
        rules_toolbar.addWidget(self.import_rules_button)
        layout.addLayout(rules_toolbar)
        self.rules = QTextEdit()
        self.rules.setAcceptRichText(False)
        layout.addWidget(self.rules, 1)
        self.template_files = QLabel()
        self.template_files.setWordWrap(True)
        layout.addWidget(self.template_files)
        self.addTab(page, "开发规范")

        resources = QWidget()
        resource_layout = QVBoxLayout(resources)
        hint = QLabel("可跳过。Skills 会复制到项目；技能需由 Agent 按需加载。")
        hint.setWordWrap(True)
        resource_layout.addWidget(hint)
        filter_row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索 Skills")
        self.search.setToolTip("筛选不会取消已勾选项。")
        self.search.textChanged.connect(self.filter_resources)
        filter_row.addWidget(self.search)
        resource_layout.addLayout(filter_row)
        columns = QHBoxLayout()
        self.skill_list = self._resource_column(columns, "已有 Skills", self.load_skills, self.choose_skill)
        resource_layout.addLayout(columns, 1)
        self.resource_status = QLabel("从已有列表勾选，或手动添加本地 Skill。")
        self.resource_status.setWordWrap(True)
        resource_layout.addWidget(self.resource_status)
        self.addTab(resources, "Skills（可选）")

        confirmation = QWidget()
        confirmation_layout = QVBoxLayout(confirmation)
        hint = QLabel("确认名称、位置和所选内容后创建；可返回修改。")
        hint.setWordWrap(True)
        confirmation_layout.addWidget(hint)
        self.confirmation = QTextBrowser()
        confirmation_layout.addWidget(self.confirmation, 1)
        self.addTab(confirmation, "确认创建")
        self.confirmation_page = confirmation
        self.currentChanged.connect(self.refresh_confirmation)
        self.template_choice.currentIndexChanged.connect(self.select_template)
        self.project_type.currentIndexChanged.connect(self.refresh_structure_hint)
        self.select_template(0)
        self.refresh_structure_hint()

    def _resource_column(self, columns, title, refresh, choose):
        column = QVBoxLayout()
        column.addWidget(QLabel(title))
        listing = QListWidget()
        listing.setWordWrap(True)
        column.addWidget(listing, 1)
        buttons = QHBoxLayout()
        button = QPushButton("发现已有 Skills")
        button.clicked.connect(refresh)
        buttons.addWidget(button)
        choose_button = QPushButton("选择 Skill 目录")
        choose_button.clicked.connect(choose)
        buttons.addWidget(choose_button)
        column.addLayout(buttons)
        columns.addLayout(column, 1)
        return listing

    def select_template(self, index):
        template = self.templates[index]
        self.rules.setPlainText(template["rules"])
        self.template_files.setText("附加文件：" + ("、".join(template["files"]) or "无"))

    def selection(self):
        def checked(listing):
            return [listing.item(i).data(Qt.ItemDataRole.UserRole) for i in range(listing.count())
                    if listing.item(i).checkState() == Qt.CheckState.Checked]
        vault_subdirs = [name for name, checkbox in self.vault_directory_checks.items() if checkbox.isChecked()]
        return validate_selection({"template": self.templates[self.template_choice.currentIndex()],
                                   "rules": self.rules.toPlainText(), "skills": checked(self.skill_list),
                                   "project_type": self.project_type.currentText(),
                                   "technology_stack": self.technology_stack.text(),
                                   "vault_subdirs": vault_subdirs}, layout=self.project_layout)

    def refresh_structure_hint(self, *_):
        project_type = self.project_type.currentText()
        profile = PROJECT_TYPE_PROFILES.get(project_type, "general")
        directories = [*self.project_layout["management_directories"], *PROJECT_DIRECTORY_PROFILES[profile]]
        self.structure_hint.setText(
            f"{project_type}：创建目录 {', '.join(directories)}。"
            "代码、数据、素材和输出目录留在项目自身，不接入 Obsidian；可取消不需要的笔记、任务或文档入口。"
        )

    def _add_resource(self, listing, entry, checked=False):
        location = entry.get("path", "")
        key = (id(listing), os.path.normcase(location) if location else entry.get("url", ""))
        if key in self.resource_items:
            if checked:
                self.resource_items[key].setCheckState(Qt.CheckState.Checked)
            return
        suffix = " · " + entry["agent"] if entry.get("agent") else ""
        item = QListWidgetItem(entry["name"] + suffix)
        item.setData(Qt.ItemDataRole.UserRole, entry)
        item.setToolTip(entry.get("path") or entry.get("url", ""))
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        listing.addItem(item)
        self.resource_items[key] = item
        query = self.search.text().strip().casefold()
        item.setHidden(bool(query and query not in (item.text() + item.toolTip()).casefold()))

    def filter_resources(self, *_):
        query = self.search.text().strip().casefold()
        for listing in (self.skill_list,):
            for i in range(listing.count()):
                item = listing.item(i)
                item.setHidden(bool(query and query not in (item.text() + item.toolTip()).casefold()))

    def _start_read(self, key, operation):
        if key in self.workers:
            return
        worker = ReadWorker(operation)
        self.workers[key] = worker
        # Bound QObject methods disconnect automatically if the dialog is destroyed.
        worker.signals.finished.connect(self.skills_finished)
        self.resource_status.setText("正在读取已有资源…")
        self.window.pool.start(worker)

    def load_skills(self):
        agents = [r for r in self.window.service.resources() if r.kind == "agent"]
        def observe(cancel):
            result, errors = [], []
            for agent in agents:
                if cancel.is_set():
                    break
                try:
                    for skill in discover_skills(agent):
                        result.append({"id": agent.id + ":" + skill.name, "name": skill.name,
                                       "path": str(skill.path), "url": "", "agent": agent.name})
                except (UserError, OSError) as exc:
                    errors.append(agent.name + "：" + str(exc))
            return {"items": result, "errors": errors}
        self._start_read("skills", observe)

    def skills_finished(self, result):
        self.workers.pop("skills", None)
        if result is None:
            self.resource_status.setText("Skills 发现失败，请检查登记目录，或手动选择已有 Skill。")
            return
        for entry in result["items"]:
            self._add_resource(self.skill_list, entry)
        self.resource_status.setText(f"发现 {len(result['items'])} 个已有 Skills。" + "；".join(result["errors"]))

    def choose_skill(self):
        directory = QFileDialog.getExistingDirectory(self, "选择已有 Skill 目录（包含 SKILL.md）")
        if directory:
            if not (Path(directory) / "SKILL.md").is_file():
                QMessageBox.information(self, "Skill 不可用", "请选择包含 SKILL.md 的已有 Skill 目录。")
                return
            self._add_resource(self.skill_list, {"id": "manual", "name": Path(directory).name,
                               "path": directory, "url": "", "agent": "手动指定"}, True)

    def import_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入初始化模板", "", "JSON 模板 (*.json)")
        if not path:
            return
        try:
            template = load_template(Path(path))
        except (UserError, OSError) as exc:
            QMessageBox.warning(self, "模板不可用", str(exc))
            return
        self.templates.append(template)
        self.template_choice.addItem(template["name"] + "（自定义）")
        self.template_choice.setCurrentIndex(len(self.templates) - 1)

    def import_rules(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择开发规范", "", "Markdown / 文本 (*.md *.txt)")
        if not path:
            return
        try:
            self.rules.setPlainText(load_rules(Path(path)))
        except (UserError, OSError) as exc:
            QMessageBox.warning(self, "规范未载入", str(exc))

    def export_template(self):
        try:
            template = dict(self.templates[self.template_choice.currentIndex()], rules=self.rules.toPlainText())
            template = validate_template(template)
            path, _ = QFileDialog.getSaveFileName(self, "另存当前模板（选择新文件）", "project-template.json", "JSON 模板 (*.json)")
            if path:
                save_template(path, template)
        except (UserError, OSError) as exc:
            QMessageBox.warning(self, "模板未保存", str(exc))

    def refresh_confirmation(self, *_):
        if self.currentWidget() is not self.confirmation_page:
            return
        try:
            directory, values = self.preview_context()
            selection = self.selection()
        except UserError as exc:
            self.confirmation.setPlainText("请返回检查初始化选项：\n" + str(exc))
            return
        def items(entries, empty):
            return ("<ul>" + "".join("<li>" + escape(item["name"]) + "</li>" for item in entries) + "</ul>") if entries else "<p>" + empty + "</p>"
        template = selection["template"]
        text = ("<h2>" + escape(values["NAME"]) + "</h2><p>" + escape(values["GOAL"]).replace("\n", "<br>")
                + "</p><h3>保存位置</h3><p>" + escape(str(directory))
                + "</p><h3>项目类型与技术栈</h3><p>" + escape(selection["project_type"] + " · " + selection["technology_stack"])
                + "</p><p>自动分配编号，保留现有项目。</p>"
                + "<h3>开发规范</h3><p>" + escape(template["name"]) + " · 写入 AGENTS.md</p>"
                + f"<h3>复制到项目的 Skills（{len(selection['skills'])} 项）</h3>"
                + items(selection["skills"], "未选择。以后可按需补充。")
                + "<h3>按类型创建的目录</h3>"
                + items([{"name": name} for name in [*self.project_layout["management_directories"], *selection["project_directories"]]], "无。")
                + "<h3>接入 Obsidian 的快捷入口</h3>"
                + items([{"name": name} for name in selection["vault_subdirs"]], "仅项目入口说明。")
                + "<p>项目任务 Markdown 是 SQLite 生成的备份；个人计划/待办只保存在主 SQLite。"
                "源码、数据集、依赖、构建结果和输出目录不创建 Obsidian 联接。</p>"
                + "<h3>创建内容</h3><p>结构、规则与背景就绪；任务预置 T-001 核对规划，里程碑留空，不生成通用阶段。规划状态为草案，须经用户确认。</p>")
        if template["files"]:
            text += "<h3>自定义模板附加文件</h3><ul>" + "".join("<li>" + escape(path) + "</li>" for path in template["files"]) + "</ul>"
        text += "<p>仅创建文件，不运行技能脚本。创建后复制同一接手提示词；需求留空时，首轮先核对目标并请你确认规划。</p>"
        self.confirmation.setHtml(text)

    def cancel_reads(self):
        for worker in self.workers.values():
            worker.cancel.set()
