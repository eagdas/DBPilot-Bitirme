"""5B'nin eşleştirilmiş bloklarını ve eğitim dışı kanıtlarını arşivler."""

from .model import Attempt, FINAL, Metric, SCIENTIFIC_COMMIT, SCIENTIFIC_POLICY, SCIENTIFIC_ROLLBACK, digest
from .sources import candidate_from, distribution_metrics, event, evidence_for, location, read


class Bundle:
    def __init__(self, root, report_file):
        self.root = root
        self.directory = report_file.parent.resolve()
        self.manifest, self.manifest_evidence = read(root, self.directory / "sha256.json")

    def checked(self, name, *, json=False):
        path = location(self.directory, self.directory / name)
        body, evidence = read(self.root, path) if json else (None, evidence_for(self.root, path))
        if evidence.sha256 != self.manifest.get(path.relative_to(self.directory).as_posix()):
            raise ValueError(f"Bilimsel deney kanıtının özeti uyuşmuyor: {name}")
        return body, evidence

    def block_evidence(self, prefix):
        return tuple(self.checked(name)[1] for name in sorted(self.manifest)
                     if name.startswith(prefix + "/") and (name.endswith(".jsonl") or name.endswith("/plan.json")))


def metrics(block):
    a, b = (block["arms"][name] for name in ("a", "b"))
    for key, name in (("wall_seconds", "elapsed_s"), ("throughput", "throughput")):
        yield Metric("tum", name, "total", a[key], b[key])
    for key, amount in a["phase_totals"].items():
        if key in b["phase_totals"]:
            yield Metric("tum", "phase_" + key, "total", amount, b["phase_totals"][key])
    for scope, group in a["summaries"].items():
        for key, distribution in group.items():
            name = "client_elapsed_us" if key == "client_us" else key
            yield from distribution_metrics(scope, name, distribution, b["summaries"].get(scope, {}).get(key))


def attempt(report, series, block, prefix, protocol, evidence):
    index = series["index"]
    candidate = candidate_from(series["database"], index)
    if not block.get("outcome_sha256") or not all(block["arms"][side]["complete"] for side in ("a", "b")):
        raise ValueError("Başarılı bilimsel blokta tamamlanma veya sonuç özeti eksik.")
    condition = {"volume": "base", "workload": series["scenario"], "clients": series["clients"],
                 "transaction_mode": block["transaction"], "data_digest": series["source_digest"],
                 "table_counts": series["table_counts"], "ratio_unit": "call",
                 "operation_ratios_pct": series["ratios"], "calls_or_repetitions": series["calls"]}
    run = {key: block.get(key) for key in ("started_utc", "finished_utc", "order", "seed", "interval", "mode")}
    run.update(study_id=report["id"], series_analysis=series.get("analysis"),
               scientific_policy=SCIENTIFIC_POLICY if protocol == SCIENTIFIC_ROLLBACK else None,
               training_eligible=False, evidence_status="araştırma")
    before = {"candidate_name": index["name"], "candidate_origin": None, "estimated_impact_pct": None}
    return Attempt(digest([protocol, report["id"], prefix])[:32], protocol, digest([protocol, candidate.id, condition]),
                   candidate, condition, before, FINAL, FINAL, run, {"index": series.get("index_cost")},
                   tuple(metrics(block)), (), evidence)


def collect_scientific(root, attempts, events):
    protocol = SCIENTIFIC_ROLLBACK
    for report_file in sorted((root / ".dbpilot-stage5b").glob("*/study.json")):
        # Çalışan veya manifesti tamamlanmamış süreçten kısmi kayıt alınmaz.
        if not report_file.with_name("sha256.json").is_file():
            continue
        bundle = Bundle(root, report_file)
        report, report_proof = bundle.checked("study.json", json=True)
        if not report.get("finished_utc"):
            continue
        prereg, prereg_proof = bundle.checked("preregistration.json", json=True)
        events.append(event(protocol, "5B_ön_kayıt", prereg_proof, prereg))
        for row in report["calibration"]:
            events.append(event(protocol, "5B_kalibrasyon", report_proof, row))
        if report.get("failure"):
            events.append(event(protocol, "5B_seri_hatası", report_proof, report["failure"]))
            for name in sorted(bundle.manifest):
                if not name.endswith("/block.json"):
                    continue
                block, block_proof = bundle.checked(name, json=True)
                if not block.get("outcome_sha256"):
                    errors = {side: arm["errors"] for side, arm in block["arms"].items()}
                    events.append(event(protocol, "5B_eksik_blok", block_proof, {"path": name, "errors": errors}))
        if "live-faults.json" in bundle.manifest:
            faults, fault_proof = bundle.checked("live-faults.json", json=True)
            events.append(event(protocol, "5B_hata_yoklaması", fault_proof, faults))
        if report.get("commit"):
            prefix = report["commit"]
            if prefix + "/commit.json" in bundle.manifest:
                block, proof = bundle.checked(prefix + "/commit.json", json=True)
                reset, reset_proof = bundle.checked(prefix + "/reset.json", json=True)
                if not (reset["equivalent_to_source"] and block["final_equivalent"] and block["independent_date_check"]
                        and block["linked_customer_checks"] and block["protocol"] == SCIENTIFIC_COMMIT):
                    raise ValueError("COMMIT doğrulaması tamamlanmadı.")
                original = report["profiles"]["lab"]["source_before"]
                series = {"database": "DBPilot_Lab", "scenario": "commit-insert-update", "clients": 4, "calls": 8,
                          "source_digest": digest(original), "table_counts": {k: v["count"] for k, v in original["rows"].items()},
                          "index": block.get("index") or {"schema": "dbo", "table": "Orders",
                              "name": "IX_Orders_CustomerId_OrderDate", "keys": ["CustomerId", "OrderDate"]},
                          "ratios": {"okuma": 0, "ekleme": 50, "guncelleme": 50}}
                attempts.append(attempt(report, series, block, prefix, SCIENTIFIC_COMMIT,
                                        (report_proof, proof, reset_proof, *bundle.block_evidence(prefix))))
        for prefix in report["series"]:
            series, proof = bundle.checked(prefix + "/series.json", json=True)
            analysis = series["analysis"]
            if analysis["blocks"] != len(series["blocks"]) or not series["pre_and_post"]:
                raise ValueError("Bilimsel serinin blok sayısı veya bütünlük kaydı uyuşmuyor.")
            events.append(event(protocol, "5B_" + series["kind"], proof,
                                {key: value for key, value in series.items() if key != "blocks"}))
            if series["kind"] == "AA":
                continue
            if series["kind"] != "AB":
                raise ValueError("Bilinmeyen bilimsel seri türü.")
            for number, registered in enumerate(series["blocks"], 1):
                block_prefix = f"{prefix}/{number:02}"
                block, block_proof = bundle.checked(block_prefix + "/block.json", json=True)
                if registered != block or block["verification"] != series["pre_and_post"]:
                    raise ValueError("Bilimsel blok ve seri doğrulaması uyuşmuyor.")
                attempts.append(attempt(report, series, block, block_prefix, protocol,
                                        (report_proof, proof, block_proof, *bundle.block_evidence(block_prefix))))
