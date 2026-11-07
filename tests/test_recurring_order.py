"""Series ordering survives filters, check-ins, edits and application reloads."""
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent

from selfManger.action_center import ActionCenter
from selfManger.domain import UserError
from selfManger.storage import Store
from selfManger.ui.recurring_list import MIME_TYPE, RecurringDragHandle
from selfManger.ui.theme import setup_theme
from tests.support import TestDirectory, cleanup_ui_test, evidence_root
from tests import test_action_center as fixture


def create_series(center, title):
    return center.save_action({"title": title, "due_date": date.today().isoformat(), "repeat": "daily"})["id"]


class RecurringOrderTests(unittest.TestCase):
    def setUp(self):
        temporary = TestDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.center = ActionCenter(Store(self.root / "data"))
        self.ids = [create_series(self.center, title) for title in ("A shared", "B hidden", "C shared")]

    def test_reload_date_checkin_edit_and_new_series(self):
        a, b, c = self.ids
        self.center.reorder_recurring(c, a)
        self.center.complete(c, True, date.today().isoformat())
        self.center.save_action({"title": "Renamed", "due_date": date.today().isoformat(), "repeat": "daily"}, c)
        center = ActionCenter(Store(self.root / "data"))
        for day in (date.today(), date.today() + timedelta(days=1)):
            self.assertEqual([row["id"] for row in center.recurring_actions(day=day)], [c, a, b])
        self.assertTrue(center.recurring_actions(day=date.today())[0]["done"])
        self.assertEqual([row["id"] for row in center.recurring_actions(status="open")], [a, b])
        self.assertEqual([row["id"] for row in center.recurring_actions(status="done")], [c])
        new = create_series(center, "0 new")
        self.assertEqual(center.recurring_order(), [c, a, b, new])

    def test_filtered_move_keeps_hidden_series_and_rejects_stale_drop(self):
        a, b, c = self.ids
        self.assertEqual([row["id"] for row in self.center.recurring_actions(query="shared")], [a, c])
        self.center.reorder_recurring(c, a)
        self.assertEqual(self.center.recurring_order(), [c, a, b])
        self.center.reorder_recurring(c, b, True)
        self.assertEqual(self.center.recurring_order(), [a, b, c])
        with self.assertRaises(UserError):
            self.center.reorder_recurring("missing", a)
        self.assertEqual(self.center.recurring_order(), [a, b, c])
        self.center.save_action({"title": "No repeat", "due_date": date.today().isoformat()}, b)
        self.assertEqual(self.center.recurring_order(), [a, c])
        self.assertEqual(len(self.center.actions("today")), 3)
        self.center.delete_record("action", c)
        self.assertEqual(self.center.recurring_order(), [a])


class RecurringOrderUiTests(unittest.TestCase):
    setUpClass = classmethod(fixture.ActionPageTests.setUpClass.__func__)
    setUp = fixture.ActionPageTests.setUp
    make_window = fixture.ActionPageTests.make_window
    until_idle = fixture.ActionPageTests.until_idle
    settle = fixture.ActionPageTests.settle

    def close_window(self, window):
        cleanup_ui_test(self, self.app)

    def test_handle_drop_persists_and_checkin_stays_in_place(self):
        setup_theme(self.app)
        window = self.make_window()
        window.navigation.setCurrentRow(window.PLAN)
        self.settle(window)
        page = window.planning_page
        a, b = [create_series(page.service, title) for title in ("甲计划", "乙计划")]
        page.select_view("recurring")
        self.settle(window)
        handles = page.list.findChildren(RecurringDragHandle)
        self.assertEqual(len(handles), 2)
        handle = next(h for h in handles if h.identity == b)
        with patch("selfManger.ui.recurring_list.QDrag") as drag:
            handle.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(1, 1),
                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            handle.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(40, 1),
                Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            drag.return_value.exec.assert_called_once()
            mime = drag.return_value.setMimeData.call_args.args[0]
        self.assertEqual(bytes(mime.data(MIME_TYPE)).decode(), b)
        item = next(page.list.item(i) for i in range(page.list.count())
                    if (page.list.item(i).data(Qt.ItemDataRole.UserRole) or {}).get("id") == a)
        event = Mock()
        event.source.return_value = handle
        event.mimeData.return_value = mime
        event.position.return_value = QPointF(40, page.list.visualItemRect(item).top() + 3)
        self.assertTrue(page.list.accepts(event))
        page.list.dragMoveEvent(event)
        self.assertIsNotNone(page.list.drop_line)
        page.list.dropEvent(event)
        self.settle(window)
        self.assertEqual(page.service.recurring_order(), [b, a])
        def visible_ids():
            return [(page.list.item(i).data(Qt.ItemDataRole.UserRole) or {}).get("id")
                    for i in range(page.list.count()) if page.list.item(i).data(Qt.ItemDataRole.UserRole)]
        self.assertEqual(visible_ids(), [b, a])
        item = page.list.item(1)
        item.setCheckState(Qt.CheckState.Checked)
        self.settle(window)
        self.assertEqual(visible_ids(), [b, a])
        page.set_day(date.today() + timedelta(days=1))
        self.settle(window)
        self.assertEqual(visible_ids(), [b, a])
        page.list.grab().save(str(evidence_root() / "recurring-order.png"))
        page.grab().save(str(evidence_root() / "recurring-page.png"))
        page.select_view("today")
        self.settle(window)
        self.assertFalse(page.list.reordering_enabled)


if __name__ == "__main__":
    unittest.main()
