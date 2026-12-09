from uuid import uuid4
"""Compact project summaries and archive restrictions use the real isolated UI."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, QEvent
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QLabel, QLineEdit,
                              QMessageBox, QPushButton, QToolButton, QWidget)
from selfManger.domain import UserError
from selfManger.obsidian import project_file_shortcuts
from selfManger.project_read_models import milestone_rows
from selfManger.ui.projects import ProjectInfoDialog, ProjectShortcutsDialog
from tests import test_project_task_interactions as fixture
from tests.support import evidence_root
from selfManger.runtime import TaskContext
from selfManger.ui.theme import setup_theme, apply_theme


class ProjectCompactTests(unittest.TestCase):
    setUpClass = classmethod(fixture.ProjectTaskInteractionTests.setUpClass.__func__)
    setUp = fixture.ProjectTaskInteractionTests.setUp
    make_window = fixture.ProjectTaskInteractionTests.make_window
    until_idle = fixture.ProjectTaskInteractionTests.until_idle
    settle = fixture.ProjectTaskInteractionTests.settle
    close_window = fixture.ProjectTaskInteractionTests.close_window
    seed = fixture.ProjectTaskInteractionTests.seed

    def test_startup_only_shows_the_main_window(self):
        shown = []

        class ShowObserver(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                    shown.append(obj)
                return False

        observer = ShowObserver()
        self.app.installEventFilter(observer)
        try:
            window = self.make_window()
            self.assertEqual(shown, [window])
            page = window.project_page
            self.assertFalse(page.obsidian_button.isWindow())
            self.assertFalse(page.obsidian_button.isHidden())
            overview = page.overview
            for card in (overview.brief_card, overview.tasks_card,
                         overview.documents_card, overview.properties_card,
                         overview.milestones_card, overview.activity_card):
                self.assertFalse(card.isWindow())
        finally:
            self.app.removeEventFilter(observer)

    def test_summary_navigation_archive_reactivation_and_layout(self):
        window, page, workspace, identity = self.seed()
        setup_theme(self.app)
        titles = ['梳理数据同步与冲突策略', '完成 Windows 桌面原型', '验证离线文件恢复', '整理交付说明', '准备下一轮体验反馈']
        for n in range(5):
            window.store.add_planned_task({'title': titles[n], 'source': 'ai',
                'project_id': identity, 'project_root': str(workspace.root),
                'status': 'done' if n == 0 else 'active' if n == 1 else 'planned'}, source_ref="project-doc:fixture:" + uuid4().hex)
        workspace.create_milestones_document(identity, TaskContext())
        workspace.set_project_info(identity, {"owner": "项目负责人", "priority": "medium", "end_date": "2026-11-30"},
                                   TaskContext(), description="构建轻量、可靠的个人文件管理工具。围绕文件同步、冲突处理与离线恢复，先完成桌面端核心流程，再逐步完善使用体验。")
        directory = workspace.path(workspace.project(identity)['path'])
        milestone_path = directory / 'PLAN.md'
        plan_front = milestone_path.read_text(encoding='utf-8').split('\n# ', 1)[0]
        milestone_path.write_text(plan_front + "\n# 阶段计划\n\n| 状态 | 里程碑 | 目标日期 |\n|---|---|---|\n| 已完成 | 明确目标与验收条件 | 2026-11-05 |\n| 进行中 | 桌面端核心流程 | 2026-11-20 |\n| 待开始 | 首轮使用与反馈 | 2026-11-30 |\n", encoding='utf-8')
        materials = directory / '文档'
        materials.mkdir(exist_ok=True)
        (materials / '产品设计说明.md').write_text('# 产品设计说明\n核心流程与范围', encoding='utf-8')
        (materials / '阶段验收记录.md').write_text('# 阶段验收记录\n验证方式与待办', encoding='utf-8')
        for name in ('selfManger', 'DataAgent', '个人知识整理', '桌面工具集'):
            workspace.create(name, '隔离视觉夹具', False, TaskContext())
        handoff = directory / 'PROGRESS.md'
        handoff.write_text('## 2026-11-09 — 完成同步策略评审\n明确本地文件优先级与冲突处理方式，下一步验证断网后的恢复流程。\n\n## 2026-11-08 — 桌面原型可用\n文件列表与项目入口完成首轮联调。', encoding='utf-8')
        page.preferred_project = identity
        page.refresh()
        self.settle(window)
        self.assertEqual([page.documents.tabText(i) for i in range(page.documents.count())],
                         ["概览", "任务", "笔记与资料", "Agent 协作"])
        self.assertEqual(page.project_prompt_button.text(), "AI 提示词")
        self.assertFalse(hasattr(page, "hero_body"))
        page.overview.task_shortcut.click()
        self.assertIs(page.documents.currentWidget(), page.task_page)
        self.assertEqual(page.task_lists["tasks"].count(), 7)
        item0 = page.task_lists["tasks"].item(1)
        card0 = page.task_lists["tasks"].itemWidget(item0)
        status_btn0 = card0.findChild(QToolButton, "ProjectTaskItemStatusBtn")
        self.assertIsNotNone(status_btn0)
        self.assertEqual(status_btn0.text(), "进行中")
        page.documents.setCurrentWidget(page.overview)
        self.assertGreaterEqual(page.overview.side_sections.indexOf(page.overview.milestones_card), 0)
        self.assertEqual(page.overview.main_sections.indexOf(page.overview.milestones_card), -1)
        browse = next(b for b in page.overview.documents_card.findChildren(QPushButton) if b.text() == '浏览 →')
        browse.click()
        self.assertIs(page.documents.currentWidget(), page.project_material_page)
        self.assertTrue(page.upload_project_material_button.isEnabled())
        page.documents.setCurrentWidget(page.overview)
        self.assertTrue(page.overview.add_milestone.isEnabled())
        with patch.object(page, "open_project_document") as opened:
            page.overview.open_milestone_document.click()
            opened.assert_called_once_with("PLAN.md")
        for theme, size in [('light', (1440, 960)), ('dark', (1440, 960)), ('narrow', (1024, 760))]:
            apply_theme(self.app, "light" if theme == "narrow" else theme)
            window.resize(*size)
            page.documents.setCurrentWidget(page.overview)
            self.app.processEvents()
            self.assertEqual(page.overview.layout_mode, 'narrow' if theme == 'narrow' else 'wide')
            self.assertGreater(page.overview.tasks_card.width(), 0)
            self.assertEqual(page.obsidian_button.y(), page.obsidian_shortcuts_button.y())
            self.assertGreater(page.obsidian_shortcuts_button.x(), page.obsidian_button.x())
            self.assertTrue(window.grab().save(str(evidence_root() / f'project-compact-{theme}.png')))
        workspace.set_archived(identity, True, TaskContext())
        page.set_state_filter('archived')
        page.preferred_project = identity
        page.refresh()
        self.settle(window)
        self.assertIn('只读', page.project_readonly_hint.text())
        self.assertFalse(page.project_readonly_hint.isHidden())
        self.assertTrue(page.edit_project_info_button.isHidden())
        self.assertFalse(page.archive_button.isHidden())
        self.assertFalse(page.upload_project_material_button.isEnabled())
        checks = [c for c in page.overview.tasks_card.findChildren(QCheckBox) if not c.isHidden()]
        self.assertEqual(len(checks), 4)
        self.assertTrue(all(not c.isEnabled() for c in checks))
        browse.click()
        self.assertIs(page.documents.currentWidget(), page.project_material_page)
        page.documents.setCurrentWidget(page.overview)
        self.assertTrue(window.grab().save(str(evidence_root() / 'project-compact-archived.png')))
        with patch.object(page, 'selected', return_value=None) as selected:
            page.archive_button.click()
            self.assertEqual(selected.call_count, 1)
        workspace.set_archived(identity, False, TaskContext())
        page.set_state_filter('active')
        page.preferred_project = identity
        page.refresh()
        self.settle(window)
        self.assertTrue(page.edit_project_info_button.isEnabled())
        self.assertTrue(page.upload_project_material_button.isEnabled())
        self.assertTrue(all(c.isEnabled() for c in page.overview.tasks_card.findChildren(QCheckBox) if not c.isHidden()))

    def test_header_shortcuts_button_adds_and_removes_selected_files(self):
        window, page, workspace, identity = self.seed()
        (workspace.root / "myself/.obsidian").mkdir()
        source = workspace.path(workspace.project(identity)["path"] + "/README.md")
        original = source.read_bytes()
        folder = source.parent / "文件夹验证"
        folder.mkdir()
        nested = folder / "说明.md"
        nested.write_text("原文件", encoding="utf-8")
        self.assertFalse(page.archive_button.isHidden())
        self.assertTrue(page.delete_project_button.isHidden())

        def choose(dialog):
            self.assertIsInstance(dialog, ProjectShortcutsDialog)
            dialog.add_files()
            dialog.add_folder_button.click()
            self.assertEqual(set(dialog.files()), {"README.md", "文件夹验证/"})
            dialog.show()
            self.app.processEvents()
            self.assertTrue(dialog.grab().save(str(evidence_root() / "project-file-shortcuts.png")))
            dialog.buttons.button(QDialogButtonBox.StandardButton.Save).click()
            return dialog.result()

        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(source)], "")), \
             patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)), \
             patch.object(ProjectShortcutsDialog, "exec", choose):
            page.obsidian_shortcuts_button.click()
            self.settle(window)
        report = project_file_shortcuts(workspace, identity)
        self.assertEqual(set(report["files"]), {"README.md", "文件夹验证/"})

        def remove(dialog):
            dialog.listing.selectAll()
            dialog.remove_button.click()
            dialog.buttons.button(QDialogButtonBox.StandardButton.Save).click()
            return dialog.result()

        with patch.object(ProjectShortcutsDialog, "exec", remove):
            page.obsidian_shortcuts_button.click()
            self.settle(window)
        self.assertEqual(project_file_shortcuts(workspace, identity)["files"], [])
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(nested.read_text(encoding="utf-8"), "原文件")

    def test_edit_info_upload_and_open_summary_material(self):
        window, page, workspace, identity = self.seed()
        def edit(dialog):
            dialog.owner.setText("负责人")
            dialog.description.setPlainText("精简项目管理，保留信息和可操作入口。")
            dialog.confirm()
            return dialog.result()
        with patch.object(ProjectInfoDialog, "exec", edit):
            page.edit_project_info_button.click()
        self.settle(window)
        self.assertEqual(workspace.project(identity)['project_info']['owner'], '负责人')
        descriptions = page.overview.brief_card.findChildren(QLabel, "ProjectBriefText")
        self.assertEqual([view.text() for view in descriptions if not view.isHidden()],
                         ['精简项目管理，保留信息和可操作入口。'])
        source = self.root / '说明.md'
        source.write_text('# 示例资料\n保留原文件', encoding='utf-8')
        with patch.object(QFileDialog, 'getOpenFileNames', return_value=([str(source)], '')):
            page.upload_project_material_button.click()
        self.settle(window)
        page.documents.setCurrentWidget(page.overview)
        self.assertEqual(page.project_files.count(), 1)
        self.assertEqual(source.read_text(encoding='utf-8'), '# 示例资料\n保留原文件')
        with patch.object(page.overview, 'open_document') as opened:
            button = next(b for b in page.overview.documents_card.findChildren(QPushButton)
                          if b.text() == '打开 →' and not b.isHidden())
            button.click()
            opened.assert_called_once_with('文档/说明.md')

        workspace.create_note(identity, "笔记检索示例", TaskContext())
        page.refresh_project_files()
        self.settle(window)
        self.assertEqual(page.project_files.count(), 2)
        page.file_search.setText("检索")
        self.settle(window)
        self.assertEqual(page.selected_project_file(), "笔记/笔记检索示例.md")
        page.file_search.setText("说明")
        self.settle(window)
        self.assertEqual(page.selected_project_file(), "文档/说明.md")
        self.assertIn("保留原文件", page.project_file_preview.toPlainText())

    def test_existing_project_skills_dialog_uses_local_scan_and_moves_selected_copy(self):
        from selfManger.ui.project_skills import ProjectSkillsDialog

        window, page, workspace, identity = self.seed()
        source = self.root / "portable-skill"
        source.mkdir()
        (source / "SKILL.md").write_text("# 可移植技能", encoding="utf-8")
        entry = {"name": source.name, "path": str(source), "agent": "测试来源"}

        def edit(dialog):
            self.settle(window)
            self.assertEqual(dialog.available.count(), 1)
            initial_count = dialog.installed.count()
            self.assertEqual(initial_count, 2)  # built-in project-workflow in .agents & .claude
            dialog.available.setCurrentRow(0)
            dialog.add_button.click()
            self.settle(window)
            self.assertEqual(dialog.installed.count(), initial_count + 2)
            dialog.resize(720, 480)
            self.assertTrue(dialog.grab().save(str(evidence_root() / "project-skills.png")))
            target_row = next(i for i in range(dialog.installed.count())
                              if dialog.installed.item(i).text() == f".agents/skills/{source.name}")
            dialog.installed.setCurrentRow(target_row)
            dialog.remove_button.click()
            self.settle(window)
            self.assertEqual(dialog.installed.count(), initial_count + 1)
            dialog.reject()
            return dialog.result()

        page.documents.setCurrentWidget(page.agent_page)
        with patch("selfManger.ui.project_skills.discover_local_skills",
                   return_value={"items": [entry], "errors": []}), \
             patch.object(ProjectSkillsDialog, "exec", edit), \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.skills_button.click()
        custom_remaining = [s for s in workspace.project_skills(identity, TaskContext()) if s["name"] == source.name]
        self.assertEqual(len(custom_remaining), 1)
        self.assertTrue(custom_remaining[0]["relative"].startswith(".claude/skills/"))

    def test_overview_shows_all_eight_milestones(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QScrollArea
        from selfManger.ui.project_widgets import MilestoneRail, PreviewLabel

        setup_theme(self.app)
        window, page, workspace, identity = self.seed()
        workspace.create_milestones_document(identity, TaskContext())
        directory = workspace.path(workspace.project(identity)['path'])
        milestone_path = directory / 'PLAN.md'
        plan_front = milestone_path.read_text(encoding='utf-8').split('\n# ', 1)[0]
        names = [f'阶段 {index + 1}：完成核心流程与验收记录' for index in range(8)]
        milestone_path.write_text(
            plan_front + '\n# 里程碑\n\n| 状态 | 里程碑 | 目标日期 |\n|---|---|---|\n' + ''.join(
                f'| {"已完成" if index < 5 else "待开始"} | {name} | 待定 |\n'
                for index, name in enumerate(names)), encoding='utf-8')
        original = milestone_path.read_bytes()
        page.refresh()
        self.settle(window)
        scroll = page.findChild(QScrollArea, 'ProjectDetailScroll')
        for theme, size in (('light', (1908, 1022)), ('dark', (980, 760))):
            apply_theme(self.app, theme)
            window.resize(*size)
            self.app.processEvents()
            card = page.overview.milestones_card
            previews = [v for v in card.findChildren(PreviewLabel) if not v.isHidden()]
            checks = [v for v in card.findChildren(QCheckBox, 'ProjectMilestoneCheck') if not v.isHidden()]
            rails = [v for v in card.findChildren(MilestoneRail) if not v.isHidden()]
            self.assertEqual([v.toolTip() for v in previews], names)
            self.assertEqual([v.isChecked() for v in checks], [True] * 5 + [False] * 3)
            self.assertTrue(checks[-1].isEnabled())
            self.assertEqual([v.last for v in rails], [False] * 7 + [True])
            scroll.ensureWidgetVisible(previews[-1])
            self.app.processEvents()
            bottom = previews[-1].mapTo(scroll.viewport(), QPoint(0, previews[-1].height() - 1))
            self.assertGreaterEqual(bottom.y(), 0)
            self.assertLess(bottom.y(), scroll.viewport().height())
            self.assertTrue(window.grab().save(str(evidence_root() / f'all-milestones-{theme}.png')))
        self.assertEqual(milestone_path.read_bytes(), original)
        checks[-1].click()
        self.settle(window)
        self.assertIn(f'| 已完成 | {names[-1]} |', milestone_path.read_text(encoding='utf-8'))

    def test_milestone_add_edit_conflict_and_one_archive_confirmation(self):
        window, page, workspace, identity = self.seed()
        path = workspace.path(workspace.project(identity)["path"] + "/PLAN.md")
        original = path.read_bytes()

        def save_title(title):
            def edit(dialog):
                self.assertIn("里程碑", dialog.windowTitle())
                dialog.findChildren(QLineEdit)[1].setText(title)
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                self.settle(window)
                return dialog.result()
            return edit

        with patch.object(QDialog, "exec", save_title("首个里程碑")):
            page.overview.add_milestone.click()
        [row] = milestone_rows(workspace.read(path))
        self.assertEqual((row["id"], row["name"], row["status"]), ("M-001", "首个里程碑", "草案"))
        self.assertTrue(path.read_bytes().startswith(original.split(b"|---|")[0]))
        edit = next(button for button in page.overview.milestones_card.findChildren(QPushButton)
                    if button.accessibleName() == "编辑里程碑：首个里程碑" and not button.isHidden())
        with patch.object(QDialog, "exec", save_title("更新后标题")):
            edit.click()
        self.assertEqual(milestone_rows(workspace.read(path))[0]["name"], "更新后标题")
        expected = workspace.read(path)
        path.write_text(expected + "\n外部追加\n", encoding="utf-8")
        with self.assertRaisesRegex(UserError, "其他程序修改"):
            workspace.edit_milestone(identity, expected, {"name": "覆盖外部"}, row["line_number"], TaskContext())

        for archived in (True, False):
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as question, \
                 patch.object(QMessageBox, "exec", side_effect=AssertionError("触发了第二次确认")):
                page.archive_button.click()
                self.settle(window)
                question.assert_called_once()
            self.assertEqual(page.selected()["state"], "archived" if archived else "active")

    def test_empty_tasks_and_long_chinese_previews(self):
        from selfManger.ui.project_widgets import PreviewLabel
        from PySide6.QtWidgets import QLabel
        setup_theme(self.app)
        window, page, workspace, identity = self.seed()
        workspace.create_milestones_document(identity, TaskContext())
        directory = workspace.path(workspace.project(identity)['path'])
        milestone = "完成项目核心流程、梳理复杂边界与验收条件，并形成可重复执行的验证记录，覆盖离线恢复、冲突处理和资料同步等真实使用场景。"
        milestone_path = directory / 'agent/MILESTONES.md'
        milestone_path.write_text('# 里程碑\n\n| 状态 | 里程碑 | 目标日期 |\n|---|---|---|\n' + ''.join(
            f'| {state} | {milestone} | 待定 |\n' for state in ('已完成', '已完成', '待开始')), encoding='utf-8')
        original = milestone_path.read_bytes()
        (directory / 'agent/HANDOFF.md').write_text('## 2026-11-09 — 项目使用体验优化记录\n' + milestone * 4 + '\n\n## 2026-11-08 — 讨论后续优化方向\n' + milestone * 3, encoding='utf-8')
        materials = directory / '文档'
        materials.mkdir(exist_ok=True)
        for name in ('项目介绍与阶段评估_2026-11-05.md', '项目经历候选与技术亮点_2026-11-02.md', '项目面试拷打手册_2026-11-04.md'):
            (materials / name).write_text('# 合成资料', encoding='utf-8')
        page.refresh()
        self.settle(window)
        for theme in ('light', 'dark'):
            apply_theme(self.app, theme)
            window.resize(1380, 850)
            self.app.processEvents()
            self.assertFalse(any(v.isVisible() for v in page.overview.tasks_card.findChildren(QLabel, 'ProjectOverviewValue')))
            self.assertIn('添加任务', page.overview.task_shortcut.text())
            previews = page.overview.milestones_card.findChildren(PreviewLabel)
            self.assertEqual(len([v for v in previews if not v.isHidden()]), 3)
            for view in previews:
                if not view.isHidden():
                    self.assertEqual(view.toolTip(), milestone)
                    self.assertLessEqual(view.text().count('\n'), 1)
                    self.assertTrue(view.text().replace('\n', '') == milestone or view.text().endswith('…'))
            self.assertTrue(window.grab().save(str(evidence_root() / f'project-empty-long-{theme}.png')))
        self.assertEqual(milestone_path.read_bytes(), original)
