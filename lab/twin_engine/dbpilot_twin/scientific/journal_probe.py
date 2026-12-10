"""SQL bağlantısı olmadan aynı kayıt yükünde arabellek yöntemlerini karşılaştırır."""

from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
from pathlib import Path
from threading import Barrier
from time import perf_counter_ns, thread_time_ns
from uuid import uuid4

from ..__main__ import utc
from ..results import json_text
from ..scenario import store
from .journal import PackedJournal, RECORD, SPOOL_RECORDS
from .study import publish_hashes


def arm(folder, mode, workers, count):
    folder.mkdir()
    start_barrier, end_barrier = Barrier(workers, timeout=10), Barrier(workers, timeout=10)
    timing = {"client_us": 752.31, "begin_us": 118.15, "rollback_us": 194.18}

    def writer(client):
        try:
            if mode == "json":
                path = folder/f"{client}.jsonl"
                with path.open("x", encoding="utf-8", buffering=65536, newline="\n") as file:
                    start_barrier.wait()
                    start, cpu_start = perf_counter_ns(), thread_time_ns()
                    for ordinal in range(count):
                        file.write(json_text({"ordinal": ordinal, "kind": "guncelleme", "query": "siparis_guncelleme",
                                              "result": 16, "timing": timing}) + "\n")
                    end, cpu_end = perf_counter_ns(), thread_time_ns()
                    end_barrier.wait()
            else:
                path = folder/f"{client}.bin"
                with path.open("xb", buffering=0) as file:
                    journal = PackedJournal(file, count, spool=mode == "spool")
                    start_barrier.wait()
                    start, cpu_start = perf_counter_ns(), thread_time_ns()
                    for ordinal in range(count):
                        journal.append(ordinal, 0, timing)
                    end, cpu_end = perf_counter_ns(), thread_time_ns()
                    end_barrier.wait()
                    journal.flush()
            return start, end, cpu_end - cpu_start, path.stat().st_size
        except BaseException:
            start_barrier.abort()
            end_barrier.abort()
            raise

    with ThreadPoolExecutor(max_workers=workers) as threads:
        results = list(threads.map(writer, range(workers)))
    return {"wall_ms": (max(item[1] for item in results) - min(item[0] for item in results))/1e6,
            "cpu_ms": sum(item[2] for item in results)/1e6, "file_bytes": sum(item[3] for item in results)}


def main():
    output = Path(__file__).resolve().parents[4]/".dbpilot-stage5b1"/f"journal-probe-{uuid4().hex}"
    output.mkdir()
    orders = list(permutations(("json", "packed", "spool")))
    workers, count = 8, 1100
    store(output/"preregistration.json", {"registered_utc": utc(), "orders": orders, "workers": workers,
                                         "records_per_worker": count, "record_bytes": RECORD.size,
                                         "spool_records": SPOOL_RECORDS, "sql_executed": False})
    results = []
    for number, order in enumerate(orders, 1):
        results.append({mode: arm(output/f"{number}-{mode}", mode, workers, count) for mode in order})
    store(output/"result.json", results)
    publish_hashes(output)
    print(output / "result.json")


if __name__ == "__main__":
    main()
