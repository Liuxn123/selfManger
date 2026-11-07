"""New backups use the fixed product password while old archives remain readable."""
import unittest
from pathlib import Path
from unittest.mock import patch

from selfManger import archives
from selfManger.application import ApplicationService, BACKUP_PASSWORD
from selfManger.domain import Resource, UserError
from selfManger.runtime import TaskContext
from selfManger.security import SecretStore
from selfManger.storage import Store
from tests.support import TestDirectory


class FixedBackupPasswordTests(unittest.TestCase):
    def setUp(self):
        temporary = TestDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root / "data")
        with patch.object(SecretStore, "get", side_effect=AssertionError("must not read credentials")):
            self.service = ApplicationService(self.store)
        self.service.set_backup_root(str(self.root / "backups"))
        source = self.root / "source"
        source.mkdir()
        (source / "example.txt").write_text("original data", encoding="utf-8")
        self.resource = Resource("测试资料", "folder", {"path": str(source), "automatic_backup": True})
        self.context = TaskContext()

    def test_manual_archives_use_fixed_password_and_preserve_previous_versions(self):
        with patch.object(self.service.secrets, "get", side_effect=AssertionError("must not read credentials")):
            result = self.service.backup(self.resource, self.context, "ignored-caller-password")
            self.store.set_setting("backup_keep", 1)  # Obsolete policy must not prune manual archives.
            second = self.service.backup(self.resource, self.context)
        for report in (result, second):
            archive = Path(report["archive"])
            self.assertTrue(self.service.verify_backup(archive, BACKUP_PASSWORD, self.context)["valid"])
            with self.assertRaises(UserError):
                self.service.verify_backup(archive, "ignored-caller-password", self.context)
        with self.assertRaises(AttributeError):
            self.service.common_password = "different-password"

    def test_old_archive_password_restores_without_changing_new_password(self):
        old_password = "old-fixture-password"
        report = archives.create_archive(self.resource, self.root / "old-backups", old_password, self.context)
        archive = Path(report["archive"])
        target = self.root / "restored"
        plan = self.service.plan_restore(self.resource, self.context, source=str(archive),
                                         target=str(target), password=old_password)
        self.service.restore(self.resource, plan, self.context, old_password)
        self.assertEqual((target / "example.txt").read_text(encoding="utf-8"), "original data")
        self.assertEqual(self.service.common_password, BACKUP_PASSWORD)


if __name__ == "__main__":
    unittest.main()
