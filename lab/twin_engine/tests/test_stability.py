from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID

from dbpilot_twin.profiles import LAB
from dbpilot_twin.safety import SafetyError, Target
from dbpilot_twin.scientific import runner, stability
from dbpilot_twin.scientific.journal import PackedJournal, RECORD, SPOOL_RECORDS, read_records
from dbpilot_twin.scientific.stability_commit import budget_stop


class ProtocolTests(TestCase):
    def test_warms_each_active_query_even_when_rare(self):
        plan = [[0, 0, 0, 1, 2, 3], [3, 3]]
        warm = stability.warmups(plan, 9)
        self.assertEqual(warm, stability.warmups(plan, 9))
        self.assertEqual(Counter(warm[0]), dict.fromkeys(range(4), 24))
        self.assertEqual(Counter(warm[1]), {3: 24})

    def test_switches_copy_roles_and_starts_equally(self):
        schedule = [stability.roles(i) for i in range(4)]
        self.assertEqual(len(set(schedule)), 4)
        self.assertEqual(sum((order[0] == "b") != swap for swap, order in schedule), 2)

    def test_pilot_only_determines_bounded_confirmation_budget(self):
        blocks = [{"physical_rates": rates} for rates in ((1000, 1500), (700, 100), (450, 1200), (1000, 500))]
        outcome = {"aa": {"one": {"blocks": blocks, "clients": 4}},
                   "calibration_rates": {"cal": {"throughput": 12_000, "clients": 1}}, "journals": {}}
        first = stability.derive_design(outcome)
        self.assertGreater(first["aa"]["one"]["unbounded_approx_blocks"], first["aa"]["one"]["blocks"])
        self.assertEqual(first["aa"]["one"]["blocks"], 12)
        self.assertEqual(first["calibration"]["cal"], 3000)

    def test_excluded_database_and_aw_commit_are_rejected(self):
        for target in (Target.SOURCE, Target.ADVENTUREWORKS, Target.STABILITY_AW_A):
            with self.assertRaises(SafetyError):
                runner.permit(target, "commit")

    def test_commit_continuation_requires_verified_budget_cause(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            path = root/"pair/block.json"
            path.parent.mkdir()
            errors = [{"cancelled_barrier": True, "error_type": "BrokenBarrierError", "error": ""},
                      {"cancelled_barrier": False, "error_type": "TimeoutError", "error": "Oturum bütçesi tükendi."}]
            block = {"arms": {"packed": {"errors": errors}}}
            path.write_text(json.dumps(block), encoding="utf-8")
            manifest = {"pair/block.json": sha256(path.read_bytes()).hexdigest()}
            self.assertTrue(budget_stop(root, {"failure": {"error_type": "SafetyError"}}, manifest))
            errors[1]["error"] = "other failure"
            path.write_text(json.dumps(block), encoding="utf-8")
            with self.assertRaises(SafetyError):
                budget_stop(root, {}, manifest)
            self.assertFalse(budget_stop(root, {}, {"pair/block.json": sha256(path.read_bytes()).hexdigest()}))


class JournalTests(TestCase):
    def test_packed_round_trip_preserves_zero_and_missing_metrics(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "arm.bin"
            with path.open("wb") as stream:
                journal = PackedJournal(stream, 2)
                journal.append(0, 0, {"client_us": 1.234, "rollback_us": 0})
                journal.append(1, 0, {"client_us": 9.12, "begin_us": 7})
                self.assertEqual(stream.tell(), 0)
                journal.flush()
                journal.flush()
            rows = list(read_records(path, [LAB.workloads[0]]))
            self.assertEqual(rows[0][-1], {"client_us": 1.234, "rollback_us": 0})
            self.assertEqual(rows[1][-1], {"client_us": 9.12, "begin_us": 7})
            self.assertEqual(path.stat().st_size, 2 * RECORD.size)

    def test_spool_and_short_write(self):
        stream = BytesIO()
        journal = PackedJournal(stream, SPOOL_RECORDS + 1, spool=True)
        for number in range(SPOOL_RECORDS):
            journal.append(number, 0, {"client_us": 0.1})
        self.assertEqual(stream.tell(), SPOOL_RECORDS * RECORD.size)
        failing = PackedJournal(Mock(write=Mock(return_value=0)), 1)
        failing.append(0, 0, {"client_us": 1})
        with self.assertRaises(OSError):
            failing.flush()

    def test_partial_packed_arm_has_no_throughput_and_retains_completed_records(self):
        @contextmanager
        def session(target):
            yield Mock()

        with TemporaryDirectory() as temporary, patch.object(runner, "require_owner"), patch.object(
            runner, "phase_counters", return_value=dict.fromkeys(runner.PHASE_NAMES, 0)
        ), patch.object(runner, "measured_call", side_effect=[((1,), {"client_us": 100}), OSError("injected")]):
            folder = Path(temporary) / "arm"
            arm = runner.run_arm(Mock(session=session), Target.STABILITY_LAB_A, str(UUID(int=1)), folder, "test",
                                 [[LAB.workloads[0]]], [[0, 0]], "packed", warmup=0, stability=True)
            self.assertFalse(arm["complete"])
            self.assertIsNone(arm["throughput"])
            self.assertEqual((folder / "client-0.bin").stat().st_size, RECORD.size)
