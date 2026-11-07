"""Dashboard shares recurring order and editable plans with the planning page."""
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from selfManger.action_center import ActionCenter
from selfManger.dashboard_reminders import IMPORT_MARKER, import_dashboard_reminders, review_reminders
from selfManger.runtime import TaskContext
from selfManger.storage import Store
from selfManger.ui.theme import setup_theme, apply_theme
from selfManger.ui.today_widgets import ROW_DATA
from tests.support import TestDirectory, evidence_root
from tests import test_plan_modules as fixture


class DashboardReminderTests(unittest.TestCase):
    def setUp(self):
        temporary = TestDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root / "data")
        self.center = ActionCenter(self.store)
        self.service = SimpleNamespace(store=self.store,
            backup_resources=lambda: [SimpleNamespace(name="测试备份")],
            backup_health=lambda *_: {"state": "待校验"}, backup_root=lambda: self.root / "backups")

    def test_existing_database_import_preserves_edits_completion_and_deletion(self):
        # Model an installation that predates the one-time import marker.
        with self.store.connect() as db:
            db.execute("DELETE FROM settings WHERE key=?", (IMPORT_MARKER,))
        store = Store(self.root / "data")
        self.assertFalse(store.setting(IMPORT_MARKER, False))
        import_dashboard_reminders(self.service, TaskContext())
        records = self.store.planned_tasks()
        self.assertEqual(len(records), 3)
        monthly = next(row for row in records if row["title"] == "月度复盘待写")
        backup = next(row for row in records if row["title"] == "资料备份校验")
        edited = {**monthly, "title": "自己安排的复盘", "due_date": (date.today() + timedelta(days=5)).isoformat(),
                  "notes": "保留我的修改"}
        self.center.save_action(edited, monthly["id"])
        self.center.complete(backup["id"], True)
        other = next(row for row in records if row["id"] not in {monthly["id"], backup["id"]})
        self.center.delete_record("action", other["id"])
        import_dashboard_reminders(self.service, TaskContext())
        self.assertEqual(self.store.planned_task(monthly["id"])["notes"], "保留我的修改")
        self.assertEqual(self.store.planned_task(monthly["id"])["due_date"], edited["due_date"])
        self.assertEqual(self.store.planned_task(backup["id"])["status"], "done")
        self.assertEqual(len(self.store.planned_tasks()), 2)
        self.assertEqual(self.service.backup_health(None, None)["state"], "待校验")

    def test_new_database_has_no_legacy_notices_and_import_is_atomic(self):
        import_dashboard_reminders(self.service, TaskContext())
        self.assertEqual(self.store.planned_tasks(), [])
        self.store.set_setting(IMPORT_MARKER, False)
        save_action = ActionCenter.save_action
        def fail_after_write(center, *args):
            save_action(center, *args)
            raise RuntimeError("write failed after inserting an action")
        with patch.object(ActionCenter, "save_action", fail_after_write):
            with self.assertRaises(RuntimeError):
                import_dashboard_reminders(self.service, TaskContext())
        self.assertEqual(self.store.planned_tasks(), [])
        self.assertFalse(self.store.setting(IMPORT_MARKER))
        import_dashboard_reminders(self.service, TaskContext())
        self.assertEqual(len(self.store.planned_tasks()), 3)

    def test_existing_monthly_action_is_reused_and_unreadable_backup_does_not_block(self):
        self.store.set_setting(IMPORT_MARKER, False)
        monthly = next(item for item in review_reminders(self.center, date.today())
                       if item["period_key"].startswith("monthly:"))
        existing = self.center.save_action({"title": "月度复盘待写", "due_date": monthly["day"], "notes": "我的正文"})
        with patch.object(self.service, "backup_health", side_effect=OSError("unavailable")):
            import_dashboard_reminders(self.service, TaskContext())
        self.assertEqual(len(self.store.planned_tasks()), 3)
        self.assertEqual(self.store.planned_task(existing["id"])["notes"], "我的正文")
        backup = next(row for row in self.store.planned_tasks() if row["title"] == "资料备份校验")
        self.assertIn("状态暂不可读", backup["notes"])


class DashboardPlanUiTests(unittest.TestCase):
    setUpClass = classmethod(fixture.PlanModuleTests.setUpClass.__func__)
    setUp = fixture.PlanModuleTests.setUp
    make_window = fixture.PlanModuleTests.make_window
    until_idle = fixture.PlanModuleTests.until_idle
    settle = fixture.PlanModuleTests.settle
    close_window = fixture.PlanModuleTests.close_window

    def test_unfinished_order_and_longterm_editor_refresh(self):
        setup_theme(self.app)
        window = self.make_window()
        page, center = window.today_page, window.planning_page.service
        today = date.today().isoformat()
        ids = [center.save_action({"title": title, "due_date": today, "repeat": "daily"})["id"]
               for title in ("甲周期", "乙周期", "丙周期")]
        center.reorder_recurring(ids[2], ids[1])
        center.complete(ids[0], True, today)
        active = center.save_plan({"title": "六级考试", "notes": "每日复习", "status": "active"})
        center.save_plan({"title": "默认推进中的长期计划"})
        center.save_plan({"title": "已完成计划", "status": "done"})
        center.save_plan({"title": "已归档计划", "status": "archived"})
        page.manual_refresh()
        self.settle(window)
        expected = [row["id"] for row in center.recurring_actions(status="open")]
        def workbench_ids():
            listing = page.group_lists["today"]
            return [listing.item(i).data(ROW_DATA)["planned_task_id"] for i in range(listing.count())]
        self.assertEqual(workbench_ids(), expected)
        self.assertEqual(page.focus.next_title.text(), "丙周期")
        titles = [page.attention.item(i).data(ROW_DATA)["title"] for i in range(page.attention.count())]
        self.assertEqual(set(titles), {"六级考试", "默认推进中的长期计划"})
        item = next(page.attention.item(i) for i in range(page.attention.count())
                    if page.attention.item(i).data(ROW_DATA)["plan_id"] == active["id"])
        page.open_attention(item)
        self.settle(window)
        editor = window.planning_page.editor
        self.assertEqual(editor.record["id"], active["id"])
        editor.title.setText("六级考试复习")
        editor.save.click()
        self.settle(window)
        self.assertIn("六级考试复习", [row["title"] for row in page.attention_rows()])
        window.navigation.setCurrentRow(window.TODAY)
        window.resize(1400, 900)
        self.settle(window)
        for mode in ("light", "dark"):
            apply_theme(self.app, mode)
            self.app.processEvents()
            window.grab().save(str(evidence_root() / f"dashboard-plans-{mode}.png"))
        apply_theme(self.app, "light")

    def test_imported_notices_appear_in_daily_plan_and_use_regular_editor(self):
        window = self.make_window()
        page = window.planning_page
        window.store.set_setting(IMPORT_MARKER, False)
        with patch.object(window.service, "backup_resources", return_value=[]):
            window.navigation.setCurrentRow(window.PLAN)
            page.select_view("today")
            self.settle(window)
        monthly = next(row for row in page.rows if row["title"] == "月度复盘待写")
        self.assertTrue(any(page.list.item(i).text().startswith("月度复盘待写") for i in range(page.list.count())))
        page.open_editor(record=window.store.planned_task(monthly["id"]))
        page.editor.title.setText("修改后的月度复盘")
        page.editor.notes.setPlainText("自己的复盘安排")
        page.editor.save.click()
        self.settle(window)
        self.assertEqual(window.store.planned_task(monthly["id"])["notes"], "自己的复盘安排")
        self.assertEqual(len(window.store.planned_tasks()), 2)


if __name__ == "__main__":
    unittest.main()
