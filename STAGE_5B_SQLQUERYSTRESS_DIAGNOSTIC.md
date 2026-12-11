# DBPilot 5B — SQLQueryStress ve Python tanı planı

Bu tek oturumluk plan, aynı yerel SQL Server Express üzerinde görülen süre farkının SQL ifadesinin çalışmasına mı, istemci davranışına mı eşlik ettiğini inceler. 5B.5’in 35 dakikalık pilotundan bağımsızdır. İlk oturumun 23 dosyası, ön kaydı ve ön kayda bağlı 35 kaynak dosyası SHA-256 ile doğrulandı. SQLite deneyim hafızasının özeti ilk oturumun bitiş özetiyle eşleşti. Canlı tanı ölçümü henüz yapılmadı. [5B.5 ilk oturumu](STAGE_5B5_REPORT.md) · [Kök neden alternatifleri](STAGE_5B_ROOT_CAUSE_ALTERNATIVES.md)

## Ortak koşullar

| Koşul | Uygulama |
| --- | --- |
| Sunucu ve veri | `lpc:.\DBPILOTLAB`, SQL Server 2022 Express. İki istemci de **aynı fiziksel** `DBPilot_5B3_Lab_B` ikizini kullanır. İkizin 5B.3 sahiplik kimliği ve tablo, veri, şema ve indeks özeti başlangıçta doğrulanır. Özeti, 5B.5’in ilk oturumunda kaydedilen sentetik kaynak özetiyle karşılaştırılır. |
| Sorgu | `siparis_okuma`. `@customer int = 1372`, `@fromDate date = 2024-01-01`, `@toDate date = 2025-01-01`, `@region char(2) = 'NL'`. Her çağrının beklenen tek satırı `(14, 21)`. İki istemci aynı iç ifadeyi ve tür imzasını `sys.sp_executesql` ile çalıştırır. SQLQueryStress’in kurulu sürümünde otomatik parametre türü çıkarımı kullanılmaz. |
| Oturum | Windows bütünleşik kimliği ve Shared Memory. Bağlantı 8 sn, komut 20 sn, kilit 5 sn. Autocommit ve `READ COMMITTED` doğrulanır. Dil, ANSI seçenekleri, `ARITHABORT`, `XACT_ABORT`, `NOCOUNT` ve ağ taşıması ölçümden önce denetlenir. SQLQueryStress’in paketle gelen varsayılan oturum ayarları bu tanı için hazırlanan yerel `querysettings.sql` ile eşitlenir. |
| İş yükü | Tek işçi, salt okuma, bekleme eklenmeden **1.200 çağrı/kol** ve ölçüm dışında **48 ısınma çağrısı/kol**. Aynı ortam ve indeksle, aynı veri üzerinde, araçlar sırayla çalışır. Ölçüm arasında geri yükleme, sunucu geneli önbellek temizliği ve plan zorlama yapılmaz. |
| Python (A) | Mevcut `scientific.runner.run_arm` kullanılır. Kip `packed`, `stability=True`, `warmup_plans=[[0]*48]`, `schedules=[[0]*1200]`, `recipes=[[LAB.workloads[0]]]`, `window_ns=None`, `tag="qstress-diag-v1"`. `pyodbc.pooling=False`. Salt okuma yolunda yazma işlemi açılmaz. |
| SQLQueryStress (B) | Resmî ortak yük motorunun `sqlstresscmd` 0.9.23 paketi. Sürüm çıktısı `0.9.8.97`, SqlClient `6.1.5`. `ForceDataRetrieval=true`, havuz boyutu bir, istatistik mesajları ve zorla iptal seçeneği kapalı. Her çağrı mantıksal bağlantıyı açıp kapatır. Isınma ve ölçüm ayrı CLI çağrılarıdır, dolayısıyla ısınma sunucu önbelleğini hazırlar ve ölçüm sürecinin bağlantı havuzunu hazırlamaz. |

5B.5’e ayrılmış hedeflerde sabit çağrı sayısına izin verilmediği için bu tasarım farklı bir sahipliği doğrulanmış ikizi kullanır. Hedef doğrulanamazsa deney durur. SQLQueryStress, sonuç satırını tüketir ve ilk sütuna erişir. Python iki değeri her çağrıda doğrular. SQLQueryStress tarafında aynı sonuç canlı ön denetimde ayrıca doğrulanır. Sürücü, bağlantı sıfırlamaları, iş parçacığı önceliği (`BelowNormal`), koruma sorguları ve sonuç tüketimi istemci sürelerinde fark bırakabilir. [Sorgu tanımı](lab/twin_engine/dbpilot_twin/profiles/lab.py) · [Python ölçüm yolu](lab/twin_engine/dbpilot_twin/scientific/runner.py) · [SQLQueryStress yük motoru](https://github.com/ErikEJ/SqlQueryStress/blob/master/src/SQLQueryStress/LoadEngine.cs) · [Shared Memory](https://learn.microsoft.com/en-us/troubleshoot/sql/connect/use-server-name-parameter-connection-string) · [Oturum `SET` seçenekleri](https://learn.microsoft.com/en-us/sql/t-sql/functions/options-transact-sql?view=sql-server-ver16)

## Ön kayıtlı sıra ve 30 dakika sınırı

| Geçen süre | İş |
| --- | --- |
| 00:00–04:00 | Kimlik, sahiplik ve veri doğrulaması. İki araçta birer zamanlanmamış çağrıyla taşıma, oturum, sonuç ve DMV eşleştirme kontrolü. Başlangıç ve bitiş gözlemcisi çalıştırılır. |
| 04:00–10:00 | Blok 1 `ABBA`, blok 2 `BAAB`. |
| 11:00–17:00 | Blok 3 `BAAB`, blok 4 `ABBA`. |
| 18:00–24:00 | Blok 5 `ABBA`, blok 6 `BAAB`. |
| 24:00–27:00 | Akış, sayaç eşleştirme ve normal oturum kapanışını doğrulama. |
| 27:00–30:00 | Son veri özeti, yarım sonuçların kaydı, SHA-256 manifesti. |

En çok 6 blok, 24 ölçüm kolu ve 28.800 ölçüm çağrısı planlandı. Her blok öncesi dış kronometreye en az 150 sn, her yeni kol öncesi planlanan bitişe en az 60 sn kalması gerekir. Yük için mutlak üst kesme noktası 24. dakikadır. Python kolu monoton `deadline_ns`, SQLQueryStress sorgusu sunucu tarafında UTC bitiş kontrolü kullanır. SQLQueryStress’in sabit çağrı sürümü bir koşunun duvar saati zaman aşımını yönetmez. Bitiş kontrolü yeni iş yükü ifadesini engeller. Arızalı veya kapanmakta olan istemcinin çıktısı 30. dakikada kesik sayılır, kalan süre ayrı bildirilir ve yeni kol açılmaz. Çalışma zamanı yetmeyen blok atlanır. Hata ya da kesinti sonrası otomatik tekrar yapılmaz. Üç kısa grup aynı oturum içindedir ve farklı günlerde bağımsız doğrulama yerine kullanılamaz.

## Çalıştırma öncesi denetimler

1. `Lab.exclusive()` uygulama kilidini ayrı bir master oturumunda alın ve bütün deney boyunca tutun. `monitor_sessions` etkin toplayıcı bulursa durun. `restore_sessions` ile hedef ikizde başka kullanıcı oturumu olmadığını doğrulayın. Test sonunda SPID, uygulama, PID, bağlantı zamanı ve açık işlem sayısını yeniden kontrol edin. Etkin oturumu zorla kapatmayın. Kaynak veri tabanına bağlanmak gerekmez. [Mevcut örnek ve sahiplik denetimi](lab/twin_engine/dbpilot_twin/safety.py) · [Oturum tanıları](lab/twin_engine/dbpilot_twin/twins.py)
2. Ölçüm dışındaki veri özeti için B ikizinde `require_owner` ve `snapshot` kullanın. Beklenen özet `.dbpilot-stage5b5/session-01/session.json` içindeki `integrity.DBPilot_Lab` alanıdır. Kaynak ve pilot arşivi salt okunur kalır. Kol bazında aynı ısınmayı uygulayın. Sıra başlarında ve blok sonlarında plan önbelleğinde kayıp veya yeniden derleme varsa kaydedin.
3. Yerel araç ayar dosyasının özgün kopyasını koruyun. Üretilen `querysettings.sql` dosyasını `sqlstresscmd.dll` yanındaki **yerel** `querysettings.sql` olarak kullanın. Her iki araçta canlı ön denetimde `DBCC USEROPTIONS` veya `sys.dm_exec_sessions` ile izolasyon ve oturum ayarlarını, `sys.dm_exec_connections` ile taşıma ve kimliği karşılaştırın. Kurulu pakette ayar kapsamı veya taşıma doğrulanamazsa ölçüme başlamayın. [SQLQueryStress bağlantı ayarları](https://github.com/ErikEJ/SqlQueryStress#connection-settings) · [SQL Server oturum sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-sessions-transact-sql?view=sql-server-ver16)
4. İlk turda iki aracın etiketli iç sorgusu için birer yeni yürütme görmek gerekir. B ön denetimi için bir çağrılık `verify.json` vardır. İstemci sonuç özetindeki çağrı sayısını DMV yürütme ve dönen satır farkıyla kontrol edin. SQLQueryStress CSV’si tek başına bütün başarılı çağrıları doğrulamaz. Hata, süre aşımı veya eksik kayıt varsa o bloğun ham çıktısı saklanır ve tanı durur.

Girdi üreticisi SQL Server’a bağlanmaz. Varsayılan çıktıdaki SQL iş yükü sunucu tarafında kilitlidir. Canlı oturum hazır olduğunda açık UTC sınırı verilerek yeni, bağımsız bir çalışma dizini üretilir. Bu sınır oturumun 24. dakikasına karşılık gelmelidir. [Yerel hazırlama betiği](scripts/Prepare-DBPilotSqlStressDiagnostic.py)

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
& $python -X utf8 .\scripts\Prepare-DBPilotSqlStressDiagnostic.py
```

Canlı adımda ilk komutun verdiği yol `$run` olarak kullanılır. Dosyayı hazırlamak bağlantı veya ölçüm başlatmaz. Aşağıdaki CLI çağrıları ön denetimden sonraki **tek bir B kolu** içindir. Aynı çıktı adını sonraki kollarda kullanmayın. Kurulu sürüm `-r` ile CSV yazar, `--format` seçeneği yoktur. [Sabitlenmiş NuGet paketi](https://www.nuget.org/packages/sqlstresscmd/0.9.23)

```powershell
$deadline = [DateTime]::UtcNow.AddMinutes(24).ToString("yyyy-MM-ddTHH:mm:ss'Z'")
$run = & $python -X utf8 .\scripts\Prepare-DBPilotSqlStressDiagnostic.py --deadline-utc $deadline
$env:DOTNET_ROOT = (Resolve-Path '.dbpilot-validation/tools/dotnet-10.0.404').Path
$cli = (Resolve-Path '.dbpilot-validation/tools/sqlstresscmd-0.9.23/sqlstresscmd.exe').Path
# Oturum kontrollerinden sonra yalnız sıradaki B kolu çalıştırılır.
& $cli -s (Join-Path $run 'warmup.json') -t 1 -r (Join-Path $run '01-b1-warmup.csv')
# Ölçüm öncesi SQL sayaçları, ısınma bittikten sonra burada alınır.
& $cli -s (Join-Path $run 'measure.json') -t 1 -r (Join-Path $run '01-b1-measure.csv')
```

## Ölçülecek farkın kapsamı

- **Ortak birincil ölçü.** SQL ifadesinin tamamlanan çağrı başına ortalama motor süresi, CPU süresi ve mantıksal/fiziksel okuma miktarı. `scientific.reliability_probe.observe` ve `engine_delta` ile ölçüm sınırlarında aynı veri tabanı ve `qstress-diag-v1` etiketli iç ifade izlenir. A kolunda başlangıç yoklaması ısınmadan sonra `boundary_probe` üzerinden yapılır. B kolunda dış gözlemci ısınma süreci çıktıktan sonra başlar. DMV yürütme sayısı 1.200 olmalı. Plan anahtarları, kuşaklar, `set_options`, plan özeti ve sayaçların artışı geçerli olmalı. Fiziksel okuma veya plan farkı varsa önce SQL işinin gerçekten eşleşip eşleşmediği değerlendirilir. [Mevcut sayaç yordamları](lab/twin_engine/dbpilot_twin/scientific/reliability_probe.py) · [SQL Server ifade sayaçları ve çözünürlük](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16)
- **İstemci ortalaması.** Python `client_us` ortalaması ile CSV’deki `AvgClientSeconds` milisaniyeye çevrilir. İki süre bağlantı açılışını içermez. SQLQueryStress’in çıktı çözünürlüğü ve farklı sonuç tüketimi kaydedilir. Python’un medyan/p95 değerleri yalnız kendi dağılımı için raporlanır. SQLQueryStress için çağrı dağılımı çıkarılmaz. CLI’nin süreç/araç duvar süresi, Python’un ölçüm döngüsü süresinden ayrı sütunlara yazılır. [SQLQueryStress zaman ve sonuç tüketimi kodu](https://github.com/ErikEJ/SqlQueryStress/blob/master/src/SQLQueryStress/LoadEngine.cs#L500-L574)
- **Gözlem maliyeti ve beklemeler.** Sınır gözlemlerinin süresi ayrı tutulur. `STATISTICS IO/TIME` kapalı kalır. İlk denetimde taşıma ve istemci oturumu dış gözlemle kontrol edilir. Python oturum beklemeleri ve SQLQueryStress’in süreç bitiminden sonra kaybolan oturum sayaçları eşdeğer sayılmaz. Ek bekleme yoklamaları gerekirse ayrı sonraki tanı olarak kaydedilir. Sunucu geneli bekleme farkı tek sorguya atfedilmez.
- **Yorum.** Pozitif ölçülerde her blokta aracın iki kolunun geometrik ortalamasından `B/A − 1` hesaplanır. Sıfır içerebilen sayaçlarda mutlak fark kullanılır. Altı blokta yön, aralık ve ters sıralarda farkın değişip değişmediği gösterilir. Motor metrikleri benzerken istemci ortalaması ayrışırsa sürücü ve oturum davranışı hipotezi öncelik kazanır. Motor metrikleri iki istemcide aynı yönde değişirse sunucu veya ortam hipotezi güçlenir. Sayaçlar veya plan eşleşmezse ayrım belirsiz kalır. Bu kısa tanı ±%5 A/A eşdeğerlik veya %5 kayıt ek yükü için onay yerine geçmez. Eğitim etiketi üretilmez.

Yerel araç `.dbpilot-validation/tools/sqlstresscmd-0.9.23/` altındadır. Deney girdileri, ham çıktılar, ortam bilgisi ve manifestler ayrı `.dbpilot-validation/sqlstress-diagnostic/` altında tutulur. Kurulum sırasında .NET SDK’nın kullanıcı deposunda oluşturduğu HTTPS geliştirme sertifikası açık onayla kaldırıldı. Mevcut sertifika korundu. Windows PATH’i ve SQL Server ayarları değiştirilmedi.
