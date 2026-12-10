from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

import pyodbc

from dbpilot_twin.profiles import LAB
from dbpilot_twin.safety import MeasurementError, SafetyError, Target
from dbpilot_twin.scientific import plans, runner, study
from dbpilot_twin.scientific.statistics import effects


class AnalysisTests(unittest.TestCase):
    def test_effects_classify_paired_intervals(self):
        for baseline, offsets, decision in ((100, range(-3, 5), "eşdeğer"), (100, range(8, 16), "kazanım"),
                                             (100, range(-16, -8), "kayıp"), (100, range(-30, 41, 10), "belirsiz")):
            with self.subTest(decision=decision):
                pairs = [(baseline, baseline + effect) for effect in offsets]
                result = effects(pairs, seed=4)
                self.assertEqual(result, effects(pairs, seed=4))
                self.assertEqual(result["blocks"], 8)
                self.assertEqual(result["decision"], decision)
                self.assertGreater(result["sd_pct"], 0)
                self.assertGreater(result["iqr_pct"], 0)
        self.assertEqual(effects([(100, 90)], seed=4, direction="lower")["decision"], "belirsiz")

    def test_refuses_to_infer_from_missing_or_degenerate_values(self):
        self.assertIsNone(effects([], seed=4)["ci95_pct"])
        result = effects([(10, 10)] * 8, seed=4)
        self.assertEqual(result["decision"], "belirsiz")
        self.assertIsNone(result["paired_dz_log_ratio"])
        for invalid in (0, -1, float("nan"), float("inf")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                effects([(invalid, 1)], seed=7)

    def test_tail_threshold_and_repeatable_per_client_workload(self):
        self.assertNotIn("p99", runner.latency(list(range(199))))
        self.assertIn("p99", runner.latency(list(range(200))))
        first = study.plan("read90", 4, 240, 17)
        self.assertEqual(first, study.plan("read90", 4, 240, 17))
        self.assertNotEqual(first, study.plan("read90", 4, 240, 18))
        self.assertTrue(all(sequence.count(2) == sequence.count(3) == 12 for sequence in first))
        with self.assertRaises(ValueError):
            study.plan("mixed", 4, 231, 17)

    def test_plan_analysis_counts_operators_and_records_missing_plan(self):
        xml = ('<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">'
               '<RelOp PhysicalOp="Index Seek"><IndexScan><Object Index="[IX_Order]"/></IndexScan></RelOp>'
               '<RelOp PhysicalOp="Index Seek"/></ShowPlanXML>')
        self.assertEqual(plans.inspect(xml), {"operators": {"Index Seek": 2}, "indexes": ["IX_Order"]})
        self.assertIsNone(plans.inspect(None))
        with self.assertRaises(ValueError):
            plans.inspect("<other/>")


class ArmTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.target = Target.SCIENCE_LAB_BASELINE
        self.owner = str(UUID(int=5))
        self.recipe = LAB.workloads[0]

    def run_simulated_arm(self, **kwargs):
        connection = Mock()

        @contextmanager
        def session(target):
            self.assertIs(target, self.target)
            yield connection

        lab = Mock(session=session)
        with patch.object(runner, "require_owner"), patch.object(
            runner, "phase_counters", return_value=dict.fromkeys(runner.PHASE_NAMES, 0)
        ):
            return runner.run_arm(lab, self.target, self.owner, self.root / "arm", "test", [[self.recipe]],
                                  [[0, 0]], "light", warmup=0, **kwargs)

    def test_source_old_twin_lookalike_and_aw_commit_are_rejected(self):
        for target in (Target.SOURCE, Target.ADVENTUREWORKS, Target.BASELINE, self.target.value):
            with self.subTest(target=target), self.assertRaises(SafetyError):
                runner.permit(target, "rollback")
        with self.assertRaises(SafetyError):
            runner.permit(Target.SCIENCE_AW_BASELINE, "commit")

    def test_faults_keep_partial_raw_and_invalidate_throughput(self):
        for fault in (pyodbc.Error("08S01", "simulated connection drop"), MeasurementError("DMV missing"), KeyboardInterrupt()):
            with self.subTest(fault=type(fault).__name__), TemporaryDirectory() as folder:
                self.root = Path(folder)
                with patch.object(runner, "measured_call", side_effect=[((1,), {"client_us": 100}), fault]):
                    arm = self.run_simulated_arm()
                self.assertFalse(arm["complete"])
                self.assertIsNone(arm["throughput"])
                self.assertEqual(arm["errors"][0]["ordinal"], 1)
                self.assertEqual(len((self.root / "arm/client-0.jsonl").read_text().splitlines()), 1)

    def test_raw_stream_failure_cannot_become_a_valid_run(self):
        opened = Path.open

        def deny_raw(path, *args, **kwargs):
            if path.name.startswith("client-"):
                raise OSError("simulated journal write failure")
            return opened(path, *args, **kwargs)

        with patch.object(Path, "open", deny_raw):
            arm = self.run_simulated_arm()
        self.assertFalse(arm["complete"])
        self.assertEqual(arm["errors"][0]["error_type"], "OSError")

    def test_snapshot_mismatch_is_rejected_before_any_workload(self):
        with patch.object(study, "capture", side_effect=[object(), object()]), self.assertRaises(SafetyError):
            study.verify(Mock(), LAB, object(), None)

    def test_disagreeing_final_snapshot_invalidates_series(self):
        with patch.object(study, "verify", side_effect=[["a", "a"], ["a", "b"]]), patch.object(
            study, "paired_block", return_value={}
        ) as run, patch.object(study, "sleep"), patch.object(study, "store"), self.assertRaises(SafetyError):
            study.run_series(self.root / "series", Mock(), self.owner, LAB, Mock(), [], None, "mixed", 1, 40, "AA")
        self.assertEqual(run.call_count, 8)
        self.assertFalse((self.root / "series/series.json").exists())
