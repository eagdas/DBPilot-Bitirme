"""Sabit süreli, ön kayıtlı 5B.4 okuma doğrulaması."""

from argparse import ArgumentParser
from dataclasses import asdict
from hashlib import sha256
from itertools import permutations
import json
from math import ceil, log, log1p
from pathlib import Path
from statistics import median, stdev
from time import perf_counter_ns, sleep
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import LAB
from ..results import error_info
from ..safety import FIXED_WINDOW_TWINS, Lab, SafetyError, atomic_owner, require_owner
from ..scenario import capture, digest, store
from ..twins import prepare, restore_twin, snapshot, verify_index_delta
from .reliability import backup_layout, ensure_complete, verify_restore_block
from .runner import run_arm
from .statistics import effects
from .study import environment, install, make_recipes, publish_hashes


TARGET = FIXED_WINDOW_TWINS[1]
BASE_ROLES = ("ref", "a", "b")
INDEX_ROLES = ("ref", "a", "candidate_ref", "candidate")
BASE_ORDERS = tuple(permutations(BASE_ROLES))
INDEX_ORDERS = tuple(tuple(INDEX_ROLES[i] for i in order) for order in (
    (0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1)))
POLICY = {
    "protocol": "s5b4-fixed-window-v1", "seed": 20261211054, "equivalence_pct": 5,
    "max_overhead_pct": 5, "bootstrap_draws": 10000, "min_blocks": 8, "max_blocks": 12,
    "pilot_windows_s": (4, 8), "pilot_blocks": 2, "pilot_budget_s": 350,
    "long_study_window_s": 12, "study_budget_cap_s": 1680, "minimum_matrix_cap_s": 2220,
    "epochs": 2, "epoch_gap_s": 60,
    "warmup_calls_per_client": 48, "fixed_recipe": "siparis_okuma",
    "clock_tolerance": "max(50 ms, pencerenin %2’si)",
    "state_preparation": "her kol aynı yedek ve fiziksel hedef, kümelenmiş tarama ve 48 doğrulanmış ısınma çağrısı",
    "stop": "Hata, sözleşme süresinin veya ön kayıtlı blok sayısının dolması. Otomatik tekrar yok.",
    "training_eligible": False,
}


def elapsed(start):
    return (perf_counter_ns() - start) / 1e9


def remaining(deadline):
    return (deadline - perf_counter_ns()) / 1e9


def budget_guard(deadline, reserve=0):
    if remaining(deadline) <= reserve:
        raise TimeoutError("5B.4 ön kayıtlı süre bütçesi yeni pencereye yetmiyor.")


def analyze(blocks, *, indexed=False, min_blocks=POLICY["min_blocks"]):
    def contrast(numerator, denominator):
        return effects([(block["rates"][denominator], block["rates"][numerator]) for block in blocks],
                       seed=POLICY["seed"], bound_pct=POLICY["equivalence_pct"],
                       min_blocks=min_blocks, draws=POLICY["bootstrap_draws"])

    def within_overhead(effect):
        return (effect["ci95_pct"] is not None and stdev(effect["paired_change_pct"]) > 0
                and max(effect["median_pct"], effect["ci95_pct"][1]) <= POLICY["max_overhead_pct"])

    duration_valid = all(block["clock_ok"] for block in blocks)
    # Sabit süre oranı, aynı miktarda işin süre ek yükünü (ref hızı / kayıtlı hız - 1) tahmin eder.
    baseline_overhead = contrast("ref", "a")
    result = {"clock_ok": duration_valid, "baseline_overhead": baseline_overhead,
              "baseline_overhead_pass": duration_valid and within_overhead(baseline_overhead)}
    if indexed:
        candidate_overhead = contrast("candidate_ref", "candidate")
        result.update(candidate_overhead=candidate_overhead, ab=contrast("candidate", "a"),
                      candidate_overhead_pass=duration_valid and within_overhead(candidate_overhead))
        result["accepted"] = result["baseline_overhead_pass"] and result["candidate_overhead_pass"]
    else:
        result["aa"] = contrast("b", "a")
        result["accepted"] = result["baseline_overhead_pass"] and result["aa"]["decision"] == "eşdeğer"
    return result


def log_spread(blocks):
    return max(stdev(log(block["rates"][b]/block["rates"][a]) for block in blocks)
               for a, b in (("a", "b"), ("a", "ref")))


def study_design(pilot):
    selected = {}
    for clients in (1, 4):
        cases = [pilot["cases"][f"read{clients}-{seconds}s"]["blocks"] for seconds in POLICY["pilot_windows_s"]]
        short, long = cases
        short_noise = log_spread(short)
        incomplete_long = len(long) < POLICY["pilot_blocks"]
        noise = short_noise if incomplete_long else log_spread(long)
        long_seconds = POLICY["pilot_windows_s"][-1]
        window_s = (POLICY["long_study_window_s"] if incomplete_long or noise > 0.065 or not all(b["clock_ok"] for b in long)
                    else long_seconds)
        requested = POLICY["max_blocks"] if noise > 0.045 else POLICY["min_blocks"]
        approx = ceil((1.96*noise/log1p(POLICY["equivalence_pct"]/100))**2)
        prep = max(1.0, median(block["elapsed_s"]/3 - long_seconds for block in long))
        selected[f"read{clients}"] = {"window_s": window_s, "blocks": POLICY["min_blocks"], "wanted": requested,
                                       "pilot_log_sd_short": short_noise, "pilot_log_sd_long": None if incomplete_long else noise,
                                       "pilot_full_long_blocks": len(long), "approx_blocks": approx, "prep_per_arm_s": prep}

    def projected():
        one, four = selected["read1"], selected["read4"]
        aa = sum(3*p["blocks"]*(p["window_s"]+p["prep_per_arm_s"]) for p in selected.values())
        ab = 4*one["blocks"]*(one["window_s"]+one["prep_per_arm_s"]+1)
        return ceil(1.15*(aa+ab) + 3*POLICY["epoch_gap_s"] + 55)

    minimum = projected()
    if minimum > POLICY["minimum_matrix_cap_s"]:
        raise ValueError("Referans pilot, en küçük onay matrisinin kaynak bütçesine sığmadığını gösteriyor.")
    if minimum <= POLICY["study_budget_cap_s"]:
        for entry in selected.values():
            entry["blocks"] = entry["wanted"]
            if projected() > POLICY["study_budget_cap_s"]:
                entry["blocks"] = POLICY["min_blocks"]
    return {"cases": selected, "budget_s": projected(), "minimum_matrix_projection_s": minimum,
            "pilot_status": pilot.get("status"), "pilot_in_confirmation": False}


def roles_for(number, indexed, n):
    if indexed:
        return INDEX_ORDERS[number % len(INDEX_ORDERS)]
    if n == 12:
        return BASE_ORDERS[number % len(BASE_ORDERS)]
    balanced = (0, 3, 4, 1, 2, 5, 0, 3)
    return BASE_ORDERS[balanced[number % len(balanced)]]


def verified_snapshot(lab, owner, source, indexed, target=TARGET):
    with lab.session(target) as connection:
        require_owner(connection, target, owner)
        measured = snapshot(connection, target, LAB, clustered_scan=True)
    if indexed:
        verify_index_delta(measured, source, LAB.index, LAB)
    elif measured != source:
        raise SafetyError("Sabit pencere ikizi, doğrulanmış yedek içeriğine uymuyor.")
    return digest(measured.export())


def reset(lab, master, owner, backup, logical, target=TARGET):
    master.timeout = 120
    try:
        return restore_twin(lab, master, target, owner, backup, logical)
    finally:
        master.timeout = lab.timeout


def run_block(folder, lab, master, owner, source, backup, logical, recipes, role_order, seconds, deadline, *,
              target=TARGET, tag="5b4-fixed-read", boundary_probe=None, observed_roles=()):
    if (bool(boundary_probe) != bool(observed_roles)
            or not set(observed_roles).issubset(role_order)
            or any(role.endswith("ref") for role in observed_roles)):
        raise ValueError("Sınır gözlemcisi yalnız planlanan kayıtlı kollarda kullanılabilir.")
    folder.mkdir(parents=True)
    start = perf_counter_ns()
    warm = [[0]*POLICY["warmup_calls_per_client"] for _ in recipes]
    schedules = [[0] for _ in recipes]
    store(folder/"plan.json", {"order": role_order, "target": target.value, "window_s": seconds, "tag": tag,
                               "schedule": "tek sorgu ve parametre kümesini pencere sonuna dek tekrarla",
                               "recipes": [[asdict(work) for work in recipe] for recipe in recipes],
                               "warmup_plans": warm, "observed_roles": observed_roles})
    raw = {"order": role_order, "started_utc": utc(), "arms": {}}
    for role in role_order:
        budget_guard(deadline, reserve=seconds)
        item = raw["arms"][role] = {"started_utc": utc(), "validation": {}}
        try:
            began = perf_counter_ns()
            item["restore"] = reset(lab, master, owner, backup, logical, target=target)
            item["restore_s"] = elapsed(began)
            indexed = role.startswith("candidate")
            if indexed:
                item["index_cost"] = install(lab, target, owner, LAB, LAB.index)
            began = perf_counter_ns()
            item["validation"]["before_sha256"] = verified_snapshot(lab, owner, source, indexed, target=target)
            item["validation"]["before_s"] = elapsed(began)
            began = perf_counter_ns()
            item["measure"] = run_arm(
                lab, target, owner, folder/role, tag, recipes, schedules, "reference" if role.endswith("ref") else "packed",
                warmup_plans=warm, stability=True, deadline_ns=deadline, window_ns=seconds*1_000_000_000,
                boundary_probe=boundary_probe if role in observed_roles else None)
            item["measure_total_s"] = elapsed(began)
            ensure_complete(item["measure"])
            began = perf_counter_ns()
            item["validation"]["after_sha256"] = verified_snapshot(lab, owner, source, indexed, target=target)
            item["validation"]["after_s"] = elapsed(began)
            if item["validation"]["before_sha256"] != item["validation"]["after_sha256"]:
                raise SafetyError("Sabit pencere kolunun başlangıç ve bitiş özeti farklı.")
        except Exception as error:
            item["failure"] = error_info(error)
            raise
        finally:
            item["finished_utc"] = utc()
            store(folder/"block.json", raw)
    measures = {role: item["measure"] for role, item in raw["arms"].items()}
    return {"elapsed_s": elapsed(start), "started_utc": raw["started_utc"], "finished_utc": utc(),
            "rates": {role: measure["throughput"] for role, measure in measures.items()},
            "calls": {role: sum(w["done"] for w in measure["workers"]) for role, measure in measures.items()},
            "clock_ok": all(m["fixed_window_clock"]["on_time"] for m in measures.values()),
            "clock": {role: m["fixed_window_clock"] for role, m in measures.items()},
            "comparable_window_s": seconds}


def enroll(root, lab, master, owner, prepared, recipes, report, case, clients, seconds, n, deadline, *, indexed=False, pilot=False):
    source, backup, logical = prepared
    state = report["cases"][case] = {"blocks": [], "window_s": seconds, "clients": clients, "epochs": []}
    epoch_started = utc()
    state["epochs"].append(epoch_started)
    for number in range(n):
        if not pilot and number == n//2:
            gap = POLICY["epoch_gap_s"]
            budget_guard(deadline, reserve=gap+seconds)
            sleep(gap)
            epoch_started = utc()
            state["epochs"].append(epoch_started)
        order = roles_for(number, indexed, n)
        if pilot and number == 1:
            order = tuple(reversed(BASE_ORDERS[0]))
        folder = root/case/f"{number+1:02}"
        block = run_block(folder, lab, master, owner, source, backup, logical, recipes[:clients], order, seconds, deadline)
        block["epoch_started_utc"] = epoch_started
        state["blocks"].append(block)
        store(root/"study.json", report)
        print(f"5B.4 {case} {number+1}/{n}", flush=True)
    state["analysis"] = analyze(state["blocks"], indexed=indexed)
    store(root/"study.json", report)
    return state["analysis"]


def load_pilot(path, base):
    path = path.resolve()
    if path.name != "study.json" or path.parent.parent != base.resolve() or not path.parent.name.startswith("pilot-"):
        raise ValueError("Onay için bu çalışma alanındaki 5B.4 pilot yolu gerekir.")
    payload = path.read_bytes()
    checksum = sha256(payload).hexdigest()
    expected = json.loads(path.with_name("sha256.json").read_bytes())
    data = json.loads(payload)
    if (expected.get("study.json") != checksum or data.get("protocol") != POLICY["protocol"]
            or data.get("phase") != "pilot"):
        raise ValueError("Pilot protokolü veya SHA-256 özeti geçersiz.")
    if not usable_pilot(data):
        raise ValueError("Onay için yeterli, bütünlüğü doğrulanmış gürültü pilotu gerekir.")
    return data, checksum


def usable_pilot(data):
    checksums = data.get("integrity", {})
    if (set(checksums) != {target.value for target in (*FIXED_WINDOW_TWINS, LAB.source)}
            or len(set(checksums.values())) != 1 or not data.get("connection_diagnostic")):
        return False
    if data.get("status") != "tamamlandı":
        failure = data.get("failure", {})
        budget_ends = {"5B.4 ön kayıtlı süre bütçesi yeni pencereye yetmiyor.",
                       "Sabit ölçüm penceresi ön kayıtlı bütçeye sığmıyor."}
        if failure.get("error_type") != "TimeoutError" or failure.get("error") not in budget_ends:
            return False
    for clients in (1, 4):
        for position, seconds in enumerate(POLICY["pilot_windows_s"]):
            blocks = data.get("cases", {}).get(f"read{clients}-{seconds}s", {}).get("blocks", [])
            minimum = 1 if position and data["status"] != "tamamlandı" else POLICY["pilot_blocks"]
            if not minimum <= len(blocks) <= POLICY["pilot_blocks"]:
                return False
    return True


def run(workspace, folder, owner, report, selected, deadline):
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    with lab.exclusive() as master:
        if monitor_sessions(master):
            raise SafetyError("Panel toplayıcıları sabit süreli ölçüm öncesinde kapalı olmalı.")
        report["environment"] = environment(workspace, master)
        with ZipFile(folder/"protocol-source.zip", "x", compression=ZIP_DEFLATED) as source_zip:
            for name in report["environment"]["code_sha256"]:
                source_zip.write(workspace/name, name)
        setup = report["setup"] = {}
        source = prepare(lab, master, owner, uuid4().hex, setup, LAB, fixed_window=True)
        backup = setup["backup"]["file"]
        logical = backup_layout(master, backup)
        prepared = source, backup, logical
        try:
            report["connection_diagnostic"] = verify_restore_block(lab, master, owner, backup, logical, target=TARGET)
            recipes = [[client[0]] for client in make_recipes(lab, LAB, TARGET, clients=4)]
            if len(recipes) != 4 or any(recipe != [LAB.workloads[0]] for recipe in recipes):
                raise SafetyError("5B.3'te kullanılan sabit okuma şablonu ve parametreleri doğrulanamadı.")
            if report["phase"] == "pilot":
                for clients in (1, 4):
                    for seconds in POLICY["pilot_windows_s"]:
                        enroll(folder, lab, master, owner, prepared, recipes, report, f"read{clients}-{seconds}s",
                               clients, seconds, POLICY["pilot_blocks"], deadline, pilot=True)
            else:
                first, fourth = (selected["cases"][case] for case in ("read1", "read4"))
                first_result = enroll(folder, lab, master, owner, prepared, recipes, report, "read1",
                                      1, first["window_s"], first["blocks"], deadline)
                report["index_gate"] = "açık" if first_result["accepted"] else "A/A veya kalibrasyon belirsiz"
                if first_result["accepted"]:
                    try:
                        enroll(folder, lab, master, owner, prepared, recipes, report, "read1-index",
                               1, first["window_s"], first["blocks"], deadline, indexed=True)
                    finally:
                        report["final_index_reset"] = reset(lab, master, owner, backup, logical)
                enroll(folder, lab, master, owner, prepared, recipes, report, "read4",
                       4, fourth["window_s"], fourth["blocks"], deadline)
        finally:
            report["integrity"] = {target.value: digest(capture(lab, LAB, target).export())
                                   for target in (*FIXED_WINDOW_TWINS, LAB.source)}
            if any(checksum != digest(source.export()) for checksum in report["integrity"].values()):
                raise SafetyError("5B.4 ikizlerinin veya kaynağın başlangıç ve bitiş içeriği farklı.")
            if monitor_sessions(master):
                raise SafetyError("Panel toplayıcısı çalışma sırasında açıldı.")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=("pilot", "study"))
    parser.add_argument("--pilot", type=Path)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    workspace = Path(__file__).resolve().parents[4]
    base = workspace/".dbpilot-stage5b4"
    selected, checksum = {"budget_s": POLICY["pilot_budget_s"]}, None
    if args.phase == "study":
        if args.pilot is None:
            parser.error("Onay için bütünlüğü doğrulanmış pilotun study.json dosyası gerekir.")
        try:
            pilot, checksum = load_pilot(args.pilot, base)
            selected = study_design(pilot)
        except (OSError, ValueError, KeyError) as error:
            parser.error(str(error))
    folder = base/f"{args.phase}-{uuid4().hex}"
    folder.mkdir(parents=True)
    store(folder/"preregistration.json", {**POLICY, "phase": args.phase, "design": selected,
                                         "pilot_sha256": checksum, "registered_utc": utc()})
    owner = atomic_owner(base/"owner-id.txt")
    print(f"5B.4 kayıt dizini: {folder}", flush=True)
    report = {"protocol": POLICY["protocol"], "phase": args.phase, "status": "başladı",
              "started_utc": utc(), "label": args.label, "cases": {}, "training_eligible": False}
    try:
        run(workspace, folder, owner, report, selected, perf_counter_ns()+selected["budget_s"]*1_000_000_000)
        report["status"] = "tamamlandı"
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(folder/"study.json", report)
        publish_hashes(folder)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
