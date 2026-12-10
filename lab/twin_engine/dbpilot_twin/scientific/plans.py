"""Arşivdeki SQL Server Showplan XML kayıtlarını çevrimdışı inceler."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
from pathlib import Path
from xml.etree import ElementTree


SHOWPLAN = {"sp": "http://schemas.microsoft.com/sqlserver/2004/07/showplan"}


def inspect(xml):
    if not xml:
        return None
    root = ElementTree.fromstring(xml)
    if root.tag != f"{{{SHOWPLAN['sp']}}}ShowPlanXML":
        raise ValueError("SQL Server Showplan XML bekleniyor.")
    return {"operators": dict(Counter(item.attrib["PhysicalOp"] for item in root.findall(".//sp:RelOp", SHOWPLAN))),
            "indexes": sorted({item.get("Index").strip("[]") for item in root.findall(".//sp:Object[@Index]", SHOWPLAN)})}


def summarize(folder):
    groups = defaultdict(lambda: {"available": 0, "missing": 0, "operators": Counter(), "indexes": Counter()})
    for path in sorted(folder.glob("*/cal-*/detail/plans-*.json")):
        for query, xml in json.loads(path.read_text(encoding="utf-8")).items():
            profile = path.relative_to(folder).parts[0]
            side = "Candidate" if "_Candidate-" in path.parent.parent.name else "Baseline"
            group = groups[profile, side, query]
            observation = inspect(xml)
            if observation is None:
                group["missing"] += 1
            else:
                group["available"] += 1
                group["operators"].update(observation["operators"])
                group["indexes"].update(observation["indexes"])
    return [{"profile": profile, "side": side, "query": query, **value}
            for (profile, side, query), value in sorted(groups.items())]


def main():
    parser = ArgumentParser(description="Aşama 5B teşhis planlarının çevrimdışı özeti")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.directory), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
