"""Regression tests for T-166 project management functional closures and bug fixes."""
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QDialogButtonBox, QPushButton

from tests import test_project_task_interactions as project_fixture
from selfManger.action_center import ActionCenter
from selfManger.domain import UserError
from selfManger.project_read_models import delete_milestone_row, milestone_rows
from selfManger.project_task_backup import project_task_backup_status, write_project_task_backup
from selfManger.runtime import TaskContext
from selfManger.ui.help import GuideDialog
from selfManger.ui.projects import DeleteProjectDialog, ProjectInfoDialog, ProjectPromptDialog


class ProjectT166ClosureTests(unittest.TestCase):
    setUpClass = classmethod(project_fixture.ProjectTaskInteractionTests.setUpClass.__func__)
    setUp = project_fixture.ProjectTaskInteractionTests.setUp
    make_window = project_fixture.ProjectTaskInteractionTests.make_window
    until_idle = project_fixture.ProjectTaskInteractionTests.until_idle
    settle = project_fixture.ProjectTaskInteractionTests.settle
    close_window = project_fixture.ProjectTaskInteractionTests.close_window
    seed = project_fixture.ProjectTaskInteractionTests.seed

    def test_delete_milestone_preserves_other_rows_and_checks_conflict(self):
        source = (
            "\ufeff| 编号 | 阶段成果 | 验收条件 | 目标日期 | 状态 | 验收证据 |\r\n"
            "|---|---|---|---|---|---|\r\n"
            "| M-001 | 阶段一 | 条件一 | 2026-12-01 | 未开始 | 无 |\r\n"
            "| M-002 | 阶段二 | 条件二 | 2026-12-15 | 进行中 | 测试 |\r\n"
        )
        rows = milestone_rows(source.removeprefix("\ufeff").replace("\r\n", "\n"))
        updated = delete_milestone_row(source, rows[0]["line_number"])
        self.assertTrue(updated.startswith("\ufeff"))
        self.assertIn("\r\n", updated)
        self.assertNotIn("M-001", updated)
        self.assertIn("M-002", updated)

        window, page, workspace, project = self.seed()
        context = TaskContext()
        path = workspace.path(workspace.project(project)["path"] + "/agent/MILESTONES.md")
        path.write_bytes(source.encode("utf-8"))
        expected = path.read_text(encoding="utf-8").removeprefix("\ufeff").replace("\r\n", "\n")
        workspace.delete_milestone(project, expected, rows[0]["line_number"], context)
        after = path.read_text(encoding="utf-8")
        self.assertNotIn("M-001", after)
        self.assertIn("M-002", after)
        with self.assertRaises(UserError):
            workspace.delete_milestone(project, expected, rows[0]["line_number"], context)

    def test_unschedule_plan_delete_backup_sync_period_actions_and_unlink(self):
        window, page, workspace, project = self.seed()
        center = ActionCenter(window.store)
        today_key = date.today().isoformat()
        plan = center.save_plan({"title": "关联计划", "project_id": project, "project_root": str(workspace.root)})
        task = center.save_project_task({
            "title": "排期项目任务", "project_id": project,
            "project_root": str(workspace.root), "goal_id": plan["id"],
        })
        scheduled = center.schedule_project_task_today(task)
        self.assertEqual(scheduled["due_date"], today_key)
        write_project_task_backup(window.store, workspace, project)
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")

        # Period actions include scheduled project tasks when workbench_projects is supplied.
        scope = {(str(workspace.root), project)}
        period = center.period_actions(date.today(), date.today(), workbench_projects=scope)
        self.assertEqual([row["id"] for row in period], [task["id"]])

        # Deleting the linked plan unlinks goal_id AND refreshes the project task Markdown snapshot.
        center.delete_record("plan", plan["id"])
        self.assertIsNone(window.store.planned_task(task["id"])["goal_id"])
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")

        # Unscheduling clears due_date.
        unscheduled = center.unschedule_project_task(window.store.planned_task(task["id"]))
        self.assertIsNone(unscheduled["due_date"])

        # Unlinking project records clears project_id/project_root without deleting the records.
        other_plan = center.save_plan({"title": "待解绑计划", "project_id": project, "project_root": str(workspace.root)})
        report = center.unlink_project_records(project, str(workspace.root))
        self.assertEqual(report, {"tasks": 1, "plans": 1})
        self.assertIsNone(window.store.planned_task(task["id"])["project_id"])
        self.assertIsNone(next(p for p in center.plans() if p["id"] == other_plan["id"])["project_id"])

    def test_ui_backup_refresh_task_filters_dialogs_and_guide_markdown(self):
        window, page, workspace, project = self.seed()
        center = ActionCenter(window.store)
        today_key = date.today().isoformat()
        t1 = center.save_project_task({
            "title": "进行中任务", "status": "active", "due_date": today_key,
            "project_id": project, "project_root": str(workspace.root),
        })
        t2 = center.save_project_task({
            "title": "未开始任务", "status": "planned",
            "project_id": project, "project_root": str(workspace.root),
        })
        page.refresh()
        self.settle(window)

        # Clicking refresh_project_task_backup no longer crashes on missing resource arg.
        page.refresh_project_task_backup()
        self.settle(window)
        self.assertEqual(project_task_backup_status(window.store, workspace, project)["state"], "current")

        # Task filter & search narrow the displayed list without mutating stored tasks.
        page.task_filter.setCurrentIndex(page.task_filter.findData("active"))
        visible_ids = [
            page.task_lists["tasks"].item(i).data(0x0100)["id"]
            for i in range(page.task_lists["tasks"].count())
            if isinstance(page.task_lists["tasks"].item(i).data(0x0100), dict)
        ]
        self.assertEqual(visible_ids, [t1["id"]])
        page.task_filter.setCurrentIndex(page.task_filter.findData("all"))
        page.task_search.setText("未开始")
        visible_ids = [
            page.task_lists["tasks"].item(i).data(0x0100)["id"]
            for i in range(page.task_lists["tasks"].count())
            if isinstance(page.task_lists["tasks"].item(i).data(0x0100), dict)
        ]
        self.assertEqual(visible_ids, [t2["id"]])
        page.task_search.clear()

        # Context editor dirty detection works.
        self.assertEqual(page.has_unsaved_project_context(), [])
        page.views[3].setPlainText(page.views[3].toPlainText() + "\n新增未保存内容")
        self.assertEqual(page.has_unsaved_project_context(), ["agent/PROJECT.md"])
        self.assertEqual(page.project_context_save_buttons["agent/PROJECT.md"].text(), "保存 *")

        # Prompt dialog includes shortcut buttons.
        prompt_dialog = ProjectPromptDialog(page, page.selected())
        buttons = {btn.text(): btn for btn in prompt_dialog.findChildren(QPushButton)}
        self.assertIn("项目盘点与重规划", buttons)
        self.assertIn("阶段验收", buttons)
        buttons["项目盘点与重规划"].click()
        self.assertIn("项目盘点与重规划", prompt_dialog.request.toPlainText())
        prompt_dialog.deleteLater()

        # ProjectInfoDialog uses Chinese Save/Cancel buttons.
        info_dialog = ProjectInfoDialog(page, {}, "")
        self.assertEqual(info_dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).text(), "保存")
        self.assertEqual(info_dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel).text(), "取消")
        info_dialog.deleteLater()

        # DeleteProjectDialog offers optional unlink checkbox when references exist.
        del_dialog = DeleteProjectDialog(page, page.selected(), (2, 1))
        self.assertFalse(del_dialog.unlink_records.isHidden())
        self.assertFalse(del_dialog.unlink_records.isChecked())
        del_dialog.deleteLater()

        # GuideDialog uses styledMarkdown typography.
        guide = GuideDialog(window)
        self.assertTrue(guide.viewer.property("styledMarkdown"))
        guide.deleteLater()
