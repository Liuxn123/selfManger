from __future__ import annotations

import unittest

from selfManger import project_git
from selfManger.project_git import validate_project_repository_url


class ProjectGitRemoteSafetyTests(unittest.TestCase):
    def test_repository_url_validation_accepts_safe_https_and_ssh(self):
        for value in (
            "https://github.com/example/project.git",
            "ssh://git@github.com/example/project.git",
            "git@github.com:example/project.git",
        ):
            with self.subTest(value=value):
                self.assertTrue(validate_project_repository_url(value))

    def test_repository_url_validation_rejects_insecure_or_credential_bearing_values(self):
        for value in (
            "http://example.com/project.git",
            "git://example.com/project.git",
            "https://user@example.com/project.git",
            "https://user:secret@example.com/project.git",
            "https://example.com/project.git?token=secret",
            "ssh://git@example.com/project.git#fragment",
            "ssh://example.com:bad/project.git",
            "-c core.sshCommand=evil",
            "https://example.com/project.git extra",
        ):
            with self.subTest(value=value):
                self.assertFalse(validate_project_repository_url(value))

    def test_retired_git_scan_and_action_helpers_are_removed(self):
        self.assertFalse(hasattr(project_git, "project_git_repositories"))
        self.assertFalse(hasattr(project_git, "read_project_git_status"))
        self.assertFalse(hasattr(project_git, "run_project_git_action"))


if __name__ == "__main__":
    unittest.main()
