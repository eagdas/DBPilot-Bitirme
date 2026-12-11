"""Paired XE diagnostic using independent, persistent ODBC and SqlClient workers."""

from argparse import ArgumentParser
from contextlib import closing
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from itertools import permutations
import json
from math import exp, log
import ntpath
import os
from pathlib import Path
from queue import Empty, Queue
from random import Random
import shutil
from statistics import mean
import subprocess
import sys
from threading import Thread
from time import perf_counter, sleep
from uuid import uuid4


source = Path(__file__).with_name("Invoke-DBPilotXeValidation.py")
spec = spec_from_file_location("paired_xe_capture", source)
xe = module_from_spec(spec)
spec.loader.exec_module(xe)
study = xe.study
ROOT = xe.ROOT
WORKERS = ROOT/"lab/paired_measurement"
APPS = {"A": "DBPilot-Paired-Python", "B": "DBPilot-Paired-CSharp"}
xe.APPS = APPS  # The capture loader belongs only to this process.
ORDER = tuple(permutations(("off", "on1", "on2")))
START_MINUTES = (3, 5, 8, 10, 13, 15)
CALLS = 1200
WARMUPS = 48
CAP_SECONDS = 1800


def await_message(queue, phase, limit):
    try:
        message = queue.get(timeout=max(0, limit-perf_counter()))
    except Empty as error:
        raise TimeoutError(f"İşçi {phase} sınırında yanıt vermedi.") from error
    if message is None or message.get("phase") != phase:
        raise study.SafetyError(f"İşçi {phase} aşamasına ulaşmadı: {message}.")
    return message["data"]


def read_messages(stream, queue, transcript):
    with transcript.open("x", encoding="utf-8") as output, closing(stream):
        for line in stream:
            output.write(line)
            output.flush()
            try:
                queue.put(json.loads(line))
            except json.JSONDecodeError:
                queue.put({"phase": "invalid", "line": line.strip()})
    queue.put(None)


def wait_disconnect(master, pid):
    until = perf_counter()+3
    observations = study.active_sessions(master)
    while observations and perf_counter() < until:
        if any(row[1] not in APPS.values() or row[2] != pid or row[4] for row in observations):
            raise study.SafetyError(f"İkizde beklenmeyen oturum var: {observations}")
        sleep(.05)
        observations = study.active_sessions(master)
    study.assert_idle(master)


def csharp_command(runtime):
    return [str(study.previous.DOTNET), "exec", "--depsfile", str(runtime/"sqlstresscmd.deps.json"),
            "--runtimeconfig", str(runtime/"sqlstresscmd.runtimeconfig.json"), str(runtime/"PairedMeasure.dll")]


def context_key(identity):
    return [identity[name] for name in ("Machine", "Instance", "MajorVersion", "Edition", "Target", "Transport",
        "AuthScheme", "IsolationLevel", "SessionOptions", "SessionLanguage", "LockTimeoutMs", "OpenTransactions",
        "PacketSize", "EncryptOption", "AutoClose")]


def run_worker(capture, runtime, folder, owner, actor, label, calls, detailed, enabled, deadline, expected_context):
    folder.mkdir()
    study.assert_idle(capture.master)
    remaining = deadline-perf_counter()
    if not 10 < remaining < 120:
        raise TimeoutError("Yeni işçi için güvenli süre kalmadı.")
    expiry = datetime.now(UTC)+timedelta(seconds=remaining)
    config = folder/"worker-request.json"
    study.store(config, {"owner": owner, "token": capture.token, "label": label, "deadlineUtc": expiry,
                          "warmup": WARMUPS, "calls": calls, "detailed": detailed})
    command = [sys.executable, "-X", "utf8", str(WORKERS/"python_worker.py")] if actor == "A" else csharp_command(runtime)
    queue = Queue()
    capture_started = False
    result = {}
    deadline_for_exit = deadline+23
    launched = perf_counter()
    try:
        with (folder/"worker-stderr.log").open("xb") as err:
            process = subprocess.Popen([*command, str(config)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=err, text=True, encoding="utf-8", cwd=folder)
            thread = Thread(target=read_messages, args=(process.stdout,queue,folder/"worker-stdout.jsonl"), daemon=True)
            thread.start()
            try:
                ready = await_message(queue, "ready", min(launched+20,deadline))
                ready_ms = (perf_counter()-launched)*1000
                identity = ready["identity"]
                # Windows venv executables can launch a separate CPython process behind their stdio pipes.
                worker_pid = ready.get("processId") if actor == "A" else process.pid
                if type(worker_pid) is not int or worker_pid <= 0:
                    raise study.SafetyError("İşçi kendi süreç kimliğini doğrulamadı.")
                if expected_context is not None and context_key(identity) != expected_context:
                    raise study.SafetyError(f"İşçinin bağlantı seçenekleri eşleşmedi: {identity}")
                sessions = study.active_sessions(capture.master)
                if (len(sessions) != 1 or sessions[0][:3] != [identity["SessionId"],APPS[actor],worker_pid]
                        or sessions[0][4] or study.monitor_sessions(capture.master)):
                    raise study.SafetyError(f"İşçi hazırken SQL oturumu güvenli değil: {sessions}")
                if enabled:
                    capture.start()
                    capture_started = True
                process.stdin.write("GO\n")
                process.stdin.flush()
                measured = await_message(queue,"measured",deadline_for_exit)
                at_measured = perf_counter()
                if at_measured >= deadline or measured["completed"] != calls:
                    raise study.SafetyError("İşçi tamamlanma sayısı veya ölçüm sonu geçersiz.")
                done = await_message(queue,"done",deadline_for_exit)
                if done["failure"] is not None or done["completed"] != calls:
                    raise study.SafetyError(f"İşçi kapanışı başarısız: {done}")
            finally:
                process.stdin.close()
                try:
                    code = process.wait(timeout=max(.1,deadline_for_exit-perf_counter()))
                except subprocess.TimeoutExpired as error:
                    raise TimeoutError(f"PID {process.pid} normal kapanış için ayrılan süreyi aştı.") from error
                thread.join(timeout=1)
            if code:
                raise study.SafetyError(f"İşçi {code} koduyla kapandı.")
            exited = perf_counter()
        wait_disconnect(capture.master,worker_pid)
        worker = json.loads((folder/"worker-result.json").read_bytes())
        samples = worker["samples"]
        if len(samples) != calls or worker["completed"] != calls or worker["failure"] is not None:
            raise study.SafetyError("İşçi ham örnekleri istemci sayısıyla eşleşmedi.")
        if identity != worker["identity"]:
            raise study.SafetyError("İşçi başlangıç ve bitiş oturum bilgileri eşleşmedi.")
        result = {"actor": actor, "label": label, "calls": calls, "xe_on": enabled, "identity": identity,
                  "launcher_pid": process.pid, "worker_pid": worker_pid,
                  "client_ms": study.latency([row["clientMs"] for row in samples]),
                  "wall_ms": worker["measurementMs"], "open_ms": worker["openMs"], "close_ms": worker["closeMs"],
                  "file_write_ms": done["fileWriteMs"], "setup_ms": worker["setupMs"], "warmup_ms": worker["warmupMs"],
                  "startup_to_ready_ms": ready_ms, "ready_wait_ms": worker["waitMs"],
                  "measurement_to_exit_ms": (exited-at_measured)*1000, "process_ms": (exited-launched)*1000}
        if detailed:
            result.update({name: study.latency([row[key] for row in samples])
                           for name,key in (("execute_ms","executeMs"),("fetch_ms","fetchMs"))})
    finally:
        if capture_started:
            if result and not detailed:
                result["xe"] = xe.xe_result(capture,folder,actor,label,calls)
            else:
                records = capture.finish(folder)
                study.store(folder/"decoded.json", records)
                if result:
                    by_event = {event:[record for record in records if record["event"] == event] for event in xe.EVENTS}
                    if any(r["label"] != label or r["app"] != APPS[actor] for r in records):
                        raise study.SafetyError("Ön denetimde başkasına ait XE kaydı var.")
                    result["event_counts"] = {event:len(group) for event,group in by_event.items()}
                    result["pilot_engine"] = {event:study.latency([row["duration"] for row in group]) for event,group in by_event.items() if group}
    study.store(folder/"result.json",result)
    return result


def percentile_interval(ratios, seed):
    values = [log(value) for value in ratios]
    generator = Random(seed)
    draws = sorted(exp(mean(generator.choices(values,k=len(values)))) for _ in range(10000))
    return {"effect_pct": 100*(exp(mean(values))-1), "ci95_pct": [100*(draws[250]-1),100*(draws[9749]-1)],
            "block_pct": [100*(r-1) for r in ratios]}


def evaluate(blocks):
    complete = [block for block in blocks if len(block) == 6]
    gates = {}
    for actor in APPS:
        runs = [{arm["role"]:arm["wall_ms"] for arm in block if arm["actor"] == actor} for block in complete]
        aa = percentile_interval([item["on1"]/item["on2"] for item in runs], 20261211)
        load = percentile_interval([(item["on1"]*item["on2"])**.5/item["off"] for item in runs], 20261211)
        aa["accepted"] = len(runs) == len(ORDER) and aa["ci95_pct"][0] >= -5 and aa["ci95_pct"][1] <= 5
        load["accepted"] = len(runs) == len(ORDER) and load["ci95_pct"][1] <= 5
        gates[actor] = {"aa":aa,"overhead":load,"blocks":len(runs)}
    return gates


def run(folder, capture, runtime, owner, report, started):
    expected_context = None
    common_events = set(xe.EVENTS)
    for actor in APPS:
        result = run_worker(capture,runtime,folder/f"preflight-{actor}",owner,actor,f"pilot{actor}",160,
                            True,True,min(started+140,perf_counter()+50),expected_context)
        expected_context = context_key(result["identity"])
        common_events &= {event for event,count in result["event_counts"].items() if count == 160}
        report["preflight"].append(result)
        study.store(folder/"session.json",report)
    if not common_events:
        raise study.SafetyError("İki istemcide çağrı başına kayıt veren ortak XE olayı bulunamadı.")
    chosen = next(event for event in xe.EVENTS if event in common_events)
    report["selected_event"] = chosen
    capture.choose_event(chosen)
    print(f"Ortak SQL oturumu koşulları ve iki 160 çağrılık {chosen} ön koşusu doğrulandı.",flush=True)

    for i, minute in enumerate(START_MINUTES):
        xe.until(started,minute)
        block = []
        report["blocks"].append(block)
        actors = "AB" if i % 2 == 0 else "BA"
        for actor in actors:
            roles = ORDER[i if actor == "A" else (i+3)%len(ORDER)]
            for role in roles:
                arm = run_worker(capture,runtime,folder/f"b{i+1:02d}-{actor}-{role}",owner,
                                 actor,f"cal{i+1}",CALLS,False,role!="off",
                                 min(started+1180,perf_counter()+45),expected_context)
                block.append({"role":role,**arm})
                study.store(folder/"session.json",report)
        print(f"Eşleştirilmiş kalibrasyon bloku {i+1}/6 tamamlandı.",flush=True)

    report["gates"] = evaluate(report["blocks"])
    study.store(folder/"session.json",report)
    if not all(result[gate]["accepted"] for result in report["gates"].values() for gate in ("aa","overhead")):
        report["outcome"] = "kabul_kapısı_geçilmedi"
        return

    for i,order in enumerate(("ABBA","BAAB")):
        xe.until(started,18+2*i)
        block = []
        report["comparison"].append(block)
        for j,actor in enumerate(order,1):
            arm = run_worker(capture,runtime,folder/f"cmp{i+1}-{j}-{actor}",owner,actor,
                             f"cmp{i+1}",CALLS,False,True,min(started+1560,perf_counter()+45),expected_context)
            block.append(arm)
            study.store(folder/"session.json",report)
        print(f"İstemciler arası karşılaştırma bloku {i+1}/2 tamamlandı.",flush=True)
    report["outcome"] = "karşılaştırma_tamamlandı"


def previous_archive():
    prior = study.previous.prior_evidence()
    for leaf in ("sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309", "sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f"):
        folder = ROOT/".dbpilot-validation"/leaf
        manifest = json.loads((folder/"sha256.json").read_bytes())
        if any(study.previous.file_hash(folder/name) != checksum for name, checksum in manifest.items()):
            raise study.SafetyError(f"Önceki arşivin manifesti eşleşmedi: {leaf}")
        prior[leaf] = {"files":len(manifest),"manifest":study.previous.file_hash(folder/"sha256.json")}
    return prior


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", required=True)
    parser.add_argument("--assembly", type=Path, required=True)
    parser.add_argument("--resume-startup", type=Path)
    args = parser.parse_args()
    assembly = args.assembly.resolve()
    if not assembly.is_relative_to(ROOT/".dbpilot-validation") or assembly.name != "PairedMeasure.dll":
        raise study.SafetyError("Yalnız çalışma alanındaki onaylı ölçüm derlemesi kullanılabilir.")
    if " ".join((WORKERS/"siparis_okuma.sql").read_text(encoding="utf-8").split()) != xe.NORMAL_SQL:
        raise study.SafetyError("İki işçinin sorgusu mevcut laboratuvar sözleşmesine uymuyor.")
    os.environ["DOTNET_ROOT"] = str(study.previous.DOTNET.parent)
    os.environ["DOTNET_GENERATE_ASPNET_CERTIFICATE"] = "false"
    os.environ["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    parent = ROOT/".dbpilot-validation/paired-measurement"
    recovery = None
    if args.resume_startup:
        attempt = args.resume_startup.resolve()
        if attempt.parent != parent.resolve() or not attempt.name.startswith("run-"):
            parser.error("Yalnız bu tanının arşivlenmiş başlangıç girişimi sürdürülebilir.")
        prior = json.loads((attempt/"session.json").read_bytes())
        manifest = json.loads((attempt/"sha256.json").read_bytes())
        if (prior["status"] != "eksik" or prior["preflight"] or prior["blocks"] or not prior["cleanup"]["removed"]
                or prior["remaining_target_sessions"]
                or not prior["failure"].startswith("SafetyError: İşçi hazırken SQL oturumu güvenli değil:")
                or any(study.previous.file_hash(attempt/name) != checksum for name,checksum in manifest.items())):
            parser.error("Girişim ölçümsüz ve temiz kapanmış bir başlatma denemesi olarak doğrulanamadı.")
        worker = json.loads((attempt/"preflight-A/worker-result.json").read_bytes())
        if worker["completed"] or worker["measurementStart"]:
            parser.error("Geçmişte ölçülmüş bir kol yeniden başlatılamaz.")
        recovery = {"archive": attempt.name, "budget_started_utc": prior.get("budget_started_utc",prior["started_utc"])}
    token = uuid4().hex
    folder = parent/f"run-{token}"
    folder.mkdir(parents=True)
    runtime = parent/f"runtime-{token}"
    shutil.copytree(study.previous.PACKAGE/"tools/net10.0/any",runtime)
    shutil.copy2(assembly,runtime/assembly.name)
    contract = folder/"source"
    shutil.copytree(WORKERS,contract,ignore=shutil.ignore_patterns("__pycache__","bin","obj"))
    for path in (Path(__file__),source,Path(study.__file__)):
        shutil.copy2(path,contract/path.name)
    old = json.loads((xe.PREVIOUS_RUN/"session.json").read_bytes())
    owner = old["restore"]["owner"]
    archive = previous_archive()
    study.store(folder/"preregistration.json",{"target":study.DATABASE,"cap_s":CAP_SECONDS,"workers":APPS,
        "calls":CALLS,"warmups":WARMUPS,"diagnostic_calls":160,"block_start_minutes":START_MINUTES,
        "roles_A":ORDER,"roles_B":[ORDER[(i+3)%6] for i in range(6)],"overhead_pct":5,"aa_pct":5,
        "ci_pct":95,"bootstrap_draws":10000,"seed":20261211,"comparison_orders":["ABBA","BAAB"],
        "csharp_sha256":study.previous.file_hash(assembly),"training_eligible":False})

    now = datetime.now(UTC)
    budget_started = datetime.fromisoformat(recovery["budget_started_utc"]) if recovery else now
    elapsed = (now-budget_started).total_seconds()
    if not 0 <= elapsed < 115:
        parser.error("Ön denetimi sürdürmek için ayrılan başlangıç bütçesi doldu.")
    started = perf_counter()-elapsed
    report = {"status":"başladı","started_utc":study.previous.utc(),"budget_started_utc":budget_started.isoformat(),
              "startup_recovery": recovery,"prior_before":archive,"preflight":[],"blocks":[],"comparison":[]}
    print(folder,flush=True)
    study.pyodbc.pooling = False
    lab = study.Lab(study.pyodbc.connect)
    capture = None
    try:
        with lab.exclusive() as master:
            inventory = study.inventory(master)
            sessions = xe.existing_sessions(master)
            database_id,directory = xe.verify_catalog(master)
            if shutil.disk_usage(ntpath.splitdrive(directory)[0]+"\\").free < 1024**3 or study.fingerprint(owner) != old["target_after"]:
                raise study.SafetyError("İkiz bütünlüğü veya XE dosya alanı doğrulanamadı.")
            report["dbid"] = database_id
            capture = xe.Capture(master,lab,token,directory,database_id,started+1650,folder)
            try:
                capture.create(folder)
                run(folder,capture,runtime,owner,report,started)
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
            with lab.session(safety.Target.MASTER) as master:
                report["cleanup"] = xe.cleanup(master,capture.name)
        if report.get("blocks") and not report.get("gates") and any(len(block)==6 for block in report["blocks"]):
            report["gates"] = evaluate(report["blocks"])
        report["prior_after"] = previous_archive()
        report["elapsed_s"] = perf_counter()-started
        report["finished_utc"] = study.previous.utc()
        if report["elapsed_s"] >= CAP_SECONDS:
            report.update(status="eksik",failure="Ön kayıtlı süre sınırı aşıldı.")
        study.store(folder/"session.json",report)
        study.publish_hashes(folder)
    return int(report["status"] != "tamamlandı")


if __name__ == "__main__":
    raise SystemExit(main())
