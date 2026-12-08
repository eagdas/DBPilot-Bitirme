# DBPilot · Aşama 2 — Yerel SQL Server entegrasyonu

**Tarih** · 8 Aralık 2026  
**Temel** · DBPilot 0.5.5 ve Aşama 1’de derlenen SQLite örnek hostu. [Aşama 1 raporu](REPO_ANALYSIS.md)

**Sonuç** · Ayrı `DBPILOTLAB` SQL Server 2022 Express örneği kuruldu, `DBPilot_Lab` sentetik verisi yüklendi ve DBPilot’a bağlandı. Top SQL, metrik trendi ve eksik indeks anlık görüntüsü uygulamanın API’leri üzerinden doğrulandı. Panel açık ve `Orders(CustomerId, OrderDate)` önerisi görüntülenebiliyor.

## 1. Çalışan panel

Panel [http://127.0.0.1:5275/login](http://127.0.0.1:5275/login) adresinde açık. Kullanıcı adı `dbpilot-local`. Proje klasöründe ve paneli başlatan Windows hesabında aşağıdaki komut parolayı yerel panoya kopyalar. Parolayı giriş alanına yapıştırın.

```powershell
powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1 -CopyPassword
```

Başlatma betiği doğrulama kopyasındaki mevcut DLL’yi kullanıyor. Rastgele panel parolası ve SQLite kimlik bilgilerini şifreleyen anahtar farklı dosyalarda, Windows DPAPI `CurrentUser` kapsamında saklanıyor. Uygulama parola özetini ve anahtarı yalnız kendi süreç ortamından alıyor. SQLite üstverisi `.dbpilot-stage2/metadata.sqlite` altında. Panel kapandığında aynı Windows hesabından `powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1 -LabCollectors` komutuyla kayıtlı hedef ve iki toplayıcı tekrar açılabilir. [Başlatma betiği](scripts/Start-DBPilotLocal.ps1)

| Kontrol | Gözlem |
| --- | --- |
| Dinleme adresi | `netstat` tek dinleyiciyi `127.0.0.1:5275` üzerinde gösterdi. |
| Web girişi | `/login` HTTP 200 döndürdü ve derlenmiş JavaScript girişini sundu. `/api/login` oturum çerezi verdi. Oturumsuz `/api/instances` HTTP 401 döndürdü. |
| Sağlık ve üstveri | `/health` `{"status":"ok"}` döndürdü. Yetkili `/api/instances` tek hedef olarak `DBPILOTLAB` kaydını döndürdü. |
| Toplayıcı ve MCP | İlk açılışta toplayıcı kapalıydı. Laboratuvar profiliyle yeniden açıldığında Quartz günlüğünde yalnız `IndexSnapshot` ve `InstanceMetrics` işleri kaydedildi. `SlowSql`, `Deadlock` ve MCP kapalı. |
| Panelde sonuçlar | Oturum açtıktan sonra `DBPILOTLAB` örneğini ve `DBPilot_Lab` veritabanını seçin. [Top SQL](http://127.0.0.1:5275/performance/topsql) · [Eksik indeksler](http://127.0.0.1:5275/performance/missing-index) · [Metrik trendi](http://127.0.0.1:5275/performance/metrics) |

## 2. Git sürüm kontrolü planı

Kök klasör tek çalışma ağacı olacak. İlk commit DBPilot ve First Responder Kit’in değiştirilmemiş kaynak anlık görüntülerini, lisans ve telif bildirimlerini içerecek. `package-lock.json`, proje tanımları, güvenli yapılandırma şablonları, raporlar, `lab/sql/` ve yerel başlatma betiği sürümlenecek. Dijital ikiz, deney hafızası ve model çalışması ileride kökte ayrı bileşenler olarak eklenebilecek. Kaynak kopyalarında Git geçmişi bulunmadığı için başlangıç commit’i, indirilmiş sürümlerin içe aktarımını temsil edecek.

Köke hazırlanan `.gitignore`, ZIP’leri, kurulum ve doğrulama klasörlerini, `node_modules`, `bin`, `obj`, Vite çıktısı, test çıktısı ve logları, SQLite/SQL Server veri ve yedek dosyalarını, XE ve trace dosyalarını, yerel yapılandırmaları ve gizli bilgi dosyalarını dışarıda tutuyor. Aşama 1’e ait yerel derleme ve test bağlantıları Git dışında olan kanıtlara işaret ediyor. Kurallar geçici bir Git çalışma ağacında doğrulandı. Dışlanması beklenen dokuz örnek yol dışlandı, takip edilmesi gereken dokuz örnek yol ve 302 DBPilot kaynak yolu görünür kaldı. Git for Windows’ta `*.sqlite` deseninin SQLite kaynak klasörlerine de eşleşmesi, bu iki klasör için istisna eklenerek giderildi. [Git dışlama kuralları](.gitignore)

İlk içe aktarım için sıralama `git init -b main`, `git add --dry-run .`, listelenen dosyaların ve yapılandırma istisnalarının denetimi, `git add` ve `git diff --cached --stat`. Başlangıç commit’i bundan sonra atılabilir. Visual Studio’nun Git’i tam yoluyla veya PATH’e eklenmiş ayrı Git kurulumu kullanılabilir. Proje kökünde Git deposu başlatılmadı ve commit atılmadı.

## 3. Kurulum, SQL Server bağlantısı ve ortak örneğin sınırı

| Kontrol | Sonuç |
| --- | --- |
| Önceki aşamadan kalan durum | Çalışan SQLite paneli ve iki SQL betiği bulundu. Servis listesi, örnek kayıt defteri ve SQL Setup günlükleri `DBPILOTLAB` kurulumu göstermedi. Tamamlanmış derleme ve panel yapılandırması yeniden yapılmadı. |
| Ayrı örnek | Mevcut Microsoft imzalı SQL Server 2022 Express medyasından yalnız veritabanı motoru `DBPILOTLAB` adıyla kuruldu. Bağlanılan sürüm `16.0.1000.6`, `Express Edition (64-bit)`. `MSSQL$DBPILOTLAB` çalışıyor. [Microsoft Setup seçenekleri](https://learn.microsoft.com/en-us/sql/database-engine/install-windows/install-sql-server-from-the-command-prompt?view=sql-server-ver16) |
| Yerel laboratuvar erişimi | Kurulum TCP kapalı başladı. Yeni örnekte `Listen All=No`, yalnız IPv4 loopback ve sabit `51433` portu etkinleştirildi. Karma kimlik doğrulaması için sadece yeni servis yeniden başlatıldı. `netstat` ve SQL bağlantısı `127.0.0.1:51433` adresini doğruladı. `sa` devre dışı, SQL Browser durmuş. Güvenlik duvarı değiştirilmedi. [TCP/IP ayarları](https://learn.microsoft.com/en-us/sql/tools/configuration-manager/tcp-ip-properties-ip-addresses-tab) · [Kimlik doğrulama ayarı](https://learn.microsoft.com/en-us/sql/database-engine/configure-windows/change-server-authentication-mode?view=sql-server-ver16) |
| Mevcut SQLEXPRESS | Önceki salt okunur kontrolde Windows kimlik doğrulaması `Shared memory / NTLM` olarak doğrulanmıştı. Devam işlemi başlangıcı ve sonunda servis aynı işlem kimliğiyle (`15596`) çalışıyordu. Kayıt defterindeki `LoginMode=1` ve `TCP Enabled=0` değişmedi. Kişisel veritabanlarında sorgu, DDL veya veri yazma işlemi yapılmadı. |
| İzlenen hedefin bağlantı kodu | `SqlServerProvider.BuildConnectionString` `Host`, `Port`, `UserID`, `Password` kullanıyor. `IntegratedSecurity` ayarı bulunmuyor. Vue formu ve `InstanceService` yeni SQL hedefi için SQL kullanıcı adı ve parola istiyor. SQLite örnek hostuyla açılmak, SQL sağlayıcısının kimlik doğrulama biçimini değiştirmiyor. [Sağlayıcı](DBPilot-0.5.5/src/DBPilot.SqlServer/SqlServerProvider.cs#L1082) · [Backend doğrulama](DBPilot-0.5.5/src/DBPilot.Core/Instances/InstanceService.cs#L281) · [Arayüz doğrulaması](DBPilot-0.5.5/web/src/views/instance/List.vue#L128) |
| Windows kimlik doğrulaması | İşletim sistemi ve SqlClient bunu destekliyor. Mevcut DBPilot izleme akışında doğrudan seçilemiyor. İleride açık bir `Windows` seçeneği eklenirse sağlayıcı `IntegratedSecurity=true` kullanabilir ve yalnız bu modda kullanıcı adı/parolayı istemez. Kimlik, tarayıcı kullanıcısından değil uygulama sürecini çalıştıran Windows hesabından gelir. Eski hedef kayıtları SQL kimlik doğrulaması varsayımını korumalı. Bu değişiklik yapılmadı. [SqlClient kimlik doğrulaması](https://learn.microsoft.com/en-us/sql/connect/ado-net/sql/authentication-sql-server?view=sql-server-ver16) |

DBPilot’un yerleşik indeks toplayıcısı `CollectInstanceAsync` içinde `TargetDatabasesAsync(cfg, null)` ile örneğin sistem dışı veritabanlarını dolaşıyor. Eksik indeks görüntüsündeki `db` seçimi, saklanmış sonuçları süzüyor. Top SQL’in veritabanı filtresi var, ancak diğer toplayıcıların çoğu sunucu düzeyi DMV’lere erişiyor. Bu nedenle mevcut kişisel veritabanlarını barındıran `SQLEXPRESS`, DBPilot’a izlenen hedef olarak bağlanmadan önce bu sınır dikkate alınmalı. `VIEW SERVER PERFORMANCE STATE` gibi sunucu düzeyi haklar, yalnızca `DBPilot_Lab` için tanımlanan bir veritabanı kullanıcısının erişimini tek başına sınırlamaz. İndeks ve Top SQL doğrulaması için önerilen hedef, yalnızca sentetik laboratuvarı barındıran ayrı bir yerel SQL Server örneği. [İndeks toplama](DBPilot-0.5.5/src/DBPilot.Core/Indexes/IndexDiagnoseService.cs#L142) · [Top SQL DMV yetkisi](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16)

### Uygulanan bağlantı kapsamı

`dbpilot_lab_monitor`, yalnız ayrı örnekte oluşturuldu ve `DBPilot_Lab` kullanıcısına eşlendi. `VIEW SERVER PERFORMANCE STATE` ve gerekli veritabanı düzeyi metadata yetkileri verildi. TCP ile doğrudan giriş, eksik indeks DMV erişimi, `sysadmin=0` ve `ALTER ANY EVENT SESSION=0` doğrulandı. DBPilot bağlantı testi `ok=true` döndürdü. Sihirbaz ayrıca `VIEW SERVER STATE`, `VIEW ANY DEFINITION` ve `ALTER ANY EVENT SESSION` uyarılarını bildirdi. Doğrulanan akış bunlara ihtiyaç duymadığı için hesaba eklenmedi. Panel hedefi motor `SQL Server`, adres `127.0.0.1`, port `51433` ve kayıt numarası `1`. SQL izleme parolası DPAPI ile saklandı ve yalnızca `127.0.0.1` üzerinden yapılan HTTP isteğiyle DBPilot’a iletildi. DBPilot parolayı SQLite kimlik bilgisi deposunda şifreli saklıyor. [Bağlantı kanıtı](.dbpilot-stage2/lab-connection-evidence.json) · [İzin kataloğu](DBPilot-0.5.5/src/DBPilot.Core/Instances/PermissionCatalog.cs) · [Eksik indeks DMV yetkisi](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-db-missing-index-details-transact-sql?view=sql-server-ver16)

İlk port denetiminde SQL Server’ın bağlantı özelliği `51433` değerini işaretli 16 bit biçiminde `-14103` olarak verdi. Denetim bunu normalleştirdikten sonra doğrudan bağlantı, `netstat` ve panel aynı portu doğruladı. SQL Server ayarı bu tanılama nedeniyle değiştirilmedi.

## 4. DBPilot_Lab ve sentetik senaryo

| Tablo | İlişki ve içerik | Doğrulanan satır sayısı |
| --- | --- | ---: |
| `dbo.Customers` | `CustomerId` birincil anahtar, sentetik ad ve bölge kodu | 2.000 |
| `dbo.Products` | `ProductId` birincil anahtar, sentetik ad ve liste fiyatı | 200 |
| `dbo.Orders` | `OrderId` birincil anahtar, müşteriye dış anahtar, tarih ve durum | 60.000 |
| `dbo.OrderDetails` | `(OrderId, LineNumber)` birleşik anahtar, sipariş ve ürüne dış anahtar, miktar ve fiyat | 180.000 |

Dört tablo ve veri tek transaction’da hazırlandı. Veri, sabit `2026` tohumu ve `2024-01-01` başlangıcıyla üretildi. Tekrar çalıştırılabilir sorgu `1372` numaralı müşterinin `NL` bölgesindeki 2024 siparişlerini sayar. Yalnız `DBPILOTLAB` örneği, `DBPilot_Lab` veritabanı ve sürüm işareti `1` kabul edilir. Kurulum betiği mevcut veritabanında, satırları değiştirmeden durur. [Kurulum ve veri](lab/sql/01-create-and-seed.sql) · [Okuma senaryosu](lab/sql/02-read-workload.sql) · [Satır sayıları](.dbpilot-stage2/lab-data-counts.log)

### Gerçekleşen doğrulama

İlk tek tabloluk okuma sorgusu 14 sipariş ve durum toplamı 21 üretti. `Orders` için 158 mantıksal okuma görüldü, eksik indeks DMV’si boş döndü. Müşteri bölgesi filtresi için `Customers` ile birleştirilen ikinci sorgu aynı 14 siparişi ve 21 durum toplamını üretti. SQL Server bu sorgu için gerçek bir eksik indeks önerisi kaydetti. [İlk ölçüm](.dbpilot-stage2/lab-workload.log) · [Birleştirmeli sorgu ölçümü](.dbpilot-stage2/lab-workload-join.log)

| Kanıt | Gözlem |
| --- | --- |
| Doğrudan SQL Server | Birleştirmeli sorgu 20 kez çalıştı. Son yürütmede 160 mantıksal okuma ve 6,920 ms geçen süre ölçüldü. Sonuç aynı çalışmada `Orders` için 158, `Customers` için 2 mantıksal okumayla tutarlı. |
| DBPilot Top SQL | `DBPilot_Lab` filtresinde 20 yürütme, toplam 3.200 mantıksal okuma, toplam 137,672 ms ve ortalama 6,8836 ms. |
| DBPilot metrikleri | 10 saniyelik aralıkta 12 CPU ve 12 kullanıcı bağlantısı veri noktası döndü. |
| SQL Server DMV ve DBPilot anlık görüntüsü | `[DBPilot_Lab].[dbo].[Orders]` için eşitlik sütunu `[CustomerId]`, aralık sütunu `[OrderDate]`, 20 `user_seeks`, optimizer etki tahmini `%97,22`. DBPilot anlık görüntüsü 8 Aralık 2026 saat 20:11:12’de alındı. |

DMV’deki `%97,22`, optimizer’ın tahmini etki değeridir. DBPilot aşağıdaki aday betiği oluşturdu. Son kontrolde `Orders` üzerindeki kümelenmemiş indeks sayısı `0` olduğu için değer uygulama sonrası bir ölçüm içermez. [DBPilot API kanıtı](.dbpilot-stage2/lab-panel-evidence.json)

```sql
CREATE INDEX [IX_Orders_CustomerId_OrderDate]
ON [DBPilot_Lab].[dbo].[Orders] ([CustomerId], [OrderDate]);
```

Kurulu laboratuvarda Windows hesabıyla yalnız iş yükünü tekrarlamak için aşağıdaki komut yeterli. Sonuçları panelde görmek için `DBPILOTLAB` ve `DBPilot_Lab` seçiliyken eksik indekslerin yeniden toplanmasını tetikleyin.

```powershell
$labServer = 'lpc:.\DBPILOTLAB'
sqlcmd -S $labServer -E -C -b -I -d DBPilot_Lab -i .\lab\sql\02-read-workload.sql
```

## 5. Extended Events ve SQL Server’a yazan işlemler

`SlowSqlCollectService`, `SqlServerProvider.EnsureSlowSqlCaptureAsync` üzerinden `DBPilot_SlowSql` sunucu oturumunu oluşturup başlatabilir. SQL Server 2022’nin deadlock okuyucusu mevcut `system_health` oturumunu okur. Kaynakta SQL Server 2008 için özel `DBPilot_Deadlock` oluşturan farklı bir yol bulunuyor. İki iş de bu çalışmada kapalı tutuldu. Son SQL kontrolünde `DBPILOTLAB` üzerindeki `DBPilot_SlowSql` ve `DBPilot_Deadlock` oturumlarının sayısı `0` idi. `IndexSnapshot` ve `InstanceMetrics` işleri SQL Server’dan okuyup DBPilot’un yerel SQLite üstverisine yazdı. Bu aşamadaki SQL yazmaları ayrı örneğin yapılandırması, laboratuvar hesabı ve sentetik veritabanıyla sınırlıydı. [Slow SQL akışı](DBPilot-0.5.5/src/DBPilot.Core/SlowSql/SlowSqlCollectService.cs) · [XE sağlayıcı kodu](DBPilot-0.5.5/src/DBPilot.SqlServer/SqlServerProvider.cs#L699) · [Quartz ayarları](DBPilot-0.5.5/src/DBPilot.AspNetCore/Scheduling/QuartzExtension.cs)

## 6. Açık teknik bulgular ve çözüm önerileri

| Bulgu | Öneri |
| --- | --- |
| Türkçe sayı dönüşümü | Aşama 1 testinde `"1.5".TryDouble()` Türkçe Windows ayarında `15` üretti. Betik, CSV ve makine verisi için kültürü `CultureInfo.InvariantCulture` olarak açıkça belirten dar bir aşırı yükleme eklenebilir. Kullanıcı girişinde beklenen kültür ayrıca belirtilmeli. Kültür belirtmeden gelen ayraçların binlik olarak kabul edilmesi engellenmeli. Noktalı ve virgüllü değerleri, sayısal nesneyi ve geçersiz girdiyi `tr-TR` ile invariant testlerinde kapsayın. Sistem kültürünü değiştirmeyin. [Dönüşüm kodu](DBPilot-0.5.5/src/DBPilot.Common/Extension/TryConvertExtension.cs#L17) · [Başarısız test](DBPilot-0.5.5/tests/DBPilot.UnitTests/CommonTests/TryConvertExtensionTests.cs#L25) |
| `System.Security.Cryptography.Pkcs` | Aşama 1, çözümlenen `8.0.1` ve `9.0.13` için orta/yüksek önem bildirdi. İki duyuru için belirtilen asgari düzeltilmiş sürümler `8.0.2`, `9.0.21` ve `10.0.13`. Önce transitif paketi getiren bağımlılığı belirleyin. Üst paketi güncelleyerek veya hedef çerçeveye uygun paket sürümünü sabitleyerek düzeltin. İki hedefi yeniden derleyip transitif denetimi ve testleri çalıştırın. [CVE-2026-84008](https://github.com/advisories/GHSA-846f-f764-76mx) · [CVE-2026-70162](https://github.com/advisories/GHSA-2fmv-rv2c-59x7) |
| `MySqlConnector` | Aşama 1’de `2.4.0` için orta önem bildirildi. Üst proje duyurusuna göre `2.6.1` ve sonrası düzeltmeyi içeriyor. Bunu ayrı bir bakım commit’inde uyumluluk ve derleme testiyle yükseltin. SQL Server kapsamındaki yeni bileşenler MySQL sürücüsüne bağımlı olmak zorunda değil. [MySqlConnector duyurusu](https://github.com/advisories/GHSA-473q-m89c-ghf8) |
| Frontend bağımlılık denetimi | Aşama 1’de npm kurulumu `--no-audit` ile yapıldı. Ayrı bir bakım çalışmasında tam kilit dosyası için `npm audit` ve `dotnet list package --include-transitive --vulnerable` çalıştırın. Aşama 2’de bağımlılık sürümü değiştirilmedi. |
