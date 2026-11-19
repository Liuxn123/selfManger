from uuid import uuid4
"""Project task edits use shared SQLite records."""
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QToolButton

from tests import test_plan_modules as fixture
from tests.support import evidence_root
from selfManger.project_workspaces import ProjectWorkspace
from selfManger.runtime import TaskContext
from selfManger.storage import Store
from selfManger.domain import UserError
from selfManger.ui.projects import ProjectDialog
from selfManger.ui import projects
from selfManger.ui.plan_module_widgets import ProjectTaskStatusDialog
from selfManger.ui.theme import setup_theme
from selfManger.ui.task_dialog import UnifiedTaskDialog
from tests.legacy_project_task_fixture import _render
from selfManger.project_details import ProjectDetailReader
from selfManger.project_task_backup import project_task_backup_status, write_project_task_backup


class ProjectTaskInteractionTests(unittest.TestCase):
    setUpClass = classmethod(fixture.PlanModuleTests.setUpClass.__func__)
    setUp = fixture.PlanModuleTests.setUp
    make_window = fixture.PlanModuleTests.make_window
    until_idle = fixture.PlanModuleTests.until_idle
    settle = fixture.PlanModuleTests.settle
    close_window = fixture.PlanModuleTests.close_window

    def seed(self):
        window = self.make_window()
        workspace = ProjectWorkspace(self.root / "workspace")
        workspace.initialize(TaskContext())
        project = workspace.create("交互验证", "仅隔离数据", False, TaskContext())["project_id"]
        item = workspace.project(project)
        for source, filename in (("ai", "TASKS-AI.md"), ("manual", "TASKS-MANUAL.md")):
            path = workspace.path(item["path"] + "/agent/" + filename)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_render(source, []), encoding="utf-8")
        window.store.set_setting("project_workspace", str(workspace.root))
        page = window.project_page
        page.refresh()
        window.navigation.setCurrentRow(window.PROJECT)
        self.settle(window)
        return window, page, workspace, project

    def test_shared_task_dialog_loads_plan_options_from_sqlite(self):
        window, _page, _workspace, _project = self.seed()
        plan = window.planning_page.service.save_plan({"title": "SQLite 中的长期计划"})
        dialog = UnifiedTaskDialog(window)
        index = dialog.goal.findData(plan["id"])
        self.assertGreaterEqual(index, 0)
        self.assertIn("SQLite 中的长期计划", dialog.goal.itemText(index))
        dialog.close()

    def test_shared_task_dialog_discloses_unavailable_project_list(self):
        window, _page, workspace, _project = self.seed()
        window.store.set_setting("project_workspace", str(workspace.root))
        with patch.object(ProjectWorkspace, "registry", side_effect=PermissionError("locked")):
            dialog = UnifiedTaskDialog(window)
        self.assertIn("项目列表加载失败（PermissionError）", dialog.project.toolTip())
        self.assertIn("手动输入项目编号", dialog.project.toolTip())
        dialog.close()

    def select_task(self, page, identity, source="manual"):
        widget = page.task_lists["tasks"]
        for index in range(widget.count()):
            row = widget.item(index)
            if (row.data(Qt.ItemDataRole.UserRole) or {}).get("id") == identity:
                widget.setCurrentItem(row)
                return row
        self.fail("shared task not shown")

    def test_project_detail_survives_linked_task_read_failure(self):
        window, _page, workspace, project = self.seed()
        with patch("selfManger.project_details.ActionCenter.project_tasks",
                   side_effect=sqlite3.DatabaseError("injected query failure")):
            report = ProjectDetailReader(window.store, workspace.root).read(
                project, "active", ("agent/STATUS.md", "agent/TASKS.md", "agent/HANDOFF.md"),
                TaskContext(), record_use=False)

        self.assertEqual(report["linked_tasks"], [])
        self.assertTrue(any("关联行动读取失败（DatabaseError）" in error for error in report["errors"]))
        self.assertNotIn("error", report["documents"][0])

    def test_active_actions_order_status_delete_and_restart(self):
        window, page, workspace, project = self.seed()
        center = window.planning_page.service
        scope = {"project_id": project, "project_root": str(workspace.root)}
        completed = center.save_action({**scope, "title": "已完成", "status": "done"})
        active = center.save_action({**scope, "title": "进行中", "status": "active"})
        page.refresh()
        self.settle(window)
        rows = page.linked_project_tasks({"id": project})
        self.assertEqual([row["id"] for row in rows], [active["id"], completed["id"]])
        self.assertIn("进行中", self.select_task(page, active["id"]).text())
        setup_theme(self.app)
        window.resize(1440, 1000)
        page.documents.setCurrentWidget(page.task_page)
        self.app.processEvents()
        output = evidence_root().parent
        self.assertTrue(page.task_page.grab().save(str(output / "project-tasks.png")))
        def save(dialog):
            dialog.combo.setCurrentIndex(dialog.combo.findData("done"))
            dialog.save.click()
            self.settle(window)
            self.assertEqual(dialog.result(), 1)
            return dialog.result()
        with patch.object(ProjectTaskStatusDialog, "exec", save):
            page.edit_shared_task_status()
        self.assertEqual(window.store.planned_task(active["id"])["status"], "done")
        self.assertIsNone(center.documents.path("action", active["id"]))
        self.select_task(page, active["id"])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.delete_shared_task()
            self.settle(window)
        self.assertIsNone(window.store.planned_task(active["id"]))
        self.assertFalse(window.today_page.open_daily_button.isVisible())
        self.assertEqual(len(center.actions()), 1)
        reopened = Store(window.store.root)
        self.assertIsNone(reopened.planned_task(active["id"]))
        self.assertEqual(reopened.planned_task(completed["id"])["status"], "done")

    def test_project_task_mutations_do_not_write_legacy_documents(self):
        window, page, workspace, project = self.seed()
        task = window.store.add_planned_task({"title": "原AI任务", "source": "ai", "project_id": project,
                                              "project_root": str(workspace.root)}, source_ref="project-doc:fixture:" + uuid4().hex)
        path = workspace.path(workspace.project(project)["path"] + "/agent/TASKS-AI.md")
        path.write_text(_render("ai", [task]), encoding="utf-8")
        original = path.read_bytes()
        page.refresh()
        self.settle(window)
        self.assertEqual(window.store.planned_task(task["id"])["title"], "原AI任务")
        self.select_task(page, task["id"], "ai")
        def complete(dialog):
            dialog.combo.setCurrentIndex(dialog.combo.findData("done"))
            dialog.save.click()
            self.settle(window)
            self.assertEqual(dialog.result(), 1)
            return dialog.result()
        with patch.object(ProjectTaskStatusDialog, "exec", complete):
            page.edit_shared_task_status()
        self.assertEqual(window.store.planned_task(task["id"])["status"], "done")
        self.assertEqual(path.read_bytes(), original)
        backup_path = workspace.path(workspace.project(project)["path"] + "/任务/项目任务.md")
        self.assertIn("原AI任务", backup_path.read_text(encoding="utf-8"))
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")
        self.select_task(page, task["id"], "ai")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.delete_shared_task()
            self.settle(window)
        page.refresh()
        self.settle(window)
        self.assertIsNone(window.store.planned_task(task["id"]))
        self.assertEqual(path.read_bytes(), original)
        self.assertNotIn("原AI任务", backup_path.read_text(encoding="utf-8"))
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")

    def test_sqlite_project_task_backup_is_generated_and_personal_actions_are_excluded(self):
        window, page, workspace, project = self.seed()
        project_root = str(workspace.root)
        project_task = window.store.add_planned_task({
            "title": "SQLite 项目任务", "source": "ai", "project_id": project,
            "project_root": project_root, "status": "planned",
        }, source_ref="project-doc:fixture:" + uuid4().hex)
        personal_action = window.store.add_planned_task({
            "title": "个人每日行动", "source": "manual", "project_id": project,
            "project_root": project_root, "status": "planned",
        })
        before = project_task_backup_status(window.store, workspace, project)
        self.assertEqual(before["state"], "stale")  # SQLite changed after the empty initialization snapshot
        self.assertEqual(before["task_count"], 1)
        page.update_project_task_backup_status(before)
        self.assertFalse(page.project_task_backup_label.isHidden())
        self.assertFalse(page.refresh_project_task_backup_button.isHidden())
        report = write_project_task_backup(window.store, workspace, project)
        self.assertEqual(report["task_count"], 1)
        path = Path(report["path"])
        content = path.read_text(encoding="utf-8")
        self.assertIn("SQLite 项目任务", content)
        self.assertNotIn("个人每日行动", content)
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")

        page._sync_project_task_backup(project)
        self.assertTrue(page.project_task_backup_label.isHidden())
        self.assertTrue(page.refresh_project_task_backup_button.isHidden())
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")
        self.assertIsNotNone(window.store.planned_task(project_task["id"]))
        self.assertIsNotNone(window.store.planned_task(personal_action["id"]))
        content = path.read_text(encoding="utf-8")
        self.assertIn("SQLite 项目任务", content)
        self.assertNotIn("个人每日行动", content)

        path.write_text(content.replace("SQLite 项目任务", "手工改动"), encoding="utf-8")
        with self.assertRaises(UserError):
            write_project_task_backup(window.store, workspace, project)
        conflict = page._sync_project_task_backup(project)
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "conflict")
        self.assertEqual(conflict["state"], "conflict")
        self.assertFalse(page.project_task_backup_label.isHidden())
        self.assertTrue(page.refresh_project_task_backup_button.isHidden())

    def test_retired_split_document_import_is_not_exposed(self):
        window, page, workspace, project = self.seed()
        self.assertFalse(hasattr(page, "import_legacy_project_tasks_button"))
        self.assertFalse(hasattr(page, "import_legacy_project_tasks"))
        self.assertEqual(list(page.task_lists), ["tasks"])

    def test_invalid_document_reports_location_preserves_source_and_other_details(self):
        window, page, workspace, project = self.seed()
        path = workspace.path(workspace.project(project)["path"] + "/agent/TASKS-AI.md")
        invalid = _render("ai", [{"id": "new", "title": "错误类型任务", "source": "ai", "kind": "invalid-kind"}])
        path.write_text(invalid, encoding="utf-8")
        page.refresh()
        self.settle(window)
        self.assertEqual(path.read_text(encoding="utf-8"), invalid)
        from tests.legacy_project_task_fixture import import_legacy_project_task_documents
        with self.assertRaises(UserError) as error:
            import_legacy_project_task_documents(window.store, workspace, project)
        self.assertIn("TASKS-AI.md", str(error.exception))
        self.assertIn("错误类型任务", str(error.exception))
        self.assertIn("invalid-kind", str(error.exception))
        self.assertNotEqual(page.project_name.text(), "读取中…")
        path.write_text(invalid.replace("| invalid-kind |", "| task |"), encoding="utf-8")
        page.refresh()
        self.settle(window)
        from tests.legacy_project_task_fixture import import_legacy_project_task_documents
        import_legacy_project_task_documents(window.store, workspace, project)
        self.assertEqual(window.store.planned_tasks(project_id=project, project_root=str(workspace.root))[0]["title"], "错误类型任务")

    def test_empty_legacy_kind_defaults_but_unknown_kind_remains_an_error(self):
        for value in (None, ""):
            self.assertEqual(Store._validate_planned_task({"title": "旧记录", "kind": value})["kind"], "task")
        with self.assertRaises(UserError):
            Store._validate_planned_task({"title": "无效记录", "kind": "invalid-kind"})

    def test_project_refresh_does_not_reimport_legacy_task_rows(self):
        window, page, workspace, project = self.seed()
        other = workspace.create("另一个项目", "隔离切换", False, TaskContext())["project_id"]
        task = window.store.add_planned_task({"title": "旧AI类型任务", "source": "ai", "project_id": project,
                                              "project_root": str(workspace.root)}, source_ref="project-doc:fixture:" + uuid4().hex)
        path = workspace.path(workspace.project(project)["path"] + "/agent/TASKS-AI.md")
        path.write_text(_render("ai", [task]).replace("| task |", "| AI规划 |"), encoding="utf-8")
        with patch.object(QMessageBox, "warning") as warning:
            page.refresh()
            self.settle(window)
            for identity in (other, project, other, project):
                index = next(i for i, row in enumerate(page.rows) if row["id"] == identity)
                page.table.selectRow(index)
                self.settle(window)
            warning.assert_not_called()
        self.assertEqual(window.store.planned_task(task["id"])["source"], "manual")
        self.assertEqual(window.store.planned_task(task["id"])["kind"], "task")
        self.assertIn("旧AI类型任务", self.select_task(page, task["id"], "ai").text())
        self.assertIn("| AI规划 |", path.read_text(encoding="utf-8"))
        self.assertEqual(window.store.planned_task(task["id"])["title"], "旧AI类型任务")

    def test_repeat_occurrence_can_be_undone_without_changing_start_date(self):
        from datetime import date, timedelta
        window, page, workspace, project = self.seed()
        center = window.planning_page.service
        start = (date.today() - timedelta(days=2)).isoformat()
        task = center.save_action({"title": "每日重复", "project_id": project, "project_root": str(workspace.root),
                                   "due_date": start, "repeat": "daily"})
        center.complete(task["id"], True, date.today().isoformat())
        page.refresh()
        self.settle(window)
        row = self.select_task(page, task["id"]).data(Qt.ItemDataRole.UserRole)
        self.assertTrue(row["done"])
        self.assertEqual(row["due_date"], start)
        def undo(dialog):
            dialog.combo.setCurrentIndex(dialog.combo.findData("planned"))
            dialog.save.click()
            self.settle(window)
            self.assertEqual(dialog.result(), 1)
            return dialog.result()
        with patch.object(ProjectTaskStatusDialog, "exec", undo):
            page.edit_shared_task_status()
        self.assertFalse(center.actions("today")[0]["done"])
        self.assertEqual(window.store.planned_task(task["id"])["due_date"], start)

    def test_status_failure_preserves_dialog_and_cancel_delete_keeps_record(self):
        window, page, workspace, project = self.seed()
        task = window.planning_page.service.save_action({"title": "失败保留", "project_id": project,
                                                        "project_root": str(workspace.root)})
        page.refresh()
        self.settle(window)
        self.select_task(page, task["id"])
        def fail(dialog):
            dialog.combo.setCurrentIndex(dialog.combo.findData("done"))
            dialog.save.click()
            self.settle(window)
            self.assertTrue(dialog.isEnabled())
            self.assertFalse(dialog.error.isHidden())
            self.assertEqual(dialog.combo.currentData(), "done")
            dialog.reject()
            return dialog.result()
        with patch.object(ProjectTaskStatusDialog, "exec", fail), patch("selfManger.action_center.ActionCenter.set_project_task_status", side_effect=UserError("模拟保存失败")):
            page.edit_shared_task_status()
        self.assertEqual(window.store.planned_task(task["id"])["status"], "planned")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            page.delete_shared_task()
        self.assertIsNotNone(window.store.planned_task(task["id"]))

    def test_task_editor_failure_keeps_draft_and_retry_updates_same_identity(self):
        window, page, workspace, project = self.seed()
        task = window.store.add_planned_task({"title": "编辑原文", "source": "ai", "project_id": project,
                                              "project_root": str(workspace.root)}, source_ref="project-doc:fixture:" + uuid4().hex)
        page.refresh()
        self.settle(window)
        self.select_task(page, task["id"], "ai")
        original = window.store.update_planned_task
        calls = []
        def fail_once(*args, **kwargs):
            calls.append(True)
            if len(calls) == 1:
                raise OSError("模拟写入失败")
            return original(*args, **kwargs)
        def edit(dialog):
            dialog.title.setText("保留草稿")
            dialog.confirm()
            self.settle(window)
            self.assertEqual(dialog.title.text(), "保留草稿")
            self.assertTrue(dialog.isEnabled())
            self.assertFalse(dialog.save_error.isHidden())
            self.assertEqual(window.store.planned_task(task["id"])["title"], "编辑原文")
            dialog.confirm()
            self.settle(window)
            self.assertEqual(dialog.result(), 1)
            return dialog.result()
        with patch.object(UnifiedTaskDialog, "exec", edit), patch.object(window.store, "update_planned_task", side_effect=fail_once):
            page.edit_shared_task()
        self.assertEqual(window.store.planned_task(task["id"])["title"], "保留草稿")
        self.assertEqual(len(window.store.planned_tasks()), 1)
        backup = workspace.path(workspace.project(project)["path"] + "/任务/项目任务.md")
        self.assertIn("保留草稿", backup.read_text(encoding="utf-8"))
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")

    def test_stale_task_rows_cannot_mutate_previous_project_after_switch(self):
        window, page, workspace, project = self.seed()
        task = window.store.add_planned_task({"title": "上一项目任务", "source": "ai", "project_id": project,
                                              "project_root": str(workspace.root)}, source_ref="project-doc:fixture:" + uuid4().hex)
        page.refresh()
        self.settle(window)
        self.select_task(page, task["id"], "ai")
        with patch.object(page, "selected", return_value={"id": "another-project", "state": "active"}):
            self.assertIsNone(page.selected_shared_task())
            with patch.object(UnifiedTaskDialog, "exec") as opened, patch.object(window.store, "set_planned_task_status") as saved:
                page.edit_shared_task()
                page.toggle_shared_task(task["id"], True)
                opened.assert_not_called()
                saved.assert_not_called()
        self.assertEqual(window.store.planned_task(task["id"])["status"], "planned")

    def test_new_project_opens_without_warning_and_four_steps_work(self):
        window, page, workspace, project = self.seed()
        with patch.object(QMessageBox, "warning") as warning:
            dialog = ProjectDialog(page)
            dialog.name.setText("测试新项目")
            dialog.folder_name.setText("test-new-project")
            dialog.goal.setPlainText("仅验证，不创建真实项目")
            for _ in range(3):
                dialog.next_step()
            self.assertEqual(dialog.initialization_panel.currentIndex(), 3)
            dialog.confirm()
            self.assertEqual(dialog.result(), 1)
            warning.assert_not_called()
            dialog.deleteLater()

    def test_retired_project_git_scan_is_not_exposed_by_ui(self):
        self.assertFalse(hasattr(projects, "project_git_repositories"))

    def test_task_row_status_button_changes_status(self):
        window, page, workspace, project = self.seed()
        center = window.planning_page.service
        scope = {"project_id": project, "project_root": str(workspace.root)}
        active = center.save_action({**scope, "title": "右侧快捷状态测试", "status": "active"})
        page.refresh()
        self.settle(window)
        row = self.select_task(page, active["id"])
        card = page.task_lists["tasks"].itemWidget(row)
        status_btn = card.findChild(QToolButton, "ProjectTaskItemStatusBtn")
        self.assertIsNotNone(status_btn)
        self.assertEqual(status_btn.text(), "进行中")
        page.set_shared_task_status(active, "done")
        self.settle(window)
        self.assertEqual(window.store.planned_task(active["id"])["status"], "done")


if __name__ == "__main__":
    unittest.main()
