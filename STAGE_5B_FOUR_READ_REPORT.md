# DBPilot 5B — Dört eşzamanlı Python okuma istemcisinin doğrulanması

11 Aralık 2026, Türkiye saati

## Amaç ve kapsam

Önceki tek istemcili tanıda kullanılan Python ölçüm düzeni, aynı anda çalışan dört saf okuma istemcisine uyarlandı. Amaç, aynı okuma koşulunun tekrarlanabilirliğini ve Extended Events (XE) kaydının etkisini toplam aktarım hızı üzerinden sınamaktı. Önceki çalışmanın C# koşuları, 5B.5 pilotu, karma iş yükü ve indeks karşılaştırmaları bu çalışmanın kapsamı dışındaydı. [Önceki Python/C# raporu](STAGE_5B_PAIRED_MEASUREMENT_REPORT.md)

## Ön kayıt ve yöntem

| Öğe | Ön kayıtlı düzen |
|---|---|
| Ortam | SQL Server 2022 Express, `DBPILOTLAB` örneği, sahiplik işareti doğrulanan `DBPilot_5B_AutoClose_Lab` araştırma ikizi, `AUTO_CLOSE OFF` |
| Sorgu ve bağlantı | Önceki Python aracındaki sipariş okuma SQL’i ve türlenmiş parametreler. Müşteri `1372`, tarih aralığı `2024-01-01`–`2025-01-01`, bölge `NL`, beklenen sonuç `(14, 21)`. Her istemci için havuzsuz bir yerel Shared Memory bağlantısı ve aynı oturum ayarları |
| İstemci düzeni | Dört ayrı Python süreci. Kol başına istemci başına 48 ısınma ve 1.200 ölçüm çağrısı. Başlangıç sapması sınırı 25 ms. Kollar arasında bağlantı yeniden açıldı |
| Ön denetim | Bir XE açık kol. İstemci başına 160 ölçüm çağrısı ve her istemci için tam XE eşleşmesi |
| Onay blokları | Her blokta bir XE kapalı ve iki XE açık kol. Altı olası kol sırası birer kez, başlangıçtan 3, 5, 8, 10, 13 ve 15 dakika sonra |
| İstatistik | Bağımsız tekrar birimi deney bloku. Blok oranlarının geometrik ortalaması ve 10.000 blok yeniden örneklemesiyle yüzdelik %95 güven aralığı |
| Kabul | A/A aktarım hızı oranının %95 güven aralığının tamamı ±%5 içinde. XE ek yükünün %95 güven aralığı üst sınırı en çok +%5 |
| Durdurma | En fazla 30 dakika. Altı blokluk sabit bütçe ve başlangıç denetimi. Sonuca bağlı ek blok planlanmadı |

[Ön kayıt](.dbpilot-validation/four-read/run-064ec5398adb466783863fe233b82e7e/preregistration.json)

Her dört bağlantı hazırlanıp ısınma tamamlandığında süreçler ortak monoton saatten alınan başlangıç zamanını bekledi. Dört istemci bitene kadar bağlantılar açık tutuldu. Bağlantı açma, oturum hazırlığı, ısınma, kapanış ve ham dosya yazımı ana ölçümün dışında kaydedildi. Toplam aktarım hızı, dört istemcide sonucu doğrulanmış çağrı sayısının ortak başlangıç ile son istemcinin bitişi arasındaki süreye bölünmesiyle hesaplandı. İstemci hızları her istemcinin kendi başlangıç ve bitiş süresinden hesaplandı. Windows’ta Python monoton performans sayacı süreçler arasında ortak bir zaman tabanı kullanır. [Python zamanlayıcı belgesi](https://docs.python.org/3.14/library/time.html#time.perf_counter) · [Python işçisi](lab/paired_measurement/four_read_worker.py) · [Deney yürütücüsü](scripts/Invoke-DBPilotFourRead.py)

Geçici XE oturumu araştırma ikizinin veritabanı kimliği, ölçüm uygulaması ve çalışmaya özgü SQL işaretiyle filtrelendi. Her ölçüm için yalnızca `sp_statement_completed` olayı sayıldı. Olaylar istemci etiketi ve SQL oturum kimliğiyle eşleştirildi. Tamamlanan çağrı sayısı, olay dizisinin tekilliği ve XE kayıp sayaçları denetlendi. İstemci zamanı sorgu gönderme ve sonucu tüketme süresini kapsar. XE motor süresi, CPU zamanı ve okuma sayaçları ayrı ele alındı. [Microsoft XE hedefleri belgesi](https://learn.microsoft.com/en-us/sql/relational-databases/extended-events/targets-for-extended-events-in-sql-server?view=sql-server-ver16)

## Ön denetim

Dört istemcinin her biri 160 kez beklenen sonucu döndürdü ve 160 XE olayıyla eşleşti. Toplam 640 çağrı 1,251 saniyede tamamlandı ve 511,59 çağrı/sn elde edildi. İlk ve son istemcinin başlangıcı arasındaki fark 0,127 ms, ortak hedefe göre en büyük başlangıç sapması 0,676 ms idi. Dördünün aynı anda ölçüm yaptığı süre ortak pencerenin %97,67’sini kapsadı. Bu ön denetim onay istatistiklerine katılmadı. [Ön denetim ve ham kayıtlar](.dbpilot-validation/four-read/run-064ec5398adb466783863fe233b82e7e/pilot)

## Canlı doğrulama sonuçları

**Ön kayıtlı iki kabul kapısı da dört istemcili saf okuma koşulunda geçti.** Koşu 21:51:07,852–22:06:40,423 arasında **15 dk 32,57 sn** sürdü. Altı blok ve 18 kol tamamlandı. Her istemci toplam 21.600, dört istemci birlikte 86.400 ölçüm çağrısında beklenen sonucu verdi. Ana koşuda XE açık 12 koldaki 57.600 çağrı ve ön denetimdeki 640 çağrı toplam **58.240** tekil XE olayıyla bire bir eşleşti. Her XE açık kolda olay ve arabellek kaybı sayaçları sıfırdı. [Oturum ve kol sonuçları](.dbpilot-validation/four-read/run-064ec5398adb466783863fe233b82e7e/session.json)

| Ölçüt | Nokta tahmini | %95 güven aralığı | Ön kayıtlı karar |
|---|---:|---:|---|
| A/A toplam aktarım hızı farkı | −%1,30 | [−%2,86, +%0,51] | Geçti |
| XE toplam süre ek yükü | −%9,30 | [−%27,03, +%2,28] | Geçti |

A/A oranı, ikinci XE açık kolun hızının birinci XE açık kolun hızına bölünmesiyle hesaplandı. XE ek yükünde, iki açık kolun toplam sürelerinin geometrik ortalaması aynı bloktaki kapalı kolun toplam süresine bölündü. Aşağıdaki kol hızları ortak başlangıçtan en son tamamlanan istemciye kadar geçen süreyi kullanır. [Bağımsız ham kayıt özeti](.dbpilot-validation/four-read/analysis/summary.json)

| Blok | Çalıştırma sırası | XE kapalı çağrı/sn | XE açık 1 çağrı/sn | XE açık 2 çağrı/sn | A/A farkı | XE ek yükü |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Kapalı → Açık 1 → Açık 2 | 520,49 | 527,40 | 537,81 | +%1,98 | −%2,27 |
| 2 | Kapalı → Açık 2 → Açık 1 | 540,28 | 533,43 | 513,79 | −%3,68 | +%3,20 |
| 3 | Açık 1 → Kapalı → Açık 2 | 545,24 | 543,39 | 525,24 | −%3,34 | +%2,06 |
| 4 | Açık 1 → Açık 2 → Kapalı | 536,57 | 552,87 | 545,46 | −%1,34 | −%2,29 |
| 5 | Açık 2 → Kapalı → Açık 1 | 286,08 | 532,75 | 537,92 | +%0,97 | −%46,56 |
| 6 | Açık 2 → Açık 1 → Kapalı | 544,36 | 531,36 | 519,52 | −%2,23 | +%3,61 |

XE açık kolların blok içi hız ortalaması **533,41 çağrı/sn** idi. Altı blok ortalaması 523,61–549,16 çağrı/sn aralığında kaldı ve değişim katsayısı %1,70 oldu. XE kapalı kolların hız ortalaması **495,50 çağrı/sn**, medyanı 538,42 çağrı/sn ve değişim katsayısı %20,78 idi. En büyük başlangıç sapması 1,704 ms ile 25 ms sınırının altında kaldı. Dört istemcinin eşzamanlı çalıştığı sürenin ortak pencereye oranı medyan %99,27, aralık %51,64–%99,72 idi. En düşük örtüşme beşinci bloktaki XE kapalı kolda görüldü.

### İstemci bazında doğrulama

Gecikme ve hız sütunları ana koşudaki 12 XE açık kolun ortalamalarıdır. p95 sütununda her istemcinin her koldaki p95 değerlerinin ortalaması yer alır. İstemci hızları ayrı pencerelere dayandığından tablodaki değerler toplam aktarım hızını hesaplamak için toplanmadı.

| İstemci | Doğrulanan çağrı, tüm ana kollar | XE olayı, ana kollar | İstemci ort. | İstemci p95 ort. | SQL motoru ort. | Kendi hızı |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 21.600 | 14.400 | 7,452 ms | 9,225 ms | 7,021 ms | 134,10 çağrı/sn |
| 2 | 21.600 | 14.400 | 7,481 ms | 9,271 ms | 7,051 ms | 133,57 çağrı/sn |
| 3 | 21.600 | 14.400 | 7,444 ms | 9,225 ms | 7,014 ms | 134,24 çağrı/sn |
| 4 | 21.600 | 14.400 | 7,461 ms | 9,237 ms | 7,026 ms | 133,93 çağrı/sn |

XE açık ana kollarda SQL motoru ortalaması **7,028 ms**, istemci ortalaması **7,459 ms** idi. Altı blok ortalamasının değişim katsayısı motor için %1,48, istemci için %1,71 oldu. Aradaki yaklaşık 0,43 ms, iki ölçüm sınırı arasındaki süreyi gösterir. Sürücü, SQL sarmalayıcısı, süreç zamanlama ve istemcide sonuç işleme payları ayrı ölçülmedi. XE CPU ortalaması 6,155 ms ve çağrı başına mantıksal okuma ortalaması 160,002 idi. Fiziksel okuma ve yazma kaydedilmedi. XE CPU örnekleri 0, 15 veya 16 ms değerlerinde toplandığından tek çağrı düzeyinde ince CPU farkları bu veriden çıkarılamaz.

## Eleştirel değerlendirme ve açık kalan konular

- **Beşinci blokta asimetrik yavaşlama gözlendi.** XE kapalı kolda istemci 1 ve 4 sırasıyla 13,970 ve 13,955 ms, istemci 2 ve 3 ise 7,211 ve 7,220 ms ortalama gecikme gösterdi. Yavaş iki istemcide fark 300 çağrılık dört ardışık bölümün tamamına yayıldı. İstemci 2 ve 3 yaklaşık 8,67 saniyede, istemci 1 ve 4 yaklaşık 16,77 saniyede bitirdi. Başlangıç açıklığı yalnız 0,032 ms idi. Bu kolda motor olayları ve zamanlayıcı ya da bekleme tanıları bulunmadığından yavaşlamanın hangi katmandan kaynaklandığı belirsizdir. [Beşinci blok, XE kapalı ham kayıtları](.dbpilot-validation/four-read/run-064ec5398adb466783863fe233b82e7e/b05-off)
- **Eksi ek yük tahmini beşinci bloğa duyarlı.** Ön kayıtlı ana hesaba altı blok dahil edildi. Keşifsel olarak beşinci blok çıkarıldığında nokta tahmini +%0,83, aynı yüzdelik yöntemin bu beş blok için tüm olası yeniden örneklemeleriyle hesaplanan %95 aralık [−%1,43, +%3,13] oldu. Bu hesap kabul kuralını değiştirmedi. Ölçümde XE’nin performansı iyileştirdiğine dair nedensel çıkarım yapılmadı.
- **Kabulün kapsamı sınırlı.** Altı blok aynı bilgisayarda tek akşama yayıldı. Altı kol sırası dengelendi ancak günler arası veya ana makineler arası değişkenlik ölçülmedi. Sabit çağrı sayısında yavaş kalan istemciler nedeniyle dört istemci yükü pencere boyunca eşit kalmayabilir. Hesaplanan aralıklar bu kısa koşunun bloklarıyla sınırlıdır. Sorgu metni, parametreler, sonuç ve oturum ayarları eşleşti. Bu çalışmada sorgu planı kimliği ve zamanlayıcı dağılımı ayrı arşivlenmedi.

## Güvenlik ve doğrulama

- Yalnız yerel `DBPILOTLAB` örneğindeki sahipliği doğrulanmış araştırma ikizine sorgu gönderildi. Araştırma ikizi ve veritabanı envanterinin deney öncesi ve sonrası karşılaştırmaları eşleşti. İkiz çevrimiçi ve `AUTO_CLOSE OFF` durumunda kaldı. Deney bağlantıları kapandı.
- Bu koşunun geçici XE oturumu kaldırıldı. Yerel örneğe bağımsız salt okunur sorgu, oturumun hem tanım hem de etkin oturum sayısını sıfır olarak döndürdü.
- Ana koşunun SHA-256 manifestindeki 413 dosya yeniden doğrulandı. Ham kayıtlardan istemci sayıları, XE eşleşmeleri ve ortak pencere aktarım hızları yeniden hesaplandı. 5B.5 pilotunun ön kaydı ve kanıt özeti, önceki ölçüm arşivlerinin manifestleri ve SQLite hafızasının SHA-256 değeri koşu öncesi ve sonrası aynıydı. [SHA-256 manifesti](.dbpilot-validation/four-read/run-064ec5398adb466783863fe233b82e7e/sha256.json)
- Ortak kabul kapısı ve XE eşleştirme kuralları için 10 çevrimdışı kontrol geçti. Kontroller eksik blok, sınır dışı eşdeğerlik ve ek yük, eksik XE olayı, farklı SQL oturumu ve farklı olay türünü de kapsadı. Önceki güvenilirlik ve Express pilotu testlerinden toplam 10 test geçti.

Ön kayıtlı bütçe sonunda koşu kapatıldı. C# karşılaştırması, 5B.5 oturumları, karma iş yükü ve indeks A/B deneyleri çalıştırılmadı. Bu tanı koşusundan makine öğrenmesi etiketi üretilmedi.
