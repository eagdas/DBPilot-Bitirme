from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from random import Random
from threading import Barrier, BrokenBarrierError, Lock
from time import perf_counter_ns

from .benchmark import sample
from .results import METRICS, change_pct, distribution, error_info, json_text
from .safety import SafetyError, require_owner, rows


RATIOS = {"normal": (70, 15, 15), "okuma": (90, 5, 5), "karma": (50, 25, 25), "yazma": (10, 45, 45)}
KINDS = ("okuma", "ekleme", "guncelleme")
SEED = 20261210


def schedules(scenario, clients, calls, seed):
    if scenario not in RATIOS or clients not in (1, 4, 8) or calls not in (20, 40, 60, 80, 100):
        raise ValueError("Senaryo, istemci veya çağrı sayısı desteklenmiyor.")
    reads, inserts, updates = (calls * pct // 100 for pct in RATIOS[scenario])
    generator = Random(seed)
    plan = []
    for client in range(clients):
        first_read = (reads + 1) // 2 if client % 2 == 0 else reads // 2
        operations = [0] * first_read + [1] * (reads - first_read) + [2] * inserts + [3] * updates
        generator.shuffle(operations)
        plan.append(operations)
    return plan


def lock_waits(connection):
    return {name: (count, elapsed) for name, count, elapsed in rows(connection, """
        SELECT wait_type,waiting_tasks_count,wait_time_ms FROM sys.dm_exec_session_wait_stats
        WHERE session_id=@@SPID AND wait_type LIKE N'LCK[_]M[_]%'
    """)}


class Journal:
    def __init__(self, file):
        self.file = file
        self.lock = Lock()
        self.records = []

    def add(self, row):
        line = json_text(row) + "\n"
        with self.lock:
            self.file.write(line)
            self.file.flush()
            self.records.append(row)


def run_side(lab, target, owner, run_id, phases, client_workloads, schedule, journal, *, operation=None, fail_fast=False):
    """Her dalgada her istemciye bir çağrı verir. SQL zamanlayıcısı dalga içindeki sırayı belirler."""
    barrier = Barrier(len(schedule), timeout=45)
    measure = sample if operation is None else operation

    def worker(client):
        stats = None
        try:
            with lab.session(target) as connection:
                require_owner(connection, target, owner)
                for phase in phases:
                    orders = range(4) if phase == "isinma" else schedule[client]
                    if phase == "olcum":
                        before = lock_waits(connection)
                    barrier.wait()
                    started = perf_counter_ns()
                    for wave, number in enumerate(orders):
                        barrier.wait()
                        workload = client_workloads[client][number]
                        entry = {"target": target.value, "phase": phase, "client": client + 1,
                                 "wave": wave + 1, "workload": workload.name, "kind": workload.kind,
                                 "parameters": workload.parameters}
                        try:
                            entry.update(measure(connection, target, owner, f"{run_id}_{client + 1}", workload,
                                                phase == "olcum"), status="geçti")
                        except Exception as error:
                            entry.update(error_info(error))
                            journal.add(entry)
                            if isinstance(error, SafetyError) or phase == "isinma" or fail_fast:
                                raise
                        else:
                            journal.add(entry)
                    finished = perf_counter_ns()
                    if phase == "olcum":
                        after = lock_waits(connection)
                        waits = {name: {"count": count - before.get(name, (0, 0))[0],
                                        "ms": elapsed - before.get(name, (0, 0))[1]}
                                 for name, (count, elapsed) in after.items() if (count, elapsed) != before.get(name, (0, 0))}
                        stats = {"client": client + 1, "start_ns": started, "end_ns": finished, "lock_waits": waits}
                        journal.add({"target": target.value, "phase": "istemci_ozeti", **stats})
        except BrokenBarrierError:
            journal.add({"target": target.value, "phase": "istemci_hatasi", "client": client + 1,
                         "status": "altyapı_hatası", "error": "İstemci eşzamanlama bariyeri kesildi."})
        except Exception as error:
            barrier.abort()
            journal.add({"target": target.value, "phase": "istemci_hatasi", "client": client + 1, **error_info(error)})
        return stats

    with ThreadPoolExecutor(max_workers=len(schedule)) as pool:
        return [stat for stat in pool.map(worker, range(len(schedule))) if stat is not None]


def summarize_side(records, target, client_stats):
    samples = [row for row in records if row["target"] == target.value and row["phase"] == "olcum"]
    passed = [row for row in samples if row["status"] == "geçti"]
    grouped = {}
    for name in ("tum", *KINDS, *sorted({row["workload"] for row in passed})):
        entries = [row for row in passed if name in ("tum", row["kind"], row["workload"])]
        grouped[name] = {metric: distribution([row[metric] for row in entries if metric in row]) for metric in METRICS}
    seconds = ((max(stat["end_ns"] for stat in client_stats) - min(stat["start_ns"] for stat in client_stats)) / 1e9
               if client_stats else None)
    wait_counts = Counter()
    wait_ms = Counter()
    for stat in client_stats:
        for name, wait in stat["lock_waits"].items():
            wait_counts[name] += wait["count"]
            wait_ms[name] += wait["ms"]
    return {"operations_planned_or_attempted": len(samples), "operations_succeeded": len(passed),
            "operation_counts": dict(Counter(row["kind"] for row in passed)), "groups": grouped,
            "elapsed_s": seconds, "instrumented_rollback_ops_per_s": len(passed) / seconds if seconds else None,
            "cpu_total_us": sum(row["cpu_us"] for row in passed) if passed and all("cpu_us" in row for row in passed) else None,
            "lock_wait_counts": dict(wait_counts), "lock_wait_ms": dict(wait_ms), "client_stats": client_stats,
            "failures": dict(Counter(row["status"] for row in samples if row["status"] != "geçti")),
            "timeout_count": sum(bool(row.get("timeout")) for row in samples)}


def compare(baseline, candidate):
    changes = {}
    for name in baseline["groups"].keys() & candidate["groups"].keys():
        changes[name] = {}
        for metric in METRICS:
            first = baseline["groups"][name][metric]
            second = candidate["groups"][name][metric]
            if first and second:
                changes[name][metric] = {stat: change_pct(first[stat], second[stat]) for stat in ("mean", "median", "p95")}
    primary = changes["tum"]["client_elapsed_us"]["median"]
    throughput = (candidate["instrumented_rollback_ops_per_s"] / baseline["instrumented_rollback_ops_per_s"] - 1) * 100
    return {"improvement_pct": changes, "throughput_change_pct": throughput, "outcome": label_gain(primary),
            "throughput_outcome": label_gain(throughput)}


def label_gain(change):
    return None if change is None else "kazanım" if change >= 5 else "performans_kaybı" if change <= -5 else "yakın"
