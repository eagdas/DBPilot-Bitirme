# DBPilot Aşama 5B.1 — Ölçüm Kararlılığı ve Akademik Doğrulama

**Akademik kabul karşılanmadı.** Dört yeni A/A serisinin tamamı belirsiz kaldı. Ön kayıtlı 27 dakikalık bütçede altı kalibrasyon hücresinden dördü tamamlandı ve yalnız biri kabul ölçütünü karşıladı. Bu sonuçla dört indeks adayının A/B doğrulaması açılmadı. Dört COMMIT bütünlük bloku ayrı bütçede tamamlandı.

## Kök neden incelemesi

Aşama 5B’de dört A/A serisinin hiçbirinde pratik eşdeğerlik gösterilemedi. Aynı veri ve indekslere sahip kopyalarda 32 bloğun 24’ü tek başına ±%5 sınırını aştı. Altı ek yük hücresinde ise iki blokluk medyan +%5’in üzerindeydi. Bu iki gözlem, kısa süreli doğal değişkenlik ile kayıt aracının maliyetinin tek bir duvar süresi farkından çıkarılamadığını gösterir. 5B.1, ikisini ayırmak için önce yalın kipte ayrı A/A pilotu, ardından aynı kopyada dört kayıt seçeneğinin dengeli pilotunu, son olarak bağımsız bir onay koşusunu kullanır. [5B raporu](STAGE_5B_REPORT.md) · [5B ham koşusu](.dbpilot-stage5b/study-d99f6321397e42339fe413330ee06de8/study.json)

| Etken | Ölçülen veya kaynakta doğrulanan mekanizma | 5B.1’de uygulanan kontrol |
| --- | --- | --- |
| Windows zamanlayıcısı ve istemci iş parçacıkları | Başlangıç bariyeri işçilere aynı anda çalışma hakkı verir. İşletim sistemi her işçinin gerçekten ne zaman CPU alacağını belirler. Python’da JSON oluşturma ve kayıt yazımı GIL ve disk üzerinden diğer işçilerle rekabet edebilir. | İşçi başlangıç zamanları, işçi CPU süresi ve ölçüm aralığındaki Windows toplam CPU doluluğu kaydedilir. İşçi başı ikili arabellek ortak yazma kilidi gerektirmez. |
| SQL Server kaynak paylaşımı | İki fiziksel veritabanı aynı Express örneğinin zamanlayıcılarını, tampon havuzunu ve depolamayı kullanır. Oturum toplam CPU/GÇ ve kilit bekleme süreleri, aynı iş yükünün farklı kaynak talebi gösterip göstermediğini incelemeye yarar. | Pencere başı/sonu oturum farkları, seri dışında örneklenen SQL zamanlayıcı kuyrukları ve tampon sayfaları saklanır. Faz sayaçları fiziksel disk yazma sayısı yerine kirli sayfa işaretleme sayacını içerir. |
| Plan önbelleği ve ısınma | 5B’de blok UUID’si iç sorgu metnindeki yoruma eklendi. Yorumu değiştiren her blok farklı metin oluşturdu. İlk 24 karışık çağrı bazı şablonları içermeyebiliyordu. | 5B.1’de SQL etiketi koşul boyunca sabit, ısınma her etkin şablon ve istemci için 24 çağrı. Isınmanın ilk ve son yarı gecikmeleri ve koşu sonu önbellek plan özetleri ayrı saklanır. |
| Kayıt yükü | 5B hafif kip her çağrıda Python nesnesini JSON’a çevirip arabelleğe yazıyordu. Erken biten işçi diğerleri hâlâ çalışırken arabelleğini de boşaltabiliyordu. | İkili kipte ölçüm içindeki işlem sabit boyutlu kaydı yazmakla sınırlı. Ertelenmiş kipte dosya yazımı son işçi ölçüm döngüsünü tamamladıktan sonra başlar. |

Bu gözlemler CPU zamanlayıcı gecikmesini veya CPU frekans değişimini tek başına ölçmez. Windows toplam CPU doluluğu `100 × (Δçekirdek + Δkullanıcı − Δboşta) / (Δçekirdek + Δkullanıcı)` ile hesaplanır ve SQL Server ile Python’u da içerir. Seri sonu SQL plan ve zamanlayıcı görüntüsü, pencere içindeki plan yeniden derlemelerinin ve beklemelerin tam zaman çizelgesini vermez. Ölçüm dışı tanılar çalışma yolunun yükünü artırmadan olası açıklamaları daraltır. [Windows CPU zaman sayaçları](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getsystemtimes) · [SQL Server zamanlayıcı sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-os-schedulers-transact-sql?view=sql-server-ver16) · [SQL Server önbellek plan sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16) · [Python iş parçacıkları ve GIL](https://docs.python.org/3.14/library/threading.html#gil-and-performance-considerations) · [Ölçümün gözlemci etkisi](https://sape.inf.usi.ch/publications/cu-cs-1042-08.html)

5B’nin kayıtlı A/A planlarında 192 işçi-blok ısınma planının 22’sinde ölçülen en az bir sorgu şablonu ısıtılmamıştı. Bu eksiklerin 20’si yoğun okuma koşullarındaydı. Yeni yalın pilotta kayıt serileştirmesi yapılmadığı halde fiziksel kopya log aktarım oranı standart sapmaları 0,082–0,321 arasındaydı. İki göstergenin birlikte görülmesi, eski gürültünün tümünü JSON’a bağlamayı desteklemez. Örneğin eski Lab 8 istemcili karma koşulunda CPU ve aktarım log oranlarının korelasyonu −0,95 iken dört istemcili yoğun okumada +0,71 idi. Bu korelasyonlar her biri sekiz eşleştirilmiş bloktan gelir ve CPU’nun nedensel etkisini ölçmez. [Eski ham kayıt analizi ve pilot özeti](.dbpilot-stage5b1/pilot-analysis.txt)

### Önceki altı sapma

| 5B hücresi | İki eşleşmenin ek yükü | Yalın süreler (sn) | Gözlenen ayrım |
| --- | ---: | ---: | --- |
| Lab saf okuma / 1 / Candidate | −%10,81, +%23,25 | 1,730 / 1,346 | Günlük örnek medyanları 40,5–41,0 µs iken fark işaret değiştirdi. |
| Lab saf ekleme / 4 / Candidate | +%9,01, +%9,01 | 1,825 / 1,800 | Bulgular iki sırada benzer. Kısa pencere, kayıt ve işlem maliyetini tek başına ayırmaya yetmiyor. |
| Lab saf güncelleme / 8 / Candidate | +%24,83, −%6,20 | 3,389 / 3,831 | Günlük örnek medyanları 44,5–47,0 µs iken duvar farkı yaklaşık 31 yüzde puan değişti. |
| Lab karma / 4 / Baseline | +%1,45, +%93,57 | 2,684 / 1,566 | Medyanı yükselten ikinci yalın kol çok daha kısa sürdü. |
| AdventureWorks saf ekleme / 4 / Baseline | +%41,98, −%6,24 | 1,467 / 2,360 | En büyük değişim yalın kolda, kayıt medyanları 10,8–13,5 µs. |
| AdventureWorks saf güncelleme / 8 / Candidate | +%9,65, +%13,78 | 1,024 / 1,068 | İki sırada da eşik aşıldı. Yaklaşık bir saniyelik pencereler ve iki tekrar nedeniyle belirsizlik yüksekti. |

## Mimari ve önceden belirlenen sınırlar

5B’nin güvenlik ve sorgu yürütme yolu kullanıldı. Yeni deneylerin dört ayrı ikizi DBPILOTLAB örneğindeki `DBPilot_5B1_Lab_A/B` ve `DBPilot_5B1_AW_A/B` adlarına sınırlandı. Kaynaklardan `COPY_ONLY, CHECKSUM` yedeği alındı. Oturum ve her iş ifadesi hedef veritabanı ile sahiplik işaretini kontrol etti. Pencere öncesi ve sonrası veri, şema ve indeks özetleri doğrulandı. Kaynaklara indeks uygulanmadı. [Güvenlik katmanı](lab/twin_engine/dbpilot_twin/safety.py) · [İkiz hazırlama ve doğrulama](lab/twin_engine/dbpilot_twin/twins.py)

| Kayıt seçeneği | Ölçüm sırasında yapılan işlem | Sınır ve hata davranışı |
| --- | --- | --- |
| Yalın referans | Sorgu doğrulaması ve sonuç özeti | Çağrı başı süre günlüğü tutulmaz. |
| 5B biçiminde JSONL | Her çağrının verisini ve zamanlarını serileştirip 64 KiB dosya arabelleğine yazma | Arabellek doldukça pencere içinde yazabilir. |
| Parçalı ikili | Her çağrı için 38 baytlık ikili kayıt | İstemci başına 512 kayıt, yaklaşık 19 KiB; dolan parça pencere içinde yazılır. |
| Ertelenmiş ikili | Her çağrı için 38 baytlık kaydı önceden ayrılan arabelleğe yazma | 3.000 çağrı ve sekiz istemciyle ham arabellek üst sınırı 912.000 bayt. Normal istisnada eldeki kayıtlar yazılır. Zorla sonlandırma arabellekteki verileri kaybettirebilir. |

Kayıtlar işlem sırasını, sorgu tarifinin numarasını ve `BEGIN`, SQL, `ROLLBACK` veya `COMMIT` zamanlarını içerir. Dönen değer uygulama tarafından her çağrıda beklenen değerle karşılaştırılır. Doğrulanmış değerin özetini oluştururken önceden kodlanan ortak değer kullanılır. Böylece aynı çağrı için tekrar JSON oluşturulmaz. İkili günlükte değer, koşu planındaki sorgu tarifi ve doğrulama özetiyle izlenir. Yeni pilot, kayıt biçiminin maliyetini ayırmak için bütün kollarda aynı ısınmayı, güvenliği ve sonuç özeti yolunu kullanır. Eski 5B ve yeni pilot duvar süreleri farklı protokolleri içerir. [Kayıt biçimi](lab/twin_engine/dbpilot_twin/scientific/journal.py) · [Ölçüm yürütücüsü](lab/twin_engine/dbpilot_twin/scientific/runner.py)

Pilot ve onay dizinleri ayrıdır. Pilot bütçesi 12, onay bütçesi 27 dakika. Bütçe kontrolü yeni blok ve ölçüm çağrısı başlatmayı sınırlar. Çıkış, açık işlemin geri alınması, durum doğrulaması ve kanıt yazımı ek süre alabilir. ±%5 A/A sınırı ve +%5 kalibrasyon hedefi korundu. A/A’da fiziksel B/A, mantıksal b/a ve ikinci/ilk çalışma sırası için ayrı eşleştirilmiş %95 aralıklar hesaplanır. Üç aralığın da ±%5 içinde kalması gerekir. Bu kontrol rol takasının fiziksel kopya farkını görünmez kılmasını önler. Kalibrasyonda medyan ek yük ve geometrik oranın %95 aralığının üst sınırı +%5’i aşmamalı. Bu aralık koşulu, iki tekrarın yanlış güven vermesine karşı önceden kaydedilen ek kesinlik ölçütüdür.

Her A/A hücresinde dört blokluk yalın pilottan log oranlarının standart sapması `s` hesaplandı. Planlama, `(1,96 × s / log(1,05))²` değerini dördün katına yukarı yuvarlayıp 8–12 blokla sınırladı. Bu bir aralık genişliği yaklaşımıdır. Dört gözlemden güvenilir bir güç garantisi çıkarılamaz. Ölçüm çağrı sayıları pilot hızına göre yaklaşık 6 saniyeyi hedefledi ve istemci başına 3.000 ile sınırlandı. Kabul için her onay kolunun gerçek penceresi en az 4 saniye olmalı. Fiziksel başlangıç sırası ve mantıksal roller dörder blokta dengelendi. Pilot ve onay tohumları ayrıdır. İki kısa zaman dilimi farklı gün veya bilgisayar tekrarını temsil etmez. Eşleştirilmiş %95 bootstrap aralığı çağrılardan değil bloklardan oluşur. [Deney politikası ve yürütücü](lab/twin_engine/dbpilot_twin/scientific/stability.py) · [Performans ölçümlerinde tekrar tasarımı](https://kar.kent.ac.uk/33611/)

## Ayrı pilotun sonuçları

Pilot iki veri tabanında 16 yalın A/A çifti ve sekiz dört kollu kayıt karşılaştırması tamamladı. Ertelenmiş ikili kayıt, günlük hazırlama ve yazma çağrısı medyanını Lab’da 21,10 µs’den 4,50 µs’ye, AdventureWorks’te 25,25 µs’den 5,50 µs’ye düşürdü. Aynı sayıda çağrı için ham dosya boyutu 514.533 ve 529.219 bayttan her iki veri tabanında 145.920 bayta düştü. Bu bileşen farkı toplam duvar süresi farkından daha tutarlıydı. Ertelenmiş kipin yalın referansa göre dört eşleşmesinde Lab’da −%2,45 ile +%39,44, AdventureWorks’te −%4,35 ile +%4,99 görüldü. Pilot, kabul ölçütü olarak kullanılmadı. 240 çağrılık pilotta parçalı kipin 512 kayıt sınırı dolmadığı için pencere içinde parça yazmanın maliyeti ayrı bileşen yoklamasında incelendi. [Pilot dosyaları](.dbpilot-stage5b1/pilot-faa45d73eca74886939f6238c86721a7/study.json) · [Pilot özeti](.dbpilot-stage5b1/pilot-analysis.txt)

| A/A koşulu | Pilot log-oran SS | Yaklaşık gereken blok | Onay blokları | Çağrı / istemci |
| --- | ---: | ---: | ---: | ---: |
| Lab yoğun okuma / 4 | 0,321 | 167 | 12 | 740 |
| Lab karma / 8 | 0,131 | 28 | 12 | 520 |
| AdventureWorks yoğun okuma / 4 | 0,171 | 48 | 12 | 480 |
| AdventureWorks karma / 8 | 0,082 | 11 | 12 | 480 |

İlk üç koşulda pilotun gerektirdiği yaklaşık blok sayısı bütçeyi aşıyordu. Bu koşullar için onay deneyi yine yürütüldü ve geniş aralıkların belirsiz sayılacağı önceden kaydedildi. [Onay ön kaydı](.dbpilot-stage5b1/study-1fe3c003592941e49a079826f8fd7f68/preregistration.json)

## Onay A/A ve kalibrasyon

Dört A/A serisinde 48 eşleştirilmiş blok ve 309.120 ölçüm çağrısı tamamlandı. Altı planlı kalibrasyon hücresinin dördünde 32 eşleştirilmiş blok ve 224.320 çağrı tamamlandı. Sayılara ısınma ve bütçe bitişinde duran AdventureWorks blokları dahil edilmedi. Tablodaki etkiler geometrik aktarım oranının yüzdesi ve eşleştirilmiş %95 güven aralığıdır. [Onay kaydı](.dbpilot-stage5b1/study-1fe3c003592941e49a079826f8fd7f68/study.json) · [Doğrulanmış analiz](.dbpilot-stage5b1/final-analysis.txt)

| A/A koşulu | Fiziksel B/A % [%95 GA] | Mantıksal b/a % [%95 GA] | İkinci/ilk % [%95 GA] | Kol süresi min–maks. |
| --- | ---: | ---: | ---: | ---: |
| Lab yoğun okuma / 4 | −16,18 [−28,33, −2,86] | −0,62 [−16,94, +19,12] | −3,08 [−18,12, +17,53] | 5,82–11,69 sn |
| Lab karma / 8 | +3,52 [−0,54, +8,48] | +1,48 [−2,61, +6,92] | +1,65 [−2,53, +6,96] | 5,64–7,87 sn |
| AdventureWorks yoğun okuma / 4 | −3,60 [−20,15, +15,61] | +5,46 [−13,34, +25,29] | +16,95 [−0,77, +37,29] | 5,28–10,57 sn |
| AdventureWorks karma / 8 | −1,35 [−11,96, +11,06] | −3,47 [−13,72, +8,23] | +0,15 [−10,40, +12,49] | 5,49–9,75 sn |

Sentetik yoğun okumada fiziksel B/A tahmini −%16,18, %95 aralığı [−%28,33, −%2,86] oldu. Fiziksel fark ilk dört blokta −%15,48, sonraki sekiz blokta −%16,53’tü. Etiketler rol değiştirince mantıksal b/a tahmini −%0,62’ye yaklaştı ve aralığı geniş kaldı. Yalnız mantıksal etiketlere bakmak iki kopya arasındaki sistematik görünümlü farkı gözden kaçırırdı. Bu bulgu kopya kimliğinin sonuçla ilişkisini gösterir. Belirli bir dosya, plan veya zamanlayıcıyı neden olarak teşhis etmez. [Lab yoğun okuma blokları](.dbpilot-stage5b1/study-1fe3c003592941e49a079826f8fd7f68/lab/read90-4/series.json)

İşçi açılışındaki zaman farkı dört seride medyan 0,10–0,23 ms, toplam Windows CPU doluluğu %20,85–%51,06 aralığındaydı. İlk ve ikinci kol arasındaki CPU doluluk farkı ile aktarım log oranının örneklem korelasyonu Lab yoğun okumada +0,95, Lab karma yükte +0,10 oldu. CPU doluluğu tamamlanan işin sonucu da olabildiği için bu ölçüm doğrudan zamanlama yanlılığı tahmini değildir. Her etkin şablon 24 kez ısıtıldı. Yine de 2.304 işçi-şablon örneğinin 1.067’sinde ısınmanın ikinci ve ilk yarı medyanı %20’den fazla farklıydı. Isınmada kapsama sağlandı, kararlı duruma ulaşma kanıtı açık kaldı. [Ölçüm karşılaştırmaları](.dbpilot-stage5b1/final-analysis.txt)

| Kalibrasyon hücresi | 5B medyanı | 5B.1 medyanı | 5B.1 geometrik etki için %95 GA | Karar |
| --- | ---: | ---: | ---: | --- |
| Lab saf okuma / 1 / Candidate | +%6,22 | +%0,72 | [−%5,53, +%2,83] | Geçti |
| Lab saf ekleme / 4 / Candidate | +%9,01 | +%3,76 | [−%0,29, +%8,34] | Belirsiz, üst sınır yüksek |
| Lab saf güncelleme / 8 / Candidate | +%9,31 | +%5,43 | [−%2,09, +%11,05] | Medyan ve üst sınır yüksek |
| Lab karma / 4 / Baseline | +%47,51 | +%19,67 | [+%10,24, +%54,42] | Medyan ve üst sınır yüksek |
| AdventureWorks saf ekleme / 4 / Baseline | +%17,87 | Kısmi | — | Dört çift tamamlandı, beşinci blok bütçede durdu |
| AdventureWorks saf güncelleme / 8 / Candidate | +%11,72 | — | — | Planlama pilotu var, onay koşusu açılmadı |

Sentetik karma yükün altıncı kalibrasyon bloğunda ikili kip 10,67 sn, yalın kip 5,77 sn sürdü. İki kolda da fiziksel okuma sayacı sıfırdı ve toplam oturum CPU’su 16,50 ve 16,65 sn ile benzerdi. Yalın koldan ikili kola toplam oturum beklemesi 1,30 sn’den 7,19 sn’ye, kilit beklemesi 0,26 sn’den 2,35 sn’ye çıktı. Windows CPU doluluğu aynı sırayla %34,9’dan %23,7’ye düştü. Benzer iş miktarı ve farklı beklemeler, bu bloktaki duvar süresi farkının yalnız günlük yazım maliyetiyle açıklanamayacağını gösteriyor. Eşzamanlı çağrıların zamanlaması ve SQL beklemeleri birbiriyle ilişkili olduğundan veriler kilitlerin veya işletim sistemi zamanlamasının tek başına nedensel etkisini izole etmiyor. [Karma yük, blok 6](.dbpilot-stage5b1/study-1fe3c003592941e49a079826f8fd7f68/lab/cal-mixed-4-0/06/block.json)

Onay, 10 Aralık 2026 saat 23:18:01’de başladı ve 23:45:02’de kapandı. AdventureWorks ekleme kalibrasyonunun beşinci ikili kolunda bir istemci ön kayıtlı süre sınırına ulaştı. Diğer istemciler bitiş bariyerinden çıkarıldı ve ham kayıtlar korundu. Üst özet ilk işçideki `BrokenBarrierError` kaydını gösterdi. Asıl `TimeoutError` blok kanıtından doğrulandı ve yeni yürütme kodunda raporun asıl nedeni göstermesi düzeltildi. Önceki tahmin, toplam süreye tam veri-şema kontrolleri ve yavaş kollardaki uzama için yeterli pay ayırmamıştı. Onay bütçesi uzatılmadı. [Bütçe nedeniyle duran blok](.dbpilot-stage5b1/study-1fe3c003592941e49a079826f8fd7f68/adventureworks/cal-insert-4-0/05/block.json)

## Bağımsız kayıt ve önbellek tanıları

- Pencerede parça yazmanın etkisini izole etmek için SQL bağlantısı olmadan her kolda sekiz işçi ve işçi başına 1.100 kayıtla altı sıralı karşılaştırma çalıştırıldı. Medyan kayıt döngüsü süresi JSONL’de 29,76 ms, parçalı ikili kipte 3,40 ms, ertelenmiş ikili kipte 2,60 ms oldu. Çıktı boyutu JSONL’de kol başına 1.407.920 bayt, ikili kiplerde 334.400 bayttı. Bu ölçüm yazılım bileşeninin maliyetini gösterir. SQL iş yükü aktarım farkı olarak kullanılmadı. [Kayıt bileşeni kanıtı](.dbpilot-stage5b1/journal-probe-661010e695cd4631ba70862f6d3f24a9/result.json)
- İlk pilot ve onay sürümündeki DMV sorgusu etiketi metnin başında arıyordu ve seri sonu plan satırları boş kaldı. Ayrı tanıda sorgu tam metinde etiketi arayacak biçimde düzeltildi. AdventureWorks’te aynı etikette plan gruplarındaki yürütme sayaçlarının toplamı 495’ten 650’ye çıktı. Yeni etikette ayrı sayaç grupları görüldü. Aynı etiket altında gözlenen grup sayısı altıdan ona değişti. Lab’da düzeltilmiş sorgu yine plan satırı döndürmedi. Bu yüzden Lab için plan tekrar kullanım oranı hesaplanamadı. Bulgular AdventureWorks’te bazı önbellek kayıtlarının tekrar kullanımıyla uyumludur. Plan değişiminin A/A farkına katkısı bu tanıyla nicel olarak ayrıştırılamadı. [Plan önbelleği ve kaynak özeti tanısı](.dbpilot-stage5b1/diagnostic-a3e545ea4f674fbf91239d6c5e571f5a/diagnostic.json)

## COMMIT doğrulaması ve güvenlik

COMMIT’in dört planlı bütünlük bloku, onay bütçesi dolduktan sonra 4 dakikalık bağımsız bütçede yürütüldü. Dört istemciyle iki A→B ve iki B→A sırası uygulandı. Her kolda 32 işlem, 256 yeni sipariş ve 64 mevcut siparişte dört tarih güncellemesi tamamlandı. Dört blokta da 60.256 son sipariş, indeks farkı dışında kopyalar arası eşit veri, beklenen anahtarlar ve tarihler, yabancı anahtar denetimi ve her blok sonunda kaynağa eşdeğer sıfırlama doğrulandı. `BEGIN`, sorgu ve `COMMIT` ayrı kaydedildi. Tek bloktaki kısa ölçüm pencereleri ve dört tekrar, bu pilotun veri doğruluğu kanıtının ötesinde genellenebilir bir performans sonucu çıkarmasına yetmez. [COMMIT koşusu](.dbpilot-stage5b1/commit-38fddc3772584181871bea6453a5444e/study.json) · [Ham COMMIT ölçümleri](.dbpilot-stage5b1/final-analysis.txt)

| COMMIT bloku | Açılış sırası | Baseline işlem/sn | Candidate işlem/sn |
| --- | --- | ---: | ---: |
| 1 | A→B | 668,48 | 418,49 |
| 2 | B→A | 780,51 | 221,41 |
| 3 | A→B | 640,91 | 408,25 |
| 4 | B→A | 748,94 | 479,32 |

62 otomatik test geçti. Canlı güvenlik yoklamalarında yanlış sahiplik `51051`, sorgu zaman aşımı `HYT00`, kilit zaman aşımı `1222` ve gerçek deadlock `1205` gözlendi. Yoklama öncesi ve sonrası ikiz verileri eşleşti. Ayrı tanı iki kaynak veritabanını onay başındaki özetle karşılaştırdı. İkisi de eşleşti. Pilot, onay, COMMIT ve tanı dosyalarına ait 1.316 SHA-256 kaydı doğrulandı. Aşama 5B dosyalarının özetleri ve mevcut deneyim hafızası SQLite dosyasının SHA-256 değeri aynı kaldı. Yeni kayıtlar eğitim dışı yerel kanıt olarak tutuldu. [Güvenlik yoklamaları](.dbpilot-stage5b1/diagnostic-a3e545ea4f674fbf91239d6c5e571f5a/live-faults.json) · [Yeni otomatik testler](lab/twin_engine/tests/test_stability.py)

## Yöntem sınırları ve açık problemler

- Tek bilgisayar ve aynı Express örneği, fiziksel kopya etkisi ile kaynak paylaşımını tam ayrıştırmaz. Daha geniş bir A/A pilotu ayrı günlerde ve ayrılmış bir laboratuvar makinesinde yapılabilir. Fiziksel dosya yerleşimi, güç planı ve ortam iş yükü kaydedilerek yeni onay bütçesi veriye bakmadan sabitlenmelidir.
- Windows toplam CPU oranı ve seri sonu SQL DMV görüntüsü, ölçüm penceresi boyunca oluşan bireysel zamanlayıcı beklemelerini göstermez. Pencereyi kirletmeden işletim sistemi zamanlama olaylarını kaydeden ayrı bir tanı ve veritabanına özel kaynak ölçümü, kalan gürültünün ayrıştırılmasına yardımcı olabilir. Böyle bir tanının maliyeti ayrıca ölçülmelidir.
- Dört pilot bloktan bulunan yaklaşık tekrar sayısı kararsızdır. Eşleştirilmiş blokların aynı ortamı paylaşması da seri bağımsızlık varsayımını zayıflatır. Eşdeğerlik sınırı sabit tutularak ayrı zamansal kümeler toplanması ve yeterli küme sayısında hiyerarşik yeniden örnekleme yapılması daha güvenilir olur.
- Ertelenmiş ikili günlük için süreç zorla kapatıldığında RAM’deki kayıtlar kaybolabilir. Parçalı ikili kayıt, daha küçük kayıp penceresi karşılığında ölçüm sırasında dosyaya yazabilir. Kalıcılık öncelikli bir koşuda iki stratejinin I/O ve çökme davranışı ayrıca doğrulanmalıdır.
- Ertelenmiş yazımın kendisi aktarım süresi dışında kalsa da dosya yazımı, arabellek çözümü ve özet çıkarımı sonraki kolun CPU veya dosya önbelleği durumunu etkileyebilir. Dengeli sıra bu etkiyi izlemeye yardım eder. Sonraki protokolde kollar arasındaki dinlenme süresi de sabitlenip ayrı pilotta sınanabilir.
- Yeni bütçe hesaplarında yalnız zamanlanan pencere değil, eşzamanlılık ve veri tabanı başına pilotun bütün hazırlık ve doğrulama süresi dikkate alınmalı. Altı kalibrasyonu tamamlamak için koşullar önceden ayrılmış oturumlara dağıtılabilir. Yeni A/B açılmadan fiziksel kopya, sıra ve iki ölçüm kipinin kabul koşulları yeniden sınanmalı.

## Yeniden çalıştırma

Kurulum ve yerel örnek hazırlığı [5B yeniden üretim kılavuzundaki](STAGE_5B_REPRODUCTION.md) yolla yapılır. Pilotun yazdırdığı `study.json` yolu ikinci komuta verilmelidir. Onay koşusu pilotun manifestteki özetini denetler ve biçim, örnek sayısı, bütçe ve eşikler için kendi ön kaydını yazar.

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase stability-pilot
$pilot = (Resolve-Path '.dbpilot-stage5b1/pilot-DENEY_KIMLIGI/study.json').Path
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase stability-study -ScientificPilot $pilot
```

Koşu dizinlerindeki `protocol-source.zip`, `preregistration.json`, `study.json` ve `sha256.json` birlikte saklanır. Ham ikili kayıtların biçimi `journal.py` dosyasındaki küçük uçlu `<IHdddd` tanımıdır. A/B ve COMMIT koşullarının kanıtı, A/A ve kalibrasyon kayıtlarından ayrı dizinlerde tutulur.

Onay koşusunun yazdırdığı dosyayı `$study` değişkenine vererek önbellek tanısını aynı sonuçtan yeniden üretebilirsiniz. Onay bütçesi COMMIT doğrulamasına ulaşmadan biterse, `stability-commit` kipi yalnız önceden planlanan dört bloktan eksik kalanları 4 dakikalık bağımsız bütünlük bütçesinde yürütür. Ana onay koşusunun örnek sayısı, süre sınırı veya sonucu bu çalışmayla değişmez.

```powershell
$study = (Resolve-Path '.dbpilot-stage5b1/study-DENEY_KIMLIGI/study.json').Path
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase stability-diagnostic -ScientificPilot $study
# Yalnız kaynak onay koşusu bütçeden dolayı kesildiyse ve COMMIT blokları eksikse
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScientificPhase stability-commit -ScientificPilot $study
```
