from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dbpilot_twin.profiles import LAB
from dbpilot_twin.safety import EXPRESS_PILOT_TWINS, SafetyError
from dbpilot_twin.scenario import store
from dbpilot_twin.scientific.express_pilot import allow_session, file_hash, planned_sessions
from dbpilot_twin.scientific.runner import run_arm, validate_fixed_window


class ExpressPilotTests(TestCase):
    def test_main_windows_and_separate_diagnostics_are_balanced(self):
        plan = planned_sessions()
        self.assertEqual(len(plan), 4)
        for item in plan:
            self.assertCountEqual([block["seconds"] for block in item["main"]], [8, 8, 16, 16])
            self.assertTrue(all(set(block["order"]) == {"ref", "a", "b"} for block in item["main"]))
            self.assertEqual(set(item["diagnostic"]["order"]), {"plain", "observed_a", "observed_b"})

    def test_new_targets_reject_non_window_work_and_four_clients(self):
        target = EXPRESS_PILOT_TWINS[1]
        recipe = [LAB.workloads[0]]
        with self.assertRaises(SafetyError):
            run_arm(None, target, "", Path("unused"), "tag", [recipe], [[0]], "packed")
        with self.assertRaises(SafetyError):
            validate_fixed_window(target, [recipe]*4, [[0]]*4, "packed", "rollback", True, 8_000_000_000)
        validate_fixed_window(target, [recipe], [[0]], "packed", "rollback", True, 8_000_000_000)

    def test_later_session_needs_verified_previous_session_and_gap(self):
        moment = datetime(2026, 12, 11, tzinfo=timezone.utc)
        with TemporaryDirectory() as directory:
            base = Path(directory)
            first, _ = allow_session(base, 1, "plan", now=moment)
            first.mkdir()
            payload = first/"session.json"
            store(payload, {"status": "tamamlandı", "preregistration_sha256": "plan", "finished_utc": moment.isoformat()})
            store(first/"sha256.json", {"session.json": file_hash(payload)})
            with self.assertRaises(SafetyError):
                allow_session(base, 1, "plan", now=moment)
            with self.assertRaises(SafetyError):
                allow_session(base, 2, "plan", now=moment+timedelta(hours=3))
            allowed, _ = allow_session(base, 2, "plan", now=moment+timedelta(hours=4))
            self.assertEqual(allowed.name, "session-02")
            store(payload, {"status": "tamamlandı", "preregistration_sha256": "plan", "finished_utc": "changed"})
            with self.assertRaises(SafetyError):
                allow_session(base, 2, "plan", now=moment+timedelta(hours=4))
