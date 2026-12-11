# DBPilot 5B — Ham XE kayıtlarının keşifsel analizi

**Python’daki dalgalanma SQL motorunda da görüldü.** XE açık en hızlı ve en yavaş Python tekrarları arasındaki 1,562 ms istemci farkının 0,764 ms’si SQL ifade süresinde, 0,799 ms’si bu sürenin dışında görüldü. **SQLQueryStress’in dış süreç süresi**, CSV’nin koşu süresine göre koşu başına medyan 2,667 sn daha uzundu. Süre farkı, bazı bloklarda sorgu yükü sırasındaki farkın dış süreç ölçümünde küçülmesine yol açtı. Bu analiz akademik kabul kararını değiştirmedi. [Çevrimdışı sayısal özet](.dbpilot-validation/sqlstress-xe/exploratory/summary.json) · [Ön kayıtlı XE doğrulama sonucu](STAGE_5B_XE_VALIDATION_REPORT.md)

## İnceleme kapsamı

11 Aralık 2026 XE oturumunun manifestindeki 213 dosya SHA-256 ile doğrulandı. 15 kayıt döneminden **14.732 ham `sp_statement_completed` olayı** XML’den tekrar ayrıştırıldı. Olay sırası, XEL dosyası ve tampon ofseti, zaman damgası, istemci adı ve önceki XML özeti arşivle eşleşti. Kayıp sayaçları sıfırdı ve bir kayıt dönemi içinde olay sırası mükerrer değildi. [Ham XE arşivi ve manifest](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/sha256.json)

12 tek çağrı denetimi ve 320 ön koşu olayı kapsam doğrulamasında kullanıldı. Değişkenlik analizi, XE açık altı tekrarın her biri için 1.200 çağrı olmak üzere araç başına **7.200 ölçüm olayına** dayanıyor. Ham XML’de iki aracın tüm ölçüm olaylarında `last_row_count=1` görüldü. `row_count` ise Python’da 0, SQLQueryStress’te 1 idi. XE kapalı altı kolun istemci kayıtları ek yük duyarlılığı ve SQLQueryStress süreç süreleri için kullanıldı. XE kapalı kolların SQL motor süreleri bu arşivde ölçülmedi. [Kayıt dönemi sayıları ve analiz kodu](.dbpilot-validation/sqlstress-xe/exploratory/analyze_xe.py)

## Araçların kendi tekrarları arasındaki değişkenlik

Tablodaki aralıklar altı kolun çağrı ortalamalarının en küçüğü ile en büyüğünü gösterir. Değişim katsayısı, bu altı ortalamanın örnek standart sapmasının kendi genel ortalamasına oranıdır. Çağrıların tamamı tek tek bağımsız tekrar olarak kullanılmadı. [Hesaplanan kol özetleri](.dbpilot-validation/sqlstress-xe/exploratory/summary.json)

| Çağrı başına ölçü | Python ort. | Python aralık | Python değişim katsayısı | SQLQueryStress ort. | SQLQueryStress aralık | SQLQueryStress değişim katsayısı |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SQL ifade süresi, ms | 6,176 | 5,910–6,674 | %5,12 | 6,639 | 6,466–6,814 | %1,90 |
| SQL CPU süresi, ms | 5,277 | 5,040–5,430 | %2,50 | 5,992 | 5,059–6,504 | %9,38 |
| Mantıksal sayfa okuması | 160,00 | 160,00–160,00 | %0,00 | 164,60 | 160,00–177,16 | %4,44 |
| İstemci gecikmesi, ms | 7,017 | 6,533–8,095 | %9,27 | 13,033 | 12,400–14,100 | %4,87 |

- Python’da SQL ifade süresi ve istemci gecikmesi daha geniş bir aralıkta değişti. SQLQueryStress’te ise CPU ve mantıksal okuma değişkenliği daha yüksekti. SQLQueryStress’in CSV’si çağrı bazında istemci gecikmesi içermediği için bu aracın istemci p95’i çıkarılamadı. Python’un kol bazında istemci p95’i 7,979–11,469 ms, SQL ifade p95’i 7,112–8,470 ms arasındaydı. SQLQueryStress’in kol bazında SQL ifade p95’i 7,431–8,256 ms arasındaydı. Bunlar aynı oturumda sırayla çalıştırılan kalibrasyon kollarının betimsel bulgularıdır. [Kol bazında ham özetler](.dbpilot-validation/sqlstress-xe/exploratory/summary.json)
- CPU ölçüleri olay başına yalnız `0`, `15.000` veya `16.000` µs değerlerini aldı. Python’da olayların %66,24’ü, SQLQueryStress’te %61,67’si sıfır CPU değeri taşıdı. Bu basamaklanma nedeniyle tek çağrının CPU tüketimini bu değerlerden hassas biçimde ayırmak mümkün değil. Kol ortalamaları kullanılabilir, ancak bu ortalamalar işlemci doygunluğunu göstermez. İki araçta da fiziksel sayfa okuması sıfırdı. [Ham CPU ve okuma frekansları](.dbpilot-validation/sqlstress-xe/exploratory/summary.json)
- Python’un bütün 7.200 çağrısı 160 mantıksal sayfa okudu. SQLQueryStress’te 6.848 çağrı 160, 352 çağrı 254 sayfa okudu. Fazla okuma 2, 3 ve 4. bloklarda sırasıyla 6, 127 ve 219 olayda görüldü. Fazla okunan çağrıların ortalama SQL süresi 7,230 ms, diğerlerininki 6,609 ms oldu. İlişki bloklar arasında aynı yönde değildi. 254 ve 160 okumalı çağrıların ortalamaları sırasıyla 3. blokta 6,793 ve 6,816 ms, 4. blokta 7,473 ve 6,581 ms idi. Fazla mantıksal okuma, gecikmenin veya plan değişiminin tekil nedeni olarak doğrulanamadı. [Okuma grubu özetleri](.dbpilot-validation/sqlstress-xe/exploratory/summary.json)

## Python dalgalanmasının kaynağı

Python’da altı tekrarın ortalama SQL ifade süresi ile ortalama istemci gecikmesi arasındaki Pearson katsayısı **0,995** oldu. En yavaş 3. blokta SQL CPU ortalaması 5,305 ms, en hızlı 5. blokta 5,236 ms idi. Her ikisinde de 160 mantıksal okuma ve sıfır fiziksel okuma vardı. Bu yüzden motorun geçen süresindeki artış, mevcut CPU ve okuma sayaçlarıyla açıklanamadı. SQL ifade süresinin dışındaki ortalama fark 5. blokta 0,623 ms, 3. blokta 1,421 ms oldu. En hızlı ve en yavaş kollar arasındaki istemci farkının bu oturumda yaklaşık yarısı iç SQL ifadesi süresinin dışında kaldı. [Python blokları ve ham zamanlayıcı](.dbpilot-validation/sqlstress-xe/exploratory/summary.json) · [Python çağrı zamanlaması](lab/twin_engine/dbpilot_twin/scientific/runner.py#L58)

Tek istemcili, tek SQL oturumlu kollarda Python’un 1.200 ardışık kayıt sırasını XE olay sırasıyla hizaladım. Bu hizalama keşifseldir ve ölçüm kollarında XE ile istemci kayıtlarına yazılmış ortak bir çağrı kimliği bulunmuyordu. Kol ortalamaları çıkarıldığında birleştirilmiş ilişki katsayısı **0,879** oldu. Beş kolda çağrı sırasındaki katsayı 0,977–0,987, 3. blokta 0,602 idi. Bir çağrı ileri veya geri kaydırmada tüm kollarda ilişki daha düşüktü. 3. blokta SQL ifade süresi ile istemci süresi arasındaki farkın p95’i 4,324 ms, diğer kollarda 0,989–1,648 ms idi. İstemci kronometresi SQL çağrısını kapsadığından bu ilişkiler, zamanlayıcı ve kök nedenleri tek başına ayırmaz. Farkta dış SQL paketi, sürücü, sonuç tüketimi ve işletim sistemi zamanlamasının ayrı payları belirlenemedi. [Sıra hizalaması ve gecikme dağılımı](.dbpilot-validation/sqlstress-xe/exploratory/summary.json)

## SQLQueryStress süre sınırlarının etkisi

Kurulu `sqlstresscmd` paketinin derleme sürümü `0.9.8.97` ve SHA-256 değeri çevrimdışı doğrulandı. İstemci zamanlayıcısı bağlantı açıldıktan sonra başlıyor ve bağlantı kapatılmadan önce duruyor. CSV `ElapsedTime` için başlangıç, arka plan işçisinin başlatılması çağrısının ardından kaydediliyor. Koşu tamamlanma geri çağrısında süre, CSV yazmadan önce hesaplanıyor. CLI ayrıca işçi durumunu 1 saniyelik aralıklarla kontrol ediyor ve işçi bittikten sonra 2 saniye bekliyor. DBPilot sarmalayıcısının dış kronometresi programı başlatmadan önce açılıyor ve süreç kapanıp CSV okununca duruyor. Dolayısıyla dış duvar süresine giriş doğrulaması, çalıştırma ve kapanışın bir bölümü de giriyor. [Kurulu derlemenin çevrimdışı IL denetimi](.dbpilot-validation/sqlstress-xe/exploratory/sqlstresscmd-il-audit.txt) · [DBPilot dış kronometresi](scripts/Invoke-DBPilotAutoCloseStudy.py#L266) · [SQLQueryStress istemci metrikleri](https://github.com/ErikEJ/SqlQueryStress/wiki)

| 1.200 çağrılık SQLQueryStress kolunda zaman kapsamı | XE kapalı medyan | XE açık medyan |
| --- | ---: | ---: |
| Dış süreç ve CSV okuma süresi | 18,510 sn | 18,528 sn |
| CSV `ElapsedTime` | 16,092 sn | 16,000 sn |
| CSV ortalamasından türetilen toplam istemci çağrı süresi | 15,600 sn | 15,480 sn |
| Kol içinde dış süre eksi CSV `ElapsedTime` | 2,608 sn | 2,777 sn |

Tüm 12 kolda dış süre ile CSV `ElapsedTime` farkı **2,355–3,117 sn**, medyan **2,667 sn** idi. Açık kollarda ilk ile son XE tamamlanması arasındaki süre, CSV koşu süresinden yalnız 37–71 ms daha kısaydı. XE olay aralığı ilk tamamlanmadan başladığı için ilk çağrıyı ve başlangıç işlemlerini içermez. Aradaki fark başlangıç ve bitiş maliyetini ayrı ayrı ölçmeye yetmiyor. 6. blokta XE açık eksi kapalı farkı CSV’de **−0,756 sn** iken dış kronometrede **+0,006 sn** oldu. Dış süre, bu örnekte yük süresindeki değişimi maskeledi. CSV’den türetilen çağrı toplamı, yuvarlanmış ortalama nedeniyle 1.200 çağrıda yaklaşık ±0,060 sn çözünürlük belirsizliği taşır. [Süre kapsamları ve kol bazında ayrım](.dbpilot-validation/sqlstress-xe/exploratory/summary.json)

| SQLQueryStress için aynı altı blokta süreye duyarlılık | XE açık/kapalı etki | Koşullu %95 güven aralığı |
| --- | ---: | ---: |
| Ön kayıtlı dış duvar süresi | −%0,05 | [−%0,19, +%0,14] |
| CSV `ElapsedTime` | −%0,93 | [−%2,94, +%1,46] |
| CSV ortalamasından türetilen çağrı toplamı | −%1,13 | [−%3,06, +%1,21] |

Üç kapsamda da bu oturumun üst sınırı %5’in altında kaldı. Dar dış süre aralığı, yük süresindeki değişkenliğin tamamını yansıtmıyordu. Python’da eşleştirilmiş istemci ortalaması için üst sınır +%5,60, ön kayıtlı döngü duvar süresinde +%5,65 oldu. XE kapalı Python istemci ortalamaları da %7,68 değişim katsayısı gösterdi. Bu arşiv XE açık/kapalı farkının hangi bölümünün motor kaynaklı olduğunu söylemeye yetmiyor. Önceki **Python ek yükü belirsiz** kararı, %5 ek yük sınırı ve ±%5 A/A eşdeğerlik sınırı korunuyor. [Duyarlılık hesabı](.dbpilot-validation/sqlstress-xe/exploratory/summary.json) · [Ön kayıtlı kabul planı](STAGE_5B_XE_VALIDATION_PLAN.md)

## Önerilen çözüm

Bir sonraki onaylı doğrulama için iki istemcide de **kalıcı işçi oturumu ve aynı ölçüm sınırları** kullanın. Kurulu SQLQueryStress’i mevcut haliyle bağımsız XE motor denetiminde kullanmaya devam edin. Ortak istemci gecikmesi ölçümü için ayrı bir küçük .NET/SqlClient tanı çalıştırıcısında Python ile aynı işçi protokolünü uygulayın.

1. Her işçi bağlantıyı bir kez açsın, sahipliği ve oturum ayarlarını doğrulasın, bu bağlantı üzerinde ısınsın. İki araç aynı tipli iç SQL’i, aynı hedef korumasını ve iki sonuç sütununu tüketme kuralını kullansın. Oturum `SET` hazırlığı ısınmadan önce yapılsın.
2. İşçi `hazır`, `ölçüm başladı`, `ölçüm bitti` ve `süreç kapandı` noktalarını monoton saatle ayrı kaydetsin. Ana ek yük ölçüsünde yalnız ölçüm başlangıcı ile bitişi arasındaki aynı kapsam kullanılsın. Bağlantı açma ve kapatma, dosya yazma ve sonuç özetleme süreleri ayrıca kaydedilsin. Çağrı başına p95 için her iki araçta da ham gecikme çıktısı tutulsun.
3. Ön kayıtlı küçük bir tanı kolunda `execute` ve `fetch` sınırlarını ayrı zamanlayıp XE ifade süresiyle eşleştirin. Bu ayrıntılı kayıt, ölçüm aracının kendi maliyeti nedeniyle ana ek yük kollarının dışında kalsın. İlk ölçümlerde aynı uzunluk ve sıra planıyla A/A ve XE açık/kapalı karşılaştırması yapılsın. Bloklar farklı zaman dilimlerine yayılsın. %5 ek yük ve ±%5 eşdeğerlik kapıları, yeni veri toplanmadan önce kayıt altına alınsın ve bu keşifsel arşiv onay bloklarına katılmasın.

Bu turda SQL Server’a bağlanılmadı, XE oturumu açılmadı ve yeni deney başlatılmadı. Ham arşiv, önceki raporlar ve ölçüm motoru yerinde korundu. Türevler ayrı yerel analiz klasöründe saklandı. [Yeniden üretilebilir arşiv analizi](.dbpilot-validation/sqlstress-xe/exploratory/analyze_xe.py) · [Çevrimdışı hesap çıktısı](.dbpilot-validation/sqlstress-xe/exploratory/summary.json)
