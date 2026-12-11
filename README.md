# DBPilot Bitirme Projesi

Microsoft SQL Server için Türkçe yönetim paneli ve kontrollü indeks deneyleri. Proje, DBPilot 0.5.5 tabanındaki paneli, kaynak veri tabanlarını değiştirmeden çalışan dijital ikiz motorunu ve ayrı bir SQLite deneyim hafızasını birleştirir.

**Güncel durum** · 5B.5 tek istemcili Express pilotunun birinci oturumu tamamlandı. Üç oturum kaldı. Bu pilotun sonuçları henüz akademik eşdeğerlik veya kayıt ek yükü kabulü sağlamıyor. Makine öğrenmesi geliştirmesi başlamadı. [Son oturum raporu](STAGE_5B5_REPORT.md)

## Kurulum gereksinimleri

| Bileşen | Gerekenler |
| --- | --- |
| Yönetim paneli | Windows x64, Windows PowerShell, Git, .NET 10 SDK ve Node.js 24 LTS ile npm |
| SQL Server laboratuvarı | Ayrı **SQL Server 2022 Express** örneği `DBPILOTLAB`. Yerel deneylerde Windows kimlik doğrulaması ve Shared Memory. Sentetik veri betiği için ODBC tabanlı `sqlcmd` |
| Deney motoru ve testler | Python 3.14 x64, sanal ortam, **Microsoft ODBC Driver 17 for SQL Server** ve `pyodbc==5.5.0` |
| İkinci veri profili | AdventureWorks deneyleri için Microsoft’un `AdventureWorks2022.bak` dosyası |

Panelin SQLite üstveri deposu ilk açılışta yerelde hazırlanır. SQL Server ancak bir izleme hedefi eklemek veya SQL deneylerini çalıştırmak için gerekir. AdventureWorks olmadan sentetik `DBPilot_Lab` profili kullanılabilir. [Git](https://git-scm.com/downloads/win) · [.NET 10 SDK](https://dotnet.microsoft.com/en-us/download/dotnet/10.0) · [Node.js](https://nodejs.org/en/download) · [Python](https://www.python.org/downloads/windows/) · [ODBC sürücüsü](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server) · [sqlcmd](https://learn.microsoft.com/en-us/sql/tools/sqlcmd/sqlcmd-utility?view=sql-server-ver16)

## 1. Türkçe paneli yerelde başlatın

```powershell
git clone https://github.com/eagdas/DBPilot-Bitirme.git
Set-Location DBPilot-Bitirme
```

Windows x64 için .NET 10 **SDK ikili ZIP paketini** `.dbpilot-validation/tools/dotnet-10.0.404/` içine açın. Bu klasör adı mevcut başlatma betiğinin beklediği yerel yoldur. `dotnet.exe` ve `sdk/` doğrudan bu klasörün altında olmalıdır. Doğrulamada SDK 10.0.404 kullanıldı. Yeni kurulumda güncel .NET 10 SDK yamasını aynı yerel klasör yapısına açabilirsiniz. Node.js 24 LTS ve `npm.cmd` mevcut PowerShell oturumunun PATH’inde olmalıdır.

Proje kökünde frontend ve SQLite örnek hostunu sırasıyla derleyin. Vite, arayüzü ASP.NET Core projesinin gömülü statik dosya dizinine üretir. [Vite yapılandırması](DBPilot-0.5.5/web/vite.config.ts) · [SQLite örnek proje](DBPilot-0.5.5/samples/DBPilot.Sample.Sqlite/DBPilot.Sample.Sqlite.csproj)

```powershell
$dotnet = (Resolve-Path '.dbpilot-validation/tools/dotnet-10.0.404/dotnet.exe').Path
$artifacts = Join-Path (Get-Location).Path '.dbpilot-validation/artifacts-stage3a'

Push-Location DBPilot-0.5.5/web
try {
    npm.cmd ci --ignore-scripts --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'npm bağımlılıkları hazırlanamadı.' }
    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Arayüz derlemesi başarısız.' }
} finally { Pop-Location }

& $dotnet build .\DBPilot-0.5.5\samples\DBPilot.Sample.Sqlite\DBPilot.Sample.Sqlite.csproj `
    -c Debug --artifacts-path $artifacts
if ($LASTEXITCODE -ne 0) { throw 'SQLite örnek hostu derlenemedi.' }

powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1
powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1 -CopyPassword
```

[Yerel paneli açın](http://127.0.0.1:5275/login). Kullanıcı adı `dbpilot-local`. Son komut, aynı Windows hesabı için üretilen parolayı panoya kopyalar. Panel yalnız `127.0.0.1` üzerinde dinler. Üstveri ve DPAPI ile korunan kimlik bilgileri `.dbpilot-stage2/` altında kalır. [Başlatma betiği](scripts/Start-DBPilotLocal.ps1) · [Türkçe panel raporu](STAGE_3A_REPORT.md)

## 2. Ayrı SQL Server laboratuvarını hazırlayın

SQL Server 2022 Express’i **`DBPILOTLAB` adlı ayrı bir örnek** olarak hazırlayın. Bu örnekte Windows kimliğiyle yerel Shared Memory bağlantısını doğrulayın. Sentetik veri kurulumunu ve yedek/geri yükleme deneylerini bu örnekte yetkili Windows hesabıyla çalıştırın. Kişisel `SQLEXPRESS` örneğini hedef seçmeyin. [SQL Server 2022 Express](https://www.microsoft.com/en-us/download/details.aspx?id=108838) · [Yerel bağlantı ayrıntıları](STAGE_2_REPORT.md)

Yalnız yeni laboratuvarda aşağıdaki komut `DBPilot_Lab` veri tabanını ve tekrarlanabilir sentetik verileri oluşturur. Betik, mevcut `DBPilot_Lab` üzerinde yazmadan durur. [Sentetik veri betiği](lab/sql/01-create-and-seed.sql)

```powershell
sqlcmd -S 'lpc:.\DBPILOTLAB' -E -b -i .\lab\sql\01-create-and-seed.sql
```

Panelde canlı Top SQL, metrikler ve eksik indeks görüntüleri istenirse ayrı laboratuvar için izleme bağlantısı ekleyin. Doğrulanan panel yapılandırması, yalnız loopback arayüzünde **`127.0.0.1:51433`** ve ayrı, sınırlı yetkili bir SQL izleme hesabı kullanır. Hesaba gerekli sunucu performans ve veri tabanı üstveri izinlerini verin. Deneylerin kullandığı yönetici Windows hesabı ayrı kalır. Panel kayıtlarını ve izleyici parolasını yerel arayüzden yönetin. Toplayıcıları açmak için aynı PowerShell betiğini `-LabCollectors` ile başlatın. Panel zaten açıksa `-Restart -LabCollectors` kullanın. [İzleme bağlantısı ve yetkiler](STAGE_2_REPORT.md#3-kurulum-sql-server-bağlantısı-ve-ortak-örneğin-sınırı)

## 3. Deney motoru ve deneyim hafızası

Proje kökünde Python ortamını kurun. Aşağıdaki iki test takımı canlı SQL Server deneyi başlatmadan çalışır.

```powershell
py -3.14 -m venv .\lab\twin_engine\.venv
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
& $python -m pip install -r .\lab\twin_engine\requirements.txt

Push-Location lab/twin_engine
try { & $python -X utf8 -m unittest discover -s tests } finally { Pop-Location }

Push-Location lab/experience_memory
try { & $python -X utf8 -m unittest discover -s tests } finally { Pop-Location }
```

Sentetik laboratuvar hazırsa aşağıdaki örnek, sahipliği doğrulanan deney ikizlerinde temel indeks senaryosunu çalıştırır. Komut deney ikizleri oluşturabilir veya mevcut izinli ikizleri aynı kaynaktan sıfırlayabilir. 5B.5’in ön kayıtlı kalan oturumları için kendi raporundaki komutları kullanın. [İkiz deney protokolü](STAGE_3B_REPORT.md) · [5B.5 oturum planı](STAGE_5B5_REPORT.md#kalan-üç-oturum)

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -Profile lab -Repetitions 16 -Warmups 4
```

AdventureWorks profili için Microsoft’un OLTP `AdventureWorks2022.bak` yedeğini proje köküne koyun. Ayrı `DBPILOTLAB` örneğinde `AdventureWorks2022` bulunmuyorsa, proje kökünde tanımlanan `$python` ile aşağıdaki komut yedeği doğrular, geri yükler ve bütünlüğü denetler. [Microsoft örnek yedekleri](https://github.com/microsoft/sql-server-samples/releases/tag/adventureworks) · [AdventureWorks entegrasyonu](STAGE_4A_REPORT.md)

```powershell
Push-Location lab/twin_engine
try { & $python -X utf8 -m dbpilot_twin.adventureworks_setup } finally { Pop-Location }
```

Deneyim hafızası yerel deney çıktılarını ayrı SQLite dosyasına içe aktarabilir ve denetleyebilir. Ham koşu dosyaları bulunan ortamda örnek içe aktarma, sorgu ve dışa aktarma komutları [deneyim hafızası raporunda](STAGE_5A_REPORT.md#komutlar) yer alır.

## Tamamlanan çalışmalar

| Aşama | Çıktı |
| --- | --- |
| 1–3A | Kaynak ve bağımlılık analizi, ayrı SQL Server laboratuvarı, Top SQL ve eksik indeks doğrulaması, Türkçe panel. [Analiz](REPO_ANALYSIS.md) · [Laboratuvar](STAGE_2_REPORT.md) · [Panel](STAGE_3A_REPORT.md) |
| 3B–4A | Yedek ve geri yükleme ile sahiplik denetimli ikizler, indeks karşılaştırması, AdventureWorks2022 desteği. [İkizler](STAGE_3B_REPORT.md) · [AdventureWorks](STAGE_4A_REPORT.md) |
| 4B–5A | İş yükü senaryoları, eşzamanlılık matrisi, deney koşulu tekilleştirme ve SQLite deneyim hafızası. [Senaryolar](STAGE_4B_REPORT.md) · [Hafıza](STAGE_5A_REPORT.md) |
| 5B–5B.2 | Blok düzeyinde ölçüm, ölçüm ek yükü, A/A eşdeğerlik, sıra ve fiziksel ikiz karşılaştırmaları. [5B](STAGE_5B_REPORT.md) · [5B.1](STAGE_5B1_REPORT.md) · [5B.2](STAGE_5B2_REPORT.md) |
| 5B.3–5B.4 | Tek hedefte kontrollü ölçüm ve sabit süreli protokol. 5B.3’te tek istemcili uzun okuma yerel kapıları geçti. 5B.4’te iki koşulun A/A aralığı belirsiz kaldı. [5B.3](STAGE_5B3_REPORT.md) · [5B.4](STAGE_5B4_REPORT.md) |
| Yöntem denetimi–5B.5 | Çevrimdışı bilimsel denetim, Express/Developer ve alternatif araç incelemesi, dört oturumluk pilotun ilk oturumu. [Yöntem](STAGE_5B_METHODOLOGY_REVIEW.md) · [Alternatifler](STAGE_5B_ROOT_CAUSE_ALTERNATIVES.md) · [5B.5](STAGE_5B5_REPORT.md) |

## Depo yapısı ve yerel veriler

- `DBPilot-0.5.5/` Türkçeleştirilen Vue arayüzü ve .NET kaynakları.
- `lab/twin_engine/` Dijital ikiz, senaryo, ölçüm ve regresyon testleri.
- `lab/experience_memory/` SQLite deneyim hafızası ve testleri.
- `lab/sql/` Sentetik veri ve iş yükü betikleri.
- `scripts/` Yerel panel ve deney başlatıcıları.

Kaynak ve raporlar Git’te, yedekler, parolalar, SQLite dosyaları, yerel ham deney çıktıları ve derleme ürünleri çalışma ortamında saklanır. Raporlardaki `.dbpilot-*/` kanıt bağlantıları, bu kayıtların bulunduğu yerel ortamda açılır. [Git dışlamaları](.gitignore)

Üçüncü taraf kaynakların lisansları kendi dizinlerindedir. [DBPilot Apache 2.0 lisansı](DBPilot-0.5.5/LICENSE.txt) · [SQL Server First Responder Kit MIT lisansı](SQL-Server-First-Responder-Kit-20260708/LICENSE.md)
