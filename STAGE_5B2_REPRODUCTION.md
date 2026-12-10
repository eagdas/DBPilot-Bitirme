# DBPilot 5B.2 — İkinci bilgisayarda bağımsız doğrulama

## 1. Ortamı kurun

Arşivi yeni bir klasöre açın. Paket ölçüm yürütücüsünü, SQL kurulum betiğini, testleri ve bu kılavuzu içerir. SQL yedekleri, kişisel veriler, yerel sahiplik dosyası, ham deney kayıtları ve SQLite hafızası ayrı kalır.

Windows üzerinde yerel SQL Server 2022 Express `DBPILOTLAB` örneği, Shared Memory, Microsoft ODBC Driver 17 ve Python 3.14 kullanın. Yürütücüyü bu özel laboratuvar örneğinde yedek alıp deney kopyası geri yükleyebilen Windows hesabıyla çalıştırın. Kurulumda mevcut bir kişisel SQL Server örneğini yeniden adlandırmak veya ona yetki eklemek gerekmez. İşletim sistemi sürümünü, CPU ve çekirdek sayısını, RAM’i, sürücünün türünü, güç planını, SQL Server derlemesini ve test zamanını kaydedin. Paket deney için web paneline ihtiyaç duymaz.

```powershell
py -3.14 -m venv lab/twin_engine/.venv
& .\lab\twin_engine\.venv\Scripts\python.exe -m pip install -r lab/twin_engine/requirements.txt
sqlcmd -S 'lpc:.\DBPILOTLAB' -E -b -i lab/sql/01-create-and-seed.sql
```

`DBPilot_Lab` zaten varsa sentetik kurulum betiğini tekrar çalıştırmayın. İkinci kaynak için Microsoft’un **AdventureWorks2022 OLTP** yedeğini kullanın. Örnek adını ve hedefin boş olduğunu kontrol edin. Yedek başlığını, dosya listesini ve sağlama toplamını doğruladıktan sonra `AdventureWorks2022` adıyla yalnız `DBPILOTLAB` örneğine, bu örneğe ait veri ve günlük yollarına geri yükleyin. [Microsoft kurulum kılavuzu](https://learn.microsoft.com/en-us/sql/samples/adventureworks-install-configure?view=sql-server-ver16)

## 2. Paketi ve regresyonu doğrulayın

```powershell
$m = Get-Content -Raw -Encoding UTF8 PACKAGE_SHA256.json | ConvertFrom-Json
foreach ($entry in $m.PSObject.Properties) {
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $entry.Name).Hash
    if ($actual -ne $entry.Value) { throw "Dosya özeti uyuşmuyor: $($entry.Name)" }
}
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location lab/twin_engine
try { & $python -m unittest discover -s tests } finally { Pop-Location }
```

İki yöntem için aynı SQL iş yükü uygulanır. Deney denetimleri yalnız `DBPilot_5B2_Lab_A/B` ve `DBPilot_5B2_AW_A/B` ikizlerinde yazmaya izin verir. Sahiplik işareti ilk koşuda o makinede oluşur. Başka bir bilgisayardan kopyalamayın. Önceki ikiz adlarında sahiplik uyuşmazlığı, etkin oturum veya fiziksel dosya yolu uyuşmazlığı görülürse nedeni raporlayın. Elle üstüne yazma veya SQL Server önbelleğini genel olarak temizleme ölçüm protokolünü değiştirir.

## 3. Bir pilot ve bir onay koşusu çalıştırın

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase crossover-pilot
# Yazdırılan gerçek pilot dizinini seçin.
$pilot = (Resolve-Path '.dbpilot-stage5b2/pilot-ORNEK/study.json').Path
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase crossover-study -ScientificPilot $pilot
```

Pilotun `study.json` dosyası ve SHA-256 manifesti onay planının girdileridir. Pilot 8 dakika ile sınırlıdır. Onay bütçesi, çağrı ve blok sayısı yerel pilotun tamamlanmış bloklarından hesaplanır. Onay için üst sınır 17 dakikadır. Yürütücü eşikleri çalışmadan önce `preregistration.json` dosyasına yazar. Başarılı veya başarısız sonuca göre tekrar sayısını artırmadan ilk onay sonucunu saklayın. Ayrı bir tarih ve donanımın sonuçları tek bir ortak yüzde olarak birleştirilmeden önce protokollerin ve başlangıç veri özetlerinin eşleştiğini doğrulayın. Pilot temelli çağrı sayıları makineler arasında farklıysa bu farkı sonuç tablosunda gösterin.

## 4. Kanıtı saklayın ve karşılaştırın

Her koşudan `preregistration.json`, `study.json`, `sha256.json`, `protocol-source.zip`, `main/*/plan.json`, `main/*/block.json`, `diagnostic/` ve `client-*.bin` dosyalarını saklayın. Blok dosyaları yöntem sırası, kopya kimliği, oturum sayaçları ve doğrulanmış sonuç özetini taşır. `plan.json` ölçüm ve ısınma dizisini içerir. İkili kayıt `journal.py` içindeki `<IHdddd` düzenini kullanır.

```powershell
$run = (Resolve-Path '.dbpilot-stage5b2/study-ORNEK').Path
$manifest = Get-Content -Raw -Encoding UTF8 (Join-Path $run 'sha256.json') | ConvertFrom-Json
foreach ($entry in $manifest.PSObject.Properties) {
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $run $entry.Name)).Hash
    if ($actual -ne $entry.Value) { throw "Kanıt özeti uyuşmuyor: $($entry.Name)" }
}
$result = Get-Content -Raw -Encoding UTF8 (Join-Path $run 'study.json') | ConvertFrom-Json
$result.profiles.lab.analysis | ConvertTo-Json -Depth 8
$result.profiles.adventureworks.analysis | ConvertTo-Json -Depth 8
```

Yerel sonuç için her iki A/A aralığını, fiziksel B/A oranını, blok içindeki mutlak log farklarının eşleştirilmiş farkını ve güven aralığını kaydedin. İkinci bilgisayarın sonucu birinci bilgisayarın ayrı bir doğrulaması olarak raporlanır. Çağrılar yerine dört kollu bloklar tekrar birimidir. Kısmi veya kabulü karşılanmayan sonuçlar araştırma kanıtı olarak saklanır.
