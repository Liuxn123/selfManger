"""Compact project summaries and archive restrictions use the real isolated UI."""
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QPushButton, QCheckBox, QFileDialog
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

    def test_summary_navigation_archive_reactivation_and_layout(self):
        window, page, workspace, identity = self.seed()
        setup_theme(self.app)
        for n in range(5):
            window.store.add_planned_task({'title': f'项目任务{n}', 'source': 'ai',
                'project_id': identity, 'project_root': str(workspace.root)})
        workspace.create_milestones_document(identity, TaskContext())
        page.refresh()
        self.settle(window)
        self.assertTrue(page.hero_body.isHidden())
        page.project_details_button.click()
        self.assertFalse(page.hero_body.isHidden())
        page.project_details_button.click()
        page.overview.task_shortcut.click()
        self.assertIs(page.documents.currentWidget(), page.task_page)
        self.assertEqual(page.task_lists['ai'].count(), 5)
        page.documents.setCurrentWidget(page.overview)
        browse = next(b for b in page.overview.documents_card.findChildren(QPushButton) if b.text() == '浏览资料 →')
        browse.click()
        self.assertIs(page.documents.currentWidget(), page.project_material_page)
        self.assertTrue(page.upload_project_material_button.isEnabled())
        page.documents.setCurrentWidget(page.overview)
        milestone = next(b for b in page.overview.milestones_card.findChildren(QPushButton) if b.text() == '查看全部 →')
        milestone.click()
        self.assertIs(page.documents.currentWidget(), page.milestones_page)
        self.assertTrue(page.edit_milestones_button.isEnabled())
        for theme, size in [('light', (1440, 960)), ('dark', (1024, 760))]:
            apply_theme(self.app, theme)
            window.resize(*size)
            page.documents.setCurrentWidget(page.overview)
            self.app.processEvents()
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
        checks = [c for c in page.overview.ai_tasks_card.findChildren(QCheckBox) if not c.isHidden()]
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
        self.assertTrue(all(c.isEnabled() for c in page.overview.ai_tasks_card.findChildren(QCheckBox) if not c.isHidden()))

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
