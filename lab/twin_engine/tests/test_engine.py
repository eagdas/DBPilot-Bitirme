from contextlib import contextmanager
import csv
from dataclasses import replace
import json
import locale
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from dbpilot_twin.adventureworks_setup import restore as restore_adventureworks
from dbpilot_twin.benchmark import WORKLOADS, ordered_targets, run_workloads
from dbpilot_twin.profiles import ADVENTUREWORKS, LAB
from dbpilot_twin.results import METRICS, error_info, save, summarize
from dbpilot_twin.safety import Lab, MeasurementError, SafetyError, Target, lab_file, require_owner, validate_identity
from dbpilot_twin.twins import create_candidate_index, restore_twin, snapshot


class TargetTests(unittest.TestCase):
    def test_wrong_address_is_rejected_before_connecting(self):
        connector = Mock()
        with self.assertRaises(SafetyError):
            Lab(connector, server=r"lpc:.\SQLEXPRESS")
        connector.assert_not_called()

    def test_arbitrary_database_is_rejected_before_connecting(self):
        connector = Mock()
        with self.assertRaises(SafetyError), Lab(connector).session("other_db"):
            self.fail("İzin verilmemiş bağlantı açıldı")
        connector.assert_not_called()

    @patch("dbpilot_twin.safety.socket.gethostname", return_value="LABPC")
    def test_server_identity_is_checked(self, _hostname):
        identity = ["LABPC", "DBPILOTLAB", Target.SOURCE.value, "Shared memory", 16]
        validate_identity(identity, Target.SOURCE)
        for column, wrong in enumerate(("OTHERPC", "SQLEXPRESS", "other_db", "TCP", 15)):
            with self.subTest(column=column), self.assertRaises(SafetyError):
                edited = identity.copy()
                edited[column] = wrong
                validate_identity(edited, Target.SOURCE)

    def test_index_is_refused_outside_candidate(self):
        connection = Mock()
        for target in (Target.MASTER, Target.SOURCE, Target.BASELINE, Target.CANDIDATE.value):
            with self.subTest(target=target), self.assertRaises(SafetyError):
                create_candidate_index(connection, target, "c7755cf1-b004-4dbd-99cf-3ed28fe6aa57")
        connection.cursor.assert_not_called()

    def test_index_is_refused_on_cross_profile_targets(self):
        connection = Mock()
        for profile, target in (
            (ADVENTUREWORKS, Target.ADVENTUREWORKS), (ADVENTUREWORKS, Target.AW_BASELINE),
            (ADVENTUREWORKS, Target.CANDIDATE), (LAB, Target.AW_CANDIDATE),
            (replace(LAB, twins=(Target.CANDIDATE, Target.BASELINE)), Target.BASELINE),
        ):
            with self.subTest(profile=profile.name, target=target), self.assertRaises(SafetyError):
                create_candidate_index(connection, target, "owner", profile)
        connection.cursor.assert_not_called()

    def test_snapshot_rejects_wrong_profile_before_access(self):
        connection = Mock()
        with self.assertRaises(SafetyError):
            snapshot(connection, Target.ADVENTUREWORKS, LAB)
        connection.cursor.assert_not_called()

    @patch("dbpilot_twin.adventureworks_setup.value", return_value=43)
    @patch("dbpilot_twin.adventureworks_setup.require_context")
    @patch("dbpilot_twin.adventureworks_setup.execute")
    def test_adventureworks_restore_never_replaces_existing_source(self, execute, _context, _value):
        backup = Mock()
        with self.assertRaises(SafetyError):
            restore_adventureworks(backup, Mock())
        execute.assert_not_called()
        backup.open.assert_not_called()

    @patch("dbpilot_twin.safety.value", return_value="unrelated-owner")
    def test_wrong_owner_prevents_writes(self, _value):
        with self.assertRaises(SafetyError):
            require_owner(Mock(), Target.CANDIDATE, "c7755cf1-b004-4dbd-99cf-3ed28fe6aa57")

    @patch("dbpilot_twin.twins.execute")
    @patch("dbpilot_twin.twins.preflight", side_effect=SafetyError("sahiplik doğrulanmadı"))
    def test_failed_preflight_prevents_restore(self, _preflight, restore):
        with self.assertRaises(SafetyError):
            restore_twin(Mock(), Mock(), Target.BASELINE, "owner", "lab.bak", {})
        restore.assert_not_called()

    @patch("dbpilot_twin.twins.execute")
    @patch("dbpilot_twin.twins.value", return_value=1)
    @patch("dbpilot_twin.twins.preflight", return_value=({}, True))
    def test_open_twin_session_prevents_restore(self, _preflight, _sessions, restore):
        with self.assertRaises(SafetyError):
            restore_twin(Mock(), Mock(), Target.CANDIDATE, "owner", "lab.bak", {})
        restore.assert_not_called()

    def test_backup_file_stays_in_lab_directory(self):
        lab_dir = r"C:\SQL\MSSQL16.DBPILOTLAB\MSSQL\Backup"
        self.assertEqual(lab_file(lab_dir, "twin.bak"), lab_dir + r"\twin.bak")
        for directory, name in ((r"C:\SQL\MSSQL16.SQLEXPRESS", "twin.bak"), (lab_dir, r"..\twin.bak")):
            with self.subTest(directory=directory, name=name), self.assertRaises(SafetyError):
                lab_file(directory, name)


def record(target, number, *, pair=1, measured=True, status="geçti"):
    return {
        "workload": WORKLOADS[0].name, "kind": "okuma", "target": target.value,
        "pair": pair, "position": 1, "measured": measured, "status": status,
        **{metric: number for metric in METRICS},
    }


class ResultsTests(unittest.TestCase):
    def test_comparison_supports_adventureworks_pairs_across_workloads(self):
        baseline, candidate = ADVENTUREWORKS.twins
        records = []
        for workload in ADVENTUREWORKS.workloads:
            for target, cost in ((baseline, 4), (candidate, 2)):
                records.append({**record(target, cost), "workload": workload.name})
        summary = summarize(records, ADVENTUREWORKS.twins)
        self.assertEqual(tuple(summary), tuple(workload.name for workload in ADVENTUREWORKS.workloads))
        self.assertTrue(all(metrics["cpu_us"]["improvement_pct"]["median"] == 50 for metrics in summary.values()))

    def test_only_complete_measured_pairs_are_summarized(self):
        baseline, candidate = Target.BASELINE, Target.CANDIDATE
        rows = [record(baseline, 4), record(candidate, 2), record(baseline, 50, pair=2),
                record(candidate, 1, pair=2, status="altyapı_hatası"),
                record(baseline, 100, measured=False), record(candidate, 100, measured=False)]
        metric = summarize(rows)[WORKLOADS[0].name]["cpu_us"]
        self.assertEqual(metric["baseline"], {"n": 1, "mean": 4, "median": 4, "p95": 4})
        self.assertEqual(metric["improvement_pct"], {"mean": 50, "median": 50, "p95": 50})

    def test_turkish_locale_preserves_machine_readable_numbers(self):
        previous = locale.setlocale(locale.LC_NUMERIC)
        try:
            locale.setlocale(locale.LC_NUMERIC, "tr-TR")
            self.assertEqual(locale.localeconv()["decimal_point"], ",")
            with TemporaryDirectory() as tmp:
                path = Path(tmp)
                workload = WORKLOADS[0]
                result = {
                    "experiment_id": "test", "index": {"name": "test"},
                    "workloads": {workload.name: {"parameters": {"price": 1.5}}},
                    "samples": [record(Target.BASELINE, 1.5), record(Target.CANDIDATE, 1.0)],
                }
                save(path, result)
                parsed = json.loads((path / "results.json").read_text(encoding="utf-8"))
                self.assertEqual(parsed["samples"][0]["cpu_us"], 1.5)
                with (path / "samples.csv").open(encoding="utf-8", newline="") as file:
                    sample = next(csv.DictReader(file))
                self.assertEqual(sample["cpu_us"], "1.5")
                self.assertEqual(json.loads(sample["parameters"])["price"], 1.5)
        finally:
            locale.setlocale(locale.LC_NUMERIC, previous)

    def test_infrastructure_timeout_is_distinct_from_invalid_measurement(self):
        timeout = error_info(RuntimeError("HYT00", "timed out"))
        self.assertEqual(timeout["status"], "altyapı_hatası")
        self.assertTrue(timeout["timeout"])
        self.assertTrue(error_info(RuntimeError("42000", "Lock request time out period exceeded. (1222)"))["timeout"])
        self.assertEqual(error_info(MeasurementError("unexpected result"))["status"], "ölçüm_hatası")

    @patch("dbpilot_twin.benchmark.sample", return_value={metric: 1 for metric in METRICS})
    def test_alternating_order_and_separate_warmups(self, _sample):
        class TestLab:
            @contextmanager
            def session(self, target):
                yield target

        records = []
        run_workloads(TestLab(), "owner", "test", 2, 1, records)
        self.assertEqual(len(records), 18)
        self.assertEqual([row["measured"] for row in records[:6]], [False, False, True, True, True, True])
        self.assertEqual(tuple(row["target"] for row in records[2:4]), ordered_targets(1))
        self.assertEqual(tuple(row["target"] for row in records[4:6]), ordered_targets(2))


if __name__ == "__main__":
    unittest.main()
