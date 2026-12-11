# DBPilot 5B — Dört istemcili karma iş yükü doğrulaması

11 Aralık 2026, Türkiye saati

## Amaç ve deney düzeni

Dört istemcili saf okuma doğrulamasında kullanılan kalıcı Python bağlantıları, ortak monoton başlangıç saati ve filtreli Extended Events (XE) kaydı, eşzamanlı okuma ve geri alınan yazma çağrılarına uyarlandı. SQL Server 2022 Express üzerindeki `DBPILOTLAB` örneğinde yalnız sahipliği doğrulanmış `DBPilot_5B_AutoClose_Lab` araştırma ikizi kullanıldı. Çalışmanın kapsamı A/A ölçüm eşdeğerliği ve XE ek yüküydü. [Dört istemcili okuma raporu](STAGE_5B_FOUR_READ_REPORT.md) · [Karma koşu ön kaydı](.dbpilot-validation/mixed-workload/run-9241437ee2f24e56af214493bc28db86/preregistration.json)

| Öğe | Ön kayıtlı düzen |
|---|---|
| Çağrı dağılımı | İstemci ve kol başına 600 okuma, 300 ekleme ve 300 güncelleme. Oranlar çağrı sayısından hesaplandı |
| Okuma | Önceki çalışmanın sipariş sorgusu, müşteri `1372`, bölge `NL`, tarih aralığı `2024-01-01`–`2025-01-01`, beklenen sonuç `(14, 21)` |
| Ekleme | Her istemcide ayrı 16 müşterilik aralıktan, 1.000.000 ofsetli sipariş anahtarıyla 16 satır |
| Güncelleme | Her istemcide 10.001–10.064 aralığının farklı 16 siparişlik bölümünde tarih değişikliği |
| Sıra ve ısınma | Okuma → ekleme → okuma → güncelleme döngüsü, istemciye göre sabit konum kaydırması. Aynı istemci bütün kollarda aynı sırayı ve parametreleri kullandı. İstemci başına 48 ısınma çağrısı |
| Koşu planı | Ön denetimde dört istemciye 160’ar çağrı. Ardından altı blokta bir XE kapalı ve iki XE açık kol. Altı olası kol sırası birer kez kullanıldı. Bloklar onay koşusunun 3, 5, 8, 10, 13 ve 15. dakikalarına yerleştirildi |
| Kabul | A/A toplam aktarım farkının %95 güven aralığı ±%5 içinde. XE süre ek yükünün %95 güven aralığının üst sınırı en çok +%5. Blok düzeyinde 10.000 yeniden örnekleme |
| Durdurma | İlk başlangıçtan itibaren en fazla 30 dakika. Doğrulanmış bir ön denetim ve altı onay bloğu. Sonuca bağlı ek blok planlanmadı |

Her yazma ayrı bir açık işlem içinde çalıştı. İstemci başarı için tam 16 etkilenen satır ve ROLLBACK sonrasında sıfır açık işlem sayısı aldı. SQL hata yolunda da açık işlem geri alındı. Kol öncesi ve sonrası dört tablonun sıralı veri özeti ile sütun ve indeks tanımlarının özeti başlangıçla karşılaştırıldı. Yazma başlamadan önce sipariş tablosundaki tetikleyici, identity ve değişiklik izleme durumları ile her istemcinin anahtar aralığı ayrıca kontrol edildi. [Karma sorgu ve ROLLBACK kodu](lab/paired_measurement/mixed_protocol.py) · [Microsoft TRY/CATCH ve XACT_STATE belgesi](https://learn.microsoft.com/en-us/sql/t-sql/language-elements/try-catch-transact-sql?view=sql-server-ver17)

İstemci gecikmesi, sorgu gönderiminden sonucun tüketilmesine kadar olan süreyi kapsadı. Yazma gecikmesine işlem başlatma ve geri alma da dahildi. XE motor gecikmesi yalnız işaretlenen iç SQL ifadesinin süresidir. Bağlantı hazırlığı, ısınma, sonuç dosyasının yazımı, XE çözümleme ve veri bütünlüğü denetimi raporlanan ölçüm penceresinin dışında tutuldu. Her işlem türünün hızı, o türde doğrulanan çağrıların ortak başlangıçtan son istemci bitişine kadar geçen süreye bölünmesiyle hesaplandı. Dört istemcinin işlem türleri birbirinin arasına karıştı ve SQL Server bu küresel sıralamayı çalışma anında belirledi. [Python işçisi](lab/paired_measurement/mixed_worker.py) · [Deney yürütücüsü](scripts/Invoke-DBPilotMixedValidation.py)

XE oturumu, araştırma ikizinin veritabanı kimliği, karma ölçüm uygulaması ve çalışma işaretiyle filtrelendi. Her çağrının iç `SELECT`, `INSERT` veya `UPDATE` ifadesi için yalnız `sp_statement_completed` olayı kullanıldı. Her XE açık kolda olaylar tekil sıra numarası, istemci etiketi, SQL oturumu ve istemci başına işlem sırası açısından denetlendi. [XE oturum tanımı](.dbpilot-validation/mixed-workload/run-9241437ee2f24e56af214493bc28db86/session-definition.sql) · [Microsoft XE dosya hedefi belgesi](https://learn.microsoft.com/en-us/sql/relational-databases/extended-events/advanced-viewing-of-target-data-from-extended-events-in-sql-server?view=sql-server-ver16)

## Ön denetim ve başlangıç düzeltmesi

İlk girişim 22:18:07’de başladı ve 6,39 saniye içinde, ölçüm kolu oluşmadan `51051` kapsam denetiminde kapandı. Salt okunur bağlantı tanısı, açık kullanıcı işlemi sayısı sıfırken parametreli koruma sorgusunda `XACT_STATE()` değerinin 1 olabildiğini gösterdi. Koruma, herhangi bir sıfır dışı durum yerine negatif işlem durumunu reddedecek biçimde düzeltildi. Sıfır açık işlem sayısı denetimi, ikiz sahipliği, hedef ve süre denetimleri ile hata yolundaki ROLLBACK korundu. İlk girişimin XE oturumu kaldırıldı ve ikiz özeti eşleşti. Düzeltme ayrı ön kayda yazıldı. 30 dakikalık bütçe ilk girişimin başlangıcından sayıldı. [İlk girişim](.dbpilot-validation/mixed-workload/run-b8ddd7ba38854b79a355e6366417153b/session.json)

Düzeltilen ön denetimde 320 okuma, 160 ekleme ve 160 güncelleme çağrısı 640 tekil XE olayıyla eşleşti. Dört istemci toplamda 781,32 çağrı/sn üretti. Ortak başlangıca göre en büyük sapma 0,569 ms oldu. Başlangıç ve son mantıksal veri özetleri eşleşti. Ön denetim verileri onay istatistiklerinin dışında tutuldu. [Doğrulanan ön denetim](.dbpilot-validation/mixed-workload/run-9241437ee2f24e56af214493bc28db86/pilot)

## Durdurma ve kabul durumu

**Canlı doğrulama iki tam blok ve altı ölçüm kolundan sonra güvenli biçimde durdu. Akademik kabul sağlanmadı.** Üçüncü blokun ilk kolu için başlangıç verisi denetlenirken mevcut güvenlik koruması etkin DBPilot izleyicisi veya araştırma ikizinde başka bir oturum bildirdi. O kolda işçiler başlamadı. Koruma iki koşula aynı hata ile yanıt verdiği için hangisinin tetiklendiği ve oturumun kimliği belirlenemedi. Kapanışta ve bağımsız kontrolde araştırma ikizinde bağlantı veya DBPilot izleyici oturumu görülmedi. Herhangi bir bağlantı zorla sonlandırılmadı. Kalan bloklar ön kayıt gereği yeniden başlatılmadı. [Canlı oturum ve kapanış kaydı](.dbpilot-validation/mixed-workload/run-9241437ee2f24e56af214493bc28db86/session.json)

İlk başlangıçtan kapanışa 22:18:07,379–22:27:27,557 arasında **9 dk 20,18 sn** geçti. Teknik düzeltme sonrası koşu 22:19:24,867’de başladı ve bunun 8 dk 2,69 sn’sini oluşturdu. 30 dakikalık üst sınır korundu.

| Blok | Çalıştırma sırası | XE kapalı çağrı/sn | XE açık 1 çağrı/sn | XE açık 2 çağrı/sn | A/A farkı | XE süre ek yükü |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Kapalı → Açık 1 → Açık 2 | 822,04 | 821,53 | 874,55 | +%6,45 | −%3,02 |
| 2 | Kapalı → Açık 2 → Açık 1 | 816,84 | 723,67 | 812,16 | +%12,23 | +%6,55 |

A/A farkı, `Açık 2` aktarım hızının `Açık 1` aktarım hızına oranından hesaplandı. XE ek yükü için iki açık kolun sürelerinin geometrik ortalaması aynı bloktaki kapalı kolun süresine bölündü. İki tamamlanmış blokla bulunan tahminler aşağıda keşifsel olarak verildi. Eksik blok sayısı ve tamamlanamayan kol sırası dengesi nedeniyle bu aralıkların kapsama gücü sınırlıdır.

| Ölçüt | Keşifsel tahmin | Blok yeniden örnekleme %95 aralığı | Ön kayıtlı kabul durumu |
|---|---:|---:|---|
| A/A toplam aktarım farkı | +%9,30 | [+%6,45, +%12,23] | Eşdeğerlik doğrulanmadı. İki gözlenen fark da ±%5 sınırının dışında |
| XE süre ek yükü | +%1,65 | [−%3,02, +%6,55] | Belirsiz. Aralık üst sınırı +%5’i aşıyor |

## İşlem türlerine göre ölçümler

Tamamlanan altı kolda dört istemcinin her biri 7.200, toplamda **28.800** çağrı doğrulandı. Bunlar 14.400 okuma, 7.200 ekleme ve 7.200 güncellemeden oluştu. XE açık dört kolda 9.600 okuma, 4.800 ekleme ve 4.800 güncelleme ölçüldü. Her istemcinin doğrulanan sırası ve SQL oturumu kendi XE olaylarıyla eşleşti. Ana ölçümlerde 19.200 ve ön denetimde 640 olmak üzere **19.840** tekil olay doğrulandı. Kayıp olay ve arabellek sayaçları sıfırdı.

Tablodaki gecikmeler tamamlanan kollardaki birleştirilmiş çağrı örneklerinden hesaplandı. Hız sütunu, her kolun ortak ölçüm penceresinden bulunan hızların ortalamasıdır. Sabit 50/25/25 karışımında ekleme ve güncellemenin çağrı hızları eşittir. Her iki hız, birlikte çalışan karma iş yükündeki payı gösterir.

| XE | İşlem | Çağrı | İstemci ort. | İstemci medyan | İstemci p95 | SQL motoru ort. | SQL motoru p95 | Ort. çağrı/sn |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Açık | Okuma | 9.600 | 8,154 ms | 7,566 ms | 10,531 ms | 7,182 ms | 9,281 ms | 403,99 |
| Açık | Ekleme | 4.800 | 2,058 ms | 1,490 ms | 4,801 ms | 1,080 ms | 2,747 ms | 202,00 |
| Açık | Güncelleme | 4.800 | 1,044 ms | 0,725 ms | 2,134 ms | 0,132 ms | 0,215 ms | 202,00 |
| Kapalı | Okuma | 4.800 | 8,091 ms | 7,550 ms | 10,609 ms | — | — | 409,72 |
| Kapalı | Ekleme | 2.400 | 1,906 ms | 1,388 ms | 4,334 ms | — | — | 204,86 |
| Kapalı | Güncelleme | 2.400 | 0,839 ms | 0,663 ms | 1,257 ms | — | — | 204,86 |

Toplam hız XE açıkta **807,98 çağrı/sn**, kapalıda **819,44 çağrı/sn** ortalamaya ulaştı. Ortak başlangıca göre en büyük sapma 0,920 ms ve dört istemcinin eşzamanlı ölçüm yaptığı süre oranı %92,79–%98,43 oldu. XE açık kollarda çağrı başına ortalama mantıksal okuma, okuma için 161,27, ekleme için 41,44 ve güncelleme için 2,26 idi. İç ifadelerde fiziksel okuma ve XE `writes` sayacı sıfırdı. XE `row_count` alanı da üç işlem türünde sıfır döndü. Yazılan 16 satır bilgisi SQL sarmalayıcısının geri alma sonrasında döndürdüğü doğrulanmış etkilenme sayısından alındı. Bu sayaçlar işlem günlüğü G/Ç’sini kapsayan bir inceleme sağlamaz. [Ham kayıtlardan çıkarılan özet](.dbpilot-validation/mixed-workload/analysis/summary.json)

## Eleştirel değerlendirme ve açık kalan konular

- İkinci blokta daha yavaş XE açık kolda eklemenin istemci p95’i 4,338 ms’den 6,997 ms’ye, motor p95’i 2,753 ms’den 3,319 ms’ye yükseldi. Güncellemede istemci p95’i 1,412 ms’den 4,542 ms’ye, motor p95’i 0,176 ms’den 0,252 ms’ye çıktı. Dalgalanma her iki ölçümde de görüldü ve istemci ölçümünde daha büyüktü. İstemci ölçümü işlem açma, geri alma, sürücü ve zamanlama sürelerini de kapsar. Bu bileşenlerin payı ve kilit beklemelerinin etkisi ayrıştırılamadı.
- Farklı istemci işlem sıralarının sabit konum kaydırması korundu. Eşzamanlı işlerin sunucuya ulaşma sırası ve kilitlerin hangi anda alındığı kontrollü değildi. Kısa, sabit çağrılı pencereler ve iki geçerli blokla oturum içi dalgalanma ile XE etkisi ayrıştırılamadı. Okuma doğrulamasının kabul sonucu saf okuma koşuluna aittir. Geri alınan yazma ölçümleri kalıcı işlem gecikmesini temsil etmez.
- Koşuyu durduran kısa süreli oturumun kimliği arşivlenemedi. Aynı güvenlik denetiminde izleyici ve ikiz bağlantısı sonuçlarının ayrı ve oturum ayrıntılarıyla kaydedilmesi, böyle bir duruşun kaynağını sonradan incelemeyi mümkün kılar.

## Güvenlik, kayıtlar ve testler

Başlangıç, tamamlanan her kolun öncesi ve sonrası ve son kapanış için veri, tablo yapısı ve indeks özetleri aynıydı. Bu eşleşme mantıksal durumu kapsar. Veritabanı envanteri ve önceden var olan XE oturumları değişmedi. İki geçici XE oturumu kaldırıldı. Bağımsız salt okunur katalog sorgusunda iki oturum için etkin oturum ve tanım sayısı sıfırdı. Önceki deney arşivleri, 5B.5 pilot kanıtları ve SQLite hafızası için koşu öncesi ve sonrası SHA-256 değerleri eşleşti.

Ana arşivdeki 177 dosyanın ve ilk girişim arşivinin SHA-256 değerleri doğrulandı. Bağımsız analizde ham XML olayları ayrıştırıldı ve her istemcinin sırası, olay tekilliği, sayaçları ve aktarım hızı yeniden hesaplandı. Çevrimdışı SQL hazırlama, karma plan ve bozuk XE kaydı kontrolleri ile önceki güvenilirlik, Express pilotu ve senaryo testlerinden 19 test geçti. İndeks A/B, C# ve sonraki 5B.5 oturumları çalıştırılmadı. Eğitim etiketi üretilmedi. [Ana arşiv SHA-256 manifesti](.dbpilot-validation/mixed-workload/run-9241437ee2f24e56af214493bc28db86/sha256.json)
