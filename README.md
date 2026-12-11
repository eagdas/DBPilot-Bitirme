# DBPilot Bitirme Projesi

SQL Server için Türkçe yönetim paneli, güvenli dijital ikiz deneyleri ve ayrı SQLite deneyim hafızası. Bu rehber Windows x64 üzerinde, laboratuvar bilgisayarında kullanılan bileşenlerle sıfırdan kurulum içindir.

**Teslim sürümü** · `ekip-kurulum-2026-12-11`. Panel, sentetik laboratuvar, AdventureWorks2022 desteği ve tanı araçları bu sürümdedir. Dört istemcili saf okuma yerel kabul kapılarını geçti. Dört istemcili karma ve yazma tanıları güvenlik duruşu nedeniyle eksik kaldı. 5B.5’in birinci oturumu tamamlandı. [Saf okuma](STAGE_5B_FOUR_READ_REPORT.md) · [Karma doğrulama](STAGE_5B_MIXED_WORKLOAD_REPORT.md) · [Yazma tanısı](STAGE_5B_WRITE_LATENCY_REPORT.md) · [5B.5](STAGE_5B5_REPORT.md)

## 1. Referans ortam ve indirmeler

| Bileşen | Referans sürümü | Resmî indirme |
|---|---|---|
| Windows ve kabuk | Windows 11 Pro x64, 26H2, derleme `26300.10248`. Windows PowerShell **5.1.26100.10248** | [Windows 11](https://www.microsoft.com/software-download/windows11) |
| Git | Git for Windows x64 **2.56.1.windows.2** | [Sabitlenmiş Git sürümü](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2) |
| .NET | x64 SDK **10.0.404**, .NET ve ASP.NET Core çalışma zamanı **10.0.15** | [SDK ZIP](https://builds.dotnet.microsoft.com/dotnet/Sdk/10.0.404/dotnet-sdk-10.0.404-win-x64.zip) · [Microsoft sürüm kaydı](https://github.com/dotnet/core/blob/main/release-notes/10.0/10.0.15/release.json) |
| Node.js ve npm | Windows x64 **24.23.0 LTS**, paketteki npm **11.21.3** | [Node.js ZIP](https://nodejs.org/dist/v24.23.0/node-v24.23.0-win-x64.zip) · [Sürüm ve özetler](https://nodejs.org/en/blog/release/v24.23.0) |
| Python | CPython x64 **3.14.2**, pip **25.3**, standart SQLite **3.50.4**, pyodbc **5.5.0** | [Python 3.14.2](https://www.python.org/downloads/release/python-3142/) · [pyodbc 5.5.0](https://pypi.org/project/pyodbc/5.5.0/) |
| SQL Server | SQL Server **2022 Express x64**, tarihsel referans derlemesi **16.0.1000.6 RTM**, örnek ve örnek kimliği **DBPILOTLAB** | [Express 2022 kurulum medyası](https://www.microsoft.com/en-us/download/details.aspx?id=108838) · [Microsoft SQL Server derleme listesi](https://support.microsoft.com/en-us/servicing/sql/sql-server-2022/kb5023451-build-versions) |
| SQL istemci araçları | Microsoft **ODBC Driver 17** x64 **17.10.6.1**. Referans ODBC `sqlcmd` **16.0.1000.6** | [ODBC 17.10.6 sürüm sayfası ve x64 MSI](https://learn.microsoft.com/en-us/sql/connect/odbc/windows/release-notes-odbc-sql-server-windows#17106) · [ODBC sqlcmd](https://learn.microsoft.com/en-us/sql/tools/sqlcmd/sqlcmd-download-install?view=sql-server-ver16) |
| SQL yönetim aracı | SSMS, kurulum menüleri ve yerel izleme hesabı için | [SSMS yükleyicisi](https://learn.microsoft.com/en-us/ssms/install/install) |
| İsteğe bağlı deney bileşenleri | **AdventureWorks2022 OLTP** tam yedeği. **SQLQueryStress `sqlstresscmd` 0.9.23**. C# tanı işçisinde **Microsoft.Data.SqlClient 6.1.5** | [AdventureWorks2022.bak](https://github.com/microsoft/sql-server-samples/releases/download/adventureworks/AdventureWorks2022.bak) · [sqlstresscmd 0.9.23](https://www.nuget.org/packages/sqlstresscmd/0.9.23) |

Arayüz Vue **3.5.41**, TypeScript **6.0.3**, Vite **8.2.2**, Ant Design Vue **4.2.6**, ECharts **6.1.0**, Pinia **4.0.3** ve Vue Router **4.6.4** kullanır. Panel DBPilot **0.5.5**, ASP.NET Core ve SQLite üstveri deposu üzerine kurulu. Paneldeki SQL sağlayıcısı **Microsoft.Data.SqlClient 7.0.2**, SQLite paketi **Microsoft.Data.Sqlite 10.0.11**. Python dijital ikiz motoru ve SQLite deneyim hafızası ayrı çalışır. [Frontend kilidi](DBPilot-0.5.5/web/package-lock.json) · [Panel NuGet kilidi](DBPilot-0.5.5/samples/DBPilot.Sample.Sqlite/packages.lock.json) · [Python gereksinimleri](lab/twin_engine/requirements.txt)

Aynı Git etiketi, kilit dosyaları, sentetik veri sürümü ve SQL yapılandırması işlevsel eşdeğerliğin temelidir. Windows hesabı, yerel parolalar ve SQLite dosyaları yeni bilgisayarda yeniden oluşur. Donanım, işletim sistemi güncellemeleri ve SQL Server yama seviyesi ölçüm sürelerini etkileyebilir. Referans SQL derlemesi eski bir tarihsel deney ortamıdır. Laboratuvarı yerelde ve ağdan yalıtılmış tutun. Microsoft’un sunduğu kurulum aracı farklı bir SQL derlemesi yüklerse sürümü kaydedin ve deney ortamını ayrı tanımlayın. Mevcut bir SQL örneğinin güncellemelerini bu kurulum için geri almayın. [SQL Server güncelleme listesi](https://learn.microsoft.com/en-us/troubleshoot/sql/releases/download-and-install-latest-updates)

Referans bilgisayar Intel Core i5-12450H kullanıyordu. SQL Server, 8 mantıksal işlemci ve 16.511.944 KiB fiziksel bellek raporladı. Windows güç planı `Dengeli` idi. İkinci bilgisayardaki ölçüm raporuyla birlikte bu alanların yeni değerlerini kaydedin.

## 2. Depoyu indirin ve araçları açın

1. Git for Windows x64’ü kurun. Repo erişim isterse GitHub’da yetkili hesabınızla oturum açın.
2. Windows PowerShell’i açın ve projeyi indirip teslim etiketine geçin. Düzenleme yapacaksanız bu etiketten kendi dalınızı açın.

```powershell
git -c core.autocrlf=false clone https://github.com/eagdas/DBPilot-Bitirme.git
Set-Location DBPilot-Bitirme
git config core.autocrlf false
git switch --detach ekip-kurulum-2026-12-11
git rev-parse --short HEAD
git --version
```

3. Proje kökünde aşağıdaki komutlarla doğrulanmış ZIP’leri açın. Klasör adlarını koruyun. Panel başlatıcısı .NET dosyasını bu yoldan bulur.

```powershell
$root = (Get-Location).Path
$tools = Join-Path $root '.dbpilot-validation/tools'
[void](New-Item -ItemType Directory -Path $tools -Force)

$downloads = @(
    @{
        Name = 'dotnet-sdk-10.0.404-win-x64.zip'
        Url = 'https://builds.dotnet.microsoft.com/dotnet/Sdk/10.0.404/dotnet-sdk-10.0.404-win-x64.zip'
        Sha256 = 'F94F02EB8451605A893164BBD9C14E7F00AC8914C370C322822E6AC91B106BCC'
        Destination = (Join-Path $tools 'dotnet-10.0.404')
        Executable = (Join-Path $tools 'dotnet-10.0.404/dotnet.exe')
    },
    @{
        Name = 'node-v24.23.0-win-x64.zip'
        Url = 'https://nodejs.org/dist/v24.23.0/node-v24.23.0-win-x64.zip'
        Sha256 = '7F8CB5585B380E593928948C25F94DEDEA987F5F5A8D51FBBF3B2A1511CC8772'
        Destination = $tools
        Executable = (Join-Path $tools 'node-v24.23.0-win-x64/node.exe')
    }
)
foreach ($item in $downloads) {
    $zip = Join-Path $tools $item.Name
    if (!(Test-Path -LiteralPath $zip)) {
        Invoke-WebRequest -UseBasicParsing -Uri $item.Url -OutFile $zip
    }
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $item.Sha256) {
        throw "SHA-256 uyuşmadı ($($item.Name)). Kurulum durduruldu."
    }
    if (!(Test-Path -LiteralPath $item.Executable)) {
        Expand-Archive -LiteralPath $zip -DestinationPath $item.Destination
    }
}
```

## 3. Türkçe paneli derleyin ve açın

Proje kökündeki aynı PowerShell oturumunda aşağıdaki komutları çalıştırın. Node’un yolu yalnız bu oturuma eklenir. Geliştirme sertifikası üretimi kapalıdır. Panel loopback adresinde HTTP kullanır.

```powershell
$root = (Get-Location).Path
$validation = Join-Path $root '.dbpilot-validation'
$dotnet = (Resolve-Path '.dbpilot-validation/tools/dotnet-10.0.404/dotnet.exe').Path
$nodeHome = (Resolve-Path '.dbpilot-validation/tools/node-v24.23.0-win-x64').Path
$node = Join-Path $nodeHome 'node.exe'
$npm = Join-Path $nodeHome 'node_modules/npm/bin/npm-cli.js'
$env:Path = "$nodeHome;$env:Path"
$env:DOTNET_CLI_HOME = $validation
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$env:DOTNET_NOLOGO = '1'
$env:NUGET_PACKAGES = Join-Path $validation 'nuget'
$env:npm_config_cache = Join-Path $validation 'npm-cache'
$artifacts = Join-Path $validation 'artifacts-stage3a'
$project = Join-Path $root 'DBPilot-0.5.5/samples/DBPilot.Sample.Sqlite/DBPilot.Sample.Sqlite.csproj'

if ((& $dotnet --version) -ne '10.0.404') { throw '.NET SDK sürümü farklı.' }
if ((& $node --version) -ne 'v24.23.0') { throw 'Node.js sürümü farklı.' }
if ((& $node $npm --version) -ne '11.21.3') { throw 'npm sürümü farklı.' }

Push-Location 'DBPilot-0.5.5/web'
try {
    & $node $npm ci --ignore-scripts --no-audit --no-fund --registry https://registry.npmjs.org/
    if ($LASTEXITCODE -ne 0) { throw 'npm ci başarısız.' }
    & $node $npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Arayüz derlemesi başarısız.' }
} finally { Pop-Location }

& $dotnet restore $project --locked-mode --artifacts-path $artifacts --source https://api.nuget.org/v3/index.json
if ($LASTEXITCODE -ne 0) { throw 'NuGet kilitli geri yükleme başarısız.' }
& $dotnet build $project -c Debug --no-restore --artifacts-path $artifacts
if ($LASTEXITCODE -ne 0) { throw 'SQLite host derlemesi başarısız.' }

powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1
Invoke-RestMethod -Uri 'http://127.0.0.1:5275/health'
powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1 -CopyPassword
```

Tarayıcıda giriş adresini açın. Kullanıcı adı `dbpilot-local`. Son komutun panoya kopyaladığı yerel parolayı yapıştırın. Sağlık kontrolünde `status = ok`, ilk girişte boş örnek listesi beklenir. Başlatıcı doğru derlemeyi, giriş yanıtını ve SQLite üstveri tabanını da doğrular. [Panel girişi](http://127.0.0.1:5275/login) · [Başlatıcı](scripts/Start-DBPilotLocal.ps1)

Port doluysa önce 5275’in hangi uygulamaya ait olduğunu kontrol edin. Kendi DBPilot panelinizi yeniden başlatmak için aynı klasörde başlatıcıya `-Restart` verin. Yerel hata günlükleri `.dbpilot-stage2/` altında oluşur. Panel bu noktada SQL Server kurulu olmasa da açılır. Canlı SQL metrikleri için sonraki adımları uygulayın.

Sabitlenmiş referans paketleriyle derleme sırasında `NU1902` ve `NU1903` güvenlik uyarıları görülebilir. Temiz kurulum doğrulamasında `System.Security.Cryptography.Pkcs`, `System.Text.Json`, `Microsoft.AspNetCore.Mvc.NewtonsoftJson` ve `MySqlConnector` uyarıları görüldü. Bu teslim aynı paketleri yeniden kurar. Paneli ve SQL örneğini yerel laboratuvar kapsamında kullanın. [Örnek NuGet güvenlik bildirimi](https://github.com/advisories/GHSA-ffhp-5cmr-mj35)

## 4. Ayrı SQL Server Express örneğini kurun

1. SQL Server 2022 Express yükleyicisinde **Custom / Özel** ardından **New SQL Server stand-alone installation** seçin. **Database Engine Services** özelliğini kurun.
2. **Instance Configuration** ekranında **Named instance** seçin. Örnek adı ve kimliği `DBPILOTLAB` olsun. Veri, günlük ve yedek dizinlerinde varsayılan `MSSQL16.DBPILOTLAB` klasör yapısını koruyun. Deney güvenlik denetimleri bu dizin bölümünü doğrular.
3. **Server Configuration → Collation** ekranında örnek collation değerini **`Turkish_CI_AS`** seçin. **Database Engine Configuration** ekranında kendi Windows hesabınızı **Add Current User** ile yalnız bu laboratuvar örneğinin yöneticisi yapın. Laboratuvar betikleri bu Windows hesabıyla bağlanır. Panel izleyicisinin SQL hesabı bir sonraki adımda ayrı oluşturulur.
4. ODBC Driver 17 x64 ve ODBC tabanlı `sqlcmd` kurun. `sqlcmd -?` çıktısında referans araç sürümü **16.0.1000.6** görünür. Microsoft’un güncel araç yükleyicisi daha yeni bir ODBC `sqlcmd` getirebilir. Böyle bir durumda komut satırı aracının sürümünü not edin. Python bağlantı sürücüsü **ODBC Driver 17** olarak kalır.
5. `Win + R` ile `SQLServerManager16.msc` açın. **SQL Server Network Configuration → Protocols for DBPILOTLAB** altında **Shared Memory** etkin olsun. **SQL Server Services** altında `SQL Server (DBPILOTLAB)` çalışıyor olmalıdır. Yalnız bu örneğin ayarlarını düzenleyin. [Yapılandırma Yöneticisi](https://learn.microsoft.com/en-us/sql/relational-databases/sql-server-configuration-manager?view=sql-server-ver16)

PowerShell’de örneği, sürümü ve taşıma türünü doğrulayın. Beklenen sonuç `DBPILOTLAB`, `16.0.1000.6`, `Express Edition (64-bit)`, `Turkish_CI_AS`, `Shared memory`.

```powershell
sqlcmd -S 'lpc:.\DBPILOTLAB' -E -d master -b -W -Q "SELECT SERVERPROPERTY('InstanceName'), SERVERPROPERTY('ProductVersion'), SERVERPROPERTY('Edition'), SERVERPROPERTY('Collation'), CONNECTIONPROPERTY('net_transport');"
Get-Item 'C:\Windows\System32\msodbcsql17.dll' | Select-Object -ExpandProperty VersionInfo
```

Yalnız yeni laboratuvarda sentetik veri tabanını oluşturun. Betik mevcut `DBPilot_Lab` üzerinde yazmadan durur. Beklenen sayılar **2.000 müşteri**, **200 ürün**, **60.000 sipariş**, **180.000 sipariş detayı**.

```powershell
sqlcmd -S 'lpc:.\DBPILOTLAB' -E -d master -b -i .\lab\sql\01-create-and-seed.sql
```

Referans sentetik kaynak uyumluluk seviyesi `160`, kurtarma modeli `SIMPLE`, `AUTO_CLOSE ON`, `READ_COMMITTED_SNAPSHOT OFF`. SQL Server varsayılanları `MAXDOP=0` ve paralellik maliyet eşiği `5`. `DBPilot_5B_AutoClose_Lab` araştırma ikizinde `AUTO_CLOSE OFF` kullanıldı. İkizleri deney yürütücüleri sahiplik ve dosya konumu denetimleriyle oluşturur. [Sentetik veri betiği](lab/sql/01-create-and-seed.sql) · [SQL Server güvenlik denetimleri](lab/twin_engine/dbpilot_twin/safety.py)

## 5. Paneli yalnız yerel SQL izleyicisine bağlayın

Bu adımlar referans paneldeki Top SQL, metrik ve eksik indeks sayfalarını etkinleştirir. Deney motoru Windows kimliğiyle Shared Memory kullanmaya devam eder.

1. SSMS ile **`lpc:.\DBPILOTLAB`** adresine Windows Authentication kullanarak bağlanın. **Sunucu Özellikleri → Security** altında **SQL Server and Windows Authentication mode** seçin. **`sa`** hesabını devre dışı tutun. [Microsoft kimlik doğrulama ayarı](https://learn.microsoft.com/en-us/sql/database-engine/configure-windows/change-server-authentication-mode?view=sql-server-ver16)
2. Configuration Manager’da **yalnız DBPILOTLAB için TCP/IP** etkinleştirin. **Protocol → Listen All = No**. **IP Addresses** sekmesinde adresi tam **127.0.0.1** olan kayıtta **Enabled = Yes**, **TCP Dynamic Ports boş**, **TCP Port = 51433**. Diğer adresleri devre dışı bırakın. Yalnız `SQL Server (DBPILOTLAB)` servisini yeniden başlatın. SQL Server Browser’ı çalıştırmayın ve güvenlik duvarında kural açmayın. [Microsoft TCP/IP alanları](https://learn.microsoft.com/en-us/sql/tools/configuration-manager/tcp-ip-properties-ip-addresses-tab)
3. Dinleyici adresini kontrol edin. Çıktıda yalnız `127.0.0.1:51433` olmalıdır.

```powershell
Get-NetTCPConnection -State Listen -LocalPort 51433 | Select-Object LocalAddress, LocalPort
```

4. SSMS’de **Security → Logins → New Login** ile **`dbpilot_lab_monitor`** adında bir SQL Authentication hesabı açın. Yeni, benzersiz parolayı SSMS’in parola alanına girin. Hesabın varsayılan veri tabanını `DBPilot_Lab` seçin. Yönetici rolü eklemeyin.
5. SSMS’de aynı örneğin `master` bağlamında aşağıdaki komutu **tek seferde** çalıştırın. Betikte parola yoktur. İkinci veri tabanı varsa izleyici kullanıcı eşlemesini de oluşturur.

```sql
SET NOCOUNT ON;
IF ISNULL(CONVERT(nvarchar(128), SERVERPROPERTY('InstanceName')), N'') <> N'DBPILOTLAB'
   OR ISNULL(CONVERT(nvarchar(30), CONNECTIONPROPERTY('net_transport')), N'') <> N'Shared memory'
   OR DB_NAME() <> N'master'
   OR DB_ID(N'DBPilot_Lab') IS NULL
   OR SUSER_ID(N'dbpilot_lab_monitor') IS NULL
    THROW 51000, 'Expected local DBPILOTLAB master, seeded database and monitor login.', 1;

GRANT VIEW SERVER PERFORMANCE STATE TO [dbpilot_lab_monitor];

DECLARE @grants nvarchar(max) = N'
    IF USER_ID(N''dbpilot_lab_monitor'') IS NULL
        CREATE USER [dbpilot_lab_monitor] FOR LOGIN [dbpilot_lab_monitor];
    GRANT CONNECT, VIEW DATABASE PERFORMANCE STATE, VIEW DEFINITION, VIEW SECURITY DEFINITION
        TO [dbpilot_lab_monitor];';
DECLARE @lab_grants nvarchar(max) = N'USE [DBPilot_Lab];' + @grants;
EXEC sys.sp_executesql @lab_grants;
IF DB_ID(N'AdventureWorks2022') IS NOT NULL
BEGIN
    DECLARE @aw_grants nvarchar(max) = N'USE [AdventureWorks2022];' + @grants;
    EXEC sys.sp_executesql @aw_grants;
END;
```

6. Panelde **Örnekler → Örnek ekle** seçin. Ad `DBPILOTLAB`, motor **SQL Server**, sunucu **127.0.0.1**, port **51433**, kullanıcı **dbpilot_lab_monitor**. Adım 4’teki parolayı girin. **Bağlantıyı test et** ve ardından kaydet. Panel hesabı için veri tabanı tablosunda yazma veya XE oturumu açma yetkisi gerekmez. [Doğrulanan izleme yetkileri](STAGE_2_REPORT.md#3-kurulum-sql-server-bağlantısı-ve-ortak-örneğin-sınırı)
7. Panel toplayıcılarıyla yeniden başlatın ve sentetik okuma yükünü çalıştırın.

```powershell
powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1 -Restart -LabCollectors
sqlcmd -S 'lpc:.\DBPILOTLAB' -E -d DBPilot_Lab -b -i .\lab\sql\02-read-workload.sql
```

Okuma sonucu sipariş adedi `14`, durum toplamı `21` olmalıdır. Panelde **Öne çıkan sorgular (Top SQL)** ve metrikleri kontrol edin. **Eksik indeksler** ekranında `DBPilot_Lab` hedefini seçip **Yeniden topla** ile anlık görüntü alın. DMV önerilerinin oluşması çalışma yükü ve önbellek durumuna bağlıdır. [Okuma iş yükü](lab/sql/02-read-workload.sql) · [Panel doğrulaması](STAGE_3A_REPORT.md)

## 6. Python ortamı ve çevrimdışı testler

Python’un resmî **Windows installer (64-bit)** yükleyicisini kullanın ve Python Launcher’ı kurun. Proje kökünde `py -3.14 --version` çıktısı **Python 3.14.2** olmalıdır. Birden çok 3.14 kurulumunuz varsa bu adımda doğru `python.exe` dosyasını tam yoluyla kullanın.

```powershell
if ((py -3.14 --version) -ne 'Python 3.14.2') { throw 'Python 3.14.2 x64 gerekli.' }
py -3.14 -m venv .\lab\twin_engine\.venv
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
& $python -m pip install --index-url https://pypi.org/simple/ --only-binary :all: -r .\lab\twin_engine\requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Python bağımlılık kurulumu başarısız.' }
& $python -m pip --version
& $python -c 'import sys,ctypes,sqlite3,pyodbc; print(sys.version.split()[0], ctypes.sizeof(ctypes.c_void_p)*8, sqlite3.sqlite_version, pyodbc.version)'
```

Son komut **`3.14.2 64 3.50.4 5.5.0`** yazmalıdır. Aşağıdaki testler canlı deney başlatmadan çalışır.

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location .\lab\twin_engine
try {
    & $python -B -X utf8 -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) { throw 'Deney motoru testleri başarısız.' }
} finally { Pop-Location }

Push-Location .\lab\experience_memory
try {
    & $python -B -X utf8 -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) { throw 'Deneyim hafızası testleri başarısız.' }
} finally { Pop-Location }
```

## 7. AdventureWorks2022 ve deneyler

### AdventureWorks2022

1. Resmî OLTP `AdventureWorks2022.bak` dosyasını proje köküne indirin. Dosyanın SHA-256 özeti referans kurulumda aşağıdaki değerdir. SQL Server servis hesabına yalnız bu dosya için okuma ve yol üzerindeki gerekli dizinlere geçiş izni sağlayın. Kullanıcı profilinizin tamamına erişim vermeyin. [Microsoft AdventureWorks yedekleri](https://github.com/microsoft/sql-server-samples/releases/tag/adventureworks)

```powershell
if ((Get-FileHash -LiteralPath .\AdventureWorks2022.bak -Algorithm SHA256).Hash -ne 'D17567ADB1521F972E1DC183A7216CEA869C4580B5D75632425BCADBAF82CE5E') {
    throw 'AdventureWorks yedeği referans dosyayla eşleşmiyor.'
}
```

2. Henüz `AdventureWorks2022` yoksa mevcut Python sanal ortamıyla geri yükleyin. Betik boş hedefi, yedek sürümünü, disk alanını, checksum’u ve veri bütünlüğünü denetler.

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location .\lab\twin_engine
try { & $python -X utf8 -m dbpilot_twin.adventureworks_setup }
finally { Pop-Location }
```

3. AdventureWorks’ü panelden izlemek için 5. bölümdeki izin betiğini tekrar çalıştırın. Veri tabanının referans ayarları `160`, `SQL_Latin1_General_CP1_CI_AS`, `SIMPLE`, `AUTO_CLOSE OFF`, `READ_COMMITTED_SNAPSHOT ON`. [AdventureWorks doğrulaması](STAGE_4A_REPORT.md)

### Yeni kurulumda deneyleri çalıştırma sırası

- İlk güvenli indeks deneyi yalnız sahipliği doğrulanan deney ikizlerini kullanır. Deney komutu kendi izinli ikizlerini oluşturabilir veya aynı kaynaktan sıfırlayabilir. AdventureWorks yoksa `lab` profili yeterlidir. [Dijital ikiz ve deney ayarları](STAGE_3B_REPORT.md)

```powershell
powershell.exe -NoProfile -File .\scripts\Invoke-DBPilotTwinExperiment.ps1 -Profile lab -Repetitions 16 -Warmups 4
```

- 5B.5’i yeni bilgisayarda tekrarlamak için toplayıcısız paneli kullanın. Yeni, boş yerel arşivle **oturum 1**’den başlayın. Sonraki oturumlar kendi ön kaydınız ve dört saatlik asgari aralıkla yürütülür. Kurulum testi için bu uzun pilotu çalıştırmak gerekmez. [5B.5 protokolü](STAGE_5B5_REPORT.md)

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location .\lab\twin_engine
try { & $python -X utf8 -m dbpilot_twin.scientific.express_pilot --session 1 }
finally { Pop-Location }
```

- SQLQueryStress veya eşleştirilmiş C# tanısının aracını hazırlamak için aşağıdaki yerel kurulum isteğe bağlıdır. Bu komut deney başlatmaz.

```powershell
$dotnet = (Resolve-Path '.dbpilot-validation/tools/dotnet-10.0.404/dotnet.exe').Path
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
& $dotnet tool install sqlstresscmd --version 0.9.23 --tool-path '.dbpilot-validation/tools/sqlstresscmd-0.9.23'
```

- C# karşılaştırma aracını geliştirecekseniz, kurulu CLI’nin **6.1.5** SqlClient kopyasıyla derleyip bağlantısız kontrol edin. Bu adım, güncel Python deney motoru için isteğe bağlıdır.

```powershell
$cliRuntime = (Resolve-Path '.dbpilot-validation/tools/sqlstresscmd-0.9.23/.store/sqlstresscmd/0.9.23/sqlstresscmd/0.9.23/tools/net10.0/any').Path
$sqlClient = Join-Path $cliRuntime 'Microsoft.Data.SqlClient.dll'
$project = (Resolve-Path 'lab/paired_measurement/PairedMeasure.csproj').Path
$nugetConfig = (Resolve-Path 'lab/paired_measurement/NuGet.Config').Path
$place = Join-Path (Get-Location).Path '.dbpilot-validation/paired-measurement'
[void](New-Item -ItemType Directory -Path $place -Force)
$products = Join-Path $place 'build'
$runtime = Join-Path $place ('self-check-' + [guid]::NewGuid().ToString('N'))
& $dotnet restore $project --configfile $nugetConfig --artifacts-path $products
if ($LASTEXITCODE -ne 0) { throw 'C# projesi geri yüklenemedi.' }
& $dotnet build $project -c Release --no-restore --artifacts-path $products "-p:SqlClientAssembly=$sqlClient"
if ($LASTEXITCODE -ne 0) { throw 'C# ölçüm aracı derlenemedi.' }
Copy-Item -LiteralPath $cliRuntime -Destination $runtime -Recurse
Copy-Item -LiteralPath (Join-Path $products 'bin/PairedMeasure/release/PairedMeasure.dll') -Destination $runtime
& $dotnet exec --depsfile (Join-Path $runtime 'sqlstresscmd.deps.json') --runtimeconfig (Join-Path $runtime 'sqlstresscmd.runtimeconfig.json') (Join-Path $runtime 'PairedMeasure.dll') --self-check
```

Kendi kontrolü `self-check` ile birlikte assembly sürümü `6.0.0.0` döndürür. NuGet paket sürümü `6.1.5` olarak kalır.

- AUTO_CLOSE, XE, Python/C#, dört istemcili ve yazma tanısı yürütücüleri kaynağa dahil. Bunların **referans canlı koşuları**, özgün ikiz sahiplik işaretlerine ve SHA-256 denetimli önceki yerel oturumlara bağlıdır. Temiz klonda bu tarihsel durum mevcut olmaz. Yeniden üretim için yeni makinede bağımsız ön kayıt ve o makinenin ürettiği kanıt zinciri gerekir. Güvenlik kontrolleri ve sabit tarihsel manifestler bu amaçla gevşetilmez. [Python/C# yöntem ayrıntıları](STAGE_5B_PAIRED_MEASUREMENT_REPORT.md) · [Yazma tanısı](STAGE_5B_WRITE_LATENCY_REPORT.md)
- Kendi deney çıktılarını ayrı SQLite hafızasına içe aktarmak, sorgulamak ve dışa aktarmak için deneyim hafızası komutlarını kullanın. Bu kurulumda üstveri SQLite dosyası panel için, deneyim SQLite dosyası araştırma için ayrı oluşur. [Deneyim hafızası komutları](STAGE_5A_REPORT.md#komutlar)

## 8. Çalışmalar ve veri sınırları

| Aşama | Çıktı ve rapor |
|---|---|
| 1–3A | Kaynak analizi, yerel SQL Server bağlantısı ve Türkçe panel. [Analiz](REPO_ANALYSIS.md) · [SQL Server](STAGE_2_REPORT.md) · [Türkçe panel](STAGE_3A_REPORT.md) |
| 3B–5A | Sahiplik denetimli ikiz, AdventureWorks, karma senaryo motoru ve kalıcı hafıza. [İkiz](STAGE_3B_REPORT.md) · [AdventureWorks](STAGE_4A_REPORT.md) · [Senaryolar](STAGE_4B_REPORT.md) · [Hafıza](STAGE_5A_REPORT.md) |
| 5B–5B.5 | Ölçüm güvenilirliği, sabit süreli protokol, bilimsel denetim ve Express pilotu. [Yöntem denetimi](STAGE_5B_METHODOLOGY_REVIEW.md) · [Alternatifler](STAGE_5B_ROOT_CAUSE_ALTERNATIVES.md) · [5B.5](STAGE_5B5_REPORT.md) |
| Sonraki tanılar | [SQLQueryStress](STAGE_5B_SQLQUERYSTRESS_RESULTS.md) · [AUTO_CLOSE](STAGE_5B_AUTO_CLOSE_REPORT.md) · [Extended Events](STAGE_5B_XE_VALIDATION_REPORT.md) · [XE keşifsel analiz](STAGE_5B_XE_EXPLORATORY_REPORT.md) · [Python/C#](STAGE_5B_PAIRED_MEASUREMENT_REPORT.md) · [Dört istemcili okuma](STAGE_5B_FOUR_READ_REPORT.md) · [Karma doğrulama](STAGE_5B_MIXED_WORKLOAD_REPORT.md) · [Karma kök neden](STAGE_5B_MIXED_WORKLOAD_DIAGNOSTIC_REPORT.md) · [Yazma gecikmesi](STAGE_5B_WRITE_LATENCY_REPORT.md) |

`DBPilot-0.5.5/` panel kaynaklarını, `lab/twin_engine/` deney motorunu, `lab/experience_memory/` kalıcı hafızayı, `lab/paired_measurement/` bağımsız ölçüm ve çevrimdışı analiz kodunu içerir. Kurulumla üretilen dosyalar, yedekler, parolalar, SQLite ve ham deney çıktıları yerel kalır. Raporlardaki `.dbpilot-*/` kanıt bağlantıları, ilgili arşiv bulunan makinede açılır. [Git dışlamaları](.gitignore) · [Çevrimdışı analiz kaynakları](lab/paired_measurement/analysis)

Geçerli bir yazma tanısı arşiviniz varsa, aşağıdaki analiz yalnız yerel kayıtları okur. Göreli örnek yolu kendi `sha256.json` dosyanızı içeren koşu diziniyle değiştirin. Benzer komutla `paired.py`, `four_read.py`, `mixed_audit.py` ve `mixed_explore.py` kendi protokollerinin arşivlerini okur.

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
& $python -B -X utf8 .\lab\paired_measurement\analysis\write_latency.py .\.dbpilot-validation\write-latency\run-KIMLIK
```

Üçüncü taraf lisansları korunur. [DBPilot Apache 2.0](DBPilot-0.5.5/LICENSE.txt) · [SQL Server First Responder Kit MIT](SQL-Server-First-Responder-Kit-20260708/LICENSE.md)
