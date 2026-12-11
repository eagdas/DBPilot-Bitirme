from contextlib import contextmanager
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dbpilot_twin.profiles import LAB
from dbpilot_twin.safety import FIXED_WINDOW_TWINS, RELIABILITY_TWINS, SafetyError
from dbpilot_twin.scientific.fixed_window import analyze, roles_for, study_design, usable_pilot
from dbpilot_twin.scientific.journal import read_records
from dbpilot_twin.scientific.runner import PHASE_NAMES, clock_summary, run_arm, validate_fixed_window


class FixedWindowTests(TestCase):
    def test_window_reports_lag_and_drain_independently(self):
        duration = 4_000_000_000
        self.assertTrue(clock_summary(0, duration, [{"start_ns": 1, "end_ns": duration}])["on_time"])
        for start, end in ((100_000_000, duration), (0, duration+100_000_000), (0, duration-1)):
            with self.subTest(start=start, end=end):
                self.assertFalse(clock_summary(0, duration, [{"start_ns": start, "end_ns": end}])["on_time"])

    def test_scope_limits_this_protocol_to_reading_on_new_owned_twins(self):
        recipes = [[LAB.workloads[0]]]
        for target in (LAB.source, RELIABILITY_TWINS[1]):
            with self.assertRaises(SafetyError):
                validate_fixed_window(target, recipes, [[0]], "packed", "rollback", True, 8_000_000_000)
        with self.assertRaises(SafetyError):
            validate_fixed_window(FIXED_WINDOW_TWINS[1], recipes, [[0]], "packed", "commit", True, 8_000_000_000)
        with self.assertRaises(ValueError):
            validate_fixed_window(FIXED_WINDOW_TWINS[1], [[LAB.workloads[1]]], [[0]], "packed", "rollback", True, 8_000_000_000)

    def test_equal_nominal_denominator_excludes_late_completion_from_journal(self):
        class StubLab:
            @contextmanager
            def session(self, _target):
                yield object()

        fake_clock = count(start=0, step=70_000_000)
        recipe = [LAB.workloads[0]]
        with (TemporaryDirectory() as directory,
              patch("dbpilot_twin.scientific.runner.perf_counter_ns", side_effect=lambda: next(fake_clock)),
              patch("dbpilot_twin.scientific.runner.require_owner"),
              patch("dbpilot_twin.scientific.runner.phase_counters", return_value=dict.fromkeys(PHASE_NAMES, 0)),
              patch("dbpilot_twin.scientific.runner.measured_call", return_value=((14, 21), {"client_us": 1}))):
            path = Path(directory)/"arm"
            arm = run_arm(StubLab(), FIXED_WINDOW_TWINS[1], "b9e5d54c-a6ec-40ba-8b8e-f00998cc4295", path, "test",
                          [recipe], [[0]], "packed", stability=True, warmup_plans=[[]], window_ns=1_000_000_000)
            self.assertTrue(arm["complete"], arm["errors"])
            self.assertEqual(arm["wall_seconds"], 1)
            worker = arm["workers"][0]
            self.assertIn("late_completion", worker)
            self.assertEqual(arm["throughput"], worker["done"])
            self.assertEqual(len(list(read_records(path/"client-0.bin", recipe))), worker["done"])

    def test_indexed_overhead_has_its_own_gate_at_candidate_speed(self):
        good, bad = [], []
        for n in range(8):
            rates = {"ref": 100+n/4, "a": 100, "b": 101-n/4, "candidate_ref": 1000+n, "candidate": 1000}
            good.append({"rates": rates, "clock_ok": True})
            bad.append({"rates": {**rates, "candidate": 880}, "clock_ok": True})
        self.assertTrue(analyze(good)["accepted"])
        self.assertTrue(analyze(good, indexed=True)["candidate_overhead_pass"])
        result = analyze(bad, indexed=True)
        self.assertFalse(result["candidate_overhead_pass"])
        self.assertGreater(result["candidate_overhead"]["ci95_pct"][0], 5)
        self.assertFalse(analyze([dict(block, clock_ok=False) for block in good])["accepted"])

    def test_pilot_cannot_accept_and_noisy_pilot_has_bounded_design(self):
        cases = {}
        for clients in (1, 4):
            for seconds in (4, 8):
                cases[f"read{clients}-{seconds}s"] = {"blocks": [
                    {"rates": {"a": 100, "b": rate, "ref": 100}, "clock_ok": True, "elapsed_s": 3*(seconds+1)}
                    for rate in (90, 115)]}
        design = study_design({"cases": cases})
        self.assertEqual(design["cases"]["read1"]["window_s"], 12)
        self.assertLessEqual(design["budget_s"], 2220)
        self.assertFalse(analyze(cases["read1-8s"]["blocks"])["accepted"])

    def test_full_verification_cost_can_extend_time_without_adding_repeats(self):
        cases = {f"read{clients}-{seconds}s": {"blocks": [
                    {"rates": {"a": 100, "b": rate, "ref": 100}, "clock_ok": True, "elapsed_s": 3*(seconds+7)}
                    for rate in (90, 115)]}
                 for clients in (1, 4) for seconds in (4, 8)}
        plan = study_design({"cases": cases})
        self.assertGreater(plan["budget_s"], 1680)
        self.assertLessEqual(plan["budget_s"], 2220)
        self.assertEqual([plan["cases"][name]["blocks"] for name in ("read1", "read4")], [8, 8])

    def test_budget_stop_reuses_complete_pilot_blocks_but_connection_error_cannot(self):
        cases = {f"read{clients}-{seconds}s": {"blocks": [
                    {"rates": {"a": 100, "b": rate, "ref": 100}, "clock_ok": True, "elapsed_s": 3*(seconds+7)}
                    for rate in (98, 101)]}
                 for clients in (1, 4) for seconds in (4, 8)}
        cases["read4-8s"]["blocks"].pop()
        pilot = {"cases": cases, "status": "eksik", "connection_diagnostic": {"force_disconnect": False},
                 "integrity": {target.value: "checksum" for target in (*FIXED_WINDOW_TWINS, LAB.source)},
                 "failure": {"error_type": "TimeoutError", "error": "5B.4 ön kayıtlı süre bütçesi yeni pencereye yetmiyor."}}
        self.assertTrue(usable_pilot(pilot))
        plan = study_design(pilot)
        self.assertEqual(plan["cases"]["read4"]["window_s"], 12)
        self.assertIsNone(plan["cases"]["read4"]["pilot_log_sd_long"])
        pilot["failure"]["error_type"] = "RestoreBlocked"
        self.assertFalse(usable_pilot(pilot))

    def test_indexed_order_puts_each_role_in_every_position(self):
        for position in range(4):
            orders = {roles_for(number, True, 8)[position] for number in range(4)}
            self.assertEqual(orders, {"a", "ref", "candidate", "candidate_ref"})
