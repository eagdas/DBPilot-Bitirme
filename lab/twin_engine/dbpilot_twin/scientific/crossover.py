"""5B.2, aynı fiziksel hedef ve iki ikizin eşleştirilmiş A/A karşılaştırması."""

from argparse import ArgumentParser
from hashlib import sha256
from itertools import product
import json
from math import ceil, log, log1p
from pathlib import Path
from random import Random
from statistics import mean, median, stdev
from time import perf_counter_ns
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import ADVENTUREWORKS, LAB
from ..results import error_info
from ..safety import CROSSOVER_TWINS, Lab, SafetyError, atomic_owner, literal, require_owner, rows, value
from ..scenario import capture, digest, store
from ..twins import named_rows, prepare, restore_twin
from .stability import execute_block
from .statistics import effects
from .study import environment, make_recipes, plan, publish_hashes


PROFILES = (LAB, ADVENTUREWORKS)
POLICY = {"protocol": "s5b2-physical-crossover-v1", "seed": 20261211052, "scenario": "read90", "clients": 4,
          "pilot_blocks": 4, "pilot_calls": 160, "pilot_budget_s": 480, "max_study_budget_s": 1020,
          "min_blocks": 8, "max_blocks": 16, "planned_arm_s": 3.5, "minimum_arm_s": 2.0, "max_calls": 660,
          "practical_pct": 5, "dispersion_precision_log": 0.025, "bootstrap_draws": 10000,
          "diagnostic_blocks_per_kind": 2, "training_eligible": False,
          "stop": "Ön kayıtlı süre, ilk ölçüm veya bütünlük hatası ya da planlanan blokların tamamlanması."}


def balanced_blocks(number, seed):
    """Dörder blokluk gruplarda sıra, kopya kimliği ve yöntem sırası dengeli."""
    if number <= 0 or number % 4:
        raise ValueError("Dengeli blok sayısı dördün pozitif katı olmalı.")
    rng = Random(seed)
    for quad in range(number // 4):
        cells = [item for item in product((0, 1), repeat=3) if sum(item) % 2 == quad % 2]
        rng.shuffle(cells)
        yield from cells


def allocations(pair, twin_first, single, single_first):
    targets = {"twin1": pair[twin_first], "twin2": pair[1-twin_first], "single1": pair[single], "single2": pair[single]}
    first, latter = ("single", "twin") if single_first else ("twin", "single")
    return targets, tuple(f"{method}{index}" for method in (first, latter) for index in (1, 2))


def log_ratio(block, method):
    return log(block["rates"][f"{method}2"] / block["rates"][f"{method}1"])


def noise_comparison(blocks, seed):
    paired = [(log_ratio(block, "twin"), log_ratio(block, "single")) for block in blocks]
    if not paired:
        return {"blocks": 0, "ci95_log": None, "decision": "belirsiz"}
    twin, single = zip(*paired)
    deltas = [abs(a)-abs(b) for a, b in paired]
    result = {"blocks": len(blocks), "paired_delta_log": deltas, "mean_delta_log": mean(deltas),
              "twin_mean_abs_log": mean(map(abs, twin)), "single_mean_abs_log": mean(map(abs, single)),
              "twin_log_sd": stdev(twin) if len(twin) > 1 else None, "single_log_sd": stdev(single) if len(single) > 1 else None,
              "ci95_log": None, "decision": "belirsiz"}
    if len(blocks) < POLICY["min_blocks"] or len(set(deltas)) == 1:
        return result
    # Dört kolu birlikte yeniden örnekleyerek yöntemler arasındaki eşleşmeyi koru.
    rng = Random(seed)
    draws = POLICY["bootstrap_draws"]
    points = sorted(mean(rng.choices(deltas, k=len(deltas))) for _ in range(draws))
    low, high = (points[round(q*(draws-1))] for q in (0.025, 0.975))
    result["ci95_log"] = [low, high]
    if low > 0:
        result["decision"] = "azalma"
    elif high < 0:
        result["decision"] = "artış"
    return result


def analyze(blocks, seed):
    pairs = {method: [(b["rates"][f"{method}1"], b["rates"][f"{method}2"]) for b in blocks]
             for method in ("twin", "single")}
    out = {name: effects(values, seed=seed, bound_pct=POLICY["practical_pct"]) for name, values in pairs.items()}
    aligned = [pair[::-1] if b["twin_first"] else pair for pair, b in zip(pairs["twin"], blocks, strict=True)]
    out["physical_b_a"] = effects(aligned, seed=seed, bound_pct=POLICY["practical_pct"])
    out["noise"] = noise_comparison(blocks, seed)
    out["windows_ok"] = bool(blocks) and all(min(b["arm_seconds"].values()) >= POLICY["minimum_arm_s"] for b in blocks)
    out["single_accepted"] = out["windows_ok"] and out["single"]["decision"] == "eşdeğer" and out["noise"]["decision"] == "azalma"
    return out


def derive_design(pilot):
    design = {}
    reserve = 45
    for profile in PROFILES:
        record = pilot["profiles"][profile.name]
        blocks = record["blocks"]
        ratios = [log_ratio(b, "single") for b in blocks]
        measured = [seconds for b in blocks for seconds in b["arm_seconds"].values()]
        rates = [r for b in blocks for r in b["rates"].values()]
        log_sd, deltas_sd = stdev(ratios), stdev(record["analysis"]["noise"]["paired_delta_log"])
        need = max(ceil((1.96*log_sd/log1p(POLICY["practical_pct"]/100))**2),
                   ceil((1.96*deltas_sd/POLICY["dispersion_precision_log"])**2))
        calls = min(POLICY["max_calls"], max(POLICY["pilot_calls"], 20*ceil(median(rates)/POLICY["clients"]*POLICY["planned_arm_s"]/20)))
        block_est = max(0, median(b["elapsed_s"] for b in blocks)-4*median(measured)) + 4*median(measured)*calls/POLICY["pilot_calls"]
        reserve += record["setup_s"] + record["verification_s"] + record["diagnostic_s"]*POLICY["diagnostic_blocks_per_kind"]
        design[profile.name] = {"blocks": POLICY["min_blocks"], "calls": calls, "pilot_single_log_sd": log_sd,
                                "pilot_noise_delta_log_sd": deltas_sd, "approx_blocks_uncapped": need,
                                "block_elapsed_projection_s": block_est}
    predicted = reserve + sum(item["blocks"]*item["block_elapsed_projection_s"] for item in design.values())
    for item in design.values():
        extra = (POLICY["max_blocks"] - POLICY["min_blocks"])*item["block_elapsed_projection_s"]
        if item["approx_blocks_uncapped"] > POLICY["min_blocks"] and (predicted + extra)*1.25 <= POLICY["max_study_budget_s"]:
            item["blocks"] = POLICY["max_blocks"]
            predicted += extra
    return {"profiles": design, "elapsed_projection_s": predicted,
            "budget_s": min(POLICY["max_study_budget_s"], max(300, 30*ceil(1.25*predicted/30)))}


def cache(master, target):
    return tuple(rows(master, """
        SELECT COUNT_BIG(*), COALESCE(SUM(CONVERT(bigint,is_modified)),0)
        FROM sys.dm_os_buffer_descriptors WHERE database_id=DB_ID(?)
    """, target.value)[0])


def files(master, target):
    return [tuple(row) for row in rows(master, """
        SELECT f.file_id, f.type_desc, f.physical_name, f.size, f.growth, f.is_percent_growth,
               v.volume_mount_point, v.file_system_type
        FROM sys.master_files f OUTER APPLY sys.dm_os_volume_stats(f.database_id,f.file_id) v
        WHERE f.database_id=DB_ID(?) ORDER BY f.file_id
    """, target.value)]


def layout(lab, master, owner, target, profile):
    with lab.session(target) as connection:
        require_owner(connection, target, owner)
        table_id = value(connection, "SELECT OBJECT_ID(?, N'U')", profile.index.qualified_table)
        if table_id is None:
            raise SafetyError("Fiziksel istatistik hedef tablosu doğrulanamadı.")
        indexes = [tuple(row) for row in rows(connection, """
            SELECT s.index_id,s.partition_number,s.page_count,s.fragment_count,s.avg_fragmentation_in_percent
            FROM sys.dm_db_index_physical_stats(DB_ID(),?,NULL,NULL,'LIMITED') s
            WHERE s.index_level=0 AND s.alloc_unit_type_desc='IN_ROW_DATA' ORDER BY 1,2
        """, table_id)]
    return {"files": files(master, target), "index_leaves": indexes}


def check_states(lab, master, owner, profile, original):
    result = {}
    for target in CROSSOVER_TWINS[profile.source]:
        with lab.session(target) as connection:
            require_owner(connection, target, owner)
        snapshot = capture(lab, profile, target)
        result[target.value] = digest(snapshot.export())
        if snapshot != original:
            raise SafetyError(f"{target.value} verisi, şeması veya indeksleri kaynaktan farklı.")
    result[profile.source.value] = digest(capture(lab, profile, profile.source).export())
    if result[profile.source.value] != digest(original.export()):
        raise SafetyError("Kaynak veritabanı özeti deney öncesi özetle eşleşmedi.")
    return result


def main_series(folder, lab, master, owner, pair, recipes, count, calls, seed, tag, deadline, state):
    def before(_, target):
        return {"cache_pages_dirty": cache(master, target)}

    blocks = state["blocks"] = []
    for index, (twin_first, single, single_first) in enumerate(balanced_blocks(count, seed), 1):
        start = perf_counter_ns()
        targets, order = allocations(pair, twin_first, single, single_first)
        work_seed = seed + 173*index
        schedule = plan(POLICY["scenario"], POLICY["clients"], calls, work_seed)
        raw = execute_block(folder/f"{index:02}", lab, owner, targets, order, recipes, schedule,
                            seed=work_seed, tag=tag, deadline=deadline, before_arm=before)
        arms = raw["arms"]
        blocks.append({"block": index, "twin_first": twin_first, "single_target": single, "single_first": single_first,
                       "rates": {name: a["throughput"] for name, a in arms.items()},
                       "arm_seconds": {name: a["wall_seconds"] for name, a in arms.items()},
                       "elapsed_s": (perf_counter_ns()-start)/1e9})
        store(folder/"summary.json", {"blocks": blocks, "analysis": analyze(blocks, seed) if index == count else None})
        print(f"{folder.parent.name} yöntem bloku {index}/{count}", flush=True)
    state["analysis"] = analyze(blocks, seed)


def diagnose(folder, lab, master, owner, profile, recipes, backup, count, seed, tag, deadline, state):
    target = CROSSOVER_TWINS[profile.source][0]
    master.timeout = 120
    try:
        file_rows = named_rows(master, f"RESTORE FILELISTONLY FROM DISK={literal(backup)}")
    finally:
        master.timeout = lab.timeout
    logical = {item["type"]: item["logicalname"] for item in file_rows}
    if len(file_rows) != 2 or set(logical) != {"D", "L"}:
        raise SafetyError("Tanı için geri yükleme dosya düzeni doğrulanamadı.")
    baseline_files = [item[:3] for item in files(master, target)]

    def before(label, actual):
        if actual is not target:
            raise SafetyError("Tanı hedefi bu profilin izinli A ikizi değil.")
        prior = cache(master, target)
        seconds = None
        if label != "retained2":
            started = perf_counter_ns()
            master.timeout = 120
            try:
                restore_twin(lab, master, target, owner, backup, logical)
            finally:
                master.timeout = lab.timeout
            seconds = (perf_counter_ns()-started)/1e9
            if [item[:3] for item in files(master, target)] != baseline_files:
                raise SafetyError("Geri yükleme fiziksel dosya kimliğini değiştirdi.")
        return {"cache_before_restore": prior, "cache_before_warmup": cache(master, target), "restore_s": seconds}

    state["diagnostics"] = {}
    for kind in ("restore", "warmup"):
        evidence = state["diagnostics"][kind] = []
        for number in range(count):
            work_seed = seed + 7037 + number*181 + (430 if kind == "warmup" else 0)
            if kind == "restore":
                first, second = ("retained", "restored") if number % 2 == 0 else ("restored", "retained")
                order = (first+"1", first+"2", second+"1", second+"2")
            else:
                order = ("base", "boosted") if number % 2 == 0 else ("boosted", "base")
            raw = execute_block(folder/kind/f"{number+1:02}", lab, owner, dict.fromkeys(order, target), order, recipes,
                                plan(POLICY["scenario"], POLICY["clients"], POLICY["pilot_calls"], work_seed),
                                seed=work_seed, tag=tag, deadline=deadline, before_arm=before,
                                extra_warmup=("boosted",) if kind == "warmup" else ())
            arms = raw["arms"]
            evidence.append({"order": order, "rates": {key: arm["throughput"] for key, arm in arms.items()},
                             "before_arm": raw["before_arm"],
                             "physical_reads": {key: arm["phase_totals"]["physical_reads"] for key, arm in arms.items()}})


def run_profile(folder, lab, master, owner, profile, selected, report, pilot, deadline):
    root = folder/profile.name
    root.mkdir()
    state = report["profiles"][profile.name] = {"blocks": []}
    started = perf_counter_ns()
    source = prepare(lab, master, owner, uuid4().hex, state, profile, crossover=True)
    pair = CROSSOVER_TWINS[profile.source]
    try:
        state["layout_before"] = {target.value: layout(lab, master, owner, target, profile) for target in pair}
        recipes = make_recipes(lab, profile, pair[0], POLICY["clients"])
        state["setup_s"] = (perf_counter_ns()-started)/1e9
        seed = POLICY["seed"] + (37_019 if pilot else 110_023) + (3911 if profile is ADVENTUREWORKS else 0)
        tag = f"5b2-{'pilot' if pilot else 'study'}-{profile.name}"
        main_series(root/"main", lab, master, owner, pair, recipes, selected["blocks"], selected["calls"], seed, tag, deadline, state)
        started = perf_counter_ns()
        diagnose(root/"diagnostic", lab, master, owner, profile, recipes, state["backup"]["file"],
                 1 if pilot else POLICY["diagnostic_blocks_per_kind"], seed, tag, deadline, state)
        state["diagnostic_s"] = (perf_counter_ns()-started)/1e9
    finally:
        started = perf_counter_ns()
        state["integrity"] = check_states(lab, master, owner, profile, source)
        state["layout_after"] = {target.value: layout(lab, master, owner, target, profile) for target in pair}
        state["verification_s"] = (perf_counter_ns()-started)/1e9


def load_pilot(path, base):
    path = path.resolve()
    if not path.is_relative_to(base.resolve()) or path.name != "study.json" or not path.parent.name.startswith("pilot-"):
        raise ValueError("Yalnız yerel 5B.2 pilot kaydı kullanılabilir.")
    contents = path.read_bytes()
    checksum = sha256(contents).hexdigest()
    data = json.loads(contents)
    manifest = json.loads(path.with_name("sha256.json").read_bytes())
    if manifest.get("study.json") != checksum or data["protocol"] != POLICY["protocol"] or data["phase"] != "pilot" or data["status"] != "tamamlandı":
        raise ValueError("Pilotun protokolü, durumu veya özeti doğrulanamadı.")
    return data, checksum


def main():
    parser = ArgumentParser(description="5B.2 fiziksel kopya çapraz A/A deneyi")
    parser.add_argument("--phase", required=True, choices=("pilot", "study"))
    parser.add_argument("--pilot", type=Path)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    base = root/".dbpilot-stage5b2"
    folder = base/f"{args.phase}-{uuid4().hex}"
    pilot = args.phase == "pilot"
    if pilot:
        checksum = None
        design = {"budget_s": POLICY["pilot_budget_s"], "profiles": {p.name: {"blocks": POLICY["pilot_blocks"],
                  "calls": POLICY["pilot_calls"]} for p in PROFILES}}
    else:
        if args.pilot is None:
            parser.error("Onay koşusu için tamamlanmış pilot kanıtı gerekli.")
        try:
            evidence, checksum = load_pilot(args.pilot, base)
            design = derive_design(evidence)
        except (ValueError, KeyError, OSError) as error:
            parser.error(str(error))
    folder.mkdir(parents=True)
    store(folder/"preregistration.json", {**POLICY, "phase": args.phase, "design": design,
                                        "pilot_sha256": checksum, "registered_utc": utc()})
    owner = atomic_owner(base/"owner-id.txt")
    print(f"5B.2 kayıt dizini: {folder}", flush=True)
    report = {"started_utc": utc(), "phase": args.phase, "protocol": POLICY["protocol"], "label": args.label,
              "status": "başladı", "profiles": {}, "training_eligible": False}
    deadline = perf_counter_ns()+design["budget_s"]*1_000_000_000
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    try:
        with lab.exclusive() as master:
            if monitor_sessions(master):
                raise SafetyError("Ölçüm sırasında panel toplayıcısı etkin.")
            report["environment"] = environment(root, master)
            with ZipFile(folder/"protocol-source.zip", "x", compression=ZIP_DEFLATED) as archive:
                for name in (*report["environment"]["code_sha256"], "scripts/Start-DBPilotLocal.ps1", "lab/sql/01-create-and-seed.sql"):
                    archive.write(root/name, name)
            for profile in PROFILES:
                if perf_counter_ns() >= deadline:
                    raise TimeoutError("Ön kayıtlı aşama bütçesi tükendi.")
                run_profile(folder, lab, master, owner, profile, design["profiles"][profile.name], report, pilot, deadline)
                store(folder/"study.json", report)
            if monitor_sessions(master):
                raise SafetyError("Ölçüm bitişinde panel toplayıcısı etkin.")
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
