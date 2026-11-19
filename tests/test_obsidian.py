from __future__ import annotations

import unittest
from tests.support import TestDirectory
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from selfManger.domain import UserError
from selfManger.obsidian import (index_uri, project_file_shortcuts, project_uri,
                                save_project_file_shortcuts)
from selfManger.project_shortcuts import ProjectShortcuts
from selfManger.project_workspaces import ProjectWorkspace, field, replace_state
from selfManger.runtime import TaskContext


class ObsidianTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TestDirectory()
        self.workspace = ProjectWorkspace(Path(self.temporary.name) / "workspace")
        self.context = TaskContext()
        self.workspace.initialize(self.context)
        (self.workspace.root / "myself/.obsidian").mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def test_uri_preserves_chinese_spaces_reserved_characters_and_lexical_entry(self):
        project = self.workspace.create("中文 # 项目", "联动验证", True, self.context)
        note = self.workspace.create_note(project["project_id"], "说明 # [草稿] &", self.context)
        report = project_uri(self.workspace, project["project_id"], note["relative"])
        params = parse_qs(urlparse(report["uri"]).query)
        entry = self.workspace.project(project["project_id"])["vault_entry"]
        expected = self.workspace.root / entry / note["relative"]
        self.assertEqual(params["path"], [str(expected)])
        self.assertEqual(params["paneType"], ["tab"])
        self.assertNotEqual(str(expected), str(expected.resolve()))
        self.assertEqual(expected.resolve(), Path(note["path"]).resolve())
        self.assertNotIn("#", report["uri"])
        self.assertEqual(field(Path(note["path"]).read_text(encoding="utf-8"), "status"), "draft")

    def test_note_duplicate_traversal_and_archive_are_rejected(self):
        project = self.workspace.create("笔记项目", "验证边界", False, self.context)
        identity = project["project_id"]
        note = self.workspace.create_note(identity, "说明", self.context)
        Path(note["path"]).write_text("用户正文", encoding="utf-8")
        with self.assertRaises(UserError):
            self.workspace.create_note(identity, "说明", self.context)
        self.assertEqual(Path(note["path"]).read_text(encoding="utf-8"), "用户正文")
        for name in ("../outside", "..", "CON", "name:stream"):
            with self.assertRaises(UserError):
                self.workspace.create_note(identity, name, self.context)
        with self.assertRaises(UserError):
            self.workspace.note_document(identity, "笔记/../agent/STATUS.md")
        self.workspace.set_archived(identity, True, self.context)
        with self.assertRaises(UserError):
            self.workspace.create_note(identity, "不能写归档", self.context)

    def test_external_note_edit_is_read_from_original_and_survives_archive(self):
        project = self.workspace.create("联动项目", "同一份文件", True, self.context)
        identity = project["project_id"]
        note = self.workspace.create_note(identity, "实验说明", self.context)
        entry = self.workspace.root / self.workspace.project(identity)["vault_entry"]
        (entry / note["relative"]).write_text("# Obsidian 编辑\n外部新内容", encoding="utf-8")
        self.assertIn("外部新内容", self.workspace.note_document(identity, note["relative"])["text"])
        self.workspace.set_archived(identity, True, self.context)
        self.assertFalse(entry.exists())
        self.assertIn("外部新内容", Path(note["path"]).read_text(encoding="utf-8"))
        with self.assertRaises(UserError):
            project_uri(self.workspace, identity, note["relative"])
        self.workspace.set_archived(identity, False, self.context)
        self.assertIn("外部新内容", Path(note["path"]).read_text(encoding="utf-8"))

    def test_wrong_entry_and_missing_vault_do_not_open_another_project(self):
        project = self.workspace.create("原项目", "入口验证", True, self.context)
        other = self.workspace.create("其他项目", "隔离", False, self.context)
        # Retain the document entry and replace its visible path with a wrong root link.
        entry = self.workspace.root / self.workspace.project(project["project_id"])["vault_entry"]
        entry.rename(entry.with_name("." + entry.name + ".saved"))
        self.workspace._link(self.workspace.project(project["project_id"])["vault_entry"], Path(other["directory"]))
        with self.assertRaisesRegex(UserError, "入口缺失或不是普通目录"):
            project_uri(self.workspace, project["project_id"], "README.md")
        (self.workspace.root / "myself/.obsidian").rmdir()
        with self.assertRaisesRegex(UserError, "知识库打开"):
            index_uri(self.workspace)

    def test_no_entry_policy_is_preserved_and_standalone_vault_can_open(self):
        project = self.workspace.create("无入口", "保持例外", False, self.context)
        before = self.workspace.registry_path.read_bytes()
        with self.assertRaisesRegex(UserError, "没有 Obsidian 入口"):
            project_uri(self.workspace, project["project_id"], "agent/STATUS.md")
        (Path(project["directory"]) / ".obsidian").mkdir()
        report = project_uri(self.workspace, project["project_id"], "agent/STATUS.md")
        self.assertEqual(report["path"], str(Path(project["directory"]) / "agent/STATUS.md"))
        self.assertEqual(self.workspace.registry_path.read_bytes(), before)

    def test_manual_index_text_survives_external_status_refresh(self):
        project = self.workspace.create("状态联动", "索引刷新", False, self.context)
        index = self.workspace.root / "myself/03-项目/项目总览.md"
        index.write_text(index.read_text(encoding="utf-8") + "\n人工导航保留\n", encoding="utf-8")
        status = Path(project["directory"]) / "agent/STATUS.md"
        status.write_text(status.read_text(encoding="utf-8").replace("status: active", "status: paused"), encoding="utf-8")
        self.workspace.refresh_indexes(self.context)
        self.assertIn("| paused |", index.read_text(encoding="utf-8"))
        self.assertIn("人工导航保留", index.read_text(encoding="utf-8"))
        self.assertEqual(parse_qs(urlparse(index_uri(self.workspace, True)["uri"]).query)["path"], [str(index.with_name("归档项目索引.md"))])

    def test_file_shortcuts_survive_archive_and_removal_preserves_originals(self):
        project = self.workspace.create("快捷方式项目", "核对文件链接生命周期", True, self.context)
        identity = project["project_id"]
        source = Path(project["directory"]) / "文档/说明 # [初版].pdf"
        source.write_bytes(b"test original")
        status = Path(project["directory"]) / "agent/STATUS.md"
        report = save_project_file_shortcuts(
            self.workspace, identity, ["README.md", "agent/STATUS.md", "文档/" + source.name], None)
        shortcut = Path(report["path"])
        entry = self.workspace.root / self.workspace.project(identity)["vault_entry"]
        saved = project_file_shortcuts(self.workspace, identity)
        alias = Path(saved["links"]["文档/" + source.name]["path"])
        self.assertTrue(alias.samefile(source))
        self.assertEqual(parse_qs(urlparse(saved["links"]["README.md"]["uri"]).query)["path"],
                         [str(shortcut / "README.md")])
        self.assertIn("README.md", saved["files"])
        self.assertTrue(entry.exists())
        self.workspace.set_archived(identity, True, self.context)
        self.assertFalse(shortcut.exists())
        self.assertFalse(entry.exists())
        self.workspace.set_archived(identity, False, self.context)
        self.assertTrue(entry.exists())
        self.assertTrue(alias.samefile(source))
        self.assertTrue((shortcut / "agent/STATUS.md").samefile(status))
        save_project_file_shortcuts(self.workspace, identity, ["README.md"], saved["original"])
        updated = project_file_shortcuts(self.workspace, identity)
        self.assertEqual(updated["files"], ["README.md"])
        with self.assertRaisesRegex(UserError, "已变化"):
            save_project_file_shortcuts(self.workspace, identity, [], saved["original"])
        save_project_file_shortcuts(self.workspace, identity, [], updated["original"])
        self.assertFalse(shortcut.exists())
        self.assertEqual(source.read_bytes(), b"test original")

    def test_saved_markdown_page_migrates_to_a_native_file_link(self):
        project = self.workspace.create("旧快捷方式", "迁移已有选择", False, self.context)
        identity = project["project_id"]
        item = self.workspace.project(identity)
        shortcuts = ProjectShortcuts(self.workspace, item)
        source = Path(project["directory"]) / "README.md"
        self.workspace.write(shortcuts.legacy_visible, shortcuts._legacy_text(["README.md"], source.parent.as_uri()))
        result = project_file_shortcuts(self.workspace, identity)
        self.assertFalse(shortcuts.legacy_visible.exists())
        self.assertTrue(Path(result["links"]["README.md"]["path"]).samefile(source))

    def test_registered_folders_load_and_selected_folder_links_survive_lifecycle(self):
        project = self.workspace.create("多种快捷方式", "读取现存联接和添加目录", True, self.context)
        identity = project["project_id"]
        project_dir = Path(project["directory"])
        chosen = project_dir / "场景 A" / "资料 [1]"
        chosen.mkdir(parents=True)
        note = chosen / "说明.md"
        note.write_text("先创建", encoding="utf-8")

        report = project_file_shortcuts(self.workspace, identity)
        self.assertEqual({row["name"] for row in report["existing"]}, {"agent/", "笔记/", "任务/", "文档/"})
        entry = self.workspace.root / self.workspace.project(identity)["vault_entry"]
        self.assertTrue(all(Path(row["path"]).parent == entry for row in report["existing"]))

        selection = ["README.md", "场景 A/资料 [1]/", "场景 A/资料 [1]/说明.md"]
        save_project_file_shortcuts(self.workspace, identity, selection, report["original"])
        report = project_file_shortcuts(self.workspace, identity)
        self.assertEqual(set(report["files"]), {"README.md", "场景 A/资料 [1]/"})
        folder = Path(report["links"]["场景 A/资料 [1]/"]["path"])
        self.assertTrue(folder.samefile(chosen))
        (chosen / "后来.md").write_text("实时接入", encoding="utf-8")
        self.assertTrue((folder / "后来.md").samefile(chosen / "后来.md"))

        self.workspace.set_archived(identity, True, self.context)
        self.assertFalse(folder.exists())
        self.workspace.set_archived(identity, False, self.context)
        self.assertTrue(folder.samefile(chosen))
        save_project_file_shortcuts(self.workspace, identity, ["README.md"], report["original"])
        self.assertFalse(folder.exists())
        self.assertTrue(note.is_file())
        self.assertTrue((chosen / "后来.md").is_file())

    def test_legacy_whole_project_directory_link_loads_without_scanning_source(self):
        project = self.workspace.create("整项目联接", "兼容旧入口", False, self.context)
        identity = project["project_id"]
        observed = self.workspace.read(self.workspace.registry_path)
        registry = self.workspace.registry()
        item, = registry["projects"]
        entry = "myself/03-项目/" + Path(item["path"]).name
        item.update(vault_entry=entry, link_policy="junction")
        self.workspace.save_registry(registry, observed)
        self.workspace._link(entry, Path(project["directory"]))
        self.assertEqual(project_file_shortcuts(self.workspace, identity)["existing"],
                         [{"name": "整个项目目录", "path": str(self.workspace.root / entry)}])

    def test_deleting_archived_project_detaches_its_folder_shortcuts(self):
        project = self.workspace.create("项目删除", "清理已归档快捷方式", True, self.context)
        identity = project["project_id"]
        item = self.workspace.project(identity)
        shortcuts = ProjectShortcuts(self.workspace, item)
        save_project_file_shortcuts(self.workspace, identity, ["文档/"], None)
        self.workspace.set_archived(identity, True, self.context)
        self.assertTrue(shortcuts.hidden.is_dir())
        self.assertTrue(self.workspace.delete_project(identity, item["name"], self.context)["deleted"])
        self.assertFalse(shortcuts.has_entry())

    def test_save_repairs_detached_hard_link_and_preserves_independent_version(self):
        project = self.workspace.create("文件更新", "保留独立文件版本", False, self.context)
        identity = project["project_id"]
        source = Path(project["directory"]) / "README.md"
        save_project_file_shortcuts(self.workspace, identity, ["README.md"], None)
        saved = project_file_shortcuts(self.workspace, identity)
        alias = Path(saved["links"]["README.md"]["path"])
        alias.write_text("编辑同一文件", encoding="utf-8")
        self.assertEqual(source.read_text(encoding="utf-8"), "编辑同一文件")
        self.workspace.write(source, "原文件被替换", "编辑同一文件")
        self.assertEqual(project_file_shortcuts(self.workspace, identity)["links"], {})
        repaired = save_project_file_shortcuts(self.workspace, identity, ["README.md"], saved["original"])
        self.assertTrue(alias.samefile(source))
        self.assertEqual((Path(repaired["recovery"]) / "README.md").read_text(encoding="utf-8"), "编辑同一文件")
        self.assertEqual(source.read_text(encoding="utf-8"), "原文件被替换")

    def test_refresh_restores_hidden_entry_after_external_status_change(self):
        project = self.workspace.create("外部恢复", "按真实项目状态修复 Vault 入口", True, self.context)
        identity = project["project_id"]
        item = self.workspace.project(identity)
        entry = self.workspace.root / item["vault_entry"]
        shortcut = Path(save_project_file_shortcuts(self.workspace, identity, ["README.md"], None)["path"])
        self.workspace.set_archived(identity, True, self.context)
        self.assertFalse(entry.exists())
        self.assertFalse(shortcut.exists())
        status = Path(project["directory"]) / "agent/STATUS.md"
        before = self.workspace.read(status)
        self.workspace.write(status, replace_state(before, "active"), before)
        with self.workspace.lock("SyncVaultEntries"):
            report = self.workspace.sync_vault_entries(self.context, only_identity=identity)
        self.assertEqual(report, {"hidden_count": 0, "restored_count": 1, "errors": []})
        self.assertTrue((entry / "agent/STATUS.md").samefile(status))
        self.assertTrue((shortcut / "README.md").samefile(Path(project["directory"]) / "README.md"))
        self.assertIn(identity, (entry.parent / "项目总览.md").read_text(encoding="utf-8"))

    def test_shortcuts_are_restored_if_project_entry_cannot_be_hidden(self):
        project = self.workspace.create("归档回退", "模拟 Vault 入口操作失败", True, self.context)
        identity = project["project_id"]
        report = save_project_file_shortcuts(self.workspace, identity, ["agent/STATUS.md"], None)
        status = Path(project["directory"]) / "agent/STATUS.md"
        previous = status.read_bytes()
        original_set_link = self.workspace._set_vault_entry_link

        def fail_hide(item, directory, present):
            if not present:
                raise UserError("模拟入口被占用")
            original_set_link(item, directory, present)

        with patch.object(self.workspace, "_set_vault_entry_link", side_effect=fail_hide):
            with self.assertRaisesRegex(UserError, "模拟入口被占用"):
                self.workspace.set_archived(identity, True, self.context)
        self.assertTrue((Path(report["path"]) / "agent/STATUS.md").samefile(status))
        self.assertEqual(status.read_bytes(), previous)
        self.assertIn("归档回退", (self.workspace.root / "myself/03-项目/项目总览.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
