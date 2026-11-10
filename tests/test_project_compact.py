from uuid import uuid4
"""Compact project summaries and archive restrictions use the real isolated UI."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, QEvent
from PySide6.QtWidgets import QPushButton, QCheckBox, QFileDialog, QToolButton, QWidget
from selfManger.ui.projects import ProjectInfoDialog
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
            for card in (overview.brief_card, overview.summary_card, overview.tasks_card,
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
        milestone_path = directory / 'agent/MILESTONES.md'
        milestone_path.write_text("# 阶段计划\n\n| 状态 | 里程碑 | 目标日期 |\n|---|---|---|\n| 已完成 | 明确目标与验收条件 | 2026-11-05 |\n| 进行中 | 桌面端核心流程 | 2026-11-20 |\n| 待开始 | 首轮使用与反馈 | 2026-11-30 |\n", encoding='utf-8')
        materials = directory / '文档'
        materials.mkdir(exist_ok=True)
        (materials / '产品设计说明.md').write_text('# 产品设计说明\n核心流程与范围', encoding='utf-8')
        (materials / '阶段验收记录.md').write_text('# 阶段验收记录\n验证方式与待办', encoding='utf-8')
        for name in ('selfManger', 'DataAgent', '个人知识整理', '桌面工具集'):
            workspace.create(name, '隔离视觉夹具', False, TaskContext())
        handoff = directory / 'agent/HANDOFF.md'
        handoff.write_text('## 2026-11-09 — 完成同步策略评审\n明确本地文件优先级与冲突处理方式，下一步验证断网后的恢复流程。\n\n## 2026-11-08 — 桌面原型可用\n文件列表与项目入口完成首轮联调。', encoding='utf-8')
        page.preferred_project = identity
        page.refresh()
        self.settle(window)
        self.assertTrue(page.hero_body.isHidden())
        page.project_details_button.click()
        self.assertFalse(page.hero_body.isHidden())
        page.project_details_button.click()
        page.overview.task_shortcut.click()
        self.assertIs(page.documents.currentWidget(), page.task_page)
        self.assertEqual(page.task_lists["tasks"].count(), 5)
        item0 = page.task_lists["tasks"].item(0)
        card0 = page.task_lists["tasks"].itemWidget(item0)
        status_btn0 = card0.findChild(QToolButton, "ProjectTaskItemStatusBtn")
        self.assertIsNotNone(status_btn0)
        self.assertEqual(status_btn0.text(), "进行中")
        page.documents.setCurrentWidget(page.overview)
        self.assertGreaterEqual(page.overview.side_sections.indexOf(page.overview.milestones_card), 0)
        self.assertEqual(page.overview.main_sections.indexOf(page.overview.milestones_card), -1)
        browse = next(b for b in page.overview.documents_card.findChildren(QPushButton) if b.text() == '浏览资料 →')
        browse.click()
        self.assertIs(page.documents.currentWidget(), page.project_material_page)
        self.assertTrue(page.upload_project_material_button.isEnabled())
        page.documents.setCurrentWidget(page.overview)
        milestone = next(b for b in page.overview.milestones_card.findChildren(QPushButton) if b.text() == '查看全部 →')
        milestone.click()
        self.assertIs(page.documents.currentWidget(), page.milestones_page)
        self.assertTrue(page.edit_milestones_button.isEnabled())
        for theme, size in [('light', (1440, 960)), ('dark', (1440, 960)), ('narrow', (1024, 760))]:
            apply_theme(self.app, "light" if theme == "narrow" else theme)
            window.resize(*size)
            page.documents.setCurrentWidget(page.overview)
            self.app.processEvents()
            self.assertEqual(page.overview.layout_mode, 'narrow' if theme == 'narrow' else 'wide')
            self.assertGreater(page.overview.summary_card.width(), 0)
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
        self.assertEqual(len(checks), 3)
        self.assertTrue(all(not c.isEnabled() for c in checks))
        browse.click()
        self.assertIs(page.documents.currentWidget(), page.project_material_page)
        page.documents.setCurrentWidget(page.overview)
        self.assertTrue(window.grab().save(str(evidence_root() / 'project-compact-archived.png')))
        # The menu action reaches the existing lifecycle handler; the visible resume button also does.
        with patch.object(page, 'selected', return_value=None) as selected:
            page.archive_project_action.trigger()
            page.archive_button.click()
            self.assertEqual(selected.call_count, 2)
        workspace.set_archived(identity, False, TaskContext())
        page.set_state_filter('active')
        page.preferred_project = identity
        page.refresh()
        self.settle(window)
        self.assertTrue(page.edit_project_info_button.isEnabled())
        self.assertTrue(page.upload_project_material_button.isEnabled())
        self.assertTrue(all(c.isEnabled() for c in page.overview.tasks_card.findChildren(QCheckBox) if not c.isHidden()))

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
        self.assertEqual(page.description_label.text(), '精简项目管理，保留信息和可操作入口。')
        source = self.root / '说明.md'
        source.write_text('# 示例资料\n保留原文件', encoding='utf-8')
        with patch.object(QFileDialog, 'getOpenFileNames', return_value=([str(source)], '')):
            page.upload_project_material_button.click()
        self.settle(window)
        page.documents.setCurrentWidget(page.overview)
        self.assertIn('1', page.overview.materials_title.text())
        self.assertEqual(source.read_text(encoding='utf-8'), '# 示例资料\n保留原文件')
        with patch.object(page.overview, 'open_document') as opened:
            button = next(b for b in page.overview.documents_card.findChildren(QPushButton)
                          if b.text() == '打开 →' and not b.isHidden())
            button.click()
            opened.assert_called_once_with('文档/说明.md')

    def test_overview_shows_all_eight_milestones(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QScrollArea
        from selfManger.ui.project_widgets import MilestoneRail, PreviewLabel

        setup_theme(self.app)
        window, page, workspace, identity = self.seed()
        workspace.create_milestones_document(identity, TaskContext())
        directory = workspace.path(workspace.project(identity)['path'])
        milestone_path = directory / 'agent/MILESTONES.md'
        names = [f'阶段 {index + 1}：完成核心流程与验收记录' for index in range(8)]
        milestone_path.write_text(
            '# 里程碑\n\n| 状态 | 里程碑 | 目标日期 |\n|---|---|---|\n' + ''.join(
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
            self.assertFalse(any(v.isVisible() for v in page.overview.summary_card.findChildren(QLabel, 'ProjectOverviewValue')))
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
