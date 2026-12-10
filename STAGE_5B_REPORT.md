# DBPilot Aşama 5B — Bilimsel Ölçüm Motoru ve Deney Geçerliliği

**Akademik kabul açık.** İki veri tabanında pilot, kalibrasyon, dört A/A ve dört A/B serisi tamamlandı. Hafif ölçümün medyan ek yükü 20 hücrenin 6’sında %5’i aştı. Dört A/A serisinin hiçbiri ±%5 pratik eşdeğerlik sınırını doğrulamadı. Bu koşullarda yeni deneyler araştırma kanıtı olarak arşivlendi ve eğitim etiketi üretmedi.

## Ölçüm sorusu ve önceki kanıtlar

Aşama 3B ve 4A tekil, sıralı sorgu çiftleriyle indeksin yönünü incelemişti. Aşama 4B gerçek karma yük ve eşzamanlılık ekledi. İstemciler her çağrıda ortak dalga bariyerinde bekliyor, her ölçümde sahipliği ayrı SQL çağrısıyla doğruluyor ve sunucu sayaçlarını sorgudan önce ve sonra okuyordu. Bu maliyetler sorgu gecikmesiyle duvar süresini farklı biçimde etkiliyordu. 4B bileşen yoklamasında tek seferlik sahiplik kontrolünün medyanı 0,58–0,72 ms, iki DMV çağrısının her birinin medyanı 104–110 ms idi. Yalın ve DMV yolları arasında aynı iş yükünde 22,10–28,66× duvar süresi katsayısı gözlendi. Bu katsayılar eski sonuçlara geriye dönük düzeltme olarak uygulanamaz. [Aşama 3B](STAGE_3B_REPORT.md) · [Aşama 4A](STAGE_4A_REPORT.md) · [Aşama 4B ek yük denetimi](STAGE_4B_REPORT.md) · [Bileşen kanıtı](.dbpilot-stage4b/overhead-6fdac2a86a8540889f279d3e91efe82b/component-probe.json)

Aşama 5A ifade başına DMV ölçümünü ana yoldan çıkarmış, dengeli başlangıç sırasıyla daha uzun bloklar çalıştırmıştı. Dört istemcili DBPilot_Lab yoğun okuma koşulunda 4B tek koşusu −%32,59 aktarım farkı gösterirken 5A’nın altı uzun blok medyanı +%20,38 idi. 5A blokları −%8,43 ile +%63,95 arasına yayıldı. 5B’nin birincil sorusu, bu ortamda ölçümün kendi etkisi ve indeksin etkisinin **blok düzeyinde** ayırt edilip edilemediğidir. [Aşama 5A](STAGE_5A_REPORT.md) · [5A doğrulama kaydı](.dbpilot-stage5a/verification.json)

## Ölçüm mimarisi

Özgün Python yürütücüsü iş yükü planını, ölçüm kiplerini, blok analizini ve kanıt arşivini yönetir. DBPilot web paneli bu çalışmada performans kaydı üretmedi. SQL Server fiziksel iş yükünü yürüttü ve kendi DMV sayaçlarını sağladı. Aşama 5B, mevcut profiller, sorgu şablonları, yerel örnek doğrulaması, sahiplik ve geri yükleme mekanizmasını kullanır. Eşzamanlı inceleme için Aşama 5B’ye özgü dört ikiz adı izin listesinde tutulur. Erişim yerel `DBPILOTLAB` ve Shared Memory ile sınırlıdır. Açık bağlantının kimliği ve sahipliği başlangıçta kontrol edilir. Her sorgu ayrıca hedef veritabanı adı ve sahiplik işaretini aynı parametreli SQL grubunda doğrular. Bu düzen ayrı bir ağ/ODBC gidiş dönüşünü kaldırır ve her çağrıdaki yazma kapsamı koşulunu korur. [Yürütücü](lab/twin_engine/dbpilot_twin/scientific/runner.py) · [Güvenlik kontrolleri](lab/twin_engine/dbpilot_twin/safety.py) · [İkiz hazırlama](lab/twin_engine/dbpilot_twin/twins.py)

| Kip | Duvar ölçümüne giren işlemler | Ölçüm penceresi dışında kalan işlemler |
| --- | --- | --- |
| Yalın referans | Ortak başlangıçtan son istemciye kadar SQL doğrulaması, sorgu ve sonucu tüketme, sonuç özeti, yazmalarda `BEGIN` ve doğrulamalı `ROLLBACK` | Bağlantı, ilk sahiplik denetimi, ısınma, başlangıç bariyerinin önündeki bekleme |
| Hafif ana yol | Referansın tamamı, çağrı zamanlayıcıları, JSON satırı oluşturma ve işçi başına arabelleğe yazma | Oturum sayaçlarının başlangıç ve bitiş okumaları, açık arabelleğin son `flush` işlemi, ham dosyadan dağılım çıkarımı, deney başı/sonu durum taraması |
| Ayrıntılı teşhis | Hafif yol, her çağrının öncesi ve sonrası plan DMV taraması, her işçi ve sorgu için ilk önbellek planı okuması | Plan dosyasını yazma ve çevrimdışı ayrıntı incelemesi |

`perf_counter_ns()` zaman tabanıdır. Aktarım hızı, başarıyla biten çağrı sayısının en erken istemci başlangıcı ile en geç bitişi arasındaki saniyeye bölünmesidir. Sorgu gecikmesi SQL grubunu gönderme ile sonucu tüketmeyi kapsar. Yazma işlemlerinde `BEGIN`, sorgu ve `ROLLBACK` veya `COMMIT` ayrı sürelerdir. Saf gidiş hızı açık uçlu bir istemci yüküyle ölçülmedi. İstemciler ilk bariyerden sonra bağımsız ilerler. İki kolda her istemcinin sıra ve parametreleri eşleşir. İş parçacıkları arasındaki yürütme sırası ve kilit sırası işletim sistemi ve SQL Server tarafından belirlenir.

Gecikme dağılımları tüm çağrılar, işlem türü ve sorgu için ayrı hesaplanır. p99 için ilgili kümede en az 200 çağrı gerekir. Bu eşik kuyruk ölçümüne bir alt sınır koyar. 200 çağrıda yalnız birkaç üst uç gözlemi bulunduğundan p99 keşif amaçlıdır. Ham kayıt 64 KiB arabellekle istemciye özel JSONL dosyasına yazılır. Ölçümden sonraki toplama sekiz istemcide en çok 40.000 çağrıyla sınırlıdır. Günlük maliyeti her 16 çağrıda örneklenir ve JSON üretimi ile yazma çağrısını kapsar. Arabelleğin dolmasıyla oluşan ara fiziksel yazmalar duvar süresine girebilir. Bu örnek, disk kalıcılığının ölçümü değildir.

Oturum CPU, mantıksal ve fiziksel okuma, SQL Server `writes` sayacı ve toplam/kilit beklemeleri faz başı ve sonu farklarıdır. Sınır DMV sorgularının kendi maliyetinden küçük bir katkı olabilir. Mantıksal yazmalar ayrıntılı kipte sorgu DMV’sinden okunur. Microsoft, oturum `writes` sayacının tamponda sayfanın kirli işaretlenmesini saydığını ve aynı sayfanın birden çok kez işaretlenebildiğini belirtir. Bu nedenle ham `physical_writes` alanı arşivde `dirty_page_mark` birimiyle yorumlanır. Gerçek depolama yazma sayısı ölçülmedi. Planlar önbelleğin derlenmiş Showplan XML kaydıdır. Operatörlerin gerçek satır sayıları veya olay izi bu aşamada toplanmadı. Teşhis CPU ve G/Ç maliyetleri ana aktarım metriğine birleştirilmedi. [SQL Server oturum sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-sessions-transact-sql?view=sql-server-ver16) · [SQL Server plan DMV’si](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-plan-transact-sql?view=sql-server-ver16)

## Ön kayıt ve istatistiksel yöntem

Ana ölçüt tamamlanan çağrı/saniye. Her blokta `r = Candidate / Baseline`, yüzde değişim `100 × (r − 1)`. Düşük değerin tercih edildiği p95 karşılaştırmasında `r = Baseline / Candidate`. Özetler blok yüzdelerinin medyanı, örneklem standart sapması, çeyrekler arası açıklık ve log oranlarının standartlaştırılmış ortalamasını (`d_z`) içerir. Raporlanan güven aralığı, sekiz eşleştirilmiş log oranın blok olarak yerine koymalı 10.000 örneklemesinden alınan yüzdelik %95 aralığıdır. Aralık geometrik ortalama oranı ölçeğinde yüzdeye çevrilir. ±%5 pratik sınırının tamamen içinde kalan aralık eşdeğerlik, üst veya alt sınırın tamamen dışında kalan aralık kazanım veya kayıp, diğer durumlar belirsizlik olarak kaydedilir. Beş yüzdeyi aşan tek blok sonuçları A/A gürültüsünü göstermek için ayrıca sayılır. Kalibrasyondaki iki tekrar ve gerçek COMMIT pilotundaki tek blok güven aralığı ve karar için yetersizdir. [İstatistik modülü](lab/twin_engine/dbpilot_twin/scientific/statistics.py) · [Eşdeğerlik sınırları ve hipotezler](https://pmc.ncbi.nlm.nih.gov/articles/PMC5502906/) · [Deney tekrarlarının hiyerarşisi](https://kar.kent.ac.uk/33611/)

Her seri dört A/B ve dört B/A sırasıyla yürütüldü. Her blokta farklı sabit tohum, istemci başına 24 ısınma ve 240 ölçüm çağrısı kullanıldı. Dört istemcili DBPilot_Lab odak A/B koşulunda 480 ölçüm çağrısı kullanıldı. Yoğun okuma `90/5/5`, karma yük `50/25/25` okuma/ekleme/güncelleme çağrı oranlarını temsil eder. A/A serileri iki zaman dilimine ayrıldı ve bu dilimler arasında 12 saniye bırakıldı. Bu, kısa dönem sıra etkisini incelemeye yarar. Ayrı gün veya fiziksel makine tekrarlarının yerini tutmaz. Sekiz blok bütçe ve pilot süreleriyle belirlendi. Pilot güç hesabı veya kararlı durum garantisi sağlamadı. Birden fazla seri ve ikincil ölçüt incelendiği için aralıklar seri bazında keşif kanıtıdır. Çağrılar bağımsız istatistiksel tekrar olarak kullanılmadı. Ön kayıt 10 Aralık 2026 saat 22:21:13’te, onay koşusu açılmadan yazıldı. [Ön kayıt](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/preregistration.json) · [Çalışma tasarımı](lab/twin_engine/dbpilot_twin/scientific/study.py)

## Pilot ve COMMIT doğrulaması

Pilot `22:14:38–22:20:46` arasında iki veritabanında tamamlandı. `mixed/1` için yalın–hafif kıyaslamasında her kolda 40, hafif–teşhis kıyaslamasında 20 çağrı çalıştı. Dört yalın–hafif pilot gözlemi −%43,09 ile −%9,61, dört hafif–teşhis duvar süresi farkı +%2.552 ile +%3.191 arasında değişti. İlk aralıktaki hızlanma görünümleri kısa pencere ve sabit pilot sırasıyla ilişkilendirilebilecek gürültüye açıktır. Bu tek gözlemler `%5` hedefini doğrulamaz. [Pilot kaydı](.dbpilot-stage5b/pilot-35017da1c7b24ac7855683dbab4bbed9/study.json)

Pilotun çevrimdışı plan incelemesinde DBPilot_Lab sipariş okumasının Candidate planında `IX_Orders_CustomerId_OrderDate`, AdventureWorks bölge okumasının Candidate planında `IX_AW2022_SalesOrderHeader_TerritoryID_OrderDate` görüldü. Pilotun durum ve satış kanalı okumalarında ilgili tablonun mevcut birincil indeksi görüldü. Plan incelemesi bir indeksin hangi sorguda seçildiğini açıklar. Planın seçilmiş olması tek başına ölçülmüş performans kazanımı göstermez. [Çevrimdışı inceleme modülü](lab/twin_engine/dbpilot_twin/scientific/plans.py) · [Pilot plan özeti](.dbpilot-stage5b/pilot-plans-derived.json)

`s5b-phase-commit-pilot-v1` yalnız sentetik 5B ikizlerinde çalıştı. Dört istemcinin her biri dört ekleme ve dört güncelleme işlemi yaptı. Her işlem 16 satır etkiledi. Her kolda 32 işlem tamamlandı. 256 yeni sipariş anahtarı, 64 ayrı mevcut siparişin dört kez güncellenen tarihleri ve müşteri yabancı anahtarları bağımsız olarak doğrulandı. İki ikiz de 60.256 siparişle bitti ve satır özetleri eşleşti. Ardından ikisi de doğrulanmış kaynaktan 60.000 siparişli başlangıca döndürüldü. Kalıcı yazma pilotunda yalnız A→B sırası denendi. Gözlenen aktarım farkı performans sonucu için yeterli tekrar sağlamıyor. [Kalıcı işlemler ve veri doğrulaması](.dbpilot-stage5b/pilot-35017da1c7b24ac7855683dbab4bbed9/lab/commit-pilot/commit.json) · [Başlangıca dönüş](.dbpilot-stage5b/pilot-35017da1c7b24ac7855683dbab4bbed9/lab/commit-pilot/reset.json)

| Kol | Duvar süresi (ms) | İşlem/sn | Medyan BEGIN / sorgu / COMMIT (ms) | p95 BEGIN / sorgu / COMMIT (ms) |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 67,35 | 475,12 | 0,47 / 3,62 / 1,01 | 1,01 / 21,43 / 1,72 |
| Candidate | 78,23 | 409,07 | 0,40 / 2,62 / 0,88 | 0,74 / 27,45 / 1,22 |

## Ana ölçümün ek yükü

Onay kalibrasyonunda her veritabanında ve her ikiz kolunda saf okuma/1, saf ekleme/4, saf güncelleme/8, karma/4 ve yoğun okuma/4 karşılaştırılır. Veri tabanı × kol × iş yükü × eşzamanlılık uzayının tamamı taranmadı. Eşleştirilmiş yalın–hafif blokta istemci başına 240 çağrı, hafif–teşhis blokta saf yük için 4, karma ve yoğun okuma için 20 çağrı çalıştırıldı. Her kip karşılaştırması iki kez yapıldı ve ikinci tekrarın sırası ters çevrildi. Tablodaki fark `100 × (hafif duvar süresi / yalın duvar süresi − 1)` oranının medyanıdır. Hedef her hücrede ≤ +%5. İki tekrar ile negatif farklar veya kollar arası farklar ek yükün kesin tahmini sayılamaz.

| Veri tabanı | Profil / istemci | Baseline farkı | Candidate farkı |
| --- | --- | ---: | ---: |
| DBPilot_Lab | Saf okuma / 1 | +%0,83 | +%6,22 |
| DBPilot_Lab | Saf ekleme / 4 | −%3,84 | +%9,01 |
| DBPilot_Lab | Saf güncelleme / 8 | +%2,80 | +%9,31 |
| DBPilot_Lab | Karma / 4 | +%47,51 | −%1,91 |
| DBPilot_Lab | Yoğun okuma / 4 | −%10,14 | −%3,13 |
| AdventureWorks2022 | Saf okuma / 1 | −%0,19 | +%3,19 |
| AdventureWorks2022 | Saf ekleme / 4 | +%17,87 | −%0,45 |
| AdventureWorks2022 | Saf güncelleme / 8 | +%2,45 | +%11,72 |
| AdventureWorks2022 | Karma / 4 | −%1,61 | −%7,38 |
| AdventureWorks2022 | Yoğun okuma / 4 | −%1,50 | −%1,28 |

**Hafif kip 20 kalibrasyon hücresinin 6’sında +%5 hedefini aştı.** Örneğin sentetik karma yükte Baseline +%47,51 ve Candidate −%1,91 gördü. Baseline’ın iki tekil farkı yaklaşık +%1 ile +%94, Candidate’ın farkları yaklaşık −%69 ile +%65 arasında değişti. AdventureWorks saf güncellemede Candidate’ın iki tekrarı da +%5’in üstündeydi. Dolayısıyla ölçümün iki kola her koşulda aynı oranda etki ettiğini varsaymak güvenli değil. Ayrıntılı kip 20 hücrenin tamamında daha uzun sürdü. Hafif kipe göre hücre medyanları **26,83×–277,41×** aralığındaydı. 277,41×, sekiz istemcili AdventureWorks saf güncelleme Baseline’ında ölçüldü. Teşhis bloklarının kısa olduğu ve oranların ayrı deneylerdeki ana aktarım hızlarını düzeltmek için kullanılamayacağı dikkate alınmalıdır. [Kalibrasyon kaydı](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/study.json)

| Bileşen | Onay kalibrasyonunda medyan | Ölçüm birimi veya sınırı |
| --- | ---: | --- |
| Bağlantı ve oturum ayarı, hafif kip | 10,94 ms | 336 işçi, zaman penceresi öncesi |
| İlk sahiplik denetimi, hafif kip | 1,11 ms | 336 işçi, aynı SQL grubundaki çağrı başı denetiminin maliyetinden ayrı |
| Başlangıç bariyerinde bekleme, hafif kip | 3,84 ms | 336 işçi, zaman penceresi öncesi |
| JSON hazırlama ve arabelleğe yazma, hafif kip | 18,00 µs | 2.752 çağrı örneği |
| Son arabellek boşaltma, hafif kip | 0,24 ms | 336 işçi, zaman penceresi sonrası |
| `BEGIN` / `ROLLBACK`, hafif kip | 0,21 / 0,91 ms | Yazma içeren 64 kolun çağrı medyanlarının medyanı |
| DMV ve ilk plan alımı, teşhis kipi | 461,42 ms | 40 teşhis kolunun çağrı medyanlarının medyanı |

Teşhis kipinde 168 plan dosyasında 368 önbellek planı gözlemi çözümlendi. Bir plan farklı işçi veya bloklarda tekrar görülebilir. [Çevrimdışı plan özeti](.dbpilot-stage5b/study-plans-derived.json) · [Doğrulanmış maliyet özeti](.dbpilot-stage5b/verified-summary.txt)

## A/A ve A/B sonuçları

### A/A kontrolleri

Onay koşularında 32 A/A bloğunda 92.160, 32 A/B bloğunda 76.800 ölçüm çağrısı tamamlandı. Bu sayılara ısınma ve kalibrasyon dahil edilmedi.

| Veri tabanı ve yük | Medyan % | Geometrik etki % [%95 aralık] | SS / ÇAA (yüzde puan) | Görünür kazanım / kayıp (8 blok) |
| --- | ---: | ---: | ---: | ---: |
| DBPilot_Lab yoğun okuma / 4 | +3,28 | +0,05 [−21,14, +26,84] | 37,56 / 33,56 | 4 / 3 |
| DBPilot_Lab karma / 8 | −0,73 | +7,10 [−9,78, +36,74] | 47,49 / 22,05 | 4 / 4 |
| AdventureWorks2022 yoğun okuma / 4 | +2,35 | +5,49 [+0,01, +12,55] | 10,05 / 8,15 | 2 / 0 |
| AdventureWorks2022 karma / 8 | −8,71 | −6,22 [−13,83, +3,46] | 14,23 / 12,33 | 2 / 5 |

Dört A/A serisinin tamamı belirsiz. İndeks ve veri yapısı eşitken 32 bloğun 12’si görünür kazanım, 12’si görünür kayıp sınırına ulaştı. Bu 24 tek-blok kararı, tek denemeli eşik etiketlerinin bu ortamda neden güvenilir olmadığını gösteriyor. 24/32 oranı yalnız bu dört kontrol koşulunun gözlemidir. Diğer koşullara veya bilgisayarlara yanlış etiket olasılığı olarak genellenemez. [Lab yoğun okuma](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/lab/aa-read90-4/series.json) · [Lab karma](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/lab/aa-mixed-8/series.json) · [AdventureWorks yoğun okuma](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/adventureworks/aa-read90-4/series.json) · [AdventureWorks karma](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/adventureworks/aa-mixed-8/series.json)

### A/B indeks deneyleri

| Aday ve iş yükü (4 istemci) | Aktarım medyanı % | Geometrik etki % [%95 aralık] | SS / ÇAA (yüzde puan) | `d_z` | p95 hız etkisi % [%95 aralık] | İndeks ms / KiB | Blok kararı |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `IX_Orders_CustomerId_OrderDate`, yoğun okuma | +61,86 | +51,39 [+1,42, +108,57] | 77,79 / 18,39 | 0,77 | −10,91 [−46,21, +25,70] | 88,61 / 1.032 | Belirsiz |
| `IX_S4B_Orders_Status_Date`, karma | +67,50 | +62,40 [+22,73, +107,33] | 63,55 / 106,47 | 1,20 | +59,70 [+26,19, +96,07] | 111,50 / 1.088 | Kazanım |
| `IX_AW2022_SalesOrderHeader_TerritoryID_OrderDate`, yoğun okuma | +44,64 | +47,07 [+42,56, +52,20] | 7,71 / 9,85 | 7,49 | +7,14 [+4,82, +9,58] | 153,69 / 952 | Kazanım |
| `IX_S4B_Header_Channel_Date`, karma | +50,47 | +49,73 [+44,07, +54,90] | 8,36 / 8,30 | 7,12 | +64,90 [+56,69, +75,66] | 53,83 / 864 | Kazanım |

Her aday tek başına Candidate’a eklendi. İlk ve üçüncü indeksler önceki DMV adaylarıyla aynı anahtar ve kapsama yapısını korur. Aday adları farklı olabilir. Tablodaki kazanım, o koşuldaki blok aralığının +%5 üstünde kaldığını ifade eder. Üç yerel kazanım ortak bir sunucudan gözlendi. A/A belirsizliği ve ek yükün koşula göre farklılaşması, yöntemin akademik kabulünü açık bırakıyor. [Lab karma A/B](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/lab/ab-secondary/series.json) · [AdventureWorks yoğun okuma A/B](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/adventureworks/ab-primary/series.json) · [AdventureWorks karma A/B](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/adventureworks/ab-secondary/series.json)

Kol başına blok medyanları, iyileşmenin işlem türlerine eşit dağılmadığını gösterdi. AdventureWorks karma koşulunda Candidate okuma medyanı 11,32 ms’den 7,45 ms’ye inerken güncelleme 0,90 ms’den 1,27 ms’ye yükseldi. Aynı koşulun faz CPU medyanı 5.641,5 ms’den 3.382,5 ms’ye indi. Kirli sayfa işaretleme medyanı 741,5’ten 882’ye çıktı. Lab yoğun okumada okuma medyanı 8,09 ms’den 4,96 ms’ye inerken ekleme 0,73 ms’den 0,81 ms’ye ve güncelleme 0,35 ms’den 0,50 ms’ye yükseldi. Bunlar kol medyanlarının betimsel karşılaştırmasıdır. Faz sayaçları tekil işlemlere atanmadı. [İşlem ve faz sayaçları](.dbpilot-stage5b/verified-summary.txt)

Önceki ana odak olan DBPilot_Lab dört istemci `90/5/5` koşulunda 5B medyan aktarım farkı +%61,86 oldu. Sekiz bloktan yedisi +%5'i geçti. Tek blok −%53,36, en yüksek blok +%231,66 verdi. Geometrik etki +%51,39 olmakla birlikte %95 aralık [+%1,42, +%108,57] olduğundan +%5 pratik kazanım sınırı doğrulanmadı. p95 gecikme hız oranı da [−%46,21, +%25,70] aralığıyla belirsiz kaldı. 4B’deki −%32,59 düşüş 5A ve 5B’de tekrarlanmadı. Protokoller, gözlem pencereleri ve gürültü düzeyleri farklı olduğu için üç aşamanın yüzdeleri ortak bir etki tahmini olarak birleştirilemez. [4B matrisi](.dbpilot-stage4b/6bd6d4d8eb594abe9217f40eaf8773ab/matrix.csv) · [5A doğrulaması](.dbpilot-stage5a/verification.json) · [5B odak A/B blokları](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/lab/ab-primary/series.json)

## Güvenlik, arşiv ve yeniden üretim

Restore öncesi isim, sahiplik, fiziksel dosya yolu ve açık oturumlar doğrulanır. Yalnız `COPY_ONLY, CHECKSUM` yedeği ve doğrulanmış ikiz kimliği kabul edilir. Bir adayın ardından bir sonraki aday için ikizler tekrar geri yüklenir. Kaynak veri özetleri, indeksler, kolonlar, ilişkiler ve ilgili ayarlar karşılaştırılır. Bu karşılaştırma fiziksel sayfa yerleşimi, plan önbelleği, günlük veya istatistik histogramlarının aynı olduğunu garanti etmez. Kaynaklar iyileştirme DDL’sine hedef edilmez. Kaynaklar dışında deney yazmaları ve canlı hata yoklamaları 5B ikizleriyle sınırlıdır.

Onay koşusu **10 Aralık 2026 22:21:13–22:43:32** arasında sürdü. İki kaynağın başlangıç ve bitiş özetleri eşleşti. A/A ve A/B tamamlanmış serilerinin başlangıç ve bitiş ikiz özetleri de eşleşti. Başlatıcı panel toplayıcılarını eski durumuna döndürdü. Canlı hata deneyleri 5B Lab Baseline’da yapıldı. Hatalı sahiplik işareti `51051` ile engellendi. Sorgu zaman aşımı `HYT00` yaklaşık 1.058 ms, kilit zaman aşımı `1222` yaklaşık 393 ms sonra gözlendi. İki oturumlu deadlock’da bir oturum `1205` ile geri alındı. Yoklamaların ardından başlangıç ve bitiş verisi eşleşti. [Onay koşusu](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/study.json) · [Canlı hata yoklamaları](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/live-faults.json) · [Toplayıcı dönüş kaydı](.dbpilot-experiments/panel-8829a189a4f84d3e8ffca8fe9383289f.json)

**42 ikiz motoru testi ve 12 hafıza testi geçti.** Bağlantı kopması, eksik sayaç, ham kayıt yazma hatası, deney sırasında kesilme ve yanlış başlangıç/bitiş özeti kontrollü testlerle enjekte edildi. Kısmi kayıtların korunması ve geçersiz koşunun aktarım hızı üretmemesi doğrulandı. Disk doldurma, sunucu kapatma ve işletim sisteminden zorla süreç sonlandırma denenmedi. Zorla sonlandırmadan sonra arabellekteki son kayıtların kalıcılığı bu aşamada doğrulanmadı. [İkiz testleri](lab/twin_engine/tests/test_scientific.py) · [Hafıza testleri](lab/experience_memory/tests/test_memory.py)

SQLite arşivi `s5b-phase-mixed-rollback-v1` ve `s5b-phase-commit-pilot-v1` kimliklerini kullanır. Ayrı protokol veya koşullar birleştirilmez. Aynı koşuldaki bloklar ayrı `experiment_id` taşır. A/A, kalibrasyon, ön kayıt ve blok düzeyi kararlar araştırma kanıtı olarak tutulur. 5B A/B ile COMMIT satırları sorgulanabilir ve gerçekleşen metrikleri içerir. Bunlardan eğitim etiketi veya dışa aktarım satırı üretilmez. `s5b-practical-5pct-v1` blok aralığı politikasını kaydeder. Eski `v1-5pct` metrik etiketleme politikası kendi protokollerinde çalışmaya devam eder. Bu ekleme SQLite şema değişikliği gerektirmedi. [SQLite aktarımı](lab/experience_memory/dbpilot_memory/scientific.py) · [Yeniden üretim kılavuzu](STAGE_5B_REPRODUCTION.md)

İlk aktarım 32 A/B bloku ve bir COMMIT pilotu ekledi. Dört geri alma koşulu ve bir COMMIT koşulu oluşturuldu. İkinci aktarım 58 denemeyi okuyup sıfır yeni satır ekledi. Eski 25 deneme ile bağlantılı kayıtların ve 1.823 etiketin içeriği özetle karşılaştırıldı. SQLite bütünlük ve yabancı anahtar kontrolleri geçti. Önceki 31 dosya, 46 pilot dosyası ve 1.612 onay dosyasının SHA-256 değerleri doğrulandı. [İlk aktarım](.dbpilot-stage5b/archive-pass-1.txt) · [Yeniden aktarım](.dbpilot-stage5b/archive-pass-2.txt) · [Bütünlük özeti](.dbpilot-stage5b/verified-summary.txt)

Deney ortamı Windows 11, 8 SQL zamanlayıcısı, yaklaşık 15,75 GiB görünen fiziksel bellek, SQL Server Express `16.0.1000.6`, Python `3.14.2`, pyodbc `5.5.0` ve ODBC `17.10.0006` idi. Git `HEAD` değeri `ebe08a036bd1d737835ca24b0225c2228adfcee4` ve çalışma ağacı değişiklik içeriyordu. Pilot için kaynak dosya özetleri, onay koşusu için bunlara ek olarak çalışan kaynakların ZIP kopyası saklandı. Çevrimdışı plan özeti modülü çalıştırıcı kaynak paketinden sonra eklendi. Ölçüm kanıtı bu bilgisayarda üretildi. İkinci bilgisayar için kılavuz hazırlandı. [Ölçüm ortamı](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/study.json) · [Onay çalışmasının kaynak paketi](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/protocol-source.zip)

## Açık problemler

- Kısa ve kapalı döngülü yerel iş yükünde Windows zamanlayıcısı, SQL Server planı, işlem geçmişi, sıcak sayfalar ve dosya yerleşimi görülen farka katkı yapabilir. Sabit 24 çağrılık ısınma her istemcinin tüm sorgu türlerini gördüğünü veya kararlı çalışma hızına ulaştığını garanti etmez. Her sorguya asgari ısınma, daha uzun sabit ölçüm pencereleri, farklı gün ve saatler, fiziksel kopya rollerinin değiştirilmesi ve ayrı makine tekrarları bu etkilerin ayrıştırılmasını sağlar. Örnek büyüklüğü yeni onay çalışmasından önce ayrı A/A gürültü pilotuna göre belirlenmeli.
- Yalın referans da doğrulama, SQL sonucu okuma, hash ve geri alma maliyeti taşır. Yalın–hafif farkı yalnız ilave ölçüm araçlarının etkisidir. Günlüğün seçili çağrılarda örneklenmesi veya ham verinin ikili biçimde yazılması maliyeti azaltabilir. Veri kaybı, kuyruk basıncı ve hata sonrası okunabilirlik için aynı kalibrasyon yeniden yapılmalı.
- Blok bootstrap’ı çağrı içi korelasyonu bağımsız örnek gibi saymadan etkileri karşılaştırmayı sağladı. Sekiz blokta yeniden örneklemenin kuyrukları kaba, aynı makine içindeki blokların seri bağımsızlığı ise belirsizdir. Önceden belirlenmiş grup düzeyinde blokları farklı günlere ve konaklara dağıtmak, yeterli tekrar sağlandığında hiyerarşik bootstrap veya uygun eşdeğerlik testi uygulamak ve birden çok adayı inceleyen çıkarımın kapsamını önceden belirlemek gerekir.
- Bu veri, birbirine yakın dört indeks ve iki kaynak ailesiyle sınırlıdır. Sonuç, ölçüm modunun maliyeti, yanlış eşik etiketleri ve karar belirsizliğiyle birlikte değerlendirilmelidir. Aynı indeks ve kaynak ailesindeki tekrarlar gelecekte aynı bölmede tutulmalı. Sonuç süreleri, deney sonrası CPU/G/Ç, indeks oluşturma maliyeti ve etiketler girdi değişkeni olamaz. Aile sayısı artmadan sınıf dengesizliği, çapraz doğrulama ve aşırı öğrenme güvenilir biçimde değerlendirilemez.

## Teknik ve akademik kabul

| Kabul alanı | Durum |
| --- | --- |
| Ölçüm mimarisi, güvenlik, geri yükleme ve SQLite arşivleme | Bu laboratuvarda doğrulandı |
| Ön kayıt, A/A ve A/B ham kayıtları, blok düzeyinde belirsizlik | Bu laboratuvarda doğrulandı |
| Hafif ölçümün her hücrede ≤ %5 medyan ek yükü | Karşılanmadı, 6/20 hücre sınırı aştı |
| A/A pratik eşdeğerliği ve ölçüm gürültüsünün kontrolü | Karşılanmadı, 4/4 seri belirsiz |
| Kalıcı yazma performansının çıkarımı | Veri bütünlüğü doğrulandı, tek blokluk pilot performans çıkarımı için yetersiz |
| Bağımsız bilgisayarda yeniden üretim ve eğitim hazırlığı | Açık |
