"""Yerel Microsoft AdventureWorks2022 yedeğini boş laboratuvar hedefine yükler."""

from hashlib import file_digest
import json
from pathlib import Path
from shutil import disk_usage

import pyodbc

from .safety import Lab, SafetyError, Target, execute, lab_file, literal, require_context, rows, value
from .twins import named_rows


def restore(backup, master):
    require_context(master, Target.MASTER)
    if value(master, "SELECT DB_ID(N'AdventureWorks2022')") is not None:
        raise SafetyError("AdventureWorks2022 zaten mevcut. Geri yükleme durduruldu.")
    with backup.open("rb") as file:
        checksum = file_digest(file, "sha256").hexdigest()
    master.timeout = 240
    media = literal(str(backup))
    header = named_rows(master, f"RESTORE HEADERONLY FROM DISK={media}")
    expected = {"databasename": Target.ADVENTUREWORKS.value, "position": 1, "backuptype": 1,
                "softwareversionmajor": 16, "compatibilitylevel": 160,
                "hasbackupchecksums": True, "isdamaged": False}
    if len(header) != 1 or any(header[0][field] != wanted for field, wanted in expected.items()):
        raise SafetyError("SQL Server 2022 AdventureWorks OLTP tam yedeği doğrulanamadı.")
    files = named_rows(master, f"RESTORE FILELISTONLY FROM DISK={media} WITH FILE=1")
    if len(files) != 2 or {file["type"] for file in files} != {"D", "L"}:
        raise SafetyError("Yedekte beklenen veri ve günlük dosyaları bulunamadı.")
    data, log = rows(master, """
        SELECT CONVERT(nvarchar(4000), SERVERPROPERTY('InstanceDefaultDataPath')),
               CONVERT(nvarchar(4000), SERVERPROPERTY('InstanceDefaultLogPath'))
        """)[0]
    destinations = {"D": lab_file(data, "AdventureWorks2022.mdf"),
                    "L": lab_file(log, "AdventureWorks2022_log.ldf")}
    free_by_volume = {}
    needed_by_volume = {}
    for file in files:
        path = destinations[file["type"]]
        volume = Path(path).anchor
        free_by_volume[volume] = disk_usage(volume).free
        needed_by_volume[volume] = needed_by_volume.get(volume, 0) + int(file["size"])
        if value(master, "SELECT file_exists FROM sys.dm_os_file_exists(?)", path) or value(
            master, "SELECT COUNT(*) FROM sys.master_files WHERE physical_name=?", path
        ):
            raise SafetyError("AdventureWorks hedef dosyası zaten mevcut.")
    if any(free_by_volume[volume] < needed for volume, needed in needed_by_volume.items()):
        raise SafetyError("AdventureWorks geri yüklemesini tamamlamak için disk alanı yetersiz.")
    moves = ", ".join(f"MOVE {literal(file['logicalname'])} TO {literal(destinations[file['type']])}" for file in files)
    options = f"FILE=1, CHECKSUM, {moves}"
    execute(master, f"RESTORE VERIFYONLY FROM DISK={media} WITH {options};")
    execute(master, f"""
        IF DB_ID(N'AdventureWorks2022') IS NOT NULL
            THROW 51000, 'AdventureWorks2022 zaten mevcut.', 1;
        RESTORE DATABASE [AdventureWorks2022] FROM DISK={media} WITH {options}, RECOVERY;
        """)
    return {"sha256": checksum, "backup_bytes": backup.stat().st_size,
            "header": {**expected, "databaseversion": header[0]["databaseversion"]},
            "files": [{key: file[key] for key in ("logicalname", "type", "size", "backupsizeinbytes")}
                      for file in files], "available_disk_bytes": free_by_volume,
            "required_disk_bytes": needed_by_volume, "verifyonly": True}


def main():
    root = Path(__file__).resolve().parents[3]
    pyodbc.pooling = False
    lab = Lab(pyodbc.connect)
    with lab.exclusive() as master:
        proof = restore(root / "AdventureWorks2022.bak", master)
        with lab.session(Target.ADVENTUREWORKS) as connection:
            connection.timeout = 240
            execute(connection, "DBCC CHECKDB WITH NO_INFOMSGS, DATA_PURITY;")
            proof["checkdb"] = True
    output = root / ".dbpilot-stage4a"
    output.mkdir(exist_ok=True)
    with (output / "restore.json").open("x", encoding="utf-8") as file:
        json.dump(proof, file, indent=2, default=str)
    print("AdventureWorks2022 geri yüklendi. Yedek ve veri bütünlüğü doğrulandı.")


if __name__ == "__main__":
    main()
