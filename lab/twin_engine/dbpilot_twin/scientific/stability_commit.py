"""Genel ölçüm bütçesi biterse yalnız kalan COMMIT bütünlük bloklarını tamamlar."""

from argparse import ArgumentParser
from hashlib import sha256
import json
import ntpath
from pathlib import Path
import re
from time import perf_counter_ns
from uuid import uuid4

import pyodbc

from ..__main__ import monitor_sessions, utc
from ..profiles import LAB
from ..results import error_info
from ..safety import Lab, SafetyError, execute, lab_file, literal, value
from ..scenario import capture, digest, store
from ..twins import named_rows
from .stability import POLICY, run_commits
from .study import environment, publish_hashes


def budget_stop(folder, report, manifest):
    failure = report.get("failure", {})
    if failure.get("error_type") == "TimeoutError" and "bütçesi tükendi" in failure.get("error", ""):
        return True
    # 5B.1'in ilk yürütümünde iptal edilen işçinin bariyer hatası üst özeti maskeleyebildi.
    for name, expected in manifest.items():
        if not name.endswith("/block.json"):
            continue
        path = (folder/name).resolve()
        if not path.is_relative_to(folder):
            raise SafetyError("Blok kanıtı onay çalışma dizini dışında.")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != expected:
            raise SafetyError("Onay blok kanıtı SHA-256 özeti uyuşmuyor.")
        block = json.loads(raw)
        if block.get("outcome_sha256"):
            continue
        causes = [entry for arm in block["arms"].values() for entry in arm["errors"] if not entry["cancelled_barrier"]]
        if causes and all(item["error_type"] == "TimeoutError" and "bütçesi tükendi" in item["error"] for item in causes):
            return True
    return False


def main():
    parser = ArgumentParser(description="5B.1 kalan COMMIT bütünlük blokları")
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    base = root/".dbpilot-stage5b1"
    path = args.study.resolve()
    if not path.is_relative_to(base.resolve()) or path.name != "study.json" or not path.parent.name.startswith("study-"):
        parser.error("Yalnız yerel onay çalışması kullanılabilir.")
    raw = path.read_bytes()
    prior = json.loads(raw)
    checksum = sha256(raw).hexdigest()
    manifest = json.loads(path.with_name("sha256.json").read_bytes())
    if manifest.get("study.json") != checksum:
        parser.error("Onay kanıtının SHA-256 özeti uyuşmuyor.")
    completed = len(prior["commit"])
    if completed >= POLICY["commit_blocks"] or prior["status"] != "eksik" or not budget_stop(path.parent, prior, manifest):
        parser.error("Bu kip yalnız bütçe nedeniyle kesilen ve COMMIT bloku kalan onay çalışmasında kullanılır.")
    pinned = prior["profiles"][LAB.name]
    owner = (base/"owner-id.txt").read_text(encoding="utf-8").strip()
    output = base/f"commit-{uuid4().hex}"
    output.mkdir()
    budget_s = 240
    store(output/"preregistration.json", {"registered_utc": utc(), "study_sha256": checksum, "completed_blocks": completed,
                                         "remaining_blocks": POLICY["commit_blocks"]-completed, "budget_s": budget_s,
                                         "purpose": "Veri bütünlüğü", "training_eligible": False})
    deadline = perf_counter_ns() + budget_s*1_000_000_000
    report = {"started_utc": utc(), "status": "başladı", "label": args.label, "phase": "commit", "commit": []}
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    try:
        with lab.exclusive() as master:
            if monitor_sessions(master):
                raise SafetyError("Panel toplayıcıları deney sırasında etkin.")
            report["environment"] = environment(root, master)
            original = capture(lab, LAB, LAB.source)
            if digest(original.export()) != digest(pinned["source_before"]):
                raise SafetyError("COMMIT kaynağı önceden onaylanan veri özetiyle eşleşmiyor.")
            saved = pinned["backup"]["file"]
            name = ntpath.basename(saved)
            directory = value(master, "SELECT CONVERT(nvarchar(4000),SERVERPROPERTY('InstanceDefaultBackupPath'))")
            backup = lab_file(directory, name)
            if not re.fullmatch(r"DBPilotTwin_[0-9a-f]{32}\.bak", name) or saved != backup:
                raise SafetyError("COMMIT yedek dosyası laboratuvar kapsamı dışında.")
            header = named_rows(master, f"RESTORE HEADERONLY FROM DISK={literal(backup)}")
            if len(header) != 1 or any(header[0][key] != expected for key, expected in (
                ("databasename", LAB.source.value), ("iscopyonly", True), ("hasbackupchecksums", True), ("backuptype", 1),
            )):
                raise SafetyError("COMMIT yedek kaynağı veya sağlama toplamı bilgisi uyuşmuyor.")
            execute(master, f"RESTORE VERIFYONLY FROM DISK={literal(backup)} WITH CHECKSUM;")
            run_commits(output, lab, master, owner, original, backup, report, deadline, completed=completed)
            report["source_unchanged"] = capture(lab, LAB, LAB.source) == original
            if not report["source_unchanged"]:
                raise SafetyError("COMMIT sonrası kaynak veri özeti değişti.")
            report["status"] = "tamamlandı"
    except (Exception, KeyboardInterrupt) as error:
        report.update(status="eksik", failure=error_info(error))
        print(str(error), flush=True)
    finally:
        report["finished_utc"] = utc()
        store(output/"study.json", report)
        publish_hashes(output)
        print(output / "study.json", flush=True)
    return report["status"] != "tamamlandı"


if __name__ == "__main__":
    raise SystemExit(main())
