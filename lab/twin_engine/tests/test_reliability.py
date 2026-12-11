from collections import Counter
from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, patch

from dbpilot_twin.results import error_info
from dbpilot_twin.safety import RELIABILITY_TWINS, RestoreBlocked, SafetyError, Target
from dbpilot_twin.scientific import reliability
from dbpilot_twin.scientific.reliability_probe import engine_delta, sql_loop
from dbpilot_twin.scientific.runner import permit
from dbpilot_twin.twins import restore_twin


def arm_row(i=0, factor=1):
    wall = {"ref": 2.5, "a": 2.5 + (i % 3)*0.01, "b": 2.51 + (i % 4)*0.01, "server": 2.53}
    wall["a"] *= factor
    wall["b"] *= factor
    return {"throughput": {k: 500/v for k,v in wall.items()}, "wall_s": wall, "end_to_end_s": wall,
            "latency_us": {k: v*400 for k,v in wall.items()}, "elapsed_s": sum(wall.values())+1}


class ReliabilityTests(TestCase):
    def test_fixed_workload_factors_and_balanced_orders(self):
        for clients in (1, 4, 8):
            self.assertEqual(reliability.schedule_for("read", clients, 40, 5), [[0]*40]*clients)
        self.assertTrue(all(Counter(a) == {0: 20, 2: 10, 3: 10} for a in reliability.schedule_for("mixed", 4, 40, 5)))
        self.assertTrue(all(Counter(column) == {"a": 1, "b": 1, "ref": 1, "server": 1} for column in zip(*reliability.ORDERS)))

    def test_gate_requires_equivalence_overhead_and_usable_window(self):
        blocks = [arm_row(i) for i in range(8)]
        self.assertTrue(reliability.analyze(blocks)["accepted"])
        self.assertFalse(reliability.analyze(blocks, short=True)["accepted"])
        self.assertFalse(reliability.analyze(blocks[:4])["accepted"])
        self.assertFalse(reliability.analyze([arm_row(i, 1.15) for i in range(8)])["accepted"])

    def test_plan_keeps_fixed_short_window_and_caps_cost(self):
        pilot = {"cases": {name: {"blocks": [arm_row(i) for i in range(4)]} for name, *_ in reliability.CASES}}
        plan = reliability.design(pilot)
        self.assertLessEqual(plan["budget_s"], reliability.POLICY["study_max_s"])
        self.assertEqual(plan["cases"]["read1-short"]["calls"], 40)
        self.assertTrue(all(row["n"] in (8, 12) for row in plan["cases"].values()))

    def test_plan_probe_never_attributes_missing_or_reset_counts(self):
        key = ("handle", 0, 1, "query", "plan")
        previous = {"plans": [(*key, 10, 50, 20, 80, 0, 0)]}
        current = {"plans": [(*key, 12, 64, 27, 100, 0, 0)]}
        result = engine_delta(previous, current, 2)
        self.assertTrue(result["usable"])
        self.assertEqual(result["counts"]["elapsed_us"], 14)
        self.assertFalse(engine_delta(previous, current, 3)["usable"])
        self.assertFalse(engine_delta(current, previous, 2)["usable"])
        self.assertFalse(engine_delta(previous, {"plans": []}, 2)["usable"])
        self.assertFalse(engine_delta(None, current, 2)["usable"])

    def test_new_targets_allow_only_rollback(self):
        for target in RELIABILITY_TWINS:
            permit(target, "rollback")
            with self.assertRaises(SafetyError):
                permit(target, "commit")
        with self.assertRaises(SafetyError):
            sql_loop(Mock(), Target.SOURCE, "unused", 2)

    @patch("dbpilot_twin.twins.execute")
    @patch("dbpilot_twin.twins.value", return_value=1)
    @patch("dbpilot_twin.twins.preflight", return_value=({}, True))
    @patch("dbpilot_twin.twins.rows", return_value=[(74,"test",921,"connect","login",1,"sleeping")])
    def test_restore_refusal_has_session_metadata_and_does_not_run_ddl(self, _rows, _preflight, _value, execute):
        with self.assertRaises(RestoreBlocked) as error:
            restore_twin(Mock(), Mock(), RELIABILITY_TWINS[1], "owner", "lab.bak", {})
        metadata, = error_info(error.exception)["restore_sessions"]
        self.assertEqual((metadata["session_id"], metadata["client_pid"], metadata["open_transactions"]), (74,921,1))
        self.assertEqual(metadata["connect_time"], "connect")
        execute.assert_not_called()

    @patch("dbpilot_twin.scientific.reliability.sleep")
    @patch("dbpilot_twin.scientific.reliability.restore_sessions", side_effect=[[{"session_id": 54, "status": "dormant"}], []])
    @patch("dbpilot_twin.scientific.reliability.restore_twin", side_effect=RestoreBlocked(RELIABILITY_TWINS[1], [{"session_id": 54}]))
    @patch("dbpilot_twin.scientific.reliability.value", return_value=54)
    @patch("dbpilot_twin.scientific.reliability.require_owner")
    def test_connection_diagnostic_observes_transient_session_without_force(self, _owner, _value, _restore, _sessions, sleep):
        lab = Mock()
        lab.session.return_value = nullcontext(Mock())
        evidence = reliability.verify_restore_block(lab, Mock(), "owner", "lab.bak", {})
        self.assertEqual(evidence["blocked_by"]["session_id"], 54)
        self.assertEqual(evidence["immediately_after_close"][0]["status"], "dormant")
        self.assertEqual(evidence["sessions_after_context_close"], [])
        self.assertFalse(evidence["force_disconnect"])
        sleep.assert_called_once()
