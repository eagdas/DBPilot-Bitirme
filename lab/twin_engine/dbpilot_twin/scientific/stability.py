"""Aşama 5B.1 için ön kayıtlı pilot, kararlılık ve kabul deneyleri."""

from argparse import ArgumentParser
from dataclasses import asdict
from hashlib import sha256
import json
from math import ceil, log, log1p
from pathlib import Path
from random import Random
from statistics import median, stdev
from time import perf_counter_ns, sleep
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import ADVENTUREWORKS, LAB
from ..results import error_info
from ..safety import Lab, SafetyError, STABILITY_TWINS, atomic_owner
from ..scenario import capture, store
from ..twins import prepare
from .faults import fault_probes
from .runner import run_arm
from .statistics import effects
from .study import catalog, commit_pilot, environment, install, make_recipes, plan, publish_hashes, restore_pair, verify
from .telemetry import sql_probe


SEED = 20261210521
AA_CASES = (("read90", 4), ("mixed", 8))
CAL_CASES = {"lab": (("read", 1, 1), ("insert", 4, 1), ("update", 8, 1), ("mixed", 4, 0)),
             "adventureworks": (("insert", 4, 0), ("update", 8, 1))}
POLICY = {"protocol": "s5b1-stability-v1", "seed": SEED, "equivalence_pct": 5, "overhead_pct": 5,
          "pilot_pair_blocks": 4, "pilot_calls": 240, "min_blocks": 8, "max_blocks": 12, "calibration_blocks": 8,
          "close_period_gap_s": 15, "warmup_per_template_per_worker": 24, "planned_wall_s": 6, "min_observed_wall_s": 4,
          "max_calls_per_client": 3000, "pilot_budget_s": 720, "study_budget_s": 1620, "commit_blocks": 4,
          "training_eligible": False, "stop": "Hata veya bütçe bitişinde dur. A/A ve ek yük kabulü geçmezse indeks A/B açılmaz."}


def warmups(schedules, seed):
    noise = Random(seed)
    per_template = POLICY["warmup_per_template_per_worker"]
    result = []
    for sequence in schedules:
        active = sorted(set(sequence))
        warmed = []
        for _ in range(per_template):
            wave = active.copy()
            noise.shuffle(wave)
            warmed.extend(wave)
        result.append(warmed)
    return result


def roles(block):
    """Dört blokta mantıksal etiket, fiziksel kopya ve açılış sırası dengelenir."""
    swap = block % 4 in (2, 3)
    order = ("a", "b") if block % 4 in (0, 2) else ("b", "a")
    return swap, order


def derive_design(pilot):
    """Yalnız pilot varyansı ve hızı kullanır, onay sonuçları tasarımı değiştirmez."""
    design = {"aa": {}, "calibration": {}, "ab_fallback": {}, "journal": "packed"}
    for key, outcome in pilot["aa"].items():
        ratios = [log(pair["physical_rates"][1] / pair["physical_rates"][0]) for pair in outcome["blocks"]]
        sigma = stdev(ratios)
        approx = ceil((1.96 * sigma / log1p(POLICY["equivalence_pct"] / 100)) ** 2)
        blocks = min(POLICY["max_blocks"], max(POLICY["min_blocks"], 4 * ceil(approx / 4)))
        clients = outcome["clients"]
        calls = planned_calls([rate for item in outcome["blocks"] for rate in item["physical_rates"]], clients)
        design["aa"][key] = {"pilot_log_sd": sigma, "unbounded_approx_blocks": approx, "blocks": blocks, "calls": calls}
    for key, item in pilot["calibration_rates"].items():
        design["calibration"][key] = planned_calls([item["throughput"]], item["clients"])
    for key, item in pilot["journals"].items():
        design["ab_fallback"][key] = planned_calls([v["arms"]["packed"]["throughput"] for v in item], 4)
    return design


def planned_calls(rates, clients):
    calls = 20 * ceil(median(rates) / clients * POLICY["planned_wall_s"] / 20)
    return min(POLICY["max_calls_per_client"], max(480, calls))


def eligible_window(arms):
    return min(arm["wall_seconds"] for arm in arms.values()) >= POLICY["min_observed_wall_s"]


def execute_block(folder, lab, owner, targets, order, recipes, schedule, *, seed, tag, deadline,
                  mode="packed", warmup=1, transaction="rollback", modes=None, before_arm=None, extra_warmup=()):
    if perf_counter_ns() >= deadline:
        raise TimeoutError("Ön kayıtlı çalışma bütçesi tükendi.")
    if extra_warmup and (not warmup or not set(extra_warmup) <= set(order)):
        raise ValueError("Ek ısınma yalnız ölçüm bloğunun ısınan kollarına uygulanabilir.")
    folder.mkdir(parents=True)
    warm = warmups(schedule, seed + 17) if warmup else None
    extra = [a + b for a, b in zip(warm, warmups(schedule, seed + 29), strict=True)] if extra_warmup else None
    modes = modes or dict.fromkeys(order, mode)
    store(folder/"plan.json", {"seed": seed, "sql_tag": tag, "targets": targets, "order": order, "modes": modes,
                              "schedule": schedule, "warmup": warm,
                              **({"extra_warmup_arms": extra_warmup, "extra_warmup_plan": extra} if extra else {}),
                              "transaction": transaction,
                              "recipes": [[asdict(work) for work in inst] for inst in recipes]})
    result = {"started_utc": utc(), "arms": {}, "seed": seed, "order": order}
    for name in order:
        if perf_counter_ns() >= deadline:
            raise TimeoutError("Ön kayıtlı kol bütçesi tükendi.")
        if before_arm:
            result.setdefault("before_arm", {})[name] = before_arm(name, targets[name])
            store(folder/"block.json", result)
            if perf_counter_ns() >= deadline:
                raise TimeoutError("Kol hazırlığı sonrasında ön kayıtlı bütçe tükendi.")
        arm = run_arm(lab, targets[name], owner, folder/name, tag, recipes, schedule, modes[name], warmup=0,
                      warmup_plans=extra if name in extra_warmup else warm, transaction=transaction, stability=True, deadline_ns=deadline)
        result["arms"][name] = arm
        store(folder/"block.json", result)
        if not arm["complete"]:
            cause = next((item for item in arm["errors"] if not item["cancelled_barrier"]), None)
            if cause and cause["error_type"] == "TimeoutError" and "bütçesi tükendi" in cause["error"]:
                raise TimeoutError(f"{folder.name}/{name} {cause['error']}")
            raise SafetyError(f"Ölçüm kolu tamamlanmadı {folder.name}/{name} {cause or arm['errors'][:1]}")
    digests = {tuple(w["result_sha256"] for w in arm["workers"]) for arm in result["arms"].values()}
    if len(digests) != 1:
        raise SafetyError("Aynı çağrı planının doğrulanmış sonuç özetleri farklı.")
    result.update(finished_utc=utc(), outcome_sha256=list(digests.pop()))
    store(folder/"block.json", result)
    return result


def aa_series(folder, lab, master, owner, profile, recipes, scenario, clients, size, total, *, pilot, deadline, tag):
    pair = STABILITY_TWINS[profile.source]
    records = []
    cut = 4 if total == 12 else total // 2
    for number in range(total):
        seed = SEED + (19_000 if pilot else 71_000) + number * 173 + clients * 409 + (0 if profile is LAB else 8191)
        if number == cut:
            sleep(POLICY["close_period_gap_s"])
        swap, order = roles(number)
        targets = dict(zip(("a", "b"), pair[::-1] if swap else pair, strict=True))
        body = execute_block(folder/f"{number+1:02}", lab, owner, targets, order, recipes[:clients],
                             plan(scenario, clients, size, seed), seed=seed, tag=tag, deadline=deadline,
                             mode="reference" if pilot else "packed")
        arms = body["arms"]
        rates = {entry["target"]: entry["throughput"] for entry in arms.values()}
        records.append({"physical_rates": [rates[x.value] for x in pair], "logical_rates": [arms[x]["throughput"] for x in ("a", "b")],
                        "ordered_rates": [arms[x]["throughput"] for x in order], "role_swap": swap, "period": 1 + (number >= cut),
                        "physical_first": arms[order[0]]["target"], "window_ok": eligible_window(arms),
                        "windows_cpu": [arms[x]["windows_cpu_busy_pct"] for x in order],
                        "arm_wall": [arms[x]["wall_seconds"] for x in order]})
    result = {"clients": clients, "calls": size, "blocks": records,
              "sql_after": {target.value: sql_probe(master, target, f"/* DBPilot5B {tag} ") for target in pair}}
    for key in ("physical_rates", "logical_rates", "ordered_rates"):
        result[key] = effects([block[key] for block in records], seed=SEED, min_blocks=POLICY["min_blocks"])
    # Fiziksel kopya ve başlangıç sırasındaki etki, dengeli etiketlerin ortalamasıyla gizlenmemeli.
    result["passed"] = (not pilot and all(block["window_ok"] for block in records)
                        and all(result[key]["decision"] == "eşdeğer" for key in ("physical_rates", "logical_rates", "ordered_rates")))
    store(folder/"series.json", result)
    return result


def journal_pilot(folder, lab, owner, target, recipes, tag, deadline):
    sequence = ("reference", "light", "packed", "spool")
    orders = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))
    measures = []
    for number, order in enumerate(orders):
        seed = SEED + 43_021 + number * 173
        labels = tuple(sequence[i] for i in order)
        measures.append(execute_block(folder/f"{number+1:02}", lab, owner, dict.fromkeys(labels, target), labels,
                                      recipes[:4], plan("mixed", 4, POLICY["pilot_calls"], seed), seed=seed, tag=tag,
                                      deadline=deadline, modes=dict(zip(labels, labels, strict=True))))
    return measures


def calibration(folder, lab, owner, target, recipes, scenario, clients, size, tag, deadline):
    blocks = []
    for number in range(POLICY["calibration_blocks"]):
        seed = SEED + 101_311 + number * 173 + clients * 409
        order = ("reference", "packed") if number % 4 in (0, 3) else ("packed", "reference")
        body = execute_block(folder/f"{number+1:02}", lab, owner, dict.fromkeys(order, target), order, recipes[:clients],
                             plan(scenario, clients, size, seed), seed=seed, tag=tag, deadline=deadline,
                             modes=dict(zip(order, order, strict=True)))
        arms = body["arms"]
        blocks.append({"reference": arms["reference"]["wall_seconds"], "packed": arms["packed"]["wall_seconds"],
                       "window_ok": eligible_window(arms), "order": order})
    pairs = [(block["reference"], block["packed"]) for block in blocks]
    analysis = effects(pairs, seed=SEED)
    # Onay ölçütü önceki medyan hedefini korur. Belirsizlik ayrıca aralığın üst sınırıyla sınanır.
    passed = all(block["window_ok"] for block in blocks) and analysis["median_pct"] <= POLICY["overhead_pct"] \
        and analysis["ci95_pct"][1] <= POLICY["overhead_pct"]
    result = {"calls": size, "clients": clients, "target": target.value, "blocks": blocks, "analysis": analysis, "passed": passed}
    store(folder/"series.json", result)
    return result


def ab_series(folder, lab, master, owner, profile, baseline, backup, recipes, index, scenario, size, tag, deadline):
    targets = dict(zip(("a", "b"), STABILITY_TWINS[profile.source], strict=True))
    restore_pair(lab, master, owner, profile, backup, STABILITY_TWINS)
    cost = install(lab, targets["b"], owner, profile, index)
    expected = verify(lab, profile, baseline, index, STABILITY_TWINS)
    arms_by_block = []
    for number in range(POLICY["min_blocks"]):
        seed = SEED + 131_071 + number * 173
        _, order = roles(number)
        body = execute_block(folder/f"{number+1:02}", lab, owner, targets, order, recipes[:4], plan(scenario, 4, size, seed),
                             seed=seed, tag=tag, deadline=deadline)
        arms_by_block.append(body["arms"])
    if verify(lab, profile, baseline, index, STABILITY_TWINS) != expected:
        raise SafetyError("A/B seri sonunda veri veya indeks özeti değişti.")
    summary = {"index": asdict(index), "index_cost": cost, "window_ok": all(map(eligible_window, arms_by_block)),
               "before_after": expected, "throughput": effects([tuple(x[k]["throughput"] for k in ("a", "b")) for x in arms_by_block], seed=SEED)}
    summary["phase_medians_by_arm"] = {name: {metric: median(block[name]["phase_totals"][metric] for block in arms_by_block)
                                              for metric in arms_by_block[0][name]["phase_totals"]} for name in ("a", "b")}
    for scope in ("tum", "okuma", "ekleme", "guncelleme"):
        summary[scope] = {metric: effects([tuple(x[k]["summaries"][scope]["client_us"][metric] for k in ("a", "b"))
                                           for x in arms_by_block], seed=SEED, direction="lower") for metric in ("median", "p95")}
    store(folder/"series.json", summary)
    return summary


def run_commits(directory, lab, master, owner, original, backup, report, deadline, *, completed=0):
    restore_pair(lab, master, owner, LAB, backup, STABILITY_TWINS)
    for n in range(completed, POLICY["commit_blocks"]):
        if perf_counter_ns() >= deadline:
            raise TimeoutError("Ön kayıtlı COMMIT bütçesi tükendi.")
        _, order = roles(n)
        install(lab, STABILITY_TWINS[LAB.source][1], owner, LAB, LAB.index)

        def commit_runner(folder, engine, run_owner, targets, ordering, recipes, schedules, **options):
            return execute_block(folder, engine, run_owner, targets, ordering, recipes, schedules,
                                 seed=SEED+n, tag="5b1-commit", deadline=deadline, **options)

        key = f"lab/commit-{n+1}"
        result = commit_pilot(directory/key, lab, master, owner, original, backup, targets=STABILITY_TWINS,
                              ordering=order, mode="packed", runner=commit_runner, protocol="s5b1-commit-verification-v1")
        report["commit"].append({"path": key, "final_rows": result["final_rows"], "order": order})
        print(f"COMMIT {key}: {result['final_rows']} sipariş", flush=True)
        store(directory/"study.json", report)


def run_phase(directory, lab, master, owner, report, design, deadline):
    pilot = report["phase"] == "pilot"
    states = {}
    for profile in (LAB, ADVENTUREWORKS):
        name = profile.name
        root_profile = directory/name
        root_profile.mkdir()
        state = report["profiles"][name] = {}
        original = prepare(lab, master, owner, uuid4().hex, state, profile, stability=True)
        pair = STABILITY_TWINS[profile.source]
        recipes = make_recipes(lab, profile, pair[0], 8)
        states[name] = (original, state["backup"]["file"], recipes)
        before = verify(lab, profile, original, None, STABILITY_TWINS)
        for scenario, clients in AA_CASES:
            key = f"{name}/{scenario}-{clients}"
            size = POLICY["pilot_calls"] if pilot else design["aa"][key]["calls"]
            blocks = POLICY["pilot_pair_blocks"] if pilot else design["aa"][key]["blocks"]
            report["aa"][key] = aa_series(directory/key, lab, master, owner, profile, recipes, scenario, clients, size, blocks,
                                          pilot=pilot, deadline=deadline, tag=f"5b1-{report['phase']}-{name}-{scenario}")
            print(f"A/A {key}: {report['aa'][key]['physical_rates']['decision']}", flush=True)
            store(directory/"study.json", report)
        if pilot:
            report["journals"][name] = journal_pilot(root_profile/"journal", lab, owner, pair[0], recipes,
                                                      f"5b1-pilot-{name}-journal", deadline)
        if verify(lab, profile, original, None, STABILITY_TWINS) != before:
            raise SafetyError("A/A sonrası ikiz özeti değişti.")
        primary = catalog(profile)[0]
        state["primary_cost"] = install(lab, pair[1], owner, profile, primary)
        for scenario, clients, side in CAL_CASES[name]:
            key = f"{name}/cal-{scenario}-{clients}-{side}"
            tag = f"5b1-{report['phase']}-{name}-cal-{scenario}"
            if pilot:
                block = execute_block(directory/key, lab, owner, {"packed": pair[side]}, ("packed",), recipes[:clients],
                                      plan(scenario, clients, POLICY["pilot_calls"], SEED), seed=SEED, tag=tag, deadline=deadline)
                report["calibration_rates"][key] = {"clients": clients, "throughput": block["arms"]["packed"]["throughput"]}
            else:
                report["calibration"][key] = calibration(directory/key, lab, owner, pair[side], recipes, scenario, clients,
                                                         design["calibration"][key], tag, deadline)
            print(f"Kalibrasyon {key}", flush=True)
            store(directory/"study.json", report)
        verify(lab, profile, original, primary, STABILITY_TWINS)
    if not pilot:
        report["gates"] = {field: all(row["passed"] for row in report[field].values()) for field in ("aa", "calibration")}
        if all(report["gates"].values()):
            for profile in (LAB, ADVENTUREWORKS):
                name = profile.name
                original, backup, recipes = states[name]
                for n, (index, scenario) in enumerate(zip(catalog(profile), ("read90", "mixed"), strict=True)):
                    size = design["aa"][f"{name}/read90-4"]["calls"] if n == 0 else design["ab_fallback"][name]
                    key = f"{name}/ab-{n+1}"
                    report["ab"][key] = ab_series(directory/key, lab, master, owner, profile, original, backup, recipes, index,
                                                  scenario, size, f"5b1-ab-{name}-{n}", deadline)
                    store(directory/"study.json", report)
        # Veri/işlem doğruluğu, indeks performans kabulünden bağımsız küçük COMMIT tekrarıdır.
        original, backup, _ = states[LAB.name]
        run_commits(directory, lab, master, owner, original, backup, report, deadline)
    for profile in (LAB, ADVENTUREWORKS):
        report["profiles"][profile.name]["source_unchanged"] = capture(lab, profile, profile.source) == states[profile.name][0]
        if not report["profiles"][profile.name]["source_unchanged"]:
            raise SafetyError("Kaynak veri özeti değişti.")
    if not pilot:
        store(directory/"live-faults.json", fault_probes(lab, owner, STABILITY_TWINS))


def main():
    parser = ArgumentParser(description="Aşama 5B.1 ölçüm kararlılığı")
    parser.add_argument("--phase", choices=("pilot", "study"), required=True)
    parser.add_argument("--pilot", type=Path)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    base = root/".dbpilot-stage5b1"
    output = base/f"{args.phase}-{uuid4().hex}"
    pilot_sha = design = None
    if args.phase == "study":
        if args.pilot is None or not args.pilot.resolve().is_relative_to(base.resolve()):
            parser.error("Onay koşusuna yerel pilot kanıtı girilmeli.")
        raw = args.pilot.read_bytes()
        pilot = json.loads(raw)
        pilot_sha = sha256(raw).hexdigest()
        manifest = json.loads(args.pilot.with_name("sha256.json").read_bytes())
        if pilot["phase"] != "pilot" or pilot["status"] != "tamamlandı" or manifest.get("study.json") != pilot_sha:
            parser.error("Pilot sonuçları tamamlanmış ve doğrulanmış olmalı.")
        design = derive_design(pilot)
    output.mkdir(parents=True)
    budget = POLICY[f"{args.phase}_budget_s"]
    store(output/"preregistration.json", {**POLICY, "registered_utc": utc(), "pilot_sha256": pilot_sha, "design": design,
                                         "aa_cases": AA_CASES, "calibration_cells": CAL_CASES})
    owner = atomic_owner(base/"owner-id.txt")
    print(f"5B.1 kayıt dizini: {output}", flush=True)
    report = {"phase": args.phase, "started_utc": utc(), "status": "başladı", "label": args.label,
              "profiles": {}, "aa": {}, "ab": {}, "journals": {}, "calibration_rates": {}, "calibration": {}, "commit": []}
    deadline = perf_counter_ns() + budget * 1_000_000_000
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    try:
        with lab.exclusive() as master:
            report["environment"] = environment(root, master)
            with ZipFile(output/"protocol-source.zip", "x", compression=ZIP_DEFLATED) as archive:
                for name in report["environment"]["code_sha256"]:
                    archive.write(root/name, name)
            if monitor_sessions(master):
                raise SafetyError("Panel toplayıcıları ölçüm sırasında etkin.")
            run_phase(output, lab, master, owner, report, design, deadline)
            if monitor_sessions(master):
                raise SafetyError("Ölçüm sonunda panel toplayıcı oturumu bulundu.")
            report["status"] = "tamamlandı"
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(output/"study.json", report)
        publish_hashes(output)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
