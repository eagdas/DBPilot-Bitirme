from argparse import ArgumentParser
import json
from pathlib import Path
import sqlite3
import sys

from .model import DEFAULT_POLICY
from .sources import collect
from .store import add_policy, import_records, open_memory, search
from .views import export, quality


def main():
    workspace = Path(__file__).resolve().parents[3]
    parser = ArgumentParser(description="DBPilot deneyim hafızası")
    parser.add_argument("--db", type=Path, default=workspace / ".dbpilot-stage5a/memory/experience.sqlite3")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("import", help="Önceki deneyleri kanıtlardan içe aktar")
    load.add_argument("--workspace", type=Path, default=workspace)
    query = commands.add_parser("query", help="Deney denemelerini filtrele")
    for field in ("protocol", "database", "table", "volume", "workload", "status"):
        query.add_argument(f"--{field}")
    query.add_argument("--keys", nargs="+")
    query.add_argument("--include", nargs="*")
    query.add_argument("--clients", type=int)
    query.add_argument("--details", action="store_true", help="Ölçümleri, hata kanıtlarını ve politika etiketlerini ekle")
    policy = commands.add_parser("add-policy", help="Önceki etiketleri koruyarak yeni eşik sürümü ekle")
    policy.add_argument("version")
    policy.add_argument("threshold", type=float)
    policy.add_argument("--note", required=True)
    for name in ("audit", "export"):
        command = commands.add_parser(name)
        command.add_argument("--policy", default=DEFAULT_POLICY)
        if name == "export":
            command.add_argument("--protocol", required=True)
            command.add_argument("--out", type=Path, required=True)
        else:
            command.add_argument("--out", type=Path)
    args = parser.parse_args()

    try:
        if args.command == "import":
            attempts, events = collect(args.workspace)
            if not attempts:
                raise ValueError("İçe aktarılabilir deney kanıtı bulunamadı.")
            with open_memory(args.db, write=True) as db:
                result = import_records(db, attempts, events)
        else:
            with open_memory(args.db, write=args.command == "add-policy") as db:
                if args.command == "query":
                    result = search(db, protocol=args.protocol, database=args.database, table=args.table,
                                    key_columns=args.keys, include_columns=args.include, volume=args.volume, workload=args.workload,
                                    clients=args.clients, status=args.status, with_details=args.details)
                elif args.command == "add-policy":
                    add_policy(db, args.version, args.threshold, args.note)
                    result = {"policy_id": args.version, "threshold_pct": args.threshold}
                elif args.command == "audit":
                    result = quality(db, args.policy)
                    if args.out:
                        with args.out.open("x", encoding="utf-8") as file:
                            json.dump(result, file, ensure_ascii=False, indent=2, allow_nan=False)
                            file.write("\n")
                else:
                    result = export(db, args.out, args.protocol, args.policy)
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        print(f"Deneyim hafızası: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
