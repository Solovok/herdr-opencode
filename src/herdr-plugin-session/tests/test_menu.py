import unittest

from api import ApiError
from menu import archive_screen, defer_screen, history_screen, status_screen, transfer_screen

SESSION = {
    "id": "sess-import-8b38a0ab36d5",
    "project_id": "proj-1",
    "runtime_session_id": "ses_abc",
    "status": "running",
    "owner_machine_id": "laptop",
    "generation": 3,
    "herdr_pane_id": "w1:p1",
    "working_dir": "/tmp/proj",
}

MACHINES = [
    {"id": "laptop", "name": "Laptop", "runtime_configured": True, "online_status": True},
    {"id": "desktop", "name": "Desktop", "runtime_configured": True, "online_status": False},
]


class FakeUI:
    def __init__(self, *, selects=None, confirms=None):
        self.selects = list(selects or [])
        self.confirms = list(confirms or [])
        self.alerts = []
        self.last_options = []

    def select(self, title, options, hint=""):
        self.last_options = options
        return self.selects.pop(0) if self.selects else None

    def confirm(self, title, message, confirm_label="Да", cancel_label="Нет"):
        return self.confirms.pop(0) if self.confirms else True

    def alert(self, title, message):
        self.alerts.append((title, message))


class FakeApi:
    def __init__(self):
        self.transferred = None
        self.deferred_call = None
        self.archived = False
        self.activated = None

    def deferred(self, session_id):
        raise ApiError("not found", 404, {})

    def transfer(self, session_id, target, request_id):
        raise ApiError(
            "offline",
            409,
            {"code": "target_unreachable", "target_machine_id": target},
        )

    def defer_transfer(self, session_id, target, request_id, **kwargs):
        self.deferred_call = (session_id, target, kwargs)
        return {"deferred_restore": {"auto_restore": True}}

    def archive(self, session_id):
        self.archived = True
        return {"id": session_id}

    def sessions(self, include_archived=False):
        return [
            {
                "id": "sess-old",
                "project_id": "proj-1",
                "owner_machine_id": "laptop",
                "archived_at": "2026-10-31T00:00:00Z",
                "generation": 1,
            }
        ]

    def projects(self):
        return [{"id": "proj-1", "name": "example.com"}]

    def machines(self):
        return MACHINES

    def activate(self, session_id, target, request_id):
        self.activated = (session_id, target)
        return {"id": session_id}


class MenuTest(unittest.TestCase):
    def test_offline_transfer_can_defer(self):
        ui = FakeUI(
            selects=["desktop", "defer"],
            confirms=[True],
        )
        api = FakeApi()
        result = transfer_screen(ui, api, {"auto_restore": True}, SESSION, MACHINES)
        self.assertEqual(result, "close")
        self.assertEqual(api.deferred_call[0], SESSION["id"])
        self.assertEqual(api.deferred_call[1], "desktop")
        self.assertTrue(api.deferred_call[2]["auto_restore"])

    def test_offline_options(self):
        ui = FakeUI(selects=["desktop", "cancel"], confirms=[True])
        api = FakeApi()
        transfer_screen(ui, api, {"auto_restore": True}, SESSION, MACHINES)
        values = [option["value"] for option in ui.last_options]
        self.assertEqual(values, ["archive", "defer", "cancel"])

    def test_archive_needs_two_confirmations(self):
        ui = FakeUI(confirms=[True, False])
        api = FakeApi()
        result = archive_screen(ui, api, SESSION)
        self.assertEqual(result, "stay")
        self.assertFalse(api.archived)

    def test_archive_runs_after_two_confirmations(self):
        ui = FakeUI(confirms=[True, True])
        api = FakeApi()
        result = archive_screen(ui, api, SESSION)
        self.assertEqual(result, "close")
        self.assertTrue(api.archived)

    def test_history_restores_selected_session(self):
        ui = FakeUI(selects=["sess-old", "desktop"], confirms=[True])
        api = FakeApi()
        history_screen(ui, api)
        self.assertEqual(api.activated, ("sess-old", "desktop"))

    def test_status_shows_session(self):
        ui = FakeUI()
        api = FakeApi()
        status_screen(ui, api, SESSION, api.projects(), MACHINES)
        self.assertEqual(len(ui.alerts), 1)
        message = ui.alerts[0][1]
        self.assertIn("example.com", message)
        self.assertIn("Generation: 3", message)


if __name__ == "__main__":
    unittest.main()
