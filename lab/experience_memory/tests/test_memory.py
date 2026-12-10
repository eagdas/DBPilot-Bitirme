from dataclasses import replace
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from dbpilot_memory.model import Attempt, Candidate, Evidence, FINAL, Metric, SCIENTIFIC_POLICY, SCIENTIFIC_ROLLBACK
from dbpilot_memory.sources import LEGACY_LAB, MIXED, candidate_from, collect, legacy, paired
from dbpilot_memory.store import add_policy, import_records, open_memory, search
from dbpilot_memory.views import export, quality, split_evidence, training_rows


def trial(id_="a" * 32, *, protocol=MIXED, condition="case", status=FINAL, gain=10):
    candidate = Candidate("DBPilot_Lab", "dbo", "Orders", ("CustomerId", "OrderDate"), ())
    design = {"volume": "base", "workload": "okuma", "clients": 4, "transaction_mode": "rollback",
              "ratio_unit": "sorgu_çağrısı", "operation_ratios_pct": {"okuma": 90, "ekleme": 5, "guncelleme": 5},
              "table_counts": {"Orders": 60000}}
    before = {"candidate_name": "IX_Test", "candidate_origin": "el_ile", "estimated_impact_pct": None,
              "baseline_read_probes": [{"client_elapsed_us": 9999}], "non_feature": "forbidden"}
    error = ({"status": status, "sqlstate": "HYT00", "timeout": True},) if status != FINAL else ()
    return Attempt(id_, protocol, condition, candidate, design, before, status, status, {"label": "hidden"},
                   {"index_cost_ms": 999}, (Metric("tum", "client_elapsed_us", "median", 100, 100 - gain, 20, 20),
                                             Metric("tum", "physical_reads", "median", 0, 0)),
                   error, (Evidence("source/results.json", "a" * 64),))


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "memory.sqlite3"

    def test_import_keeps_repeats_and_separates_protocols(self):
        attempts = [trial(), trial("b" * 32, gain=30), trial("c" * 32, protocol=LEGACY_LAB)]
        with open_memory(self.path, write=True) as db:
            self.assertEqual(import_records(db, attempts, [])["inserted_experiments"], 3)
            self.assertEqual(import_records(db, attempts, [])["replayed_experiments"], 3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM conditions").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], 1)
            rows = search(db, protocol=MIXED, database="DBPilot_Lab", volume="base", key_columns=["CustomerId", "OrderDate"],
                          workload="okuma", clients=4)
            self.assertEqual(len(rows), 2)
            self.assertFalse(search(db, key_columns=["OrderDate", "CustomerId"]))
            result, = training_rows(db, MIXED, "v1-5pct")
            self.assertEqual(result[2]["metrics"]["tum/client_elapsed_us/median"],
                             {"gain_pct": 20, "label": "kazanım", "attempt_support": 2})

    def test_conflicting_experiment_rolls_back_entire_import(self):
        with open_memory(self.path, write=True) as db:
            import_records(db, [trial()], [])
            with self.assertRaises(ValueError):
                import_records(db, [trial("b" * 32), trial(gain=30)], [])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM experiments").fetchone()[0], 1)
            changed_condition = replace(trial("b" * 32), condition={**trial().condition, "clients": 8})
            with self.assertRaises(ValueError):
                import_records(db, [changed_condition], [])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM experiments").fetchone()[0], 1)

    def test_failure_and_zero_baseline_never_get_performance_labels(self):
        with open_memory(self.path, write=True) as db:
            import_records(db, [trial(), trial("b" * 32, condition="timeout", status="altyapı_hatası", gain=-90)], [])
            labels = db.execute("SELECT experiment_id,metric,label FROM labels").fetchall()
            self.assertEqual([tuple(row) for row in labels], [("a" * 32, "client_elapsed_us", "kazanım")])
            self.assertEqual(db.execute("SELECT sqlstate,timeout FROM failures").fetchone()[:], ("HYT00", 1))
            self.assertEqual(len(list(training_rows(db, MIXED, "v1-5pct"))), 1)
            failed, = search(db, status="altyapı_hatası", with_details=True)
            self.assertEqual(failed["failures"][0]["sqlstate"], "HYT00")
            self.assertFalse(failed["labels"])

    def test_scientific_arms_remain_queryable_but_do_not_create_labels_or_training_rows(self):
        scientific = replace(trial("b" * 32, protocol=SCIENTIFIC_ROLLBACK), run={"training_eligible": False})
        evidence = (SCIENTIFIC_ROLLBACK, "5B_AA", scientific.evidence[0], {"blocks": 8})
        with open_memory(self.path, write=True) as db:
            self.assertEqual(import_records(db, [trial(), scientific], [evidence])["inserted_experiments"], 2)
            self.assertEqual(import_records(db, [trial(), scientific], [evidence])["inserted_experiments"], 0)
            self.assertEqual(len(search(db, protocol=SCIENTIFIC_ROLLBACK, with_details=True)[0]["results_after"]), 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM labels WHERE experiment_id=?", (scientific.id,)).fetchone()[0], 0)
            self.assertFalse(list(training_rows(db, SCIENTIFIC_ROLLBACK, "v1-5pct")))
            self.assertEqual(len(list(training_rows(db, MIXED, "v1-5pct"))), 1)
            with self.assertRaises(ValueError):
                list(training_rows(db, SCIENTIFIC_ROLLBACK, SCIENTIFIC_POLICY))

    def test_running_scientific_bundle_is_skipped_and_tampered_bundle_is_rejected(self):
        root = self.path.parent
        folder = root / ".dbpilot-stage5b/study-test"
        folder.mkdir(parents=True)
        report = folder / "study.json"
        report.write_text('{"finished_utc": null}', encoding="utf-8")
        self.assertEqual(collect(root), ([], []))
        (folder / "sha256.json").write_text(json.dumps({"study.json": sha256(report.read_bytes()).hexdigest()}), encoding="utf-8")
        report.write_text('{"finished_utc": "tampered"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "özeti uyuşmuyor"):
            collect(root)

    def test_policy_versions_are_immutable_and_previous_labels_remain(self):
        with open_memory(self.path, write=True) as db:
            import_records(db, [trial(gain=6)], [])
            add_policy(db, "v2-8pct", 8.0, "Test")
            add_policy(db, "v2-8pct", 8.0, "Test")
            with self.assertRaises(ValueError):
                add_policy(db, "v2-8pct", 9.0, "Test")
            self.assertEqual([tuple(row) for row in db.execute("SELECT policy_id,label FROM labels ORDER BY policy_id")],
                             [("v1-5pct", "kazanım"), ("v2-8pct", "yakın")])

    def test_export_separates_features_targets_and_split_metadata(self):
        with open_memory(self.path, write=True) as db:
            import_records(db, [trial(), trial("b" * 32)], [])
            folder = self.path.parent / "export"
            manifest = export(db, folder, MIXED, "v1-5pct")
            self.assertEqual((manifest["condition_rows"], manifest["source_attempts"]), (1, 2))
            files = [json.loads((folder / (name + ".jsonl")).read_text(encoding="utf-8")) for name in ("features", "targets", "groups")]
            self.assertEqual(len({row["row_id"] for row in files}), 1)
            self.assertFalse({"baseline_read_probes", "non_feature", "index_cost_ms", "attempt_ids", "candidate_id"}
                             & files[0]["features"].keys())
            self.assertEqual(len(files[2]["groups"]["attempt_ids"]), 2)
            self.assertIsNone(quality(db, "v1-5pct")["protocols"][MIXED]["group_split"]["global_median"]["class_preserving_disjoint_split"])
            with self.assertRaises(FileExistsError):
                export(db, folder, MIXED, "v1-5pct")

    def test_rejects_non_memory_sqlite_without_modifying_it(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE instance_settings(name TEXT)")
        original = sha256(self.path.read_bytes()).hexdigest()
        for write in (False, True):
            with self.assertRaises(ValueError), open_memory(self.path, write=write):
                self.fail("Başka uygulamanın SQLite dosyası açıldı.")
        self.assertEqual(original, sha256(self.path.read_bytes()).hexdigest())


class NormalizationTests(unittest.TestCase):
    def test_candidate_aliases_share_structural_key_but_order_matters(self):
        old = candidate_from("DBPilot_Lab", {"table": "dbo.Orders", "key_columns": ["CustomerId", "OrderDate"], "name": "old"})
        new = candidate_from("DBPilot_Lab", {"schema": "dbo", "table": "Orders", "keys": ["CustomerId", "OrderDate"], "name": "new"})
        self.assertEqual(old.id, new.id)
        self.assertNotEqual(old.id, replace(new, keys=new.keys[::-1]).id)

    def test_mixed_status_cannot_be_success_without_matching_hashes(self):
        record = {"id": "a" * 32, "status": FINAL, "features_before": {"database": "DBPilot_Lab",
                  "candidate": {"index": {"schema": "dbo", "table": "Orders", "keys": ["CustomerId"]}}},
                  "start_verification": {"a": "wrong"}, "end_verification": {"a": "other"}}
        with self.assertRaises(ValueError):
            paired(record, [], MIXED)

    def test_legacy_provisional_failure_preserves_reported_status(self):
        record = {"experiment_id": "a" * 32, "source": "AdventureWorks2022", "index": {
                  "table": "Sales.SalesOrderHeader", "name": "IX_Test", "key_columns": ["TerritoryID"]},
                  "status": "başladı", "workloads": {}, "repetitions": 16, "warmups": 4}
        attempt = legacy(record, [], {"observed": "Plan sayacı doğrulanamadı."})
        self.assertEqual((attempt.reported_status, attempt.status), ("başladı", "ölçüm_hatası"))
        self.assertFalse(attempt.metrics)
        self.assertIsNone(attempt.condition["data_digest"])

    def test_group_split_cannot_leak_candidate_family(self):
        families = {"first": {"kayıp": 2, "kayıp_yok": 1}, "second": {"kayıp": 1, "kayıp_yok": 1}}
        witness = split_evidence(families)["class_preserving_disjoint_split"]
        self.assertFalse(set(witness["train_families"]) & set(witness["test_families"]))
        self.assertIsNone(split_evidence({"first": {"kayıp": 12}, "second": {"kayıp_yok": 2}})["class_preserving_disjoint_split"])


if __name__ == "__main__":
    unittest.main()
