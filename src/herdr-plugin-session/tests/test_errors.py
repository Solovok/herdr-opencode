import unittest

from api import ApiError
from errors import format_error


class ErrorsTest(unittest.TestCase):
    def test_dirty_source(self):
        text = format_error(
            ApiError(
                "Source working tree is dirty; commit or stash changes first: src/a.py",
                409,
            )
        )
        self.assertIn("исходной рабочей копии", text)
        self.assertIn("src/a.py", text)
        self.assertIn("Закоммитьте", text)
        self.assertNotIn("working tree is dirty", text.lower())

    def test_dirty_target(self):
        text = format_error(
            ApiError(
                "Target working tree on desktop is dirty; commit or stash changes first",
                409,
            )
        )
        self.assertIn("на desktop", text)
        self.assertIn("git status", text)

    def test_safe_point(self):
        text = format_error(
            ApiError(
                "Session is not at a safe point: agent is still working; "
                "2 pending permission(s)",
                409,
            )
        )
        self.assertIn("агент ещё работает", text)
        self.assertIn("2 ожидающих разрешений", text)
        self.assertIn("/stop", text)

    def test_target_unreachable_details(self):
        error = ApiError(
            "Herdr helper on desktop is unreachable",
            409,
            {"code": "target_unreachable", "target_machine_id": "desktop"},
        )
        text = format_error(error)
        self.assertIn("desktop недоступна", text)
        self.assertIn("Включите её", text)

    def test_git_alignment_errors(self):
        missing = format_error(
            ApiError(
                "Herdr helper POST /git/sync failed (409): Commit abc123 is not "
                "available on origin. Push it from the source machine and retry.",
                409,
            )
        )
        self.assertIn("не отправлен в origin", missing)
        self.assertIn("git push", missing)

        local = format_error(
            ApiError(
                "Target working tree has local changes not present in commit "
                "abc123: a.txt. Commit or stash them first.",
                409,
            )
        )
        self.assertIn("локальные изменения", local)
        self.assertIn("a.txt", local)

    def test_unknown_stays_readable(self):
        text = format_error(ApiError("Unexpected backend failure", 500))
        self.assertIn("Не удалось выполнить действие", text)
        self.assertIn("Unexpected backend failure", text)
        self.assertIn("Повторите действие", text)


if __name__ == "__main__":
    unittest.main()
