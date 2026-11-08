"""Mixed task order persists and recurring series stay synchronized in both views."""
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from selfManger.action_center import ActionCenter
from selfManger.domain import UserError
from selfManger.storage import Store
from selfManger.ui.today_widgets import ROW_DATA
from selfManger.ui.theme import setup_theme, apply_theme
from tests.support import TestDirectory, evidence_root
from tests import test_plan_modules as fixture


def create_tasks(center):
    return [center.save_action({"title": title, "due_date": date.today().isoformat(),
                               "repeat": repeat})["id"]
            for title, repeat in (("A 周期", "daily"), ("B 普通任务", ""), ("C 周期", "daily"))]


class TodayOrderTests(unittest.TestCase):
    def setUp(self):
        temporary = TestDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.center = ActionCenter(Store(self.root / "data"))
        self.a, self.b, self.c = create_tasks(self.center)

    def ids(self, **filters):
        return [row["id"] for row in self.center.actions("today", **filters)]

    def test_mixed_order_reload_dates_completion_and_bidirectional_series_order(self):
        tomorrow = date.today() + timedelta(days=1)
        hidden = self.center.save_action({"title": "D 隐藏周任务", "due_date": tomorrow.isoformat(),
                                         "repeat": "weekly", "repeat_days": [tomorrow.isoweekday()]})["id"]
        self.center.reorder_today(self.c, self.a, date.today())
        self.assertEqual(self.ids(), [self.c, self.a, self.b])
        self.center.reorder_today(self.b, self.c, date.today())
        self.assertEqual(self.ids(), [self.b, self.c, self.a])
        self.assertEqual(self.center.recurring_order(), [self.c, self.a, hidden])
        self.center = ActionCenter(Store(self.root / "data"))
        self.assertEqual(self.ids(), [self.b, self.c, self.a])
        # The ordinary unfinished task remains visible as overdue tomorrow.
        self.assertEqual(self.ids(day=tomorrow), [self.b, self.c, self.a, hidden])
        self.center.reorder_recurring(self.a, self.c)
        self.assertEqual(self.ids(), [self.b, self.a, self.c])
        self.center.complete(self.b, True)
        self.assertEqual(self.ids(status="open"), [self.a, self.c])
        self.center.complete(self.b, False)
        self.assertEqual(self.ids(), [self.b, self.a, self.c])
        self.center.reorder_today(self.b, self.c, date.today(), True)
        self.assertEqual(self.ids(), [self.a, self.c, self.b])

    def test_stale_completed_cross_group_moves_rejected_and_two_settings_are_atomic(self):
        overdue = self.center.save_action({"title": "逾期", "due_date": (date.today() - timedelta(days=1)).isoformat()})["id"]
        self.center.complete(self.b, True)
        for source, target in (("missing", self.a), (self.b, self.a), (overdue, self.a)):
            with self.assertRaises(UserError):
                self.center.reorder_today(source, target, date.today())
        self.assertIsNone(self.center.store.setting("daily_action_order"))
        original = self.center.store.set_setting
        def fail_series(key, value):
            if key == "recurring_order":
                raise RuntimeError("failed second write")
            return original(key, value)
        with patch.object(self.center.store, "set_setting", fail_series):
            with self.assertRaises(RuntimeError):
                self.center.reorder_today(self.c, self.a, date.today())
        self.assertIsNone(self.center.store.setting("daily_action_order"))
        self.assertEqual(self.center.store.planned_task(overdue)["due_date"], (date.today() - timedelta(days=1)).isoformat())


class TodayOrderUiTests(unittest.TestCase):
    setUpClass = classmethod(fixture.PlanModuleTests.setUpClass.__func__)
    setUp = fixture.PlanModuleTests.setUp
    make_window = fixture.PlanModuleTests.make_window
    until_idle = fixture.PlanModuleTests.until_idle
    settle = fixture.PlanModuleTests.settle
    close_window = fixture.PlanModuleTests.close_window

    def test_grip_drop_updates_focus_and_checkbox_hit_area(self):
        setup_theme(self.app)
        window = self.make_window()
        center, page = window.planning_page.service, window.today_page
        a, b, c = create_tasks(center)
        page.manual_refresh()
        self.settle(window)
        listing = page.tasks
        first = listing.visualItemRect(listing.item(0))
        with patch("selfManger.ui.today_order_list.QDrag") as drag:
            listing.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(8, first.center().y()),
                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            listing.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(80, first.center().y()),
                Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            drag.return_value.exec.assert_called_once()
        # Drop the ordinary task before the first cycle using the same service signal as native DnD.
        from PySide6.QtCore import QMimeData
        from selfManger.ui.today_order_list import MIME_TYPE
        mime = QMimeData()
        mime.setData(MIME_TYPE, b.encode())
        event = Mock()
        event.source.return_value = listing
        event.mimeData.return_value = mime
        event.position.return_value = QPointF(40, first.top() + 2)
        listing.dropEvent(event)
        self.settle(window)
        self.assertEqual([listing.item(i).data(ROW_DATA)["planned_task_id"] for i in range(listing.count())], [b, a, c])
        self.assertEqual(page.focus.next_title.text(), "B 普通任务")
        QTest.qWait(450)
        self.settle(window)
        self.assertTrue(listing.isEnabled())
        rect = listing.visualItemRect(listing.item(0))
        QTest.mouseClick(listing.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(34, rect.center().y()))
        self.settle(window)
        self.assertEqual(center.store.planned_task(b)["status"], "done")
        window.resize(1400, 900)
        self.settle(window)
        for theme in ("light", "dark"):
            apply_theme(self.app, theme)
            self.app.processEvents()
            window.grab().save(str(evidence_root() / f"today-order-{theme}.png"))
        apply_theme(self.app, "light")


if __name__ == "__main__":
    unittest.main()
