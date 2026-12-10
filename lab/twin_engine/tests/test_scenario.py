from collections import Counter
from contextlib import contextmanager
from io import StringIO
import json
from threading import Barrier
import unittest
from unittest.mock import Mock, patch

from dbpilot_twin.profiles import ADVENTUREWORKS, LAB
from dbpilot_twin.profiles.model import Index
from dbpilot_twin.safety import MeasurementError, SafetyError, Target
from dbpilot_twin.scenario_cases import column_list, covers, grow, workloads
from dbpilot_twin.scenario_dataset import aggregate, attach_observed_estimate
from dbpilot_twin.scenario_run import Journal, RATIOS, SEED, run_side, schedules, summarize_side
from dbpilot_twin.twins import build_index


class ScenarioPlanTests(unittest.TestCase):
    def test_ratio_and_replay_for_all_supported_client_counts(self):
        for clients in (1, 4, 8):
            for scenario, ratio in RATIOS.items():
                with self.subTest(clients=clients, scenario=scenario):
                    plan = schedules(scenario, clients, 20, SEED)
                    self.assertEqual(plan, schedules(scenario, clients, 20, SEED))
                    self.assertNotEqual(plan, schedules(scenario, clients, 20, SEED + 1))
                    for client in plan:
                        sizes = Counter(client)
                        self.assertEqual((sizes[0] + sizes[1], sizes[2], sizes[3]), tuple(pct // 5 for pct in ratio))

    def test_rejects_unknown_scenarios_or_budgets(self):
        for scenario, clients, calls in (("other", 4, 20), ("karma", 2, 20), ("normal", 1, 11)):
            with self.assertRaises(ValueError):
                schedules(scenario, clients, calls, SEED)

    def test_write_ranges_are_disjoint_per_worker(self):
        for profile in (LAB, ADVENTUREWORKS):
            for number in (2, 3):
                operations = [workloads(profile, client)[number] for client in range(8)]
                ranges = []
                for operation in operations:
                    keys = operation.parameters
                    start = keys.get("firstNewOrder", keys.get("firstCustomer", keys.get("firstOrder")))
                    ranges.append(set(range(start, start + operation.expected)))
                self.assertEqual(len(set.union(*ranges)), sum(map(len, ranges)))


class CandidateTests(unittest.TestCase):
    def test_structured_dmv_columns_and_coverage(self):
        index = Index("dbo", "Orders", "IX_Test", column_list("[CustomerId], [OrderDate]"), ("OrderStatus",))
        self.assertTrue(covers(("CustomerId", "OrderDate", "OrderStatus"), (), index))
        self.assertTrue(covers(("CustomerId", "OrderDate"), (), index, clustered=True))
        self.assertFalse(covers(("OrderDate", "CustomerId"), ("OrderStatus",), index))
        self.assertFalse(covers(("CustomerId", "OrderDate"), (), index))
        with self.assertRaises(SafetyError):
            column_list("[CustomerId];")

    def test_growth_refuses_sources_prior_twins_and_wrong_profile(self):
        connection = Mock()
        for target in (Target.SOURCE, Target.ADVENTUREWORKS, Target.BASELINE, Target.CANDIDATE,
                       Target.SCENARIO_AW_BASELINE, Target.SCENARIO_LAB_BASELINE.value):
            with self.subTest(target=target), self.assertRaises(SafetyError):
                grow(connection, target, "owner", LAB)
        connection.cursor.assert_not_called()

    def test_build_index_refuses_non_candidate_targets(self):
        connection = Mock()
        for target in (Target.SOURCE, Target.ADVENTUREWORKS, Target.SCENARIO_LAB_BASELINE, Target.SCENARIO_AW_BASELINE):
            with self.subTest(target=target), self.assertRaises(SafetyError):
                build_index(connection, target, "owner", LAB.index)
        connection.cursor.assert_not_called()


class JournalTests(unittest.TestCase):
    def test_manual_candidate_only_uses_estimate_for_exact_structural_match(self):
        manual = {"index": {"keys": ["OnlineOrderFlag", "OrderDate"], "include": ["TotalDue"]},
                  "origin": "el_ile", "estimated_impact_pct": None}
        row = {"features_before": {"database": "AdventureWorks2022", "candidate": manual}}
        discovery = {"adventureworks": {"suggestions": [
            [["OnlineOrderFlag", "OrderDate"], [], 3, 99],
            [["OnlineOrderFlag", "OrderDate"], ["TotalDue"], 3, 91.38],
        ]}}
        updated = attach_observed_estimate(row, discovery)["features_before"]["candidate"]
        self.assertEqual(updated["estimated_impact_pct"], 91.38)
        self.assertEqual(updated["origin"], "el_ile")
        self.assertIsNone(manual["estimated_impact_pct"])

    def test_repeat_and_failure_share_one_condition_without_adding_failure_label(self):
        def evidence(name, status, gain=None):
            data = {"id": name, "condition_id": "same", "features_before": {"clients": 4}, "status": status,
                    "errors": []}
            if gain is not None:
                data.update(outcomes_after={"improvement_pct": {"tum": {"client_elapsed_us": {"median": gain}}},
                                            "throughput_change_pct": -10}, sides={})
            return data

        rows = aggregate([evidence("a", "tamamlandı", 10), evidence("b", "tamamlandı", 30), evidence("c", "altyapı_hatası")])
        self.assertEqual(len(rows), 1)
        outcome = rows[0]["outcome_after"]
        self.assertEqual((outcome["completed_attempts"], outcome["total_attempts"], outcome["median_latency_gain_pct"]), (2, 3, 20))
        self.assertEqual((outcome["label"], outcome["throughput_label"], outcome["has_performance_loss"]),
                         ("kazanım", "performans_kaybı", True))
        self.assertNotIn("outcomes_after", rows[0]["attempts"][2])

    @patch("dbpilot_twin.scenario_run.require_owner")
    @patch("dbpilot_twin.scenario_run.lock_waits", return_value={})
    @patch("dbpilot_twin.scenario_run.sample")
    def test_concurrent_failures_are_written_and_not_scored(self, sample, _waits, _owner):
        started = Barrier(4, timeout=3)

        def fail(*args):
            started.wait()
            raise MeasurementError("Sayaç bulunamadı")

        class Lab:
            @contextmanager
            def session(self, target):
                yield object()

        sample.side_effect = fail
        file = StringIO()
        journal = Journal(file)
        target = Target.SCENARIO_LAB_BASELINE
        stats = run_side(Lab(), target, "owner", "test", ("olcum",), [workloads(LAB, n) for n in range(4)],
                         [[0] for _ in range(4)], journal)
        recorded = [json.loads(line) for line in file.getvalue().splitlines()]
        self.assertEqual(len(stats), 4)
        self.assertEqual(sum(row.get("status") == "ölçüm_hatası" for row in recorded), 4)
        self.assertEqual(summarize_side(journal.records, target, stats)["operations_succeeded"], 0)


if __name__ == "__main__":
    unittest.main()
