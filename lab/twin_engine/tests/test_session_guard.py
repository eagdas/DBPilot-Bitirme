import json
import unittest
from unittest.mock import patch

from dbpilot_twin.safety import SafetyError
from dbpilot_twin.session_guard import SessionGuard, snapshot


TARGET = "DBPilot_5B_AutoClose_Lab"


def session(spid, *, monitor=False, target=True, transactions=0, pid=1234):
    return {
        "observed_utc": "2026-12-11T19:27:25.001Z",
        "session_id": spid, "program_name": "DBPilot" if monitor else "DBPilot-Mixed-Python",
        "client_pid": pid, "login_time_server": "2026-12-11T22:27:24.000",
        "connect_time_server": None, "status": "sleeping", "open_transactions": transactions,
        "dbpilot_monitor": monitor, "in_target": target,
    }


class SessionGuardTests(unittest.TestCase):
    def setUp(self):
        self.records = []
        self.guard = SessionGuard(object(), TARGET, self.records.append)

    @patch("dbpilot_twin.session_guard.rows")
    def test_snapshot_keeps_connectionless_session_and_uses_both_filters(self, select):
        select.return_value = [tuple(session(77, monitor=True, target=False).values())]
        self.assertEqual(snapshot(self.guard.master, TARGET), [session(77, monitor=True, target=False)])
        sql = select.call_args.args[1]
        self.assertIn("OUTER APPLY", sql)
        self.assertIn("s.is_user_process=1 AND (s.program_name=N'DBPilot' OR s.database_id=@target_id)", sql)
        self.assertEqual(select.call_args.args[2], TARGET)

    @patch("dbpilot_twin.session_guard.snapshot")
    def test_detection_is_recorded_without_requerying_transient_sessions(self, detect):
        monitor = session(77, monitor=True, target=False)
        twin = session(78)
        detect.side_effect = [[monitor, twin], []]
        with self.assertRaises(SafetyError):
            self.guard.idle("b03-on1:initial-state:before-fingerprint")
        detect.assert_called_once()
        self.assertEqual(self.records[0]["reasons"], ["dbpilot_monitor", "occupied_twin"])
        self.assertEqual(self.records[0]["sessions"], [monitor, twin])
        self.assertEqual(self.records[0]["phase"], "b03-on1:initial-state:before-fingerprint")

    def test_closing_uses_the_snapshot_that_detected_a_remaining_session(self):
        with self.assertRaises(SafetyError):
            self.guard.idle("run:closing", [session(80, transactions=1)])
        self.assertEqual(self.records[0]["sessions"][0]["open_transactions"], 1)

    @patch("dbpilot_twin.session_guard.snapshot", return_value=[])
    def test_clean_start_and_normal_disconnection_create_no_record(self, _):
        self.guard.idle("preflight")
        self.assertEqual(self.guard.check_workers("disconnect", {(71, "DBPilot-Mixed-Python", 1234)}, ready=False), [])
        self.assertEqual(self.records, [])

    @patch("dbpilot_twin.session_guard.snapshot")
    def test_missing_worker_wrong_pid_open_transaction_and_monitor_still_stop(self, detect):
        workers = {(71, "DBPilot-Mixed-Python", 1234)}
        for observed, reason in (
            ([], "worker_session_mismatch"),
            ([session(71, pid=4321)], "unexpected_twin_session"),
            ([session(71, transactions=1)], "open_transaction"),
            ([session(71), session(82, monitor=True, target=False)], "dbpilot_monitor"),
        ):
            with self.subTest(reason=reason):
                detect.return_value = observed
                with self.assertRaises(SafetyError):
                    self.guard.check_workers("ready", workers, ready=True)
                self.assertIn(reason, self.records[-1]["reasons"])
                self.assertEqual(self.records[-1]["expected_workers"][0]["client_pid"], 1234)
        detect.return_value = [session(71)]
        self.assertEqual(self.guard.check_workers("ready", workers, ready=True), [session(71)])
        with self.assertRaises(SafetyError):
            self.guard.check_workers("ready", workers, ready=True, configuration_ok=False)
        self.assertIn("worker_configuration_mismatch", self.records[-1]["reasons"])

    def test_unwritable_archive_falls_back_to_error_evidence_and_still_stops(self):
        def unwritable(_):
            raise OSError

        guard = SessionGuard(object(), TARGET, unwritable)
        with self.assertRaises(SafetyError) as caught:
            guard.idle("preflight", [session(83)])
        _, prefix, body = str(caught.exception).partition("{")
        payload = json.loads(prefix + body)
        self.assertTrue(payload["archive_write_failed"])
        self.assertEqual(payload["sessions"][0]["session_id"], 83)


if __name__ == "__main__":
    unittest.main()
