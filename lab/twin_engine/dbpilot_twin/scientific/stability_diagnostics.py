"""Onay istatistiğinden ayrı, 5B.1 Baseline kopyalarındaki önbellek yoklaması."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import ADVENTUREWORKS, LAB
from ..results import error_info
from ..safety import Lab, SafetyError, STABILITY_TWINS, require_owner
from ..scenario import capture, digest, store
from .faults import fault_probes
from .stability import SEED, execute_block
from .study import environment, make_recipes, plan, publish_hashes
from .telemetry import sql_probe


def main():
    parser = ArgumentParser(description="5B.1 çevrim içi plan önbelleği tanısı")
    parser.add_argument("--label", default="")
    parser.add_argument("--study", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    base = root/".dbpilot-stage5b1"
    possible = sorted(base.glob("study-*/study.json"))
    if args.study is None and len(possible) != 1:
        parser.error("Yalnız bir onay çalışması yoksa --study kullanın.")
    anchor = (args.study or possible[0]).resolve()
    if not anchor.is_relative_to(base.resolve()) or not anchor.parent.name.startswith("study-"):
        parser.error("Yalnız yerel 5B.1 onay sonucu kullanılabilir.")
    raw = anchor.read_bytes()
    checksum = sha256(raw).hexdigest()
    if json.loads(anchor.with_name("sha256.json").read_bytes()).get("study.json") != checksum:
        parser.error("Onay kanıtı SHA-256 özeti uyuşmuyor.")
    prior = json.loads(raw)
    owner = (base/"owner-id.txt").read_text(encoding="utf-8").strip()
    token = uuid4().hex
    output = base/f"diagnostic-{token}"
    output.mkdir()
    n = 80
    budget_s = 240
    store(output/"preregistration.json", {"registered_utc": utc(), "starts": ["same", "same", "new"],
                                         "calls_per_client": n, "clients": 4, "budget_s": budget_s, "training_eligible": False,
                                         "study_sha256": checksum})
    deadline = perf_counter_ns() + budget_s * 1_000_000_000
    report = {"started_utc": utc(), "label": args.label, "status": "başladı", "profiles": {}}
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    try:
        with lab.exclusive() as master:
            if monitor_sessions(master):
                raise SafetyError("Teşhis sırasında panel toplayıcısı etkin.")
            report["environment"] = environment(root, master)
            for profile in (LAB, ADVENTUREWORKS):
                target = STABILITY_TWINS[profile.source][0]
                with lab.session(target) as connection:
                    require_owner(connection, target, owner)
                before = capture(lab, profile, target)
                recipes = make_recipes(lab, profile, target, 4)
                tag = f"5b1-probe-{token}-{profile.name}"
                state = report["profiles"][profile.name] = {"snapshots": [], "unchanged": False}
                schedule = plan("read90", 4, n, SEED)
                for number, suffix in enumerate(("same", "same", "new"), 1):
                    key = f"{tag}-{suffix}"
                    execute_block(output/profile.name/f"{number}", lab, owner, {"reference": target}, ("reference",), recipes,
                                  schedule, seed=SEED, tag=key, deadline=deadline, mode="reference")
                    snapshot = sql_probe(master, target, f"/* DBPilot5B {key} ")
                    state["snapshots"].append({"sql_tag": suffix, **snapshot})
                state["unchanged"] = capture(lab, profile, target) == before
                if not state["unchanged"]:
                    raise SafetyError("Plan yoklaması başlangıç ve bitiş verileri farklı.")
                source = capture(lab, profile, profile.source)
                state["source_unchanged"] = digest(source.export()) == digest(prior["profiles"][profile.name]["source_before"])
                if not state["source_unchanged"]:
                    raise SafetyError("Kaynak başlangıç özetiyle uyuşmuyor.")
            if prior["status"] != "tamamlandı":
                store(output/"live-faults.json", fault_probes(lab, owner, STABILITY_TWINS))
            report["status"] = "tamamlandı"
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(output/"diagnostic.json", report)
        publish_hashes(output)
        print(f"Plan tanısı {output / 'diagnostic.json'}", flush=True)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
