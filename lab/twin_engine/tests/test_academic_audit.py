from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import json
import unittest
from unittest.mock import Mock, patch

from dbpilot_twin.audit_overhead import read_only_operation
from dbpilot_twin.benchmark import execution_delta
from dbpilot_twin.profiles import LAB
from dbpilot_twin.results import error_info, save
from dbpilot_twin.safety import MeasurementError, SafetyError, Target
from dbpilot_twin.scenario import run_experiment
from dbpilot_twin.scenario_dataset import aggregate


class CounterIntegrityTests(unittest.TestCase):
    def test_accepts_one_increment_next_to_an_unchanged_plan(self):
        first = (4, 15, 3, 2, 0, 1)
        second = (2, 10, 2, 1, 0, 0)
        self.assertEqual(execution_delta({"a": (3,), "b": second}, {"a": first, "b": second}, LAB.workloads[0], {}), first)

    def test_rejects_multiple_increments_a_counter_reset_and_no_plan(self):
        workload = LAB.workloads[0]
        for other in (None, (1,), (2,)):
            if other is None:
                before, after = {}, {}
            else:
                before, after = {"a": (4,), "b": (0,) if other == (2,) else (3,)}, {"a": (5,), "b": other}
            with self.subTest(other=other), self.assertRaises(MeasurementError):
                execution_delta(before, after, workload, {})

    def test_missing_counter_keeps_client_result_in_json_and_csv(self):
        workload = LAB.workloads[0]
        observed = {"result": (14, 21), "client_elapsed_us": 123.5}
        with self.assertRaises(MeasurementError) as caught:
            execution_delta({}, {}, workload, observed)
        error = error_info(caught.exception)
        self.assertEqual(error["partial_observation"], {**observed, "counter_deltas": []})
        record = {"experiment_id": "test", "index": {"name": "test"},
                  "workloads": {workload.name: {"parameters": {}}},
                  "samples": [{"workload": workload.name, "measured": True, **error}]}
        with TemporaryDirectory() as folder:
            path = Path(folder)
            save(path, record)
            with (path / "samples.csv").open(encoding="utf-8", newline="") as file:
                row = next(csv.DictReader(file))
            self.assertEqual(json.loads(row["partial_observation"])["result"], [14, 21])
            parsed = json.loads((path / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(parsed["samples"][0]["partial_observation"]["client_elapsed_us"], 123.5)
            self.assertFalse(parsed["summary"])


class AuditSafetyTests(unittest.TestCase):
    def test_calibration_cannot_execute_a_write(self):
        connection = Mock()
        for mode in ("yalin", "dmv"):
            with self.subTest(mode=mode), self.assertRaises(SafetyError):
                read_only_operation(mode, connection, Target.SCENARIO_LAB_BASELINE, "owner", "test", LAB.workloads[1], True)
        connection.cursor.assert_not_called()

    @patch("dbpilot_twin.scenario.compare", return_value={"outcome": "kazanım"})
    @patch("dbpilot_twin.scenario.summarize_side", return_value={"operations_succeeded": 20})
    @patch("dbpilot_twin.scenario.run_side", return_value=[])
    @patch("dbpilot_twin.scenario.monitor_sessions", return_value=0)
    @patch("dbpilot_twin.scenario.verify_pair", side_effect=[{"hash": "initial"}, SafetyError("Bitiş doğrulaması başarısız")])
    def test_failed_final_verification_cannot_publish_an_outcome(self, *_mocks):
        group = {"features_before": {"database": "DBPilot_Lab", "volume": "base", "data_digest": "initial"},
                 "index_cost": {}, "setup_seconds": 0}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "failed-verify"
            result = run_experiment(path, Mock(), Mock(), "owner", LAB, LAB.index, Mock(), [LAB.workloads],
                                    group, "normal", 1, 20, 1)
            self.assertEqual(result["status"], "güvenlik_engeli")
            self.assertNotIn("outcomes_after", result)
            self.assertTrue((path / "samples.jsonl").is_file())

    def test_duplicate_run_id_does_not_create_an_extra_attempt(self):
        first = {"id": "same", "condition_id": "case", "features_before": {}, "status": "altyapı_hatası"}
        with self.assertRaises(ValueError):
            aggregate([first, dict(first)])


if __name__ == "__main__":
    unittest.main()
