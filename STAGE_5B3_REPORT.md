# DBPilot Aşama 5B.3 — Ölçüm Güvenilirliği ve Kök Neden Analizi

**Tek istemcili uzun saf okuma bu laboratuvarda kabul edildi.** Genel ölçüm güvenilirliği açık kaldı. Yedi ana hücreden yalnız bu koşul hem ±%5 A/A eşdeğerliğini hem %5 ikili kayıt ek yükü hedefini karşıladı. Ön kayıtlı onay 21 dakikalık bütçe içinde 16 dk 39 sn sürdü. Çalışma 5B.3 ile kapatıldı.

## Problem ve önceki kanıt

5B’de hafif ölçüm kipinin medyan ek yükü 20 hücrenin altısında %5’i aştı. 5B.1’de ikili kayıt örnekleme maliyeti düşse de dört A/A serisi belirsiz kaldı. 5B.2’de aynı fiziksel hedef kullanıldığında Lab mutlak log oranı ortalaması 0,17296’dan 0,19844’e, AdventureWorks değeri 0,05655’ten 0,08757’ye çıktı. Her iki eşleştirilmiş farkın güven aralığı sıfırı içeriyordu. AdventureWorks’te fiziksel kopyaların B/A oranı ±%5 içinde kalırken yürütme sırasına göre karşılaştırılan çiftler belirsizdi. Aynı hedefin kullanılması, önceki koldan taşınan durumun veya doğal sistem değişkenliğinin etkisini ortadan kaldırmadı. [5B](STAGE_5B_REPORT.md) · [5B.1](STAGE_5B1_REPORT.md) · [5B.2](STAGE_5B2_REPORT.md) · [5B.2 ham kanıt özeti](.dbpilot-stage5b2/verified-summary.txt)

İkinci bilgisayarda ±%5 eşdeğerliğin doğrulanamadığı ve etkin SQL oturumunun geri yüklemeyi engellediği kullanıcı tarafından bildirildi. Çalışma klasöründeki erişilebilir 5B.2 koşuları ilk bilgisayarın pilot ve onay kayıtlarıdır. İkinci bilgisayarın ham blokları ve makine ayarları bu incelemeye girdi olarak bulunmadı. Bildirilen sonuç ayrı tutuldu ve iki bilgisayarın ölçümleri birleştirilmedi.

## Kontrollü 5B.3 protokolü

5B.3, kapsamı tek veri üretim profiline indirerek `DBPilot_Lab` tabanlı yeni, sahiplik işaretli `DBPilot_5B3_Lab_A/B` ikizlerini kullanır. Ölçüm başlangıcı tek fiziksel hedef `B`, tek istemci, tek sabit parametrik okuma ve aynı beklenen sonuçtur. Okumada `CustomerId=1372`, aynı tarih aralığı ve aynı bölge filtresi bütün kollarda kullanılır. Önce 40 çağrılı kısa pencere ve daha uzun pencere karşılaştırılır. Ardından yalnız istemci sayısı 1’den 4’e ve 8’e çıkar. Dört istemcide saf ekleme, saf güncelleme ve %50 okuma/%25 ekleme/%25 güncelleme karşılaştırılır. Ekleme ve güncelleme satırları işçilere ayrılır, işlemler geri alınır ve beklenen sonuçlar her çağrıda doğrulanır. `AdventureWorks2022` bu aşamada ölçüm hedefi olarak seçilmedi.

Her blok dört sıralı koldan oluşur. `ref` çağrı zamanlayıcısı ve ham süre kaydı kapalı olan yalın yürütücüdür. `a` ve `b` ertelenmiş ikili kayıt kullanan aynı A/A kollarıdır. `server` aynı ikili kayda ek olarak ölçüm penceresi sınırlarında SQL sayaçlarını ve bekleme türlerini okur. Dört blokluk dengeli Latin dizilimi her kolu her konuma bir kez yerleştirir. Aynı blokta sorgu şablonu, parametre ve çağrı sırası eşleşir. Ölçüm öncesi her etkin şablon istemci başına 24 kez çalıştırılır. 24/48 ısınma ve T-SQL toplu okuma tanıları ana onay istatistiğine katılmaz. Bağımsız istatistiksel tekrar birimi dört kollu bloktur. [Yürütücü](lab/twin_engine/dbpilot_twin/scientific/reliability.py) · [Mevcut ölçüm motoru](lab/twin_engine/dbpilot_twin/scientific/runner.py)

### Ölçülen zamanların kapsamı

| Ölçü | Kapsam |
| --- | --- |
| İstemci gecikmesi | Bir ODBC sorgusunun gönderiminden cevabın tüketilmesine kadar geçen monotonik süre. Yazma çağrısında `BEGIN` ve `ROLLBACK` ham kayıtta ayrı alanlardır. |
| Aktarım hızı | Tamamlanan çağrı sayısı / en erken işçi başlangıcı ile son işçi bitişi arasındaki süre. Son dosya boşaltması ve özet hesabı bu pencerenin dışındadır. |
| Gözlemci maliyeti | İkili kayıt/yalın ve SQL sınır gözlemi/ikili kayıt aynı blokta karşılaştırılır. Sınır yoklamalarının kendi süreleri ve kurulum, ısınma, boşaltma dâhil kol süresi ayrıca kaydedilir. |
| Oturum ve Windows sayaçları | SQL oturum CPU süresi, mantıksal/fiziksel okumalar, toplam ve kilit beklemelerinin sayaç farkı. Windows toplam CPU zamanı ve Python işçi CPU zamanı ayrıca kaydedilir. Windows CPU değeri SQL Server ve diğer süreçleri de içerir. |
| SQL motor süresi ve plan | Aynı SQL etiketi için önbellekteki plan kimliği, kuşak numarası ve toplam SQL `elapsed`/CPU/okuma sayaçlarının farkı. Başlangıç planı yoksa, plan kaybolursa, sayaç gerilerse veya yürütme sayısı gerçek çağrı sayısıyla eşleşmezse motor verisi kullanılmaz. |
| T-SQL toplu okuma | Tek ODBC dönüşünde, aynı predikatı ve sonucu doğrulayan bir sunucu döngüsü. Sunucu döngüsü `ms_ticks` ile ve tek ODBC çağrısı istemci saatiyle ölçülür. Değişken ataması, döngü ve derleme biçimi farklı olabildiği için fark, saf ağ veya sürücü ek yükü olarak yorumlanmaz. |

SQL plan önbelleği sayaçları sadece tamamlanmış ve hâlâ önbellekte olan ifadeleri kapsar. Microsoft belgelerine göre `total_elapsed_time` mikrosaniye biriminde raporlanır ve milisaniye doğruluğundadır. Faz bekleme türleri ölçüm bariyerleri çevresindeki beklemelerden de etkilenebilir. Disk sayaçları SQL dosyasına aittir. İşletim sistemi depolama katmanına özgü gecikmeyi ayrıca ölçmez. [Microsoft plan sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16) · [SQL ve toplu okuma kodu](lab/twin_engine/dbpilot_twin/scientific/reliability_probe.py)

## Ön kayıt, kabul ve durma

Pilot ve onay kanıtı ayrı dizinlere yazılır. İlk pilot, kısa/uzun tek istemci hücresinde dörder ve diğer hücrelerde ikişer blok kullanır. Pilottaki çağrı hızından yaklaşık 2,6 saniyelik kol hedefi, blok sapmasından yaklaşık tekrar sayısı ve yapılabilir bütçe hesaplanır. Onayda sekiz veya on iki blok seçilir. Çağrı sayısı üst sınırı 1.200, toplam onay üst sınırı 21 dakikadır. Pilot örnekleri onay aralıklarına eklenmez. Yeterli gözlem sağlanamadığında sonuç belirsiz kalır.

A/A kapısı, `b/a` aktarım oranının eşleştirilmiş blok bootstrap %95 aralığının tamamen [0,95, 1,05] içinde olmasını gerektirir. Ana ölçümün ek yükü için `a/ref` duvar süresindeki medyan fark ve geometrik oran %95 aralığının üst sınırı en fazla +%5 olmalı. Çağrı zamanlayıcısı kapalı `ref` kolu ile kalibrasyon yapılır. Uzun onay boyunca her ölçüm kolu en az 1,5 sn sürmelidir. Kısa pencere tanı amaçlıdır. Güven aralıkları sabit tohumla 10.000 blok yeniden örneklemesinden hesaplanır. A/A ve kalibrasyon kapısını geçen koşullar, yalnız aynı fiziksel hedefte her iki kola eşit geri yükleme uygulayan ek A/A doğrulaması da geçerse indeks A/B’ye girebilir. Hata, önceden belirlenen süre sınırı veya planlanan blokların bitişi yeni ölçümleri durdurur.

## Oturum güvenilirliği

ODBC havuzu ilk yeni bağlantıdan önce kapatılır. Her işçi kendi `Lab.session` bağlamında bağlantıyı açar ve kapatır. Sorgu imleçleri de bağlamla kapatılır. Geri yüklemenin mevcut sahiplik, hedef yolu ve açık kullanıcı oturumu kontrolleri korunur. Açık oturum ya da SQL Server 3101 hatası oluştuğunda hedef kapsamındaki oturum kimliği, uygulama adı, istemci PID’si, bağlantı ve giriş zamanı, açık işlem sayısı ve durum ham kayda eklenir. Oturumun bildirdiği uygulama ve PID, güvenlik kimliği olarak kullanılmaz. [Geri yükleme denetimi](lab/twin_engine/dbpilot_twin/twins.py) · [Microsoft oturum bilgileri](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-exec-sessions-transact-sql?view=sql-server-ver16) · [Microsoft bağlantı bilgileri](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-exec-connections-transact-sql?view=sql-server-ver16)

İlk pilot 18 planlı ölçüm bloğunu bitirdi. Kapanış tanısı, bağlantı kapandıktan hemen sonraki DMV görüntüsünü kalıcı bir oturum gibi değerlendirip pilotu eksik işaretledi. Dar kapsamlı takipte SPID 54, bağlantı açıkken `sleeping`, kapandıktan hemen sonra `dormant` olarak göründü. `connect_time` alanı `NULL` oldu ve sonraki 120 ms aralıklı örnekte oturum görünmedi. Düzeltilen tanı en çok 2 sn boyunca 50 ms aralıkla yalnız DMV okur. Pilot tanısının devamında SPID 57 için aynı geçiş gözlendi. Oturum kaydı yaklaşık 52 ms sonra kaldırılmıştı. Bu bekleme tanıya aittir. Aktif bir oturum varken `RESTORE` hâlâ reddedilir. Önceki ölçümler SHA-256 ile bağlandı, yalnız eksik pilot tanıları tamamlandı. İkinci bilgisayardaki önceki engelin de bu geçici durumdan kaynaklandığı doğrulanamadı. [İlk pilot](.dbpilot-stage5b3/pilot-f3bf965543414f18a77f3424d29b724e/study.json) · [Tamamlanan pilot tanısı](.dbpilot-stage5b3/pilot-diagnostics-b2e6f3f4952443e3a78c09998825e995/study.json)

Onayda gerçek açık oturum SPID 51, uygulama adı `DBPilot-Twin-Experiment`, işlem kimliği 11464, bağlantı zamanı 16:23:33,023 ve açık işlem sayısı 0 olarak kaydedildi. Koruma geri yüklemeyi engelledi. Bağlantı bağlamından çıkıldığında DMV satırı geçici olarak `dormant` göründü ve 51,70 ms sonraki örnekte kalktı. Zorla bağlantı kapatma veya otomatik geri yükleme tekrarı uygulanmadı. [Oturum doğrulamasını içeren onay kaydı](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/study.json)

## Pilot ve kilitlenen onay planı

Pilot aynı okuma için kısa/uzun pencere log A/A standart sapmalarını 0,087 ve 0,074 olarak ölçtü. Dört ve sekiz istemcide ilk tahminler sırasıyla 0,502 ve 0,021 oldu. Bu iki hücrede yalnız ikişer blok olduğundan fark örnek sayısına çok duyarlıdır. Onay toplam 21 dakika, iki pencere ile okuma/4, ekleme/4 ve güncelleme/4 hücrelerinde 12’şer, okuma/8 ve karma/4 hücrelerinde sekizer blok olarak kaydedildi. Uzun tek istemci penceresinde 400, okuma/4’te 200, okuma/8’de 180, ekleme/4’te 560, güncelleme/4’te 1.200 ve karma/4’te 340 çağrı/istemci seçildi. Pilotun gözlediği yüksek oynaklık nedeniyle onay sayısı bazı hücrelerin yaklaşık tekrar ihtiyacının altında kaldı. Örneğin okuma/4 için 407 hesabı, yalnız iki pilot bloğa dayanan bir hassasiyet göstergesidir. [Onay ön kaydı](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/preregistration.json)

## Ana onay sonuçları

Yedi hücrede 76 eşleştirilmiş blok, 304 kol ve 487.040 çağrı tamamlandı. Sayılara ısınma, toplu okuma, bağlantı tanısı ve geri yükleme kontrolleri dahil değildir. A/A sütunundaki tahmin geometrik aktarım oranıdır. Ek yük sütununda blok yüzdelerinin medyanı ve geometrik duvar süresi oranının %95 güven aralığı birlikte verilir.

| İş yükü | Blok | A/A etki ve %95 GA | A/A log oranı SS | İkili kayıt / yalın medyan ek yük ve %95 GA | Kapı sonucu |
| --- | ---: | ---: | ---: | ---: | --- |
| Okuma / 1, kısa | 12 | +%1,54 [−%1,76, +%5,15] | 0,0630 | +%0,14 [−%6,06, +%2,26] | Tanı penceresi, A/A belirsiz |
| Okuma / 1, uzun | 12 | +%0,11 [−%2,43, +%3,20] | 0,0514 | −%0,75 [−%3,04, +%1,92] | A/A ve kalibrasyon geçti |
| Okuma / 4 | 12 | −%0,81 [−%3,18, +%1,18] | 0,0415 | −%1,07 [−%3,27, +%15,76] | A/A geçti, ek yük belirsiz |
| Okuma / 8 | 8 | +%7,53 [−%0,88, +%19,66] | 0,1485 | −%2,98 [−%10,77, +%15,53] | Her iki kapı belirsiz |
| Ekleme / 4 | 12 | +%3,94 [−%0,87, +%8,86] | 0,0868 | +%2,51 [−%1,68, +%8,79] | Her iki kapı belirsiz |
| Güncelleme / 4 | 12 | −%4,32 [−%9,86, +%1,48] | 0,1091 | −%2,61 [−%6,09, +%0,99] | Kalibrasyon geçti, A/A belirsiz |
| Karma / 4 | 8 | −%5,91 [−%24,51, +%19,08] | 0,3520 | +%3,80 [−%18,01, +%40,42] | Her iki kapı belirsiz |

Tek istemcide uzun pencere hem eşdeğerliği hem de %5 ek yük hedefini sağladı. Dört istemcili okumada A/A aralığı dardı, fakat ek yükün üst sınırı %15,76’ya çıktı. Sekiz istemcili okumada aynı sorgu için log oranı değişkenliği yükseldi. Karma yük en yüksek log oranı sapmasını verdi. Bu karşılaştırma zaman içinde ayrı çalıştırılan hücreleri kapsar. İstemci sayısı veya iş yükü türünün bir sistem etkeniyle tek başına nedensel bağını belirlemez. Negatif ek yük tahminleri bir kipin sistematik olarak hızlandırdığını göstermez. Yalın ve ölçümlü kollar da doğal gürültü içerir. [Onay koşusu](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/study.json)

## Kök neden değerlendirmesi

### Ölçüm penceresi, ısınma ve kayıt maliyeti

Tek istemcide ikili kayıtlı ölçüm kolunun medyan süresi 40 çağrıda 0,258 sn, 400 çağrıda 2,596 sn oldu. Ayrı çalıştırılan kısa ve uzun hücrelerin log A/A standart sapma farkı için %95 aralık [−0,0203, +0,0430] oldu. Kısa pencerenin daha oynak olduğu bu iki hücreden tek başına doğrulanamadı. Aynı 12 uzun blok üzerinde yapılan ek incelemede, 400 istemci çağrısı 40’lık alt pencerelere ayrıldığında mutlak log A/A oranı ortalaması 0,0866, bütün çağrılar birlikte değerlendirildiğinde 0,0415 oldu. Eşleştirilmiş fark 0,0451 ve %95 aralığı [0,0315, 0,0588]. Bu bulgu aynı blok içindeki istemci çağrı sürelerinin daha uzun ortalamada dengelendiğini gösterir. Alt pencere hesabı çağrılar arasındaki süreyi kapsamadığı için ana aktarım hızı eşdeğerliğinin yerine geçemez.

Dört ek eşleştirmede 24 yerine 48 ısınma çağrısı kullanıldığında aktarım farkları sırasıyla +%10,94, −%5,14, −%5,38 ve +%2,39 oldu. Isınmayı iki katına çıkarmanın düzenli bir iyileşme sağladığı doğrulanmadı. 24 çağrı ölçüm kollarının aynı hazırlığı almasını sağlar. Her sistem durumunun kararlı hale geldiğine ilişkin bir eşik olarak kullanılamaz.

Ertelenmiş ikili kaydın örneklenen yazma medyanı hücreye bağlı olarak 3,2–8,7 µs, uzun tek istemcili okumada 7,85 µs oldu. Bu yerel süre, zamanlayıcı ve işçi eşzamanlamasının toplam maliyetini kapsamaz. 5B’nin ağır yöntemindeki çağrı başına DMV okuması yerine yeni tanı kipi ölçüm sınırlarında sayaç toplar. Sınır yoklamasının hücre medyanları 28,0–37,6 ms idi. Uzun tek istemcili okumaya SQL gözlemi eklendiğinde ölçüm penceresinde %95 aralık [−%2,81, +%6,52], kurulum ve bitiş dâhil kol süresinde medyan +%2,96 ve %95 aralık [−%0,85, +%8,81] oldu. Kısa hücrede uçtan uca medyan +%14,13 ve aralık [+%11,30, +%19,44] oldu. Rutin ölçüm için %5 hedefi yalnız yukarıdaki ikili kayıt kapısıyla değerlendirildi. SQL gözlem kipi, maliyetinin belirtilmesi gereken ayrı bir tanı aracıdır. [5B ölçüm yöntemi](STAGE_5B_REPORT.md) · [5B.3 türetimleri](.dbpilot-stage5b3/verified-summary.txt)

### Python istemcisi ve SQL Server motoru

Aşağıdaki değerler, SQL gözlem kolunda sayaç doğrulamasını geçen blokların çağrı ortalamalarının medyanıdır.

| İş yükü | Geçerli SQL ölçümü | ODBC istemcisi | SQL ifade süresi |
| --- | ---: | ---: | ---: |
| Okuma / 1, kısa | 10/12 | 6,509 ms | 5,893 ms |
| Okuma / 1, uzun | 12/12 | 6,565 ms | 5,966 ms |
| Okuma / 4 | 12/12 | 11,300 ms | 7,544 ms |
| Okuma / 8 | 5/8 | 13,738 ms | 8,737 ms |
| Ekleme / 4 | 11/12 | 3,402 ms | 2,737 ms |
| Güncelleme / 4 | 12/12 | 0,508 ms | 0,081 ms |
| Karma / 4 | 0/8 | — | — |

Uzun tek istemcili okumada SQL ifade süreleri bloklar arasında 5,688–6,584 ms değişti. İstemci süresiyle korelasyon +0,97 idi. Dolayısıyla oynaklık SQL ölçümünde de görülür. Güncellemedeki 0,081 ms, toplu sayacın 4.800 çağrıya bölünmesiyle elde edilen bir ortalamadır ve tek çağrı çözünürlüğü olarak okunmamalıdır. Ek T-SQL tanısında 180 ayrı ODBC çağrısı 1,220–1,295 sn, tek ODBC çağrısı içindeki sunucu döngüsü 1,201–1,230 sn ve bu çağrı istemciden 1,202–1,231 sn sürdü. Toplu biçimde aynı predikatın mantıksal okuma sayısı 28.982, ayrı çağrılarda 29.340–29.386 oldu. Bu fark ve yürütme biçimi nedeniyle süre farkı doğrudan Python, ODBC veya ağ maliyetine paylaştırılamaz.

Karma gözlemde plan kayıtları pencere içinde değişti. Örneğin 1.360 gerçek çağrıya karşı uç sayaç farkında 806 veya 927 yürütme kaldı. Sekiz istemcili bir okumada 1.440 çağrının 900’ü görünür kaldı. Plan önbelleği, bu hücrelerde güvenilir bir toplam sayaç olarak çalışmadı. Bu, istemci ölçümlerini iptal etmez ve plan değişiminin A/A oynaklığına neden olduğunu tek başına göstermez. [SQL plan ve ham sayaç özeti](.dbpilot-stage5b3/verified-summary.txt)

### Zamanlayıcı, kaynak paylaşımı, kilitler ve disk

| Etken | Doğrudan gözlem | Nedensel sınır |
| --- | --- | --- |
| SQL ve işletim sistemi zamanlayıcıları | Okumada 1/4/8 istemciyle Windows medyan CPU kullanımı %18,26/%31,62/%44,81 oldu. Dört ve sekiz istemcili SQL gözlem kollarında birikimli `SOS_SCHEDULER_YIELD` blok başına ortalama yaklaşık 661 ve 1.982 ms idi. | Sekiz istemcide zamanlayıcı beklemelerinin birikimli süresi ve A/A oynaklığı birlikte arttı. Windows süreçlerinin, Python iş parçacıklarının ve SQL iç zamanlayıcısının ayrı katkısı ölçülmedi. Bu süreler işçiler üzerinden toplanır. |
| Python işçileri | Uzun tek istemcili ikili kayıt kolunda 400 çağrı için medyan Python işçisi CPU zamanı 109,4 ms, medyan SQL oturumu CPU zamanı 2.085 ms oldu. Kısa penceredeki bazı Python CPU sayacı okumaları sıfırdı. | Bu toplamlarla GIL çekişmesi veya Python işçisinin zamanlayıcı beklemesi hesaplanamaz. İş parçacığı CPU sayacının çözünürlüğü kısa pencerelerde özellikle sınırlıdır. |
| Bellek içi sayfa beklemeleri | `PAGELATCH_EX` ekleme/4 gözlem kollarında birikimli 83.036 ms, güncelleme/4’te 11.493 ms oldu. | Bellek içi sayfa erişiminde bekleme görüldü. Beklenen sayfa ve hangi sorgu adımının bu beklemeyi yarattığı belirlenmedi. Bu bekleme fiziksel disk okuması anlamına gelmez. |
| Kilit ve eşzamanlı istatistik | Karma/4 ikili kayıt kolunda medyan kilit beklemesi 433,5 ms oldu. SQL gözleminde `LCK_M_S` 3.860 ms, `LCK_M_IX` 706 ms ve `WAIT_ON_SYNC_STATISTICS_REFRESH` 1.791 ms birikti. A/A kollarındaki toplam bekleme farkı ile log aktarım oranının korelasyonu −0,89’du. | Sekiz bloktaki bu keşifsel ilişki, kilitlerin ve istatistik güncellemesinin tek başına ne kadar etkili olduğunu belirlemez. |
| Önbellek ve disk | Uzun tek istemcili okumada SQL dosya G/Ç farkı ve oturumun medyan fiziksel okuması sıfırdı. Yoklama başı ve sonunda medyan 259 önbellek sayfası görüldü. Güncelleme/4’te medyan 16 fiziksel okuma ve SQL dosyalarında blok başına en çok 7 ms okuma beklemesi kaydedildi. | Sıcak okumadaki dalgalanmayı ölçüm içi fiziksel disk okuması açıklamıyor. Bu sınır, ısınma veya geri yükleme sırasında olan G/Ç’yi ve işletim sistemi önbelleğini kapsamaz. |

Veri, kısa pencerelerin hassasiyetini, istemci ve SQL motor süresinin farklılığını, karma ve yazma yüklerinde beklemelerin varlığını doğruluyor. Fiziksel kopya farkı bu oynaklığın ortaya çıkması için gerekli değildi. SQL plan değişimi, işletim sistemi zamanlayıcısı ve Python çalışma mekanizması için tekil kök neden belirlenemedi. [Ham sonuçların özeti](.dbpilot-stage5b3/verified-summary.txt) · [Microsoft bekleme türleri](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-os-wait-stats-transact-sql?view=sql-server-ver16) · [Microsoft dosya G/Ç sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-io-virtual-file-stats-transact-sql?view=sql-server-ver16)

## Koşullu A/B indeks deneyi

Tek istemcili uzun okumada, her kol öncesi aynı fiziksel ikizi aynı yedekten geri yükleyen ek sekiz A/A bloku da eşdeğerlik sağladı. Aktarım etkisi −%0,74, %95 aralık [−%4,12, +%2,59] oldu. Ardından yalnız bu koşulda sekiz A/B bloku çalıştırıldı. A baseline durumuydu. B, aynı yedekten aynı ikize geri yüklenip `IX_Orders_CustomerId_OrderDate` eklenmiş aday durumuydu. Son geri yükleme ikizi başlangıçtaki veri ve indeks özetiyle eşleştirdi.

| Ölçü | Baseline | Aday |
| --- | ---: | ---: |
| Bloklar arası medyan aktarım hızı | 143,36 çağrı/sn | 2.093,72 çağrı/sn |
| Blok medyanlarının medyanı, istemci gecikmesi | 7,163 ms | 0,447 ms |
| Blok p95 değerlerinin medyanı, istemci gecikmesi | 8,501 ms | 0,785 ms |
| Medyan SQL oturum CPU süresi / 400 çağrı | 2.143 ms | 7,5 ms |
| Medyan oturum mantıksal okuma sayısı / 400 çağrı | 64.846 | 13.646 |
| Medyan oturum fiziksel okuma sayısı / 400 çağrı | 0 | 0 |
| Ölçüm kolu süre aralığı | 2,737–2,979 sn | 0,169–0,281 sn |

Eşleştirilmiş geometrik aktarım oranı 13,34×, %95 aralık [11,63×, 15,17×] oldu. İndeks sekiz aday kolunda 71,95–93,34 ms arasında oluşturuldu, 1.056.768 bayt kullandı ve 1.122.304 bayt ayırdı. Aday ölçüm pencereleri ana A/A’da kullanılan 1,5 sn referansından çok daha kısaydı. Ayrıca A/B’de aday indeksin tek fark olduğuna ilişkin tam veri/şema taraması yalnız aday kolda ve ısınmadan önce yapıldı. Tarama iki kolun önbellek geçmişini farklı etkileyebilir. Bu sonuç sabit çağrı sayısındaki yerel indeks etkisini gösterir. İndeks etkisi için eşit süreli ölçüm ve simetrik önbellek hazırlığıyla akademik doğrulama açık kalmıştır. [Geri yüklemeli A/A](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/index/read1-long/fresh_aa) · [İndeks A/B ham kayıtları](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/index/read1-long/ab)

## Kod, testler ve kanıt arşivi

Mevcut çift ikiz ve aynı fiziksel ikiz yöntemleri korundu. Yeni akış onlardan ayrı bir komut olarak çalışır. Kayıt kodunda ertelenmiş ikili biçim ve önceki onay kapıları korundu. Yeni SQL sınır gözlemcisi isteğe bağlıdır, ayrı oturumda salt okunur DMV sorguları yapar. Sorgu çağrısı başına SQL gözlemi eklenmedi. Eski iş akışları için önceki varsayılanlar geçerlidir. [Komutlar](scripts/Invoke-DBPilotTwinExperiment.ps1) · [Güvenlik kapsamı](lab/twin_engine/dbpilot_twin/safety.py)

Dijital ikiz paketinde 63, deneyim hafızasında 12 otomatik test olmak üzere 75 test geçti. Yeni testler dengeli sıralamayı, güven aralığına dayalı kararları, SQL sayaçlarının eksik veya tutarsız olması durumunu ve yeni ikizlerin kapsam kısıtlarını da kapsar. Canlı denetimde açık kullanıcı oturumu varken geri yükleme reddedildi, oturum normal kapandıktan sonra B ikizinin son veri ve indeks parmak izi kaynağa eşleşti. A ikizinin ve `DBPilot_Lab` kaynağının başlangıç ve bitiş parmak izleri de eşleşti. [Regresyon testleri](lab/twin_engine/tests/test_reliability.py) · [Bitiriş doğrulamaları](.dbpilot-stage5b3/verified-summary.txt)

Onay 11 Aralık 2026’da Türkiye saatiyle 16:09:29–16:26:08 arasında çalıştı. Ortamda Windows 11, SQL Server Express 16.0.1000.6, Python 3.14.2, pyodbc 5.5.0, ODBC Driver 17.10.0006, 8 mantıksal işlemci ve yaklaşık 15,75 GiB RAM vardı. Ortam bilgisi her koşunun `study.json` dosyasında, yürütülen kaynak kopyası `protocol-source.zip` içinde saklandı. Her blokta `plan.json` çağrı sırasını ve parametreleri, `block.json` ölçümleri ve SQL yoklamalarını içerir. İstemci çağrıları `client-*.bin` dosyalarındadır. SQL yürütme planı için yoklamalarda özet kimlikler ve sayaçlar bulunur. [Onay ön kaydı](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/preregistration.json) · [Örnek onay bloğu](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/read1-long/01) · [Yürütülen kaynak kopyası](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/protocol-source.zip)

Üç yeni SHA-256 manifestindeki 1.251 dosya ve önceki üç aşamanın manifestlerindeki 3.728 dosya yeniden doğrulandı. SQLite deneyim hafızasının başlangıç ve bitiş SHA-256 değerleri eşleşti. Bu aşamadan eğitim etiketi üretilmedi. Ham kayıtlar Git dışında yerelde saklanıyor. [Pilot SHA-256](.dbpilot-stage5b3/pilot-f3bf965543414f18a77f3424d29b724e/sha256.json) · [Pilot tanısı SHA-256](.dbpilot-stage5b3/pilot-diagnostics-b2e6f3f4952443e3a78c09998825e995/sha256.json) · [Onay SHA-256](.dbpilot-stage5b3/study-0dbca057b9714928820a20e2774f78b5/sha256.json)

Yerel ham kayıtların bulunduğu çalışma ağacında aşağıdaki komut, SQL Server’a bağlanmadan manifestleri denetler ve raporun ana sayılarını yeniden hesaplar. [Özet türetme kodu](.dbpilot-stage5b3/summarize.py)

```powershell
& .\lab\twin_engine\.venv\Scripts\python.exe -X utf8 .\.dbpilot-stage5b3\summarize.py
```

## Açık problemler ve sonraki doğrulama

- Windows toplam CPU sayaçları, Python GIL çekişmesi, istemci zamanlayıcısı ve SQL zamanlayıcısı arasındaki nedensel payı ayırmaz. Plan kuşağı, zamanlayıcı olayları ve işlem başına daha ayrıntılı kanıt için ölçüm ek yükü önceden kalibre edilmiş, ayrı günlüklenen bir tanı tasarımı gerekir.
- Aynı SQL örneğinde saklanan bloklar ortak önbellek ve işletim sistemi durumunu paylaşır. Başlangıç sırası dengeli olsa da 5B.3 güven aralıkları bu koşuya aittir. Tek istemci sonucu ikinci bilgisayarda aynı sorgu, istemci sayısı, çağrı sayısı, ısınma ve karar kurallarıyla yeniden denenmeli. İki bilgisayarın zamanları yerine her birinin eşleştirilmiş blok etkisi karşılaştırılmalı.
- Fiziksel okuma ve dosya bekleme sayaçları ölçüm penceresini kapsar. Isınma sırasında gerçekleşen okuma veya işletim sistemi dosya önbelleği etkisi ayrıca ayrıştırılmadı. Sistem genelinde önbellek temizlemeden, kontrollü geri yükleme ve ısınma altında yeni disk gözlemi planlanabilir.
- Açık oturum tanısı ilk olarak tetiklenen anda çalıştırılmalı. SPID, uygulama adı, PID, bağlantı zamanı ve açık işlem durumu birlikte saklanmalı. Kapanıştan sonraki kısa DMV geçişi ile gerçekten açık bir bağlantı ayrı değerlendirilmeli. Bu gözlemde bağlantı zorla sonlandırılmadı.
- Çok istemcili koşul için aşamalı doğrulama, önce dört istemcili salt okumada ikili kayıt kalibrasyonunu daraltmalı. Sonraki çalışma sabit süreli aday pencereleri, iki kola eşit önbellek hazırlığı ve birden çok bağımsız zaman dilimiyle tasarlanmalı. Karma yük plan sayaçları yetersiz kalırsa, sorgu bazlı SQL toplama seçeneği ayrı bir ek yük pilotuyla incelenmeli.
