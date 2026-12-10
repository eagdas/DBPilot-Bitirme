# DBPilot Aşama 5B — Yeniden Üretim Kılavuzu

## 1. Laboratuvarı hazırlayın

- Bu çalışma Windows, SQL Server 2022 Express (`16.0.1000.6`), Python `3.14.2`, `pyodbc 5.5.0` ve Microsoft ODBC Driver 17 (`17.10`) ile yürütüldü. Ayrı bir yerel `DBPILOTLAB` örneği ve Windows kimlik doğrulaması kullanın. Ölçüm yetkili oturumla yerel Shared Memory üzerinden çalışır. Mevcut kişisel örneklerden ve veritabanlarından ayrı bir kurulum kullanın.
- Sentetik kaynak eksikse `lab/sql/01-create-and-seed.sql` betiğini, yalnız kendi laboratuvarınızda veri tabanı oluşturmaya yetkiniz varsa çalıştırın. Betik `DBPILOTLAB` örnek adını doğrular ve `DBPilot_Lab` zaten varsa durur.
- `AdventureWorks2022` kaynağı eksikse Microsoft'un resmi AdventureWorks2022 yedeğini temin edin. `STAGE_4A_REPORT.md` içindeki `HEADERONLY`, `FILELISTONLY` ve `VERIFYONLY` kontrollerini, hedef adının ve MDF/LDF yollarının boş olduğunu doğrulamayı ve `WITH MOVE, CHECKSUM, RECOVERY` adımlarını izleyin. Yedek ve veri dosyaları için laboratuvar servis hesabının erişimini ve disk alanını önceden kontrol edin. [Microsoft AdventureWorks kurulum kılavuzu](https://learn.microsoft.com/en-us/sql/samples/adventureworks-install-configure?view=sql-server-ver16)
- Önceki deneyin tam Python ve başlatıcı kaynaklarını karşılaştırmak için çalışma klasöründeki `protocol-source.zip` dosyasını ve `study.json` içindeki `environment.code_sha256` alanını kullanın. Deneyden önce `git rev-parse HEAD` ve `git status --short` çıktısını kontrol edin. Yerel değişiklik içeren oturumlarda commit kimliği tek başına kaynak dosyalarının hangi durumda kullanıldığını göstermez.

```powershell
py -3.14 -m venv lab/twin_engine/.venv
& .\lab\twin_engine\.venv\Scripts\python.exe -m pip install -r lab/twin_engine/requirements.txt
sqlcmd -S 'lpc:.\DBPILOTLAB' -E -b -i lab/sql/01-create-and-seed.sql
```

Pilot ve onay koşularının ürettiği `owner-id.txt` aynı laboratuvarda saklanmalıdır. Başka bir bilgisayara bu işareti taşımak yerine onun kendi deney ikizlerini oluşturmasını sağlayın. İkiz adı mevcutsa ve sahiplik kanıtı eşleşmiyorsa yürütücü işlemi durdurur. Önceki ikizleri elle silmek veya üstüne yazmak gerekmez.

## 2. Pilot ve onay deneyini çalıştırın

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase pilot
# İlk komutun yazdırdığı study.json yolunu aşağıda kullanın.
$pilot = (Resolve-Path '.dbpilot-stage5b/pilot-DENEY_KIMLIGI/study.json').Path
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase study -ScientificPilot $pilot
```

Betik çalışmakta olan doğrulanmış yerel DBPilot panelinin etkin toplayıcılarını deney süresince duraklatır ve önceki durumunu geri yükler. Panel olmadan ölçüm yapmak da mümkündür. Aynı anda başka performans testi, bakım görevi veya panel toplayıcısı çalıştırmayın. Güç planını, boş disk alanını, Express yapılandırmasını ve arka plan etkinliklerini kaydedin. SQL Server önbelleğine sunucu genelinde müdahale etmeyin.

`preregistration.json` pilot kanıtını, tohumları, blok sayısını, karar sınırlarını ve ölçüm tasarımını içerir. `study.json` ortamı ve koşu durumunu, `series.json` A/A ve A/B kararlarını, `block.json` iki kolun zamanlamasını taşır. `plan.json` işlem sırası ve SQL parametrelerini, `client-*.jsonl` ham ölçümleri, `plans-*.json` teşhis kipindeki önbellek planlarını içerir. COMMIT pilotunda `commit.json` ve `reset.json` birlikte incelenir. A/B dosyalarındaki blokları çağrı düzeyine açarak tekrar sayısını artırmayın.

Teşhis planlarından kullanılan fiziksel operatörleri ve indeksleri çıkarmak için `lab/twin_engine` içinde `& .\.venv\Scripts\python.exe -m dbpilot_twin.scientific.plans <deney-dizini>` komutunu çalıştırın. Bu özet plan kayıtlarını çevrimdışı işler ve SQL Server'a bağlanmaz.

## 3. Kanıtı doğrulayın ve ayrı SQLite hafızasına alın

```powershell
$studyDir = (Resolve-Path '.dbpilot-stage5b/study-DENEY_KIMLIGI').Path
$manifest = Get-Content -Raw -Encoding UTF8 (Join-Path $studyDir 'sha256.json') | ConvertFrom-Json
foreach ($entry in $manifest.PSObject.Properties) {
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $studyDir $entry.Name)).Hash
    if ($actual -ne $entry.Value) { throw "SHA-256 uyuşmuyor: $($entry.Name)" }
}
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location lab/experience_memory
try {
    & $python -m dbpilot_memory import
    & $python -m dbpilot_memory query --protocol s5b-phase-mixed-rollback-v1 --clients 4 --details
    & $python -m dbpilot_memory audit
} finally { Pop-Location }
```

İlk aktarımın eklediği `experiment_id` sayısını kaydedin. Aynı dosyalarla ikinci aktarım sıfır yeni deneme eklemelidir. Kendi makinenizde kaynak satır ve şema özetlerini, her kolun planını, hata kayıtlarını ve `study.json` durumunu karşılaştırın. İşlem planı ve veri eşdeğerliği aynı olsa bile fiziksel disk, plan önbelleği veya SQL zamanlayıcısı farklı sonuçlar üretebilir. Bu nedenle ikinci bilgisayarın blok sonuçlarını ve güven aralıklarını ayrı raporlayın. Bu aşamanın kanıtı tek bilgisayarda üretilmiştir.
