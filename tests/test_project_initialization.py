from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from uuid import uuid4
from unittest.mock import patch

from selfManger.domain import UserError
from selfManger.agent_skills import discover_local_skills
from selfManger.project_initialization import (BUILTIN_TEMPLATES, validate_template,
                                              validate_selection, save_template, load_template, load_rules)
from selfManger.project_workspaces import ProjectWorkspace
from selfManger.runtime import TaskContext
from selfManger.project_skill_copies import prepare_skill_copies, copy_project_skills


class InitializationTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.environ.get("SELFMANGER_TEST_ROOT", tempfile.gettempdir())).resolve()
        self.fixture = self.base / ("selfManger-init-test-" + uuid4().hex)
        self.fixture.mkdir()
        self.workspace = ProjectWorkspace(self.fixture / "workspace")
        self.context = TaskContext()
        self.workspace.initialize(self.context)

    def tearDown(self):
        target = self.fixture.resolve()
        if target.parent != self.base or not target.name.startswith("selfManger-init-test-"):
            raise RuntimeError("Unsafe fixture cleanup target")
        shutil.rmtree(target)

    def test_local_discovery_and_existing_project_skill_install_remove(self):
        home = self.fixture / "home"
        roots = (".codex/skills", ".claude/skills", ".gemini/antigravity/skills")
        for n, root in enumerate(roots):
            folder = home / root / f"skill-{n}"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"skill {n}", encoding="utf-8")
        invalid = home / roots[0] / "not-a-skill"
        invalid.mkdir()
        discovered = discover_local_skills(self.context.cancel, home=home)
        self.assertEqual(discovered["errors"], [])
        self.assertEqual({item["name"] for item in discovered["items"]}, {"skill-0", "skill-1", "skill-2"})
        entry = next(item for item in discovered["items"] if item["name"] == "skill-0")
        created = self.workspace.create("已有项目", "Skills 维护", False, self.context)
        identity, project = created["project_id"], Path(created["directory"])

        with patch.object(Path, "rename", autospec=True, side_effect=OSError("injected install failure")):
            with self.assertRaises(OSError):
                self.workspace.add_project_skill(identity, entry, self.context)
        self.assertEqual({item["relative"] for item in self.workspace.project_skills(identity, self.context)},
                         {".agents/skills/project-workflow", ".claude/skills/project-workflow"})
        installed = self.workspace.add_project_skill(identity, entry, self.context)
        self.assertEqual({item["relative"] for item in installed},
                         {".agents/skills/project-workflow", ".claude/skills/project-workflow",
                          ".agents/skills/skill-0", ".claude/skills/skill-0"})
        with self.assertRaisesRegex(UserError, "同名"):
            self.workspace.add_project_skill(identity, entry, self.context)
        edited = project / ".agents/skills/skill-0/SKILL.md"
        edited.write_text("用户编辑项目副本", encoding="utf-8")
        moved = self.workspace.remove_project_skill(identity, ".agents/skills/skill-0", self.context)
        self.assertEqual((Path(moved["path"]) / "SKILL.md").read_text(encoding="utf-8"), "用户编辑项目副本")
        self.assertEqual({item["relative"] for item in moved["skills"]},
                         {".agents/skills/project-workflow", ".claude/skills/project-workflow",
                          ".claude/skills/skill-0"})
        self.assertEqual((Path(entry["path"]) / "SKILL.md").read_text(encoding="utf-8"), "skill 0")

    def test_creation_preserves_templates_and_copies_complete_skills(self):
        sources = self.fixture / "sources"
        skill = sources / "skill-one"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# existing skill\n", encoding="utf-8")
        (skill / "scripts").mkdir()
        (skill / "scripts/run.py").write_text("print('never executed')\n", encoding="utf-8")
        (skill / "assets").mkdir()
        (skill / "assets/data.bin").write_bytes(bytes(range(256)))
        (skill / "empty").mkdir()
        templates = self.workspace.root / "agent/templates"
        templates.mkdir(exist_ok=True)
        original_rules = "# 自定义基础规则\n不得执行部署。\n"
        (templates / "AGENTS.md").write_text(original_rules, encoding="utf-8")
        template = copy.deepcopy(BUILTIN_TEMPLATES[0])
        template["files"] = {"docs/开发说明.md": "# {{NAME}}\n{{GOAL}}\n{{ID}}\n"}
        selection = {"template": template, "rules": "## 开发规范\n使用现有环境。",
                     "skills": [{"name": "skill-one", "path": str(skill), "agent": "existing-agent"}]}
        result = self.workspace.create("样例项目", "交付可核验结果", False, self.context, "sample", selection)
        project = Path(result["directory"])
        config = json.loads((project / ".selfManger/config.json").read_text(encoding="utf-8"))
        rules = (project / "AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(rules.startswith(original_rules))
        self.assertIn("使用现有环境", rules)
        self.assertEqual(config["project_id"], result["project_id"])
        self.assertEqual(config["skills"][0]["loading"], "project-native")
        self.assertEqual(config["project_type"], "通用项目")
        location = config["skills"][0]["location"]
        self.assertEqual(location["base"], "project")
        copied = project / location["path"]
        self.assertEqual(location["path"], ".agents/skills/skill-one")
        self.assertEqual(config["skills"][0]["storage"], "copy")
        self.assertNotEqual(copied.resolve(), skill.resolve())
        self.assertEqual((copied / "SKILL.md").read_bytes(), (skill / "SKILL.md").read_bytes())
        self.assertEqual((copied / "scripts/run.py").read_bytes(), (skill / "scripts/run.py").read_bytes())
        self.assertEqual((copied / "assets/data.bin").read_bytes(), bytes(range(256)))
        self.assertTrue((copied / "empty").is_dir())
        self.assertEqual((skill / "SKILL.md").read_text(encoding="utf-8"), "# existing skill\n")
        self.assertEqual((templates / "AGENTS.md").read_text(encoding="utf-8"), original_rules)
        self.assertIn(result["project_id"], (project / "docs/开发说明.md").read_text(encoding="utf-8"))
        self.assertFalse((project / ".selfManger/memory.md").exists())
        self.assertFalse((project / ".codex").exists())
        self.assertTrue((project / ".claude/skills/skill-one/SKILL.md").is_file())
        self.assertTrue((project / ".agents/skills/project-workflow/SKILL.md").is_file())
        self.assertTrue((project / "CLAUDE.md").is_file())
        self.assertTrue((project / "PLAN.md").is_file())
        self.assertTrue((project / "PROGRESS.md").is_file())
        self.assertFalse((project / "agent").exists())
        progress = (project / "PROGRESS.md").read_text(encoding="utf-8")
        self.assertIn("skill-one", progress)

    def test_new_project_has_draft_contract_and_single_action_source(self):
        from selfManger.project_prompts import project_prompt
        from selfManger.project_read_models import milestone_rows
        result = self.workspace.create("就绪项目", "交付目标原文", False, self.context)
        directory = Path(result["directory"])
        docs = {name: (directory / name).read_text(encoding="utf-8")
                for name in ("AGENTS.md", "CLAUDE.md", "PLAN.md", "PROGRESS.md")}
        self.assertIn("## Commands", docs["AGENTS.md"])
        self.assertIn("## Architecture", docs["AGENTS.md"])
        self.assertIn("## Boundaries", docs["AGENTS.md"])
        self.assertIn("## Gotchas", docs["AGENTS.md"])
        self.assertIn("交付目标原文", docs["AGENTS.md"])
        self.assertIn("待补", docs["AGENTS.md"])
        self.assertLessEqual(len(docs["AGENTS.md"].splitlines()), 60)
        self.assertIn("@AGENTS.md", docs["CLAUDE.md"])
        self.assertIn("- **当前阶段**：刚创建", docs["PLAN.md"])
        self.assertIn("- **规划状态**：草案", docs["PLAN.md"])
        self.assertIn("T-001", docs["PLAN.md"])
        self.assertEqual(milestone_rows(docs["PLAN.md"]), [])
        self.assertIn("project-workflow", docs["PROGRESS.md"])
        self.assertTrue((directory / ".agents/skills/project-workflow/SKILL.md").is_file())
        self.assertTrue((directory / ".claude/skills/project-workflow/SKILL.md").is_file())
        for name, text in docs.items():
            self.assertNotIn("{{", text, name)
        prompt = project_prompt("就绪项目", result["project_id"], str(directory))
        self.assertIn("AGENTS.md", prompt)
        self.assertIn("PLAN.md", prompt)
        self.assertIn("project-workflow", prompt)
        self.assertLessEqual(len(prompt.splitlines()), 12)

    def test_legacy_workspace_bodies_cannot_replace_new_contract(self):
        templates = self.workspace.root / "agent/templates"
        legacy = {"STATUS.md": "旧状态与下一步", "TASKS.md": "旧空任务",
                  "PROMPTS.md": "新项目初始化", "MILESTONES.md": "旧三列里程碑"}
        for name, text in legacy.items():
            (templates / name).write_text(text, encoding="utf-8")
        result = self.workspace.create("新约定", "使用新管理正文", False, self.context)
        directory = Path(result["directory"])
        self.assertIn("规划状态**：草案", (directory / "PLAN.md").read_text(encoding="utf-8"))
        self.assertIn("T-001", (directory / "PLAN.md").read_text(encoding="utf-8"))
        self.assertFalse((directory / "agent").exists())
        for name, text in legacy.items():
            self.assertEqual((templates / name).read_text(encoding="utf-8"), text)

    def test_acceptance_milestones_and_legacy_status_roundtrip(self):
        from selfManger.project_read_models import milestone_rows, milestone_snapshot
        result = self.workspace.create("验收项目", "核验阶段", False, self.context)
        path = Path(result["directory"]) / "PLAN.md"
        front = path.read_text(encoding="utf-8").split("\n# ", 1)[0] + "\n"
        header = front + "\n| 编号 | 阶段成果 | 验收条件 | 目标日期 | 状态 | 验收证据 |\n|---|---|---|---|---|---|\n"
        draft = header + "| M-001 | 成果 | 检查通过 | 待定 | 草案 | 无 |\n"
        path.write_text(draft, encoding="utf-8")
        row = milestone_rows(draft)[0]
        self.assertEqual(row["name"], "成果")
        self.assertFalse(row["status_editable"])
        with self.assertRaisesRegex(UserError, "草案或缺少验收证据"):
            self.workspace.set_milestone_status(result["project_id"], draft, row["line_number"], row["status_column"], "草案", True, self.context)
        self.assertEqual(path.read_text(encoding="utf-8"), draft)
        ready = draft.replace("草案", "未开始").replace("| 无 |", "| tests/report.json |")
        path.write_text(ready, encoding="utf-8")
        row = milestone_rows(ready)[0]
        self.assertTrue(row["status_editable"])
        updated = self.workspace.set_milestone_status(result["project_id"], ready, row["line_number"], row["status_column"], "未开始", True, self.context)
        self.assertEqual(updated["status"], "已验收")
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text, ready.replace("未开始", "已验收"))
        self.assertEqual(milestone_snapshot(milestone_rows(text))["progress"], 100)
        self.workspace.set_milestone_status(result["project_id"], text, row["line_number"], row["status_column"], "已验收", False, self.context)
        self.assertEqual(path.read_text(encoding="utf-8"), ready)
        legacy = front + "\n| 状态 | 里程碑 | 目标日期 |\n|---|---|---|\n| 待开始 | 旧成果 | 待定 |\n"
        path.write_text(legacy, encoding="utf-8")
        row = milestone_rows(legacy)[0]
        self.assertTrue(row["status_editable"])
        updated = self.workspace.set_milestone_status(result["project_id"], legacy, row["line_number"], 0, "待开始", True, self.context)
        self.assertEqual(updated["status"], "已完成")

    def test_project_profile_is_persisted_in_context_and_config(self):
        result = self.workspace.create("配置样例", "验收配置落盘", False, self.context,
            initialization={"project_type": "Python", "technology_stack": "Python 3.12, PySide6"})
        project = Path(result["directory"])
        config = json.loads((project / ".selfManger/config.json").read_text(encoding="utf-8"))
        agents = (project / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(config["project_type"], "Python")
        self.assertEqual(config["technology_stack"], "Python 3.12, PySide6")
        self.assertIn("Python 3.12, PySide6", agents)
        self.assertTrue((project / "code/src").is_dir())
        self.assertTrue((project / "code/tests").is_dir())
        self.assertTrue((project / "code/scripts").is_dir())
        self.assertFalse((project / "src").exists())
        self.assertIn("code/.venv", agents)
        self.assertTrue((project / "笔记").is_dir())
        self.assertTrue((project / "任务/项目任务.md").is_file())
        self.assertFalse((project / "数据").exists())
        self.assertFalse((project / "agent").exists())

    def test_project_type_profiles_and_vault_scope_are_explicit(self):
        cases = {
            "数据分析": ["数据/原始", "数据/处理", "code/notebooks", "code/src", "报告"],
            "研究/报告": ["研究", "报告", "参考资料"],
            "内容/设计": ["素材", "输出"],
            "通用项目": [],
        }
        for project_type, expected in cases.items():
            with self.subTest(project_type=project_type):
                selection = validate_selection({"project_type": project_type,
                                                "vault_subdirs": ["笔记", "文档"]})
                self.assertEqual(selection["project_directories"], expected)
                self.assertEqual(selection["vault_subdirs"], ["笔记", "文档"])
        with self.assertRaises(UserError):
            validate_selection({"vault_subdirs": ["笔记", "src"]})

    def test_validated_selection_can_be_validated_again_by_project_service(self):
        selection = validate_selection({"project_type": "Python", "vault_subdirs": ["笔记", "任务"]})
        validated_again = validate_selection(selection)
        self.assertEqual(validated_again["project_profile"], "code")
        self.assertEqual(validated_again["project_directories"], ["code/src", "code/tests", "code/scripts"])
        result = self.workspace.create("规范化配置项目", "向服务传递向导配置", False, self.context,
                                       "normalized", selection)
        self.assertTrue((Path(result["directory"]) / "code/src").is_dir())

    def test_code_template_files_follow_the_code_directory(self):
        template = dict(BUILTIN_TEMPLATES[0], files={
            "src/main.py": "print('hello')", "requirements.txt": "example",
            ".gitignore": ".venv/", "文档/说明.md": "说明",
        })
        result = self.workspace.create("代码模板", "检查代码与文档位置", False, self.context,
                                       initialization={"project_type": "Python", "template": template})
        directory = Path(result["directory"])
        self.assertEqual((directory / "code/src/main.py").read_text(encoding="utf-8"), "print('hello')")
        self.assertTrue((directory / "code/requirements.txt").is_file())
        self.assertTrue((directory / "code/.gitignore").is_file())
        self.assertTrue((directory / "文档/说明.md").is_file())
        self.assertFalse((directory / "requirements.txt").exists())

    def test_invalid_template_paths_are_rejected_before_number_reservation(self):
        bad_paths = ["../outside.md", "/absolute.md", "C:/outside.md", "agent/STATUS.md",
                     "AGENTS.md", "README.md", ".selfManger/config.json", ".git/config", ".agents/skills/x", ".claude/skills/x",
                     "nested/.env", "CON.txt", "trailing./file", "a//b", "a/../b", "a/./b"]
        for path in bad_paths:
            with self.subTest(path=path):
                template = dict(BUILTIN_TEMPLATES[0], files={path: "x"})
                with self.assertRaises(UserError):
                    self.workspace.create("invalid", "goal", False, self.context, "invalid", {"template": template})
                self.assertEqual(self.workspace.registry()["issued_ids"], [])
        self.assertEqual(list((self.workspace.root / "projects").iterdir()), [])

    def test_case_collisions_directory_collisions_and_unknown_schema_are_rejected(self):
        for files in ({"docs/A.md": "a", "docs/a.md": "b"}, {"docs": "a", "docs/file.md": "b"}):
            with self.assertRaises(UserError):
                validate_template(dict(BUILTIN_TEMPLATES[0], files=files))
        with self.assertRaises(UserError):
            validate_template(dict(BUILTIN_TEMPLATES[0], post_create="command"))
        with self.assertRaises(UserError):
            validate_template(dict(BUILTIN_TEMPLATES[0], schema_version=2))

    def test_missing_skill_is_rejected_without_consuming_a_project_number(self):
        selection = {"skills": [{"name": "missing", "path": str(self.fixture / "missing")} ]}
        with self.assertRaises(UserError):
            self.workspace.create("missing", "goal", False, self.context, "missing", selection)
        self.assertEqual(self.workspace.registry()["issued_ids"], [])

    def test_duplicate_skill_is_reused_and_knowledge_selection_is_retired(self):
        skill = self.fixture / "skills" / "same"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Existing", encoding="utf-8")
        entry = {"name": "same", "path": str(skill)}
        selection = validate_selection({"skills": [entry, entry]})
        self.assertEqual(len(selection["skills"]), 1)
        with self.assertRaises(UserError):
            validate_selection({"knowledge": [{"name": "retired", "path": str(skill)}]})

    def test_default_creation_and_duplicate_creation_preserve_config(self):
        result = self.workspace.create("default", "goal", False, self.context, "default")
        path = Path(result["directory"]) / ".selfManger/config.json"
        original = path.read_bytes()
        with self.assertRaises(UserError):
            self.workspace.create("default", "goal", False, self.context, "default")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(len(self.workspace.registry()["issued_ids"]), 1)

    def test_only_general_template_is_builtin(self):
        self.assertEqual([t["id"] for t in BUILTIN_TEMPLATES], ["general"])

    def test_template_export_writes_valid_json_and_never_overwrites(self):
        path = self.fixture / "export.json"
        template = dict(BUILTIN_TEMPLATES[0], files={"docs/example.md": "Example"})
        self.assertEqual(save_template(path, template), path)
        self.assertEqual(load_template(path), template)
        original = path.read_bytes()
        with self.assertRaisesRegex(UserError, "已存在"):
            save_template(path, dict(BUILTIN_TEMPLATES[0], name="Changed"))
        self.assertEqual(path.read_bytes(), original)

    def test_load_rules_reads_bounded_utf8_and_validates_text_length(self):
        path = self.fixture / "rules.md"
        path.write_bytes(b"\xef\xbb\xbf## Rules\r\nKeep changes small.\r\n")
        self.assertEqual(load_rules(path), "## Rules\nKeep changes small.\n")
        path.write_bytes(b"x" * 100_001)
        with self.assertRaisesRegex(UserError, "100000 字符"):
            load_rules(path)
        path.write_bytes(b"\xff")
        with self.assertRaisesRegex(UserError, "UTF-8"):
            load_rules(path)
        path.write_bytes(b"x" * 400_001)
        with self.assertRaisesRegex(UserError, "400 KB"):
            load_rules(path)

    def test_same_named_skills_are_rejected_without_number_reservation(self):
        entries = []
        for area in ("one", "two"):
            source = self.fixture / area / "same-name"
            source.mkdir(parents=True)
            (source / "SKILL.md").write_text("# " + area, encoding="utf-8")
            entries.append({"name": area, "path": str(source)})
        with self.assertRaisesRegex(UserError, "同名"):
            self.workspace.create("collision", "goal", False, self.context, "collision", {"skills": entries})
        self.assertEqual(self.workspace.registry()["issued_ids"], [])

    def test_changed_source_and_existing_destination_are_preserved(self):
        source = self.fixture / "skill"
        source.mkdir()
        marker = source / "SKILL.md"
        marker.write_text("original", encoding="utf-8")
        plan = prepare_skill_copies([{"name": "skill", "path": str(source)}], self.context)
        project = self.workspace.root / "projects" / "fixture-project"
        project.mkdir()
        marker.write_text("user changed", encoding="utf-8")
        with self.assertRaisesRegex(UserError, "发生变化"):
            copy_project_skills(plan, self.workspace, project, self.context)
        self.assertFalse((project / ".selfManger").exists())
        plan = prepare_skill_copies([{"name": "skill", "path": str(source)}], self.context)
        destination = project / ".agents/skills/skill"
        destination.mkdir(parents=True)
        (destination / "SKILL.md").write_text("keep existing", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            copy_project_skills(plan, self.workspace, project, self.context)
        self.assertEqual((destination / "SKILL.md").read_text(encoding="utf-8"), "keep existing")
        self.assertEqual(marker.read_text(encoding="utf-8"), "user changed")

    def test_skill_links_are_rejected_before_reservation(self):
        source = self.fixture / "skill"
        source.mkdir()
        (source / "SKILL.md").write_text("skill", encoding="utf-8")
        outside = self.fixture / "outside.txt"
        outside.write_text("must not copy", encoding="utf-8")
        try:
            (source / "linked.txt").symlink_to(outside)
        except OSError:
            self.skipTest("This Windows account cannot create file symlinks")
        with self.assertRaisesRegex(UserError, "链接"):
            self.workspace.create("linked", "goal", False, self.context, "linked", {
                "skills": [{"name": "skill", "path": str(source)}]})
        self.assertEqual(self.workspace.registry()["issued_ids"], [])
        self.assertEqual(outside.read_text(encoding="utf-8"), "must not copy")

    def test_copy_failure_keeps_number_and_does_not_register_partial_project(self):
        source = self.fixture / "skill"
        source.mkdir()
        marker = source / "SKILL.md"
        marker.write_text("keep source", encoding="utf-8")
        with patch("selfManger.project_workspaces.copy_project_skills", side_effect=UserError("copy interrupted")):
            with self.assertRaisesRegex(UserError, "interrupted"):
                self.workspace.create("partial", "goal", False, self.context, "partial", {
                    "skills": [{"name": "skill", "path": str(source)}]})
        registry = self.workspace.registry()
        self.assertEqual(len(registry["issued_ids"]), 1)
        self.assertEqual(registry["projects"], [])
        self.assertEqual(len(list((self.workspace.root / "projects").iterdir())), 1)
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep source")
        with self.assertRaisesRegex(UserError, "未登记项目"):
            self.workspace.create("retry", "goal", False, self.context, "retry")
        self.assertEqual(len(self.workspace.registry()["issued_ids"]), 1)




class WorkspaceDefaultsTests(unittest.TestCase):
    setUp = InitializationTests.setUp
    tearDown = InitializationTests.tearDown

    def test_workspace_defaults_control_future_creation_without_rewriting_existing_projects(self):
        existing = self.workspace.create("已有项目", "保持旧接入范围", True, self.context)
        original_item = dict(self.workspace.project(existing["project_id"]))
        config = self.workspace.root / "agent/templates/project-defaults.json"
        value = json.loads(config.read_text(encoding="utf-8"))
        value.update(initial_state="paused",
                     management_directories=["agent", "任务", "资料"],
                     vault_subdirs=["agent", "资料"])
        config.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        created = self.workspace.create("新配置项目", "使用共享配置", True, self.context)
        self.assertEqual(created["state"], "paused")
        item = self.workspace.project(created["project_id"])
        self.assertEqual(item["vault_subdirs"], ["agent", "资料"])
        self.assertTrue((Path(created["directory"]) / "资料").is_dir())
        self.assertFalse((Path(created["directory"]) / "笔记").exists())
        self.assertEqual(self.workspace.project(existing["project_id"]), original_item)

    def test_invalid_defaults_do_not_reserve_numbers_or_create_directories(self):
        config = self.workspace.root / "agent/templates/project-defaults.json"
        original = json.loads(config.read_text(encoding="utf-8"))
        registry_before = self.workspace.registry_path.read_bytes()
        for values in ({"management_directories": ["agent", "任务", "../outside"]},
                       {"management_directories": ["agent", "任务", "NUL"]},
                       {"vault_subdirs": ["agent", "not-declared"]},
                       {"initial_state": []}):
            with self.subTest(values=values):
                config.write_text(json.dumps({**original, **values}), encoding="utf-8")
                with self.assertRaises(UserError):
                    self.workspace.create("拒绝无效配置", "不产生现场", True, self.context)
                self.assertEqual(self.workspace.registry_path.read_bytes(), registry_before)
                self.assertEqual(list((self.workspace.root / "projects").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
