"""Generated guidance remains usable while project UI becomes simpler."""
import os
import unittest
from tests.support import evidence_root, start_visual_timing, visual
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from tests import test_ui_optimization as fixture
from selfManger.project_prompts import TASK_FORMAT, project_prompt
from tests.legacy_project_task_fixture import _render, import_legacy_project_task_documents
from selfManger.project_workspaces import ProjectWorkspace
from selfManger.runtime import TaskContext
from selfManger.ui.projects import ProjectDialog, ProjectPromptDialog
from selfManger.project_read_models import overview_snapshot
from selfManger.ui.theme import setup_theme, apply_theme


class ProjectSimplificationTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UIOptimizationTests.setUpClass.__func__)
    setUp = fixture.UIOptimizationTests.setUp
    make_window = fixture.UIOptimizationTests.make_window
    until_idle = fixture.UIOptimizationTests.until_idle
    close_window = fixture.UIOptimizationTests.close_window

    def test_generated_prompt_sample_imports_once_with_ai_source(self):
        window = self.make_window()
        workspace = ProjectWorkspace(self.root / "workspace")
        workspace.initialize(TaskContext())
        item = workspace.create("精简样例", "验证流程", False, TaskContext())
        item["id"] = item["project_id"]
        item["name"] = "精简样例"
        directory = Path(item["directory"])
        agents = (directory / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("## Boundaries", agents)
        self.assertIn("project-workflow", agents)
        self.assertTrue((directory / "PLAN.md").is_file())
        self.assertTrue((directory / "PROGRESS.md").is_file())
        self.assertTrue((directory / ".agents/skills/project-workflow/SKILL.md").is_file())
        self.assertFalse((directory / "agent/PROMPTS.md").exists())
        (directory / "agent").mkdir(exist_ok=True)
        ai = directory / "agent/TASKS-AI.md"
        manual = directory / "agent/TASKS-MANUAL.md"
        manual.write_text("# Historical manual task notes\n", encoding="utf-8")
        before = manual.read_bytes()
        ai.write_text("# AI 规划\n" + _render("ai", [{"id": "new", "title": "导入示例", "kind": "task", "status": "planned"}]), encoding="utf-8")
        self.assertEqual(import_legacy_project_task_documents(window.store, workspace, item["id"])["imported"], 1)
        self.assertTrue(import_legacy_project_task_documents(window.store, workspace, item["id"])["already_imported"])
        self.assertEqual(window.store.planned_tasks()[0]["source"], "manual")
        self.assertEqual(before, manual.read_bytes())
        dialog = ProjectPromptDialog(window, item)
        text = project_prompt(item["name"], item["id"], item["directory"])
        self.assertFalse(hasattr(dialog, "mode"))
        self.assertNotIn("新项目初始化", text)
        self.assertEqual(dialog.preview.toPlainText(), text)
        dialog.copy_button.click()
        self.assertEqual(QApplication.clipboard().text(), text)
        dialog.request.setPlainText("验证当前任务\n保留已有记录")
        dialog.references["PROGRESS.md"].setChecked(True)
        dialog.copy_button.click()
        self.assertIn("本轮需求：\n验证当前任务\n保留已有记录", QApplication.clipboard().text())
        self.assertIn("- PROGRESS.md", QApplication.clipboard().text())
        self.assertNotIn("- 任务/项目任务.md", QApplication.clipboard().text())
        dialog.close()

    def test_acceptance_milestones_show_checked_and_block_unverified_rows(self):
        from PySide6.QtWidgets import QCheckBox
        from selfManger.project_read_models import milestone_rows, milestone_snapshot
        window = self.make_window()
        text = ("| 编号 | 阶段成果 | 验收条件 | 目标日期 | 状态 | 验收证据 |\n"
                "|---|---|---|---|---|---|\n"
                "| M-001 | 草案成果 | 检查 | 待定 | 草案 | 无 |\n"
                "| M-002 | 缺少证据 | 检查 | 待定 | 未开始 | 无 |\n"
                "| M-003 | 已验收成果 | 检查 | 待定 | 已验收 | report.json |\n")
        rows = milestone_rows(text)
        overview = window.project_page.overview
        overview.set_data(overview_snapshot("# 状态", "", []),
                          {"directory": str(self.root), "state": "active"}, {}, [], rows, True,
                          milestones_text=text)
        checks = overview.findChildren(QCheckBox, "ProjectMilestoneCheck")
        self.assertEqual(len(checks), 3)
        self.assertEqual([check.isEnabled() for check in checks], [False, False, True])
        self.assertEqual([check.isChecked() for check in checks], [False, False, True])
        self.assertEqual(milestone_snapshot(rows)["done"], 1)

    def test_overview_exposes_empty_task_entry_and_keeps_activity(self):
        window = self.make_window()
        overview = window.project_page.overview
        self.assertFalse(hasattr(overview, "info_card"))
        snapshot = overview_snapshot("# 状态", "## 2026-10-22 — 验证\n真实动态正文", [])
        overview.set_data(snapshot, {"directory": str(self.root), "state": "active"}, {}, [], [])
        self.assertFalse(overview.tasks_card.isHidden())
        self.assertIn("添加任务", overview.task_shortcut.text())
        self.assertGreaterEqual(overview.side_sections.indexOf(overview.activity_card), 0)
        self.assertIn("真实动态正文", " ".join(label.text() for label in overview.findChildren(QLabel)))

    def test_wizard_keeps_custom_rules_without_retired_knowledge_picker(self):
        window = self.make_window()
        dialog = ProjectDialog(window.project_page)
        panel = dialog.initialization_panel
        panel.rules.setPlainText("## 我的规范\n保留这一段")
        self.assertFalse(hasattr(panel, "knowledge_list"))
        panel.setCurrentIndex(1)
        self.assertIn("保留这一段", panel.rules.toPlainText())
        dialog.reject()

    def test_first_step_creates_with_profile_and_default_rules(self):
        window = self.make_window()
        dialog = ProjectDialog(window.project_page)
        dialog.name.setText("Quick Project")
        self.assertEqual(dialog.folder_name.text(), "quick-project")
        dialog.goal.setPlainText("测试默认创建流程")
        panel = dialog.initialization_panel
        panel.project_type.setCurrentText("Python")
        self.assertFalse(dialog.code_hint.isHidden())
        self.assertTrue(panel.tabBar().isHidden())
        panel.rules.setPlainText("高级配置草稿")
        self.assertFalse(dialog.create_button.isHidden())
        dialog.create_button.click()
        self.assertEqual(dialog.result(), 1)
        self.assertEqual(dialog.initialization_selection["project_type"], "Python")
        self.assertEqual(dialog.initialization_selection["skills"], [])
        self.assertNotIn("高级配置草稿", dialog.initialization_selection["rules"])

    @visual
    def test_wizard_prompt_footer_and_overview_previews(self):
        timer = start_visual_timing(self)
        window = self.make_window()
        setup_theme(self.app)
        output = evidence_root()
        workspace = ProjectWorkspace(self.root / "visual-workspace")
        workspace.initialize(TaskContext())
        window.store.set_setting("project_workspace", str(workspace.root))
        with timer.measure("construction"):
            dialog = ProjectDialog(window.project_page)
        dialog.name.setText("示例项目")
        dialog.folder_name.setText("sample-project")
        dialog.goal.setPlainText("交付可验证结果")
        dialog.initialization_panel.project_type.setCurrentText("Python")
        with timer.measure("construction"):
            prompt = ProjectPromptDialog(window, {"name": "示例项目", "id": "P-TEST", "directory": str(self.root)})
        for theme in ("light", "dark"):
            apply_theme(self.app, theme)
            for step in range(4):
                dialog.initialization_panel.setCurrentIndex(step)
                if step == 3:
                    self.assertIn("规划状态为草案", dialog.initialization_panel.confirmation.toPlainText())
                dialog.show()
                timer.run("processEvents", self.app.processEvents)
                timer.capture(dialog, output / f"wizard-{theme}-{step}.png")
            dialog.hide()
            prompt.show()
            timer.run("processEvents", self.app.processEvents)
            timer.capture(prompt, output / f"prompt-{theme}.png")
            prompt.hide()
            window.resize(1024, 760)
            timer.run("processEvents", self.app.processEvents)
            timer.capture(window, output / f"footer-{theme}.png")
            overview = window.project_page.overview
            snapshot = overview_snapshot("# 状态", "## 2026-10-22 — 验证\n项目动态占满右侧，保留真实记录", [])
            overview.set_data(snapshot, {"directory": str(self.root), "state": "active"}, {}, [], [])
            overview.setParent(None)
            overview.resize(1000, 660)
            overview.show()
            self.app.processEvents()
            timer.capture(overview, output / f"overview-{theme}.png")
            overview.hide()
        prompt.close()
        dialog.close()
