# DBPilot 5B — Karma iş yükünde güvenlik duruşu ve yazma gecikmesi

11 Aralık 2026, Türkiye saati

Karma doğrulama iki tam blokta durdu. Üçüncü bloktaki duruşun hangi oturumdan kaynaklandığı eski kayıtlardan belirlenemedi. Gelecekteki karma koşular için güvenlik duruşu anında oturum bilgileri kaydediliyor. Mevcut yazma ölçümlerinde, özellikle güncellemelerdeki en uzun istemci gecikmeleri iç SQL ifadesinin süresinden çok daha büyüktü. Kalan sürenin hangi bileşenden geldiğini ayırmak için aşağıda ayrı bir tanı oturumu tasarlandı. Bu çalışma çevrimdışı yürütüldü. [Karma doğrulama raporu](STAGE_5B_MIXED_WORKLOAD_REPORT.md)

## Güvenlik duruşu

Üçüncü blokun `b03-on1` klasörü boş kaldı. Yürütücü bu klasörü, başlangıç özeti alınmadan önce açıyordu. İlk ve son özet denetimi arasındaki boşta olma kontrollerinden biri durdu. Bu kol için ısınma, istemci veya XE kaydı oluşmadı. Eski kontrol, herhangi bir kullanıcı oturumu `DBPilot` program adıyla bağlı olduğunda veya araştırma ikizinde herhangi bir kullanıcı oturumu bulunduğunda aynı hatayı veriyordu. İki sorgu sonunda yalnız genel hata saklandı. Kapanışta oturum listesinin boş olması, duruş anındaki oturumun kimliğini açıklamıyor. Bu duruş ile önceki kollardaki yavaşlama arasında bağlantı kurmak için kanıt yok. [Orijinal oturum kaydı](.dbpilot-validation/mixed-workload/run-9241437ee2f24e56af214493bc28db86/session.json)

Yeni ortak oturum denetimi kararını ve kaydedilecek satırları aynı DMV okumasından alır. Karma yürütücü, duruşu yeni koşunun `session-guard.jsonl` dosyasına hata yükselmeden önce ekler. Kayıtta kontrol noktası, neden, SQL oturum kimliği, program adı, istemci PID’si, giriş zamanı, bağlantı zamanı, oturum durumu ve açık işlem sayısı bulunur. SQL Server gözlem zamanı UTC olarak, DMV giriş ve bağlantı zamanları sunucunun verdiği biçimde saklanır. Bağlantı ayrıntısı henüz görünmeyen oturumlar rapora girer. Birden fazla bağlantı satırı varsa birincil bağlantı tercih edilir. Ortak araştırma ikizi kontrolünü kullanan diğer tanılarda, boşta olma denetimi duruş bilgisini mevcut hata kaydına ekler. [Oturum denetimi](lab/twin_engine/dbpilot_twin/session_guard.py) · [Karma yürütücü](scripts/Invoke-DBPilotMixedValidation.py) · [SQL Server oturum ve bağlantı belgeleri](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-exec-connections-transact-sql?view=sql-server-ver16)

DBPilot izleyicisi ve izinsiz ikiz oturumları aynı şekilde engellenir. Karma koşunun hazır olma aşamasında beklenen işçi kimlikleri ve oturum ayarları doğrulanır. Kapanışta yalnız doğrulanmış ve açık işlemi olmayan işçilerin kısa süreyle normal kapanışı beklenir. Durma kaydı yazılamazsa ayrıntı hata mesajına eklenir ve duruş sürer. Program adı ve PID tanı alanlarıdır. Hedef ikizin sahiplik, bağlantı ve ROLLBACK denetimleri ayrıca uygulanır. Oturum kaydı, denetimler arasındaki süre boyunca oluşup kaybolan bütün bağlantıların geçmişini kapsamaz. [Oturum koruması testleri](lab/twin_engine/tests/test_session_guard.py) · [SQL Server oturum alanları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-exec-sessions-transact-sql?view=sql-server-ver16)

## Ham yazma kayıtlarının analizi

İki tamamlanmış bloktan 14.400 yazma çağrısı incelendi. XE açık kollardaki 4.800 ekleme ve 4.800 güncelleme çağrısı, uygulama etiketi, SQL oturumu ve çağrı sırası üzerinden ham XML olaylarıyla yeniden eşleştirildi. Kalan 4.800 çağrıda istemci süresi vardı. Ön denetim analiz dışında tutuldu. Aşağıdaki değerler çağrı düzeyinde betimleyicidir. İki deney bloku, bağımsız tekrar birimidir. [Çevrimdışı analiz kodu](.dbpilot-validation/mixed-workload/root-cause/explore.py) · [Türetilen özet](.dbpilot-validation/mixed-workload/root-cause/summary.json)

| XE açık ölçümler | Çağrı | İstemci p95 / p99 | İç SQL ifadesi p95 / p99 | Eşleşmiş süre farkı p95 / p99 |
|---|---:|---:|---:|---:|
| Ekleme | 4.800 | 4,801 / 7,848 ms | 2,747 / 3,728 ms | 2,074 / 6,291 ms |
| Güncelleme | 4.800 | 2,134 / 6,837 ms | 0,215 / 0,326 ms | 1,816 / 6,278 ms |

Süre farkı her çağrıda istemci süresinden iç SQL ifadesinin süresi çıkarılarak hesaplandı. İç ifade dışındaki SQL işlemleri, ROLLBACK, ODBC çağrısı ve sonuç tüketimi gibi parçalar bu farkın içindedir. Farkın yüzdelikleri eşleşmiş çağrılardan hesaplandı. XE kapalı kollarda istemci p95’i ekleme için 4,334 ms, güncelleme için 1,257 ms idi. XE açık ve kapalıyla gözlenen betimleyici fark, tek başına XE’nin nedensel etkisini göstermez.

İkinci blokta `Açık 2` kolundan daha yavaş `Açık 1` koluna geçişte, eklemenin ortalama istemci süresi 0,791 ms arttı. Artışın 0,240 ms’si iç SQL süresinde, 0,551 ms’si eşleşmiş süre farkında görüldü. Güncellemenin ortalama artışı 0,641 ms idi ve bunun 0,029 ms’si iç SQL süresinde, 0,612 ms’si eşleşmiş süre farkında görüldü. Dört istemcinin tamamında her iki işlemin istemci p95’i yükseldi. Güncellemenin en uzun örneği istemcide 48,468 ms, aynı çağrının iç SQL ifadesi 0,183 ms sürdü. Bu tür örneklerin hangi aşamada biriktiği mevcut zaman damgalarından belirlenemiyor. [Kol ve istemci ayrıntıları](.dbpilot-validation/mixed-workload/root-cause/summary.json)

| Bulguların düzeyi | Sonuç |
|---|---|
| Doğrulandı | Yavaş koldaki artış ekleme ve güncellemenin iç SQL sürelerinde de görüldü. Artışın daha büyük bölümü iç ifade dışındaki süredeydi. Bu ayrım güncellemede belirgindi |
| Olası | Komşu anahtar aralıkları aynı veri sayfalarında kilit veya latch beklemesi yaratabilir. Dört istemcinin kısa işlemleri ve geri almaları işlem günlüğünde ya da zamanlayıcıda çakışabilir |
| Açık | Arşivde oturum bekleme farkları, günlük dosyası G/Ç ölçümü veya ayrı ROLLBACK süresi bulunmuyor. İç SQL dışındaki payın kilit, günlük, geri alma, sürücü veya istemci zamanlaması kaynaklı olduğu doğrulanamadı |

XE `writes` alanının sıfır olması, günlükte hiç değişiklik yazılmadığını göstermez. İşlem günlüğü geri alınabilen değişiklikleri de izler. Günlük baytları ve log dosyası yazmaları için ayrı sayaç gerekir. [SQL Server işlem günlüğü](https://learn.microsoft.com/en-us/sql/relational-databases/sql-server-transaction-log-architecture-and-management-guide?view=sql-server-ver16)

## Önerilen kısa tanı oturumu

Üst sınır **20 dakika**. Aynı sahipli araştırma ikizi, parametreler, 16 satırlık yazmalar, oturum ayarları, ayrı ROLLBACK ve başlangıç özeti kullanılır. Aynı türün karşılaştırılan kollardaki çağrı sayısı ve ısınması eşit tutulur. Tanı kayıtları önceki protokole eklenmez ve akademik kabul veya eğitim etiketi üretmez.

| Süre | Adım | Ayırdığı etki |
|---:|---|---|
| 0–3 dk | Oturumun boşta olduğunu ve sahipliği doğrula. Kısa ön denetimde her yazma için 16 satır, bir tekil iç DML olayı ve sıfır açık işlem doğrula. DML, ROLLBACK ve istemci sürelerinin beklenen sırada kaydedildiğini kontrol et | Yanlış eşleşme, eksik olay ve saat çözünürlüğü |
| 3–8 dk | Tek istemciyle saf ekleme ve saf güncelleme. İki kısa blokta sırayı ters çevir, işlem başına sabit 256 çağrı kullan | İstemciler arası çekişme bulunmadığında yazma, geri alma ve sürücü tabanı |
| 8–14 dk | Aynı saf yazma kollarını dört istemciyle ve aynı çağrı bütçesiyle çalıştır. İki kısa blokta başlangıç sırasını dengele | İstemci sayısı artınca ortaya çıkan kilit, latch, günlük ve zamanlayıcı farkları |
| 14–20 dk | Önceden belirlenen bir yazma türünde hafif kayıt ve ayrıntılı kayıt kollarının sırasını iki kısa çiftte dengele. Bulgular yetersizse bütçe sonunda dur | Tanının ölçümü ne kadar değiştirdiği |

Gelecekteki uygulamada aşağıdaki ölçümler birlikte arşivlenir:

1. **Kilit ve zamanlayıcı.** Doğrulanmış SPID’lerin aynı bağlantıda, ısınma sonrası ve ölçüm sonundaki `sys.dm_exec_session_wait_stats` farkı alınır. `LCK_M_*`, `PAGELATCH_*`, `PAGEIOLATCH_*`, `WRITELOG` ve zamanlayıcı beklemeleri ayrı tutulur. Bekleme süresi sinyal beklemesini içerdiğinden iki alan üst üste eklenmez. Kalıcı veya belirgin kilit beklemesi görülürse, ayrı kısa tanı kolunda `sys.dm_exec_requests.blocking_session_id` yalnız deney SPID’leri için gözlemlenir. Oturum toplamları tek bir çağrıya yüklenmez. [Oturum bekleme sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-session-wait-stats-transact-sql?view=sql-server-ver16) · [SQL Server engelleme tanısı](https://learn.microsoft.com/en-us/troubleshoot/sql/database-engine/performance/understand-resolve-blocking)
2. **İşlem günlüğü.** Araştırma ikizinin yalnız `LOG` dosyasındaki yazılan bayt, yazma sayısı ve yazma beklemesi farkları ölçüm penceresi düzeyinde alınır. Sonuçlar tamamlanan yazma sayısıyla birlikte verilir. `WRITELOG` artışı günlük flush beklemesiyle karşılaştırılır. Aktif işlemin ürettiği günlük baytını öğrenmek gerekirse yalnız ayrıntılı kolda, aynı işlemde ROLLBACK öncesi seyrek örnek alınır. Bu okuma kilitlerin tutulduğu süreyi uzatabileceği için ana ölçüme karıştırılmaz. Dosya sayaçları arka plan G/Ç’sini de kapsayabilir. [Dosya G/Ç sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-io-virtual-file-stats-transact-sql?view=sql-server-ver16) · [İşlem başına günlük sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-tran-database-transactions-transact-sql?view=sql-server-ver16)
3. **ROLLBACK ve istemci.** Aynı SQL çağrısında `BEGIN` ve `ROLLBACK` etrafına sunucu zaman damgaları yerleştirilir. İç DML süresi filtreli XE’den alınır. İstemci, monoton sayaçla tüm çağrıyı ve çağrı dönüşü sonrası sonuç tüketimini ayrı ölçer. Farklı saatlerin mutlak zaman damgaları birbirinden çıkarılmaz. Negatif veya ölçüm çözünürlüğünün altındaki sunucu süreleri işaretlenir. ROLLBACK doğrulaması daima `@@TRANCOUNT=0` ile tamamlanır.
4. **Ek yük ve güvenlik.** Ayrıntı modu yalnız kısa tanı kollarındadır. XE kaybı, çağrı-olay sırası, işlem bütünlüğü ve kalıcı bağlantı kapanışı her kolda doğrulanır. XE oturumu varsa yalnız araştırma ikizine ve deney istemcilerine filtrelenir ve sonunda kaldırılır. Ayrıntı modunun farkı %5 sınırına göre raporlanır. Yetersiz blok sayısında ek yük ve ±%5 A/A eşdeğerliği belirsiz kalır. %95 aralıklar blok düzeyinde değerlendirilir.

## Bulgulara bağlı sonraki karar

- **Kilit veya latch baskınsa** aynı tablo ve işlem adedini koruyup yalnız istemcilerin bitişik anahtar aralıkları yerine birbirinden uzak anahtar aralıklarını kullanması sınanır. Önceki plan ve sorgu şekli doğrulanır. Bu tanı kaynak veritabanında veya indekslerde değişiklik gerektirmez.
- **Günlük baskınsa** sonuç, oturumdaki `WRITELOG` ile ikizin günlük dosyası farklarının birlikte artıp artmadığına göre değerlendirilir. Günlük dosyasının büyümesi saptanırsa ayrı bir kontrollü karşılaştırmanın tasarımına alınır. Günlük ayarları için mevcut yetki sınırları korunur.
- **ROLLBACK baskınsa** geri alma maliyeti sorumluluğu açık biçimde raporlanır ve geri alma güvenliği korunur. **İstemci tarafı baskınsa** düşük ve yüksek gecikme örnekleri için sürücü çağrısı ile sonuç tüketimi ayrı incelenir. Gerekirse aynı bağlantıda, yazma içermeyen kısa bir ODBC denetimi istemci tabanını ölçer.
- Dört istemcili tam karma doğrulama, seçilen neden için ayırt edici ölçüm elde edildiğinde ayrı bir planla değerlendirilir. İki mevcut blok, indeks A/B veya model eğitimi için kullanılmaz.

## Doğrulama

Yeni oturum denetimi için 6 çevrimdışı test ve önceki güvenilirlik, Express pilotu ve senaryo kapsamından 19 regresyon testi geçti. İki karma arşivdeki 209 dosyanın SHA-256 değerleri, önceki araştırma arşivleri, 5B.5 pilotu ve SQLite hafızası doğrulandı. Yeni XE oturumu açılmadı. Yeni tanının SQL tarafındaki ölçümleri henüz çalıştırılmadı.
