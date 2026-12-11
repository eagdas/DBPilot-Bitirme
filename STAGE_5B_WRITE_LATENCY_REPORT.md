# DBPilot 5B — Ekleme ve güncelleme gecikmesinin canlı tanısı

11 Aralık 2026, Türkiye saati

## Deney düzeni

Karma iş yükünde gözlenen yazma dalgalanmasını incelemek için saf ekleme ve saf güncelleme kolları ayrı çalıştırıldı. Yalnız yerel SQL Server 2022 Express `DBPILOTLAB` örneğindeki sahipliği doğrulanmış `DBPilot_5B_AutoClose_Lab` ikizi kullanıldı. İşlemler önceki karma koşunun parametrelerini kullandı ve her başarılı yazma için 16 etkilenen satır ile ROLLBACK sonrasında sıfır açık işlem doğrulandı. [Onaylanan tanı planı](STAGE_5B_MIXED_WORKLOAD_DIAGNOSTIC_REPORT.md) · [Canlı koşu ön kaydı](.dbpilot-validation/write-latency/run-2f3e47281d874ca6a7a39f06edcb33b2/preregistration.json)

| Bölüm | Ön kayıtlı uygulama |
|---|---|
| Ön denetim | Dört istemci, işlem türü başına istemciye 32 ölçüm çağrısı |
| Ana tanı | Bir ve dört istemci. Her istemci seviyesi için iki blok. Her blokta bir saf ekleme ve bir saf güncelleme kolu, sıraları terslenmiş. Kol ve istemci başına 48 ısınma ve 256 ölçüm çağrısı |
| Ek yük | Dört istemcili saf güncellemede iki blok. Hafif kayıt, yalnız XE, yalnız SQL aşama saati ve ikisi birlikte. İkinci blokta sıra ters çevrildi |
| Günlük örneği | Referans gecikmelerinden ayrı. Süre kalırsa tek istemcide her işlem için sekiz örnekte ROLLBACK öncesi aktif işlemin kullandığı günlük baytı |
| Durdurma | Bütçe 20 dakika. Güvenlik veya bütünlük hatasında duruş. ±%5 A/A ve %5 XE ek yükü eşikleri korundu. Bu kısa tanı, altı onay bloklu akademik kabulün yerine geçmez |

İstemci gecikmesi, Python monoton sayacıyla ODBC çağrısı ve bağlantıdaki sonuçların sonuna kadar geçen süreyi ölçer. ODBC çağrısı dönüşünden sonraki sonuç tüketimi ayrıca kaydedildi. SQL tarafında aynı çağrı içinde `BEGIN TRANSACTION`, iç DML çağrısı ve `ROLLBACK TRANSACTION` için ayrı süreler alındı. XE, yalnız işaretli iç `INSERT` veya `UPDATE` ifadesini ölçtü. Bu nedenle XE motor süresi ile SQL sarmalayıcısının işlem başlatma ve geri alma süreleri ayrı sütunlardadır. SQL aşama saati `SYSUTCDATETIME()` kullandı. Saatin saklama hassasiyeti, bu makinedeki kısa işlemlerde ölçülebilen fiilî çözünürlüğü garanti etmez. [Tanı yürütücüsü](scripts/Invoke-DBPilotWriteLatency.py) · [Python yazma işçisi](lab/paired_measurement/write_latency_worker.py) · [SQL Server saat belgesi](https://learn.microsoft.com/en-us/sql/t-sql/functions/sysutcdatetime-transact-sql?view=sql-server-ver16)

Bekleme ve dosya sayaçları ısınmadan sonra ve tüm istemciler bitince, doğrulanmış SQL oturumları hâlâ açıkken okundu. `LCK_M_*`, `PAGELATCH_*`, `PAGEIOLATCH_*` ve `WRITELOG` ayrı değerlendirildi. Oturum beklemeleri dört işçinin toplamıdır ve aynı anda gerçekleşebilir. `signal_wait_time_ms` toplam beklemenin içindedir. Fiziksel G/Ç farkı yalnız ikizin log dosyasından alındı. Bu sayaç arka plan yazmalarını da kapsayabilir. Seyrek günlük baytı örneği ise açık işlemin ROLLBACK öncesindeki mantıksal kullanımını ölçer. [Oturum bekleme sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-session-wait-stats-transact-sql?view=sql-server-ver16) · [Dosya G/Ç sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-io-virtual-file-stats-transact-sql?view=sql-server-ver16) · [İşlem günlük sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-tran-database-transactions-transact-sql?view=sql-server-ver16)

İki ön denetimde 128 ekleme ve 128 güncelleme çağrısı, 256 tekil XE olayıyla eşleşti. ROLLBACK süreleri kayıtlıydı ve başlangıç özeti korundu. Ön denetim, ana tanı özetlerine ve karşılaştırma oranlarına dahil edilmedi.

## Duruş ve tamamlanan kapsam

**Koşu 5 dakika 5,27 saniyede güvenlik nedeniyle kapandı.** 22:45:24,420–22:50:29,687 arasında dört istemcili iki ön denetim ve üç tek istemcili ana kol tamamlandı. İkinci ana blokun ekleme kolu, veri özeti alındıktan hemen sonra ve yeni yazma işçileri açılmadan durdu. Dört istemcili ana bloklar, ek yük karşılaştırması ve açık işlem başına günlük baytı örnekleri başlamadı. Ön kayıtlı güvenlik duruşundan sonra kalan bütçe yeni koşu için kullanılmadı. [Oturum kaydı](.dbpilot-validation/write-latency/run-2f3e47281d874ca6a7a39f06edcb33b2/session.json)

22:50:28,277’deki kayıtta SQL oturum kimliği **55**, uygulama **`DBPilot-AutoClose-Python`**, istemci PID’si **11016**, durum **`dormant`** ve açık işlem sayısı **0** idi. Bağlantı zamanı için DMV satırı yoktu. Duruşun nedeni araştırma ikizinde bir oturum görülmesiydi. Kayıttaki DBPilot izleyici işareti kapalıydı. Uygulama adı, veri özeti alan bağlantının uygulama adıyla eşleşiyor ve duruş tam o bağlantının kapanışından sonraki denetimde gerçekleşti. En güçlü açıklama, koşunun özet bağlantısının SQL kataloğunda kısa süre görünmeye devam etmesidir. Özet bağlantısının kendi SPID ve PID’si önceden ayrı kaydedilmediğinden kesin kimlik eşleştirmesi yapılamadı. Kapanışta hedef oturum sayısı sıfırdı. [Duruş anı kaydı](.dbpilot-validation/write-latency/run-2f3e47281d874ca6a7a39f06edcb33b2/session-guard.jsonl)

## Ölçülen gecikmeler ve aktarım

Süreler milisaniye cinsindedir. Dört istemci satırları yalnız kısa ön denetimi temsil eder. Ana kollarla eşit çağrı bütçesi taşımadıkları için bu tablodan doğrulanmış ölçeklenme oranı çıkarılamaz.

| Koşul | Çağrı | İstemci ort. / p95 | İç SQL ort. / p95 | ROLLBACK ort. / p95 | Sonuç tüketimi p95 | Toplam çağrı/sn |
|---|---:|---:|---:|---:|---:|---:|
| Tek istemci, ekleme | 256 | 1,172 / 1,493 | 0,444 / 0,643 | 0,299 / 1,027 | 0,073 | 843,74 |
| Tek istemci, güncelleme | 512 | 0,561 / 0,791 | 0,058 / 0,105 | 0,152 / 1,002 | 0,064 | 1.708,02 ve 1.796,60 |
| Dört istemci, ekleme ön denetimi | 128 | 4,988 / 7,797 | 3,123 / 4,612 | 1,323 / 2,417 | 0,093 | 787,90 |
| Dört istemci, güncelleme ön denetimi | 128 | 1,235 / 2,978 | 0,117 / 0,349 | 0,725 / 2,017 | 0,093 | 2.753,84 |

Tek istemcili en yavaş ekleme çağrısında istemci 16,882 ms, iç SQL 0,187 ms, ROLLBACK 16,183 ms ve sonuç tüketimi 0,072 ms sürdü. En yavaş tek istemcili güncellemede bu süreler sırasıyla 15,484 ms, 0,033 ms, 14,791 ms ve 0,084 ms oldu. Bu iki örnekte gecikme SQL geri alma evresinde görüldü. ROLLBACK evresinin içindeki işlemci, zamanlayıcı ve bekleme payları ayrı zamanlanmadı. `BEGIN` ölçümlerinin çoğu ve tek istemcili ROLLBACK örneklerinin yaklaşık %87,5–%92,8’i sıfır döndü. Kısa evrelerin ortalamaları ve medyanları saat çözünürlüğünden etkilenir. Milisaniyeler süren uzun örnekler bu sınırlamadan daha az etkilenir. [Ham kayıtlardan bağımsız ana ölçüm özeti](.dbpilot-validation/write-latency/analysis/summary.json)

## Kilit, latch ve işlem günlüğü

| Koşul | `LCK_M_*` | `PAGELATCH_EX` toplam / sinyal | `WRITELOG` | Log dosyası yazma adedi / bayt / yazma beklemesi |
|---|---:|---:|---:|---:|
| Tek istemci, ekleme | 0 ms | 0 / 0 ms | 0 ms | 15 / 921.600 / 2 ms |
| Tek istemci, güncelleme | 0 ms | 0 / 0 ms | 0 ms | 30 / 1.843.200 / 6 ms |
| Dört istemci, ekleme ön denetimi | 0 ms | 415 / 61 ms | 0 ms | 7 / 430.080 / 1 ms |
| Dört istemci, güncelleme ön denetimi | 0 ms | 58 / 15 ms | 0 ms | 8 / 491.520 / 2 ms |

Bu pencerelerde `PAGEIOLATCH_*` da gözlenmedi. Dört istemcili ekleme ön denetiminde 3.737, güncelleme ön denetiminde 757 `PAGELATCH_EX` beklemesi kaydedildi. Dört istemci ölçüm penceresinin birlikte çalışılan bölümü eklemede %95,37, güncellemede %75,72 idi. `PAGELATCH_EX` bellekteki sayfanın tampon erişimine ilişkindir. Hangi sayfanın veya SQL evresinin bu beklemeyi ürettiği mevcut oturum toplamlarından belirlenemez. Eklemede DML motor süresinin de yükselmesi, eşzamanlı eklemenin iç SQL aşamasını incelemeye değer kılıyor. [SQL Server bekleme türleri](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-os-wait-stats-transact-sql?view=sql-server-ver16)

İkizin log dosyasında fiziksel yazmalar ölçüldü. Bu koşudaki düşük dosya yazma beklemesi ve `WRITELOG` kaydının bulunmaması, ölçülen pencerelerde log flush beklemesinin baskın olduğunu desteklemiyor. Açık işlem başına log baytı örnekleri alınamadığı için fiziksel yazmaları tek tek işlemlere atamak veya geri alma sırasında üretilen günlük baytını ayırmak mümkün olmadı.

## Akademik kabul ve önerilen çözüm

Tek istemcili iki güncelleme kolunun aktarım hızı farkı +%5,19 idi. Bu tek çift, ±%5 eşdeğerliği ve %95 güven aralığını sınamak için yetersiz. Ek yük kolları başlamadığı için %5 XE ek yükü kriteri bu oturumda değerlendirilemedi. Ana ve ön denetim kollarının bulguları keşifseldir.

1. **Önce bağlantı kapanışını kesinleştir.** Veri özeti bağlantısına koşuya özel bir uygulama etiketi ver ve açılışta SPID, istemci PID’si ile giriş zamanını kaydet. Bağlantı kapandıktan sonra yalnız bu kimliği doğrulanmış, açık işlemi olmayan oturumun katalogdan silinmesi için mevcut normal kapanış modelindeki gibi kısa ve sınırlı bir bekleme kullan. Başka bir oturum, kimlik uyuşmazlığı, açık işlem veya süre aşımı olduğunda dur. Yazma hazırlığına geçişte ikizin boş olması şartını koru. Bu değişiklik, duruş nedenini doğrulamayı da sağlar.
2. **Ardından eklemedeki sayfayı belirle.** Başka bir tanı onaylanırsa yalnız doğrulanmış deney SPID’lerindeki kısa latch örneklerinden veritabanı, dosya ve sayfa kimliğini al. Sayfa kimliğini araştırma ikizinde nesne ve indeksle eşleştir. Aynı dar anahtar aralığına yığılan eklemeler doğrulanırsa bir sonraki karşılaştırmada yalnız anahtar dağılımını değiştir. Kaynak veriye ve indekslere dokunmadan 16 satır, ROLLBACK ve aynı çağrı bütçesi korunabilir. [SQL Server sayfa üstverisi](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-db-page-info-transact-sql?view=sql-server-ver16)
3. **Geri alma ile günlük maliyetini ayrı tut.** Geri alma kuyruğundaki uzun örnekleri aynı işlemde zamanlamaya devam et. İşaretli ROLLBACK olayının kapsamı ve ek yükü doğrulanabilirse, kısa evrelerde sunucu duvar saatinin çözünürlük sınırını XE süresiyle karşılaştır. Günlük baytı örneğini ve log dosyası sayaçlarını ayrı değerlendir. Mevcut bulgu, log ayarı veya disk değişikliği yapmayı gerektirmiyor.

## Kapanış ve bütünlük

Ana tanıdan 768 ve ön denetimden 256 çağrı olmak üzere **1.024** tekil XE olayı ham XML üzerinden doğrulandı. Olay ve arabellek kaybı sıfırdı. Ham arşivin 107 dosyası SHA-256 ile yeniden denetlendi. Araştırma ikizi, veritabanı envanteri, önceki XE oturumları, önceki deney arşivleri, 5B.5 pilotu ve SQLite hafızasının kontrol özetleri eşleşti. Oluşturulan geçici XE oturumunun tanımı ve etkin oturum sayısı bağımsız salt okunur kontrolde sıfırdı. Araştırma ikizi çevrimiçiydi ve açık kullanıcı bağlantısı kalmadı. 16 çevrimdışı regresyon testi ve SQL hazırlama ile sayaç sınır kontrolleri geçti. Yeni bir canlı koşu başlatılmadı. [SHA-256 manifesti](.dbpilot-validation/write-latency/run-2f3e47281d874ca6a7a39f06edcb33b2/sha256.json) · [Bağımsız denetim kodu](.dbpilot-validation/write-latency/analysis/audit.py)
