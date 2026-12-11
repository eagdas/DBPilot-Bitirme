"""Verify a fixed four-client rollback workload with temporary Extended Events."""

from argparse import ArgumentParser
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import isfinite
import ntpath
import os
from pathlib import Path
from queue import Queue
import re
import shutil
import subprocess
import sys
from threading import Thread, Timer
from time import perf_counter, perf_counter_ns, sleep
from uuid import uuid4
from xml.etree import ElementTree


read_path = Path(__file__).with_name("Invoke-DBPilotFourRead.py")
spec = spec_from_file_location("mixed_read", read_path)
four = module_from_spec(spec)
spec.loader.exec_module(four)
paired, xe, study, ROOT = four.paired, four.xe, four.study, four.ROOT
WORKER = ROOT / "lab/paired_measurement/mixed_worker.py"
sys.path.insert(0, str(WORKER.parent))
import mixed_protocol as protocol
from dbpilot_twin import session_guard


PREVIOUS = ROOT / ".dbpilot-validation/four-read/run-064ec5398adb466783863fe233b82e7e"
CAP_SECONDS = 1800
START_MINUTES = (3, 5, 8, 10, 13, 15)
EVENT = "sp_statement_completed"


class MixedCapture(xe.Capture):
    def create(self, folder):
        if any(name == self.name for name, _ in xe.existing_sessions(self.master)):
            raise study.SafetyError("XE oturumunun adı kullanımda.")
        filters = " OR ".join(
            "[sqlserver].[like_i_sql_unicode_string]([statement],"
            + study.literal(f"{keyword} /* DBPilotXE {self.token} %") + ")"
            for keyword in protocol.KEYWORDS.values()
        )
        self.prefix = study.lab_file(self.directory, f"{self.name}_001.xel")
        sql = (f"CREATE EVENT SESSION {self.identifier} ON SERVER "
               f"ADD EVENT sqlserver.{EVENT}(SET collect_statement=(1) "
               "ACTION(package0.event_sequence,sqlserver.session_id,sqlserver.database_id,sqlserver.client_app_name) "
               f"WHERE ([sqlserver].[database_id]=({self.database_id}) AND "
               f"[sqlserver].[client_app_name]={study.literal(protocol.APP)} AND ({filters})))\n"
               f"{self.target(self.prefix)}\n"
               "WITH (MAX_MEMORY=4 MB, EVENT_RETENTION_MODE=ALLOW_SINGLE_EVENT_LOSS, "
               "MAX_DISPATCH_LATENCY=1 SECONDS, TRACK_CAUSALITY=OFF, STARTUP_STATE=OFF)")
        (folder / "session-definition.sql").write_text(sql + "\n", encoding="utf-8")
        self.owned = True
        study.execute(self.master, sql)
        self.deadman = Timer(max(0, self.guard_at - perf_counter()), self.expiry_cleanup)
        self.deadman.daemon = True
        self.deadman.start()

    def parse(self, records):
        seen = set()
        decoded = []
        kinds = {word: kind for kind, word in protocol.KEYWORDS.items()}
        pattern = re.compile(rf"(SELECT|INSERT|UPDATE) /\* DBPilotXE {self.token} (p[0-9]{{2}}c[1-4]) \*/ .+")
        for event, file, offset, timestamp, xml in records:
            root = ElementTree.fromstring(xml)
            actions = {item.attrib["name"]: item.findtext("value") for item in root.findall("action")}
            fields = {item.attrib["name"]: item.findtext("value") for item in root.findall("data")}
            sequence = int(actions["event_sequence"])
            sql = " ".join(fields["statement"].strip().split()).removesuffix(";")
            match = pattern.fullmatch(sql)
            if (event != EVENT or sequence in seen or int(actions["database_id"]) != self.database_id
                    or actions["client_app_name"] != protocol.APP or match is None):
                raise study.SafetyError("Mükerrer veya kapsam dışı XE olayı.")
            kind, label = kinds[match[1]], match[2]
            if sql != protocol.statement(kind, self.token, label).removesuffix(";"):
                raise study.SafetyError("XE olayındaki SQL ifade şablonu farklı.")
            seen.add(sequence)
            stats = {key: int(fields[key]) for key in xe.FIELDS}
            if any(value < 0 for value in stats.values()):
                raise study.SafetyError("XE sayaç değeri geçersiz.")
            decoded.append({"event": event, "label": label, "kind": kind, "sequence": sequence,
                            "session_id": int(actions["session_id"]), "file": file, "offset": offset,
                            "utc": timestamp, "xml_sha256": sha256(xml.encode("utf-8")).hexdigest(), **stats})
        return decoded


def prior_archives():
    evidence = four.prior_archives()
    manifest = json.loads((PREVIOUS / "sha256.json").read_bytes())
    if any(study.previous.file_hash(PREVIOUS / name) != digest for name, digest in manifest.items()):
        raise study.SafetyError("Dört istemcili okuma arşivinin özeti değişmiş.")
    return {**evidence, "four_read": {"files": len(manifest), "manifest": study.previous.file_hash(PREVIOUS / "sha256.json")}}


def verify_write_target(owner):
    with study.isolated_connection(owner) as conn:
        conn.timeout = 10
        allowed = study.rows(conn, """
            SELECT COUNT(*) FROM sys.tables t
            WHERE t.object_id=OBJECT_ID(N'dbo.Orders',N'U') AND t.temporal_type=0
              AND t.is_memory_optimized=0 AND t.is_tracked_by_cdc=0 AND t.is_replicated=0
              AND NOT EXISTS (SELECT 1 FROM sys.triggers g WHERE g.parent_id=t.object_id AND g.is_disabled=0)
              AND NOT EXISTS (SELECT 1 FROM sys.identity_columns i WHERE i.object_id=t.object_id)
              AND NOT EXISTS (SELECT 1 FROM sys.change_tracking_tables c WHERE c.object_id=t.object_id)
        """)
        if allowed[0][0] != 1:
            raise study.SafetyError("Sipariş tablosu ROLLBACK güvenlik denetiminden geçmedi.")
        for client in range(1, protocol.CLIENTS + 1):
            params = protocol.values(client)
            offset, _, first, last = params["ekleme"]
            checked = study.rows(conn, """
                SELECT (SELECT COUNT(*) FROM dbo.Customers WHERE CustomerId BETWEEN ? AND ?),
                       (SELECT COUNT(*) FROM dbo.Orders WHERE OrderId BETWEEN ? AND ?),
                       (SELECT COUNT(*) FROM dbo.Orders WHERE OrderId BETWEEN ? AND ?)
            """, first, last, offset + first, offset + last, *params["guncelleme"])
            if tuple(checked[0]) != (protocol.ROWS, 0, protocol.ROWS):
                raise study.SafetyError(f"İstemci {client} için yazma aralıkları doğrulanamadı.")


def verify_state(guard, owner, expected, phase):
    guard.idle(f"{phase}:before-fingerprint")
    started = perf_counter()
    actual = study.fingerprint(owner)
    guard.idle(f"{phase}:after-fingerprint")
    if actual != expected:
        raise study.SafetyError("Araştırma ikizinin mantıksal verisi veya şeması değişti.")
    return {"fingerprint": actual, "seconds": perf_counter() - started}


def start_worker(stack, folder, capture, owner, label, calls, expires):
    path = four.request(folder, capture, owner, label, calls, expires)
    pipe = Queue()
    stderr = stack.enter_context((folder / "worker-stderr.log").open("xb"))
    process = subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(WORKER), str(path)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                               text=True, encoding="utf-8", cwd=folder)
    thread = Thread(target=paired.read_messages, args=(process.stdout, pipe, folder / "worker-stdout.jsonl"), daemon=True)
    thread.start()
    return {"folder": folder, "pipe": pipe, "process": process, "thread": thread, "label": label}


def verify_ready(guard, ready, expected, phase):
    keys = [paired.context_key(row["identity"]) for row in ready]
    reference = expected if expected is not None else keys[0]
    allowed = {(row["identity"]["SessionId"], protocol.APP, row["processId"]) for row in ready}
    configuration_ok = (len(allowed) == protocol.CLIENTS and all(key == reference for key in keys)
                        and all(row["warmups"] == protocol.WARMUPS for row in ready))
    guard.check_workers(phase, allowed, ready=True, configuration_ok=configuration_ok)
    return allowed, reference


def wait_for_disconnect(guard, allowed, phase):
    limit = perf_counter() + 3
    while guard.check_workers(phase, allowed, ready=False):
        if perf_counter() >= limit:
            guard.idle(f"{phase}:timeout")
            return
        sleep(.05)


def client_samples(worker, ready, measured, done, calls):
    raw = json.loads((worker["folder"] / "worker-result.json").read_bytes())
    label = worker["label"]
    kinds = protocol.schedule(int(label[-1]), calls)
    if (raw["label"] != label or raw["identity"] != ready["identity"] or raw["failure"] is not None
            or done["failure"] is not None or done["completed"] != calls
            or any(raw[key] != measured[key] for key in ("gateNs", "startNs", "endNs", "completed"))
            or tuple(k for k, _ in raw["samples"]) != kinds
            or any(not isfinite(ms) or ms <= 0 for _, ms in raw["samples"])):
        raise study.SafetyError(f"{label} istemcisi sonuç doğrulamasından geçmedi.")
    return raw["samples"]


def verify_events(records, clients, calls):
    ordered = sorted(records, key=lambda event: event["sequence"])
    if (len(ordered) != protocol.CLIENTS * calls or len({e["sequence"] for e in ordered}) != len(ordered)
            or any(e["event"] != EVENT for e in ordered)):
        raise study.SafetyError("XE olaylarının sayısı, türü veya tekilliği eşleşmedi.")
    expected = {(client["label"], client["session_id"]) for client in clients}
    if {(e["label"], e["session_id"]) for e in ordered} != expected:
        raise study.SafetyError("XE olayları beklenen SQL oturumlarına ait değil.")
    for label, session_id in expected:
        kinds = tuple(e["kind"] for e in ordered if (e["label"], e["session_id"]) == (label, session_id))
        if kinds != protocol.schedule(int(label[-1]), calls):
            raise study.SafetyError(f"{label} XE olay sırası veya işlem türü sayısı farklı.")


def metrics(samples, records, wall):
    grouped = {}
    for kind in protocol.KINDS:
        durations = [ms for name, ms in samples if name == kind]
        events = [e for e in records if e["kind"] == kind] if records is not None else None
        result = {"calls": len(durations), "throughput": len(durations) / wall,
                  "client_ms": study.latency(durations)}
        if events is not None:
            result["xe"] = {"count": len(events), "engine_ms": study.latency([e["duration"] / 1000 for e in events]),
                            "cpu_ms": study.latency([e["cpu_time"] / 1000 for e in events]),
                            **{key: sum(e[key] for e in events) for key in ("logical_reads", "physical_reads", "writes")}}
        grouped[kind] = result
    return grouped


def arm(capture, guard, folder, owner, tag, calls, enabled, deadline, expected_context, expected_state):
    folder.mkdir()
    before = verify_state(guard, owner, expected_state, f"{folder.name}:initial-state")
    study.store(folder / "state-before.json", before)
    now = perf_counter()
    if not 15 < deadline - now < 105:
        raise TimeoutError("Dört istemci için yeterli süre kalmadı.")
    expires = datetime.now(UTC) + timedelta(seconds=deadline - now)
    end_limit_ns = perf_counter_ns() + int((deadline - perf_counter()) * 1e9)
    exit_limit = deadline + 22
    workers, records, trace_running = [], None, False
    with ExitStack() as stack:
        try:
            for i in range(1, protocol.CLIENTS + 1):
                workers.append(start_worker(stack, folder / f"client-{i}", capture, owner, f"{tag}c{i}", calls, expires))
            ready = [paired.await_message(w["pipe"], "ready", min(now + 24, deadline)) for w in workers]
            allowed, context = verify_ready(guard, ready, expected_context, f"{folder.name}:ready")
            study.store(folder / "ready.json", ready)
            if enabled:
                capture.start()
                trace_running = True
            gate = perf_counter_ns() + four.GATE_LEAD_NS
            for worker in workers:
                four.tell(worker, f"GO {gate}")
            measured = [paired.await_message(w["pipe"], "measured", exit_limit) for w in workers]
            study.store(folder / "measured.json", measured)
            starts = [row["startNs"] for row in measured]
            ends = [row["endNs"] for row in measured]
            if (any(row["gateNs"] != gate or row["completed"] != calls or
                    not gate <= row["startNs"] <= gate + four.START_TOLERANCE_NS or
                    not row["startNs"] < row["endNs"] <= end_limit_ns for row in measured)
                    or min(ends) <= max(starts)):
                raise study.SafetyError("Zaman penceresi, eşzamanlılık veya çağrı sayısı geçersiz.")
            for worker in workers:
                four.tell(worker, "FINALIZE")
            done = [paired.await_message(w["pipe"], "done", exit_limit) for w in workers]
        finally:
            try:
                for worker in workers:
                    worker["process"].stdin.close()
                exit_codes = [w["process"].wait(timeout=max(.1, exit_limit - perf_counter())) for w in workers]
                for worker in workers:
                    worker["thread"].join(timeout=1)
            finally:
                if trace_running:
                    records = capture.finish(folder)
                    study.store(folder / "decoded.json", records)
    if any(exit_codes):
        raise study.SafetyError(f"İşçi kapanış kodları: {exit_codes}")
    wait_for_disconnect(guard, allowed, f"{folder.name}:disconnect")
    study.store(folder / "state-after.json", verify_state(guard, owner, expected_state, f"{folder.name}:final-state"))
    clients = [{"label": w["label"], "session_id": r["identity"]["SessionId"], "pid": r["processId"]}
               for w, r in zip(workers, ready, strict=True)]
    if records is not None:
        verify_events(records, clients, calls)
    wall = (max(ends) - gate) / 1e9
    all_samples = []
    for i, (worker, r, m, d) in enumerate(zip(workers, ready, measured, done, strict=True)):
        client = clients[i]
        samples = client_samples(worker, r, m, d, calls)
        all_samples.extend(samples)
        selected = None if records is None else [e for e in records if e["label"] == client["label"]]
        client.update(calls=len(samples), kinds=metrics(samples, selected, (ends[i] - starts[i]) / 1e9))
    result = {"xe_on": enabled, "tag": tag, "calls": len(all_samples), "wall_s": wall,
              "throughput": len(all_samples) / wall, "clients": clients,
              "kinds": metrics(all_samples, records, wall),
              "max_start_lag_ms": (max(starts) - gate) / 1e6,
              "start_span_ms": (max(starts) - min(starts)) / 1e6,
              "common_overlap_pct": 100 * (min(ends) - max(starts)) / (max(ends) - gate)}
    study.store(folder / "result.json", result)
    return result, context


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", required=True)
    parser.add_argument("--resume-preflight", type=Path)
    args = parser.parse_args()
    if protocol.READ != xe.NORMAL_SQL:
        raise study.SafetyError("Başarılı okuma koşusunun sorgu şablonu değişmiş.")
    token = uuid4().hex
    folder = ROOT / ".dbpilot-validation/mixed-workload" / f"run-{token}"
    source = folder / "source"
    source.mkdir(parents=True)
    for path in (Path(__file__), read_path, Path(paired.__file__), Path(xe.__file__), Path(study.__file__),
                 Path(session_guard.__file__),
                 WORKER, Path(protocol.__file__), WORKER.with_name("python_worker.py"), *WORKER.parent.glob("*.sql")):
        shutil.copy2(path, source / path.name)
    previous = json.loads((xe.PREVIOUS_RUN / "session.json").read_bytes())
    owner = previous["restore"]["owner"]
    expected_state = previous["target_after"]
    before = prior_archives()
    resume = None
    if args.resume_preflight is not None:
        path = args.resume_preflight.resolve()
        if path.parent != folder.parent or path == folder or not re.fullmatch(r"run-[0-9a-f]{32}", path.name):
            raise study.SafetyError("Ön denetim arşivi çalışma dizinine ait değil.")
        manifest = json.loads((path / "sha256.json").read_bytes())
        failed = json.loads((path / "session.json").read_bytes())
        if (any(study.previous.file_hash(path / name) != checksum for name, checksum in manifest.items())
                or failed["status"] != "eksik" or "51051" not in failed.get("failure", "")
                or failed.get("pilot") or failed["blocks"] or not failed["cleanup"]["removed"]
                or failed["remaining_target_sessions"] or failed["final_state"]["fingerprint"] != expected_state
                or failed["prior_before"] != before or failed["prior_after"] != before):
            raise study.SafetyError("Önceki başlangıç engeli ve güvenli kapanış doğrulanamadı.")
        resume = {"archive": path.name, "previous_started_utc": failed["started_utc"],
                  "sha256": study.previous.file_hash(path / "sha256.json"),
                  "change": "ODBC autocommit: require zero user transaction count and reject negative XACT_STATE"}
    started = perf_counter()
    started_utc = datetime.now(UTC)
    first_start = datetime.fromisoformat(resume["previous_started_utc"]) if resume is not None else started_utc
    consumed_s = max(0, (started_utc - first_start).total_seconds())
    hard_deadline = started + CAP_SECONDS - consumed_s
    if hard_deadline - started < 1100:
        raise study.SafetyError("İlk ön denetimden başlayan 30 dakikalık bütçe kalan bloklara yetmiyor.")
    study.store(folder / "preregistration.json", {
        "protocol": "four-client-fixed-call-mixed-rollback-v1", "target": study.DATABASE, "token": token,
        "created_utc": study.previous.utc(), "maximum_seconds": CAP_SECONDS, "clients": protocol.CLIENTS,
        "budget_started_utc": first_start.isoformat(), "preflight_amendment": resume,
        "pilot_calls_per_client": protocol.PILOT_CALLS, "calls_per_client": protocol.CALLS,
        "warmups_per_client": protocol.WARMUPS, "rows_per_write": protocol.ROWS,
        "rotated_patterns": {i: protocol.schedule(i, len(protocol.PATTERN)) for i in range(1, 5)},
        "parameters": {i: protocol.values(i) for i in range(1, 5)}, "transaction": "rollback",
        "baseline": expected_state, "roles": four.ORDER, "block_start_minutes": START_MINUTES,
        "max_start_lag_ms": four.START_TOLERANCE_NS / 1e6, "bootstrap_seed": 20261211, "bootstrap_draws": 10000,
        "ci_pct": 95, "aa_pct": 5, "overhead_pct": 5, "training_eligible": False,
        "acceptance_metric": "aggregate throughput and wall time, whole blocks",
        "throughput_denominator": "latest finish minus common start",
        "stop_rule": "one preflight, then six blocks if verified. Stop on integrity, coverage, or deadline failure. No retries.",
    })
    report = {"status": "başladı", "started_utc": started_utc.isoformat(), "blocks": [], "prior_before": before}
    study.store(folder / "session.json", report)
    print(folder, flush=True)
    study.pyodbc.pooling = False
    os.environ["PYTHONIOENCODING"] = "utf-8"
    lab = study.Lab(study.pyodbc.connect)
    capture = None
    guard_log = folder / "session-guard.jsonl"

    def record_guard(diagnostic):
        with guard_log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(diagnostic, ensure_ascii=False) + "\n")

    try:
        with lab.exclusive() as master:
            guard = session_guard.SessionGuard(master, study.DATABASE, record_guard)
            inventory = study.inventory(master)
            sessions = xe.existing_sessions(master)
            dbid, directory = xe.verify_catalog(master)
            if shutil.disk_usage(ntpath.splitdrive(directory)[0] + "\\").free < 1024**3:
                raise study.SafetyError("XE dosya alanı yetersiz.")
            report["dbid"] = dbid
            report["initial_state"] = verify_state(guard, owner, expected_state, "run:initial-state")
            verify_write_target(owner)
            capture = MixedCapture(master, lab, token, directory, dbid, hard_deadline - 150, folder)
            try:
                capture.create(folder)
                pilot, context = arm(capture, guard, folder / "pilot", owner, "p00", protocol.PILOT_CALLS,
                                     True, min(started + 145, perf_counter() + 65), None, expected_state)
                report["pilot"] = pilot
                study.store(folder / "session.json", report)
                print("Karma iş yükü ön denetimi geçti. 640 çağrı ve XE olayı doğrulandı.", flush=True)
                for i, (minute, roles) in enumerate(zip(START_MINUTES, four.ORDER, strict=True), 1):
                    xe.until(started, minute)
                    block = []
                    report["blocks"].append(block)
                    for role in roles:
                        result, _ = arm(capture, guard, folder / f"b{i:02d}-{role}", owner, f"p{i:02d}", protocol.CALLS,
                                        role != "off", min(hard_deadline - 180, perf_counter() + 65), context, expected_state)
                        block.append({"role": role, **result})
                        study.store(folder / "session.json", report)
                    print(f"Karma iş yükü bloku {i}/6 tamamlandı.", flush=True)
                report["status"] = "tamamlandı"
            finally:
                report["cleanup"] = capture.remove()
                report["sessions_unchanged"] = xe.existing_sessions(master) == sessions
                report["inventory_unchanged"] = study.inventory(master) == inventory
                closing = session_guard.snapshot(master, study.DATABASE)
                report["remaining_target_sessions"] = [row for row in closing if row["in_target"]]
                guard.idle("run:closing", closing)
                report["final_state"] = verify_state(guard, owner, expected_state, "run:final-state")
    except Exception as error:
        report.update(status="eksik", failure=f"{type(error).__name__}: {error}")
        print(report["failure"], flush=True)
    finally:
        if capture and capture.owned and not report.get("cleanup", {}).get("removed"):
            with lab.session(xe.safety.Target.MASTER) as master:
                report["cleanup"] = xe.cleanup(master, capture.name)
        if any(len(block) == 3 for block in report["blocks"]):
            report["gates"] = four.evaluate(report["blocks"])
        report["prior_after"] = prior_archives()
        if guard_log.is_file():
            report["session_guard_log"] = guard_log.name
        report["elapsed_s"] = perf_counter() - started
        report["budget_elapsed_s"] = report["elapsed_s"] + consumed_s
        report["finished_utc"] = study.previous.utc()
        if (report["budget_elapsed_s"] >= CAP_SECONDS or report["prior_after"] != before
                or (report["status"] == "tamamlandı" and
                    (not report.get("inventory_unchanged") or not report.get("sessions_unchanged")
                     or not report.get("final_state")))):
            report.update(status="eksik", failure="Süre, bütünlük veya oturum kapanış denetimi başarısız.")
        study.store(folder / "session.json", report)
        study.publish_hashes(folder)
    return int(report["status"] != "tamamlandı")


if __name__ == "__main__":
    raise SystemExit(main())
