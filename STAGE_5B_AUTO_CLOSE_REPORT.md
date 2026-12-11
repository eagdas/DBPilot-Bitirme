# DBPilot 5B — AUTO_CLOSE araştırması ve istemci karşılaştırması

11 Aralık 2026, Türkiye saati. Araştırma, önceki SQLQueryStress karşılaştırmasında kaybolan başlangıç plan sayacını incelemek için ayrı bir ikizde yapıldı. [Önceki tanı sonucu](STAGE_5B_SQLQUERYSTRESS_RESULTS.md)

## Salt okunur envanter ve araştırma ikizi

`DBPILOTLAB` örneğindeki 30 kaynak ve deney veri tabanı `master` üstverisinden okundu. Hepsi `ONLINE` durumundaydı. Kişisel `SQLEXPRESS` örneğine bağlantı açılmadı. [Envanter](.dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309/session.json)

| Veri tabanı grubu | Sayı | AUTO_CLOSE |
| --- | ---: | --- |
| `DBPilot_Lab` ve sentetik ikizler (`Twin`, `4B`, `5A`, `5B`, `5B.1`–`5B.5`) | 19 | ON |
| `AdventureWorks2022` ve AdventureWorks ikizleri (`AW2022_Twin`, `4B`, `5B`, `5B.1`, `5B.2`) | 11 | OFF |

`DBPilot_5B_AutoClose_Lab`, `DBPilot_Lab` için daha önce alınmış `COPY_ONLY` ve `CHECKSUM` içeren yedekten oluşturuldu. Yedek başlığı, `VERIFYONLY`, veri ve günlük dosyalarının ayrı hedefleri, disk alanı ve 144 MiB dosya gereksinimi doğrulandı. Geri yükleme yeni ad ve yeni dosyalarla yapıldı. Kaynağa yeni yedek komutu gönderilmedi. İkiz sahibinin işareti ve dört tablonun içerik özetleri arşivle eşleşti. Yalnız bu yeni ikizde `AUTO_CLOSE OFF` uygulandı. [Arşiv ve sahiplik denetimi](scripts/Invoke-DBPilotAutoCloseStudy.py) · [Geri yükleme kaydı](.dbpilot-validation/sqlstress-autoclose/run-60eeeee136754a4f85116f6d5d093b23/session.json)

## Plan sayacı neden kayboluyor?

Yeni ikiz yedekten `AUTO_CLOSE ON` olarak geldi. Sorguyu bir kez çalıştırıp sayacı önce istemci oturumu açıkken, sonra bağlantı normal kapandıktan iki saniye sonra okudum. Aynı işlemi yalnız bu ikizin ayarını OFF yaptıktan sonra uyguladım. Sorgu özeti, plan özeti ve parametreler aynıydı. [ON ve OFF ham sayaçları](.dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309/session.json)

| Yeni ikizin durumu | Bağlantı açıkken etiketli plan | Son kullanıcı bağlantısı kapandıktan sonra |
| --- | ---: | ---: |
| ON | 1 | 0 |
| OFF | 1 | 1 |

Bu gözlem, son bağlantı kapandığında başlangıç için kullanılacak sayacın bu ikizde kaybolabildiğini doğrudan gösterdi. `sys.dm_exec_query_stats` satırı önbellekteki planla birlikte yaşar. SQLQueryStress’te ısınma ve ölçüm ayrı işlemler olduğundan, süreçlerin arasında bağlantı kalmayabilir. Python normalde tek bağlantıyı açık tutar. Önceki Python kolunda boşta bir bağlantı tutulduğu hâlde görülen plan kaybı için ayrı neden belirlenemedi. Bu çalışmada OFF ile birlikte ölçüm koluna özgü etiket ve sürekli açık bir `master` gözlemci oturumu kullanıldı. Bu değişikliklerin önceki Python hatasına ayrı katkıları ölçülmedi. [Microsoft `AUTO_CLOSE` belgesi](https://learn.microsoft.com/en-us/sql/relational-databases/policy-based-management/set-the-auto-close-database-option-to-off?view=sql-server-ver16) · [SQL ifade sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16)

## Ön deney ve ölçüm kapısı

İki istemci `siparis_okuma` sorgusunu `customer=1372`, `fromDate=2024-01-01`, `toDate=2025-01-01`, `region='NL'` değerleri ve `int/date/date/char(2)` türleriyle çalıştırdı. Shared Memory, Windows kimliği, `READ COMMITTED`, 5 sn kilit zaman aşımı ve SQL oturum seçenekleri eşitlendi. Kaydedilen sorgu ve plan özetleri `0x2746EEEBF510C0F4` ile `0xE9AB60C9233E00C8`, planın `set_options` değeri `4347` idi. Isınma ve ölçüm bir kol içinde aynı iç ifade, etiket ve tür imzasını kullandı. Ölçüm başlamadan önce 48 ısınma yürütmesi ve kararlı plan kaydı, bitişte aynı plan üzerinde tam yürütme ve dönüş satırı farkı arandı. [Oturum ve plan seçeneklerinin anlamı](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-plan-attributes-transact-sql?view=sql-server-ver16)

| Ön deney, 48 ısınma ve 160 ölçüm çağrısı | Doğrulanan ölçüm çağrısı | Ortalama SQL ifade süresi | Ortalama istemci süresi |
| --- | ---: | ---: | ---: |
| Python / ODBC 17 | 160 | 6,033 ms | 6,656 ms |
| SQLQueryStress / SqlClient 6.1.5 | 160 | 6,135 ms | 11,900 ms |

Python ön denetiminden hemen sonra kapanış denetimi ilk çalıştırmayı durdurdu. Aynı girişimin bitişinde açık oturum kalmadı. Python’un 160 ham kaydı ve başlangıç/bitiş SQL sayaçları manifest üzerinden yeniden doğrulandı. Python ön denetimi tekrarlanmadan aynı ikiz ve aynı bütçe başlangıcıyla SQLQueryStress ön denetimine geçildi. Normal kapanış için en çok üç saniyelik bekleme yalnız programın kendi açık işlemi olmayan oturumlarına uygulanır. Oturum zorla kapatılmadı. [İlk ön denetim arşivi](.dbpilot-validation/sqlstress-autoclose/run-60eeeee136754a4f85116f6d5d093b23) · [Sürdürülen oturum ve ön kayıt](.dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309)

## Planlanan karşılaştırmanın sonucu

İki araç ön deneyde sayaç denetimlerini geçince, 1.200 çağrılık kollarla ön kayıtlı altı blok başlatıldı. İlk `ABBA` bloku dört kolda **4.800 doğrulanmış ölçüm çağrısı** ile tamamlandı. İkinci bloktaki ilk SQLQueryStress kolunda ısınma sonu 48 yürütme ve 48 satır görünüyordu. CLI tamamlanan 1.200 çağrı bildirdi, ancak bitişte etiketli plan kaydı görünmüyordu. Bu kol karşılaştırmadan çıkarıldı ve durdurma kuralı uygulandı. Oturum 18:48:47–18:54:18 arasında **5 dk 31 sn** sürdü. Geçerli blok sayısı **1/6** oldu. [Tam blok ve durdurma kaydı](.dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309/session.json) · [İkinci blok ham kayıtları](.dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309/block-02-1-B)

| İlk blokta çalışma sırası | İstemci ortalaması | SQL ifade ortalaması | SQL CPU ortalaması | Mantıksal okuma/çağrı |
| --- | ---: | ---: | ---: | ---: |
| Python 1 | 7,629 ms | 6,480 ms | 6,479 ms | 160,00 |
| SQLQueryStress 1 | 13,500 ms | 6,832 ms | 6,810 ms | 176,06 |
| SQLQueryStress 2 | 13,200 ms | 6,724 ms | 6,722 ms | 160,47 |
| Python 2 | 7,576 ms | 6,411 ms | 6,409 ms | 160,00 |

Her kolda ısınma ve ölçüm için aynı plan anahtarı korundu. Dört kolda fiziksel okuma sıfırdı. İkinci tekrarın ilkine göre istemci süresi Python’da **%0,70**, SQLQueryStress’te **%2,22** düştü. SQL ifade süresi Python’da **%1,07**, SQLQueryStress’te **%1,58** düştü. Python kolunun çağrı bazlı p95 değerleri 10,443 ve 10,507 ms oldu. SQLQueryStress’in toplu CSV’si çağrı bazında p95 hesabına izin vermedi. [Çağrı başına sayaçlar ve ham dosyalar](.dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309)

Bu tek blokta, iki kolun geometrik ortalamalarına göre SQLQueryStress’in istemci süresi Python’dan **%75,59**, SQL ifade süresi **%5,16** uzundu. SQLQueryStress’in ilk kolunda aynı planla daha fazla mantıksal okuma görüldü. İstemci süresi ile motor süresi farklı kapsamları ölçüyor. SQLQueryStress her çağrıda havuzlanmış bağlantıyı yeniden alıyor ve zamanlanan dış pakette eşitlenen `SET` komutları var. Python aynı açık bağlantıda ölçüm yapıyor ve sonucu iki sütunuyla doğruluyor. Bu nedenle gözlenen istemci farkı tek başına Python, SqlClient, bağlantı sıfırlaması veya `SET` maliyetine paylaştırılamaz. [SQLQueryStress yük motoru](https://github.com/ErikEJ/SqlQueryStress/blob/master/src/SQLQueryStress/LoadEngine.cs#L500-L574) · [Bu koşunun ölçüm kodu](scripts/Invoke-DBPilotAutoCloseStudy.py)

## Kök neden ve kalan belirsizlik

- **Doğrulandı.** `AUTO_CLOSE ON`, yeni ikizde son bağlantı kapandıktan sonra kullanılabilir plan sayacının kaybolmasına neden olabildi. Aynı kapanış kontrolünde OFF bu kaybı önledi. İki araçta da ısınma sayacı ölçüm başlamadan doğrulanabilir hâle geldi.
- **Ayrı olay.** OFF durumunda başlayan ikinci blokta B kolunun ısınma planı vardı, bitiş kaydı yoktu. SQL Server günlüğünde o aralıkta hedef ikizin yeniden açılması veya önbellek temizliği kaydı bulunmadı. Mevcut Query Store `READ_WRITE` ve `AUTO` durumundaydı, ancak başarısız kolun etiketiyle ilişkilendirilebilen kayıt yoktu. Bu nedenle ikinci olay hedefin otomatik kapanmasına, plan değişimine, bellek baskısına veya istemciye atanamadı. SQL plan sayacının kaybolması, B kolunun 1.200 yürütmeyi gerçekten tamamladığının doğrulanmasını engelledi. [Hata günlüğü ve mevcut Query Store üstverisi](.dbpilot-validation/sqlstress-autoclose/forensic-context.json)
- **Akademik durum.** Tek geçerli blokla iki aracın genel dalgalanması, %95 güven aralığı, ±%5 A/A eşdeğerliği veya %5 ölçüm ek yükü doğrulanamaz. Gözlemci yoklaması bu blokta medyan 4,89 ms, aralık 3,40–17,76 ms sürdü ve ölçüm döngüsünün dışında kaldı. Ayrı bir ek yük kalibrasyonu yapılmadı. Eğitim etiketi üretilmedi.

## Koruma ve kapanış

Yeni ikizin dört tablosu, sütun ve indeks özetleri başlangıçta ve bitişte eşleşti. Hedef **`AUTO_CLOSE OFF`** durumunda kaldı ve etkin hedef oturumu kalmadı. Eski 30 veri tabanının ayarları ile durum listesi eşleşti. Önceki 5B ve 5B.5 arşivlerinde **5.176**, bu çalışmanın iki arşivinde **40** dosya SHA-256 ile doğrulandı. 5B.5 ön kaydı, pilot kodu ve SQLite deneyim hafızası önce ve sonra eşleşti. 74 dijital ikiz ve 12 deneyim hafızası testi geçti. Ölçüm hatasından sonra yeni bir yük açılmadı. [Yeni koşu manifesti](.dbpilot-validation/sqlstress-autoclose/run-77aa59881e2444e3ae556e410cb0f309/sha256.json)
