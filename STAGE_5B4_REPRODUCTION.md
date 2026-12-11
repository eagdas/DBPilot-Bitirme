# DBPilot 5B.4 — İkinci bilgisayarda bağımsız doğrulama

## Ortam ve başlangıç verisi

5B.4 kaynak sürümünü ve yerel onay ön kaydını ayrı bir kopyaya alın. Onay arşivindeki `protocol-source.zip` yürütülen Python paketini, sarmalayıcıyı ve bağımlılık listesini içerir. Testler ve sentetik veri betiği için aynı çalışma ağacındaki `lab` klasörünü kullanın. İlk bilgisayarın yerel `owner-id.txt`, yedek ve deneyim hafızası dosyalarını taşımayın.

Windows üzerindeki ayrı SQL Server 2022 Express `DBPILOTLAB` örneğine Shared Memory ve Windows kimliğiyle bağlanabilen bir hesap kullanın. SQL Server ve ODBC Driver sürümlerini, mantıksal CPU sayısını, RAM’i, işletim sistemi sürümünü ve koşu saatini not edin. Deney yürütücüsü örnek adını, fiziksel makineyi, SQL ana sürümünü ve bağlantı taşımasını doğrular. Yedek ve geri yükleme için ayrı laboratuvar örneğinde mevcut yönetici hesabı gerekir. Kaynak `DBPilot_Lab` için beklenen sentetik şema `lab/sql/01-create-and-seed.sql` dosyasındadır. Bu betiği yalnız kaynağın bulunmadığı ayrı `DBPILOTLAB` örneğinde çalıştırın. Kaynak varsa veriye dokunmadan ilk ve ikinci bilgisayarın `study.json` dosyasındaki `source_before` özetlerini karşılaştırın. [Sentetik veri betiği](lab/sql/01-create-and-seed.sql)

Projenin Python 3.14 sanal ortamı ve kurulu `pyodbc` kullanılabilir. Testleri önce örneğe bağlanmadan çalıştırın.

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location lab/twin_engine
try { & $python -X utf8 -m unittest discover -s tests } finally { Pop-Location }
```

## Pilot ve onay

SQL istemcilerindeki `DBPilot_5B4_Lab_A/B` bağlantılarını ve açık sorgu pencerelerini önceden normal yoldan kapatın. Çalışma sırasında panel toplayıcılarının aynı örneği sorgulamasına izin vermeyin. Yerel sarmalayıcı kendi panel çalışma biçimini kaydeder ve geri yükler. Deney sırasında diğer ağır süreçleri, güç planını veya SQL Server ayarlarını değiştirmeyin. Sunucu genelinde önbellek temizlemeyin.

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase fixed-window-pilot
# Konsola yazılan bu pilotun gerçek dizinini kullanın.
$pilot = (Resolve-Path '.dbpilot-stage5b4/pilot-<çıktıdaki-kimlik>/study.json').Path
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase fixed-window-study -ScientificPilot $pilot
```

Pilot kapandıktan sonra onay penceresi, blok sayısı ve süre bütçesi kilitlenir. Pilotun süre sınırına ulaşıldıysa onay için her kısa hücrede iki ve her uzun hücrede en az bir tam blok, geçerli kapanış tanısı ve eşleşen bütünlük özetleri gerekir. Eksik uzun hücre 12 saniyelik onay penceresi kullanır. Altyapı hatası bu devam koşulunu sağlamaz. Onayda her koşul iki zaman diliminde çalışır. Aynı pencere ve sorgu imzası seçilirse etki ve güven aralıklarını ilk bilgisayarla yan yana karşılaştırın. Pilot farklı pencere veya blok sayısı seçerse bu farkı kaydedin. İki makinenin ham çağrılarını tek bir örneklemde toplamayın. Bütçe bitince sonuç belirsiz kalsa da yeni koşu başlatmayın.

Etkin SQL oturumu yüzünden geri yükleme durursa konsol hatasıyla birlikte `study.json` ve ilgili `block.json` dosyasını saklayın. İçerik oturum kimliğini, uygulama adını, istemci PID’sini, bağlantı zamanını ve açık işlem sayısını kaydeder. Bağlantıları zorla kapatmayın veya aynı hedefe elle geri yüklemeyin.

## Kanıtı denetleyin

Pilot ve onay dizinlerinin her birinde `sha256.json` doğrulamasını çalıştırın. Her iki dizini, onay ön kaydını ve Windows/SQL Server ortam bilgilerini birlikte saklayın.

```powershell
# $run, doğrulanacak pilot veya onay dizininin yoludur.
$manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $run 'sha256.json') | ConvertFrom-Json
foreach ($entry in $manifest.PSObject.Properties) {
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $run $entry.Name)).Hash
    if ($actual -ne $entry.Value) { throw "SHA-256 uyuşmazlığı $($entry.Name)" }
}
```

`study.json` içindeki A/A oranını [−%5, +%5] sınırıyla değerlendirin. İkili kayıt kalibrasyonunda medyan ve %95 aralığının üst sınırı +%5’i geçmemeli. İndeks kolları oluşursa aynı kuralı indeksli yalın ve kayıtlı kip için de uygulayın. İşçilerin pencere geçerliliği, başlangıç/bitiş parmak izleri ve varsa altyapı hataları da rapora dâhil edilmeli.
