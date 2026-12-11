"""Execute the preregistered four-worker, read-only Python/XE diagnostic."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import sqrt
import ntpath
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
from threading import Thread
from time import perf_counter, perf_counter_ns, sleep
from uuid import uuid4


paired_path = Path(__file__).with_name("Invoke-DBPilotPairedMeasurement.py")
spec = spec_from_file_location("four_read_paired", paired_path)
paired = module_from_spec(spec)
spec.loader.exec_module(paired)
xe, study, ROOT = paired.xe, paired.study, paired.ROOT
APP = "DBPilot-FourRead-Python"
xe.APPS = {"A":APP,"B":APP}
WORKER = ROOT/"lab/paired_measurement/four_read_worker.py"
PREVIOUS = ROOT/".dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a"
CLIENTS, CALLS, WARMUPS = 4, 1200, 48
START_MINUTES = (3, 5, 8, 10, 13, 15)
ORDER = paired.ORDER
GATE_LEAD_NS = 150_000_000
START_TOLERANCE_NS = 25_000_000
CAP_SECONDS = 1800


def request(folder, capture, owner, label, calls, expiry):
    folder.mkdir()
    path = folder/"worker-request.json"
    study.store(path,{"owner":owner,"token":capture.token,"label":label,"calls":calls,
                      "warmup":WARMUPS,"deadlineUtc":expiry})
    return path


def start_process(stack, folder, config):
    pipe = Queue()
    error = stack.enter_context((folder/"worker-stderr.log").open("xb"))
    start = perf_counter()
    process = subprocess.Popen([sys.executable,"-X","utf8",str(WORKER),str(config)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=error, text=True, encoding="utf-8", cwd=folder)
    thread = Thread(target=paired.read_messages,args=(process.stdout,pipe,folder/"worker-stdout.jsonl"),daemon=True)
    thread.start()
    return {"folder":folder,"pipe":pipe,"process":process,"start":start,"thread":thread}


def tell(worker, message):
    worker["process"].stdin.write(message+"\n")
    worker["process"].stdin.flush()


def wait_for_disconnect(master, allowed):
    limit = perf_counter()+3
    sessions = study.active_sessions(master)
    while sessions and perf_counter() < limit:
        if any(tuple(row[:3]) not in allowed or row[4] for row in sessions):
            raise study.SafetyError(f"Yabancı veya açık işlemli SQL oturumu: {sessions}")
        sleep(.05)
        sessions = study.active_sessions(master)
    study.assert_idle(master)


def verify_ready(master, ready, expected):
    keys = [paired.context_key(x["identity"]) for x in ready]
    reference = expected if expected is not None else keys[0]
    if any(key != reference for key in keys) or any(x["warmups"] != WARMUPS for x in ready):
        raise study.SafetyError("Dört işçinin SQL oturum ayarları veya ısınması eşleşmedi.")
    allowed = {(x["identity"]["SessionId"],APP,x["processId"]) for x in ready}
    sessions = study.active_sessions(master)
    if (len(allowed) != CLIENTS or len(sessions) != CLIENTS or {tuple(row[:3]) for row in sessions} != allowed
            or any(row[4] for row in sessions) or study.monitor_sessions(master)):
        raise study.SafetyError(f"Hazır oturumlar dört doğrulanmış işçiyle eşleşmiyor: {sessions}")
    return allowed


def summarize_worker(folder, marker, ready, measured, done, calls):
    raw = json.loads((folder/"worker-result.json").read_bytes())
    if (len(raw["samples"]) != calls or raw["completed"] != calls or raw["failure"] is not None
            or done["failure"] is not None or done["completed"] != calls
            or raw["label"] != marker or raw["expectedResult"] != [14,21] or raw["identity"] != ready["identity"]
            or any(raw[key] != measured[key] for key in ("startNs","endNs","gateNs","completed"))):
        raise study.SafetyError("İşçinin sonuç doğrulaması veya süre arşivi eşleşmedi.")
    engine_times = {"open_ms":raw["openMs"],"warmup_ms":raw["warmupMs"],"close_ms":raw["closeMs"],
                    "file_write_ms":done["fileWriteMs"]}
    return {"label":marker,"session_id":ready["identity"]["SessionId"],"pid":ready["processId"],"calls":calls,
            "valid_result":[14,21],"client_ms":study.latency(raw["samples"]),
            "client_throughput":calls*1e9/(raw["endNs"]-raw["startNs"]),**engine_times}


def match_xe(records, clients, collective_calls):
    if len(records) != collective_calls or any(row["event"] != "sp_statement_completed" or row["app"] != APP for row in records):
        raise study.SafetyError("XE tamamlanma olayı sayısı, türü veya uygulaması eşleşmedi.")
    expected = Counter({(x["label"],x["session_id"]):x["calls"] for x in clients})
    if Counter((row["label"],row["session_id"]) for row in records) != expected:
        raise study.SafetyError("XE olayları istemci etiketi, SQL oturumu ve çağrı sayısıyla eşleşmedi.")
    for client in clients:
        events = [row for row in records if row["label"] == client["label"]]
        client["xe"] = {"count":len(events),"engine_ms":study.latency([row["duration"]/1000 for row in events]),
            "cpu_ms":study.latency([row["cpu_time"]/1000 for row in events]),
            **{key:sum(row[key] for row in events) for key in ("logical_reads","physical_reads","writes")}}


def arm(capture, folder, owner, tag, calls, enabled, deadline, expected_context):
    study.assert_idle(capture.master)
    folder.mkdir()
    now = perf_counter()
    if not 15 < deadline-now < 100:
        raise TimeoutError("Dört işçinin başlayabilmesi için yeterli süre kalmadı.")
    expiry = datetime.now(UTC)+timedelta(seconds=deadline-now)
    exit_deadline = deadline+22
    deadline_ns = perf_counter_ns()+int((deadline-perf_counter())*1e9)
    workers, records = [], None
    trace_running = False
    with ExitStack() as stack:
        try:
            for i in range(1,CLIENTS+1):
                dest = folder/f"client-{i}"
                label = f"{tag}c{i}"
                worker = start_process(stack,dest,request(dest,capture,owner,label,calls,expiry))
                workers.append({**worker,"label":label})
            ready = [paired.await_message(w["pipe"],"ready",min(now+24,deadline)) for w in workers]
            allowed = verify_ready(capture.master,ready,expected_context)
            study.store(folder/"ready.json",ready)
            if enabled:
                capture.start()
                trace_running = True
            gate_ns = perf_counter_ns()+GATE_LEAD_NS
            for worker in workers:
                tell(worker,f"GO {gate_ns}")
            measured = [paired.await_message(w["pipe"],"measured",exit_deadline) for w in workers]
            study.store(folder/"measured.json",measured)
            if any(row["gateNs"] != gate_ns or row["completed"] != calls
                   or not gate_ns <= row["startNs"] <= gate_ns+START_TOLERANCE_NS
                   or not row["startNs"] < row["endNs"] <= deadline_ns for row in measured):
                raise study.SafetyError("Eşzamanlı başlangıç, bitiş veya istemci çağrı sayısı geçersiz.")
            starts = [row["startNs"] for row in measured]
            ends = [row["endNs"] for row in measured]
            if min(ends) <= max(starts):
                raise study.SafetyError("Dört istemci aynı ölçüm zamanında etkin değildi.")
            for worker in workers:
                tell(worker,"FINALIZE")
            done = [paired.await_message(w["pipe"],"done",exit_deadline) for w in workers]
        finally:
            try:
                for worker in workers:
                    worker["process"].stdin.close()
                exit_codes = [worker["process"].wait(timeout=max(.1,exit_deadline-perf_counter())) for worker in workers]
                for worker in workers:
                    worker["thread"].join(timeout=1)
            finally:
                if trace_running:
                    records = capture.finish(folder)
                    study.store(folder/"decoded.json",records)
    if any(exit_codes):
        raise study.SafetyError(f"İşçi kapanış kodları: {exit_codes}")
    wait_for_disconnect(capture.master,allowed)
    clients = [summarize_worker(w["folder"],w["label"],r,m,d,calls)
               for w,r,m,d in zip(workers,ready,measured,done,strict=True)]
    collective_calls = sum(row["calls"] for row in clients)
    if collective_calls != CLIENTS*calls:
        raise study.SafetyError("Toplam doğrulanan istemci çağrısı planla eşleşmedi.")
    result = {"xe_on":enabled,"tag":tag,"calls":collective_calls,
              "wall_s":(max(ends)-gate_ns)/1e9,"clients":clients,
              "start_span_ms":(max(starts)-min(starts))/1e6,"max_start_lag_ms":(max(starts)-gate_ns)/1e6,
              "common_overlap_pct":100*(min(ends)-max(starts))/(max(ends)-gate_ns)}
    result["throughput"] = collective_calls/result["wall_s"]
    if enabled:
        match_xe(records,clients,collective_calls)
    study.store(folder/"result.json",result)
    return result,paired.context_key(ready[0]["identity"])


def evaluate(blocks):
    complete = [{x["role"]:x for x in block} for block in blocks if len(block) == 3]
    aa = paired.percentile_interval([b["on2"]["throughput"]/b["on1"]["throughput"] for b in complete],20261211)
    overhead = paired.percentile_interval([sqrt(b["on1"]["wall_s"]*b["on2"]["wall_s"])/b["off"]["wall_s"] for b in complete],20261211)
    aa["accepted"] = len(complete) == len(ORDER) and aa["ci95_pct"][0] >= -5 and aa["ci95_pct"][1] <= 5
    overhead["accepted"] = len(complete) == len(ORDER) and overhead["ci95_pct"][1] <= 5
    return {"aa":aa,"overhead":overhead,"blocks":len(complete)}


def prior_archives():
    evidence = paired.previous_archive()
    manifest = json.loads((PREVIOUS/"sha256.json").read_bytes())
    if any(study.previous.file_hash(PREVIOUS/name) != checksum for name,checksum in manifest.items()):
        raise study.SafetyError("Önceki Python/C# koşu kanıtları değişmiş.")
    evidence["paired"] = {"files":len(manifest),"sha256":study.previous.file_hash(PREVIOUS/"sha256.json")}
    return evidence


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--execute",action="store_true",required=True)
    parser.parse_args()
    if " ".join((WORKER.parent/"siparis_okuma.sql").read_text(encoding="utf-8").split()) != xe.NORMAL_SQL:
        raise study.SafetyError("Ortak okuma ifadesi mevcut laboratuvar sorgusuyla eşleşmedi.")
    token = uuid4().hex
    folder = ROOT/".dbpilot-validation/four-read"/f"run-{token}"
    folder.mkdir(parents=True)
    source = folder/"source"
    source.mkdir()
    for path in (Path(__file__),paired_path,Path(xe.__file__),Path(study.__file__),WORKER,
                 WORKER.parent/"python_worker.py",*WORKER.parent.glob("*.sql")):
        shutil.copy2(path,source/path.name)
    old = json.loads((xe.PREVIOUS_RUN/"session.json").read_bytes())
    before = prior_archives()
    owner = old["restore"]["owner"]
    study.store(folder/"preregistration.json",{"target":study.DATABASE,"max_seconds":CAP_SECONDS,"clients":CLIENTS,
        "calls_per_client":CALLS,"pilot_calls_per_client":160,"warmups_per_client":WARMUPS,"roles":ORDER,
        "block_start_minutes":START_MINUTES,"max_start_lag_ms":START_TOLERANCE_NS/1e6,"bootstrap_seed":20261211,
        "bootstrap_draws":10000,"ci_pct":95,"aa_pct":5,"overhead_pct":5,"training_eligible":False,
        "throughput":"sum of validated calls / (last worker end - common scheduled monotonic start)"})
    report = {"status":"başladı","started_utc":study.previous.utc(),"blocks":[],"prior_before":before}
    started = perf_counter()
    print(folder,flush=True)
    study.pyodbc.pooling = False
    os.environ["PYTHONIOENCODING"] = "utf-8"
    lab = study.Lab(study.pyodbc.connect)
    capture = None
    try:
        with lab.exclusive() as master:
            inventory = study.inventory(master)
            sessions = xe.existing_sessions(master)
            dbid,directory = xe.verify_catalog(master)
            if (shutil.disk_usage(ntpath.splitdrive(directory)[0]+"\\").free < 1024**3
                    or study.fingerprint(owner) != old["target_after"]):
                raise study.SafetyError("İkiz bütünlüğü veya XE dosya alanı doğrulanamadı.")
            report["dbid"] = dbid
            capture = xe.Capture(master,lab,token,directory,dbid,started+1650,folder)
            try:
                capture.create(folder)
                capture.choose_event("sp_statement_completed")
                pilot, context = arm(capture,folder/"pilot",owner,"pilot",160,True,min(started+145,perf_counter()+52),None)
                report["pilot"] = pilot
                study.store(folder/"session.json",report)
                print("Dört istemcili ön denetim geçti: 640 doğrulanmış çağrı ve XE olayı.",flush=True)
                for i,minute in enumerate(START_MINUTES):
                    xe.until(started,minute)
                    block = []
                    report["blocks"].append(block)
                    for role in ORDER[i]:
                        result,_ = arm(capture,folder/f"b{i+1:02d}-{role}",owner,f"b{i+1}",CALLS,role!="off",
                                       min(started+1510,perf_counter()+55),context)
                        block.append({"role":role,**result})
                        study.store(folder/"session.json",report)
                    print(f"Dört istemcili kalibrasyon bloku {i+1}/6 tamamlandı.",flush=True)
                report["status"] = "tamamlandı"
            finally:
                report["cleanup"] = capture.remove()
                report["sessions_unchanged"] = xe.existing_sessions(master) == sessions
                report["inventory_unchanged"] = study.inventory(master) == inventory
                report["remaining_target_sessions"] = study.active_sessions(master)
                if not report["remaining_target_sessions"]:
                    report["twin_unchanged"] = study.fingerprint(owner) == old["target_after"]
    except Exception as error:
        report.update(status="eksik",failure=f"{type(error).__name__}: {error}")
        print(report["failure"],flush=True)
    finally:
        if capture and capture.owned and not report.get("cleanup",{}).get("removed"):
            with lab.session(xe.safety.Target.MASTER) as master:
                report["cleanup"] = xe.cleanup(master,capture.name)
        if any(len(block)==3 for block in report["blocks"]):
            report["gates"] = evaluate(report["blocks"])
        report["prior_after"] = prior_archives()
        report["elapsed_s"] = perf_counter()-started
        report["finished_utc"] = study.previous.utc()
        if report["elapsed_s"] >= CAP_SECONDS:
            report.update(status="eksik",failure="Ön kayıtlı süre sınırı aşıldı.")
        study.store(folder/"session.json",report)
        study.publish_hashes(folder)
    return int(report["status"] != "tamamlandı")


if __name__ == "__main__":
    raise SystemExit(main())
