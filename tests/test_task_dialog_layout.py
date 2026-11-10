"""Task forms stay within the viewport even with long project and plan names."""
import unittest
from datetime import date

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QDialogButtonBox, QScrollArea

from tests import test_project_task_interactions as fixture
from tests.support import evidence_root
from selfManger.ui.task_dialog import UnifiedTaskDialog
from selfManger.ui.theme import setup_theme, apply_theme


class TaskDialogLayoutTests(unittest.TestCase):
    setUpClass = classmethod(fixture.ProjectTaskInteractionTests.setUpClass.__func__)
    setUp = fixture.ProjectTaskInteractionTests.setUp
    make_window = fixture.ProjectTaskInteractionTests.make_window
    until_idle = fixture.ProjectTaskInteractionTests.until_idle
    settle = fixture.ProjectTaskInteractionTests.settle
    close_window = fixture.ProjectTaskInteractionTests.close_window

    def test_long_options_and_expanded_fields_fit_without_horizontal_scroll(self):
        setup_theme(self.app)
        window = self.make_window()
        dialog = UnifiedTaskDialog(window)
        self.addCleanup(dialog.close)
        dialog.project.addItem('P-2026-001 · ' + '项目完整名称与边界验证' * 20, 'P-2026-001')
        dialog.project.setCurrentIndex(dialog.project.count() - 1)
        dialog.goal.addItem('长期计划 · ' + '完成核心功能并检查验收记录' * 20, 'goal-fixture')
        dialog.goal.setCurrentIndex(dialog.goal.count() - 1)
        scroll = dialog.findChild(QScrollArea, 'TaskFormScroll')
        buttons = dialog.findChild(QDialogButtonBox)
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        dialog.show()
        self.app.processEvents()
        self.assertIs(dialog.focusWidget(), dialog.title)
        self.assertFalse(save.isEnabled())
        dialog.title.setText('整理项目验收资料')
        self.assertTrue(save.isEnabled())
        controls = (dialog.title, dialog.kind, dialog.status, dialog.date, dialog.project, dialog.goal)
        for theme, size, expanded in (('light', (640, 650), False),
                                      ('dark', (600, 560), False),
                                      ('light', (520, 480), True),
                                      ('dark', (640, 650), True)):
            apply_theme(self.app, theme)
            dialog.resize(*size)
            dialog.advanced_button.setChecked(expanded)
            self.app.processEvents()
            self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
            for control in controls + ((dialog.priority, dialog.notes) if expanded else ()):
                point = control.mapTo(scroll.widget(), QPoint(0, 0))
                self.assertGreaterEqual(point.x(), 0)
                self.assertLessEqual(point.x() + control.width(), scroll.widget().width())
            self.assertEqual(dialog.advanced_fields.isHidden(), not expanded)
            self.assertTrue(save.isVisible())
            self.assertTrue(dialog.rect().contains(save.mapTo(dialog, QPoint(0, save.height() - 1))))
            if expanded:
                scroll.ensureWidgetVisible(dialog.notes)
            else:
                scroll.verticalScrollBar().setValue(0)
            self.app.processEvents()
            self.assertTrue(dialog.grab().save(str(evidence_root() / f'task-dialog-{theme}-{size[0]}-{expanded}.png')))
        dialog.has_date.setChecked(True)
        self.assertTrue(dialog.date.isEnabled())
        self.assertEqual(dialog.values()['due_date'], date.today().isoformat())
        dialog.has_date.setChecked(False)
        self.assertIsNone(dialog.values()['due_date'])
        self.assertEqual(dialog.values()['goal_id'], 'goal-fixture')
        dialog.confirm()
        self.assertEqual(dialog.result(), 1)

