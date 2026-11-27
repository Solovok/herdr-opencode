import unittest

from format import (
    deferred_label,
    format_date,
    machine_name,
    project_name,
    short_id,
    status_label,
)


class FormatTest(unittest.TestCase):
    def test_status_labels(self):
        self.assertEqual(status_label("waiting_permission"), "ждёт разрешения")
        self.assertEqual(status_label(None), "—")
        self.assertEqual(status_label("custom"), "custom")

    def test_short_id(self):
        self.assertEqual(short_id("sess-import-8b38a0ab36d5"), "ab36d5")
        self.assertEqual(short_id(None), "—")

    def test_names(self):
        projects = [{"id": "proj-1", "name": "example.com"}]
        machines = [{"id": "desktop", "name": "Desktop"}]
        self.assertEqual(project_name(projects, "proj-1"), "example.com")
        self.assertEqual(project_name(projects, "missing"), "missing")
        self.assertEqual(machine_name(machines, "desktop"), "Desktop")
        self.assertEqual(machine_name(machines, None), "—")

    def test_date(self):
        self.assertEqual(format_date("2026-10-31T12:30:00+03:00"), "31.10.2026 12:30")
        self.assertEqual(format_date(None), "—")

    def test_deferred(self):
        self.assertEqual(deferred_label(None), "нет")
        self.assertIn(
            "pending · авто, попыток: 2",
            deferred_label({"state": "pending", "attempts": 2, "auto_restore": True}),
        )
        self.assertIn(
            "failed · вручную",
            deferred_label({"state": "failed", "attempts": 1, "auto_restore": False}),
        )


if __name__ == "__main__":
    unittest.main()
