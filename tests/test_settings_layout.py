"""Settings grouping, isolated persistence, and responsive theme coverage."""
import os
import json
import unittest
from tests.support import evidence_root, start_visual_timing, visual
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QFrame, QPushButton, QLineEdit, QMessageBox

from tests import test_ui_optimization as fixture
from selfManger.ui.theme import setup_theme, apply_theme


class SettingsLayoutTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UIOptimizationTests.setUpClass.__func__)
    setUp = fixture.UIOptimizationTests.setUp
    make_window = fixture.UIOptimizationTests.make_window
    until_idle = fixture.UIOptimizationTests.until_idle
    close_window = fixture.UIOptimizationTests.close_window

    def open_settings(self):
        window = self.make_window()
        window.navigation.setCurrentRow(window.SETTINGS)
        timer = getattr(self, "_visual_timer", None)
        if timer:
            timer.run("processEvents", self.app.processEvents)
        else:
            self.app.processEvents()
        return window

    def test_backup_browse_requires_save_and_preserves_existing_archive(self):
        window = self.open_settings()
        old_root = window.service.backup_root()
        old_root.mkdir(parents=True, exist_ok=True)
        original = old_root / "old.amb"
        original.write_bytes(b"existing archive")
        destination = self.root / "new-backups"
        with patch("selfManger.ui.window.QFileDialog.getExistingDirectory", return_value=str(destination)):
            window.change_backup_location()
        self.assertEqual(window.service.backup_root(), old_root)
        self.assertIn("尚未保存", window.settings_backup_feedback.text())
        self.assertNotIn(str(destination), window.settings_backup_status.text())
        window.save_settings()
        self.assertEqual(window.service.backup_root(), destination.resolve())
        self.assertEqual(original.read_bytes(), b"existing archive")
        self.assertFalse(destination.exists())

    def test_legacy_automatic_options_have_no_scheduler_or_settings(self):
        from selfManger.domain import Resource
        from selfManger.ui.dialogs import ResourceDialog
        window = self.open_settings()
        window.store.set_setting("backup_keep", 1)
        resource = Resource("旧配置", "folder", {"path": str(self.root), "automatic_backup": True,
                                                 "backup_interval_hours": 1})
        dialog = ResourceDialog(window, "folder", resource)
        self.assertFalse(hasattr(dialog, "automatic"))
        self.assertFalse(hasattr(window, "backup_keep"))
        self.assertFalse(hasattr(window, "schedule_timer"))
        self.assertFalse(hasattr(window, "run_automatic_backup"))
        self.assertFalse(hasattr(window.service, "automatic_backup"))
        self.assertFalse(hasattr(window.service, "backup_due"))
        self.assertEqual(window.store.setting("backup_keep"), 1)
        dialog.deleteLater()

    def test_original_backup_location_workflow_with_workspace_fixture(self):
        from tests.test_ui_management import ManagementUITests
        self.window = self.open_settings()
        self.store = self.window.store
        ManagementUITests.test_simplified_settings_change_destination_without_moving_existing_backup(self)

    def test_invalid_or_busy_saves_preserve_persisted_settings(self):
        window = self.open_settings()
        old_root = window.service.backup_root()
        window.backup_path.clear()
        with patch("selfManger.ui.window.QMessageBox.warning") as warning:
            window.save_settings()
            warning.assert_called_once()
        window.jobs["fixture"] = (None, None, None)
        try:
            window.backup_path.setText(str(self.root / "pending"))
            with patch("selfManger.ui.window.QMessageBox.information") as feedback:
                window.save_settings()
                self.assertEqual(feedback.call_count, 1)
        finally:
            window.jobs.clear()
        self.assertEqual(window.service.backup_root(), old_root)

    def test_theme_persists_and_password_is_fixed_read_only(self):
        window = self.open_settings()
        index = window.appearance_mode.findData("dark")
        with patch.object(window.service, "set_appearance", wraps=window.service.set_appearance) as save_theme:
            window.appearance_mode.setCurrentIndex(index)
            save_theme.assert_called_once_with("dark")
        self.assertEqual(window.store.setting("appearance"), "dark")
        self.assertEqual(window.common_password_view.echoMode(), QLineEdit.EchoMode.Normal)
        window.settings_tabs.setCurrentIndex(2)
        self.assertTrue(window.common_password_view.isReadOnly())
        self.assertEqual(window.common_password_view.text(), "selfManger")
        self.assertFalse(hasattr(window, "common_password_reveal"))
        self.assertEqual(window.settings_tabs.count(), 3)
        self.assertFalse(hasattr(window, "git_token_status"))
        texts = {button.text() for button in window.settings_page.findChildren(QPushButton)}
        self.assertFalse(texts & {"输入 / 更换密码", "移除已保存口令", "电脑维护与配置迁移…", "设置 / 更换令牌"})

    def test_new_backup_does_not_prompt_for_a_password(self):
        window = self.open_settings()
        resource = window.service.manager_resource()
        with patch.object(window, "password_input", side_effect=AssertionError("unexpected prompt")), \
             patch.object(window, "submit") as submit, patch.object(window.service, "backup") as backup:
            window.perform(resource, "backup")
            submit.call_args.args[2](None)
            backup.assert_called_once_with(resource, None)

    @visual
    def test_all_groups_render_at_two_sizes_and_two_themes(self):
        timer = start_visual_timing(self)
        window = self.open_settings()
        setup_theme(self.app)
        evidence = evidence_root()
        for theme in ("light", "dark"):
            apply_theme(self.app, theme)
            for width, height in ((1440, 960), (960, 720)):
                window.resize(width, height)
                for group in range(window.settings_tabs.count()):
                    window.settings_tabs.setCurrentIndex(group)
                    timer.run("processEvents", self.app.processEvents)
                    self.assertEqual(window.settings_scroll.horizontalScrollBar().maximum(), 0)
                    for widget in window.settings_page.findChildren(QPushButton):
                        if widget.isVisible():
                            self.assertGreater(widget.width(), widget.fontMetrics().horizontalAdvance(widget.text()))
                    for card in window.settings_page.findChildren(QFrame, "SettingsCard"):
                        if card.isVisible():
                            self.assertLessEqual(card.width(), window.settings_scroll.viewport().width())
                    timer.capture(window, evidence / f"settings-{group}-{theme}-{width}.png")
