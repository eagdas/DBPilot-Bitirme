# DBPilot Aşama 5B.2 — Fiziksel İkiz Yanlılığı ve Alternatif Deney Protokolü

**Onay deneyi tamamlandı. Tek fiziksel hedef için akademik kabul karşılanmadı.** Tek hedefin ±%5 pratik eşdeğerliği veya iki ikize göre daha küçük blok düzeyi A/A farkı iki veritabanında da doğrulanmadı. Onay, önceden belirlenen 16 dakikalık sınır içinde 12 dakikada tamamlandı. Planlanan bloklar bittikten sonra deney tekrarlanmadı.

## Araştırma sorusu

5B’de dört A/A serisinin hiçbiri ±%5 pratik eşdeğerliği doğrulamadı. 5B.1’de sentetik yoğun okumada mantıksal rol takasından sonra b/a etkisi −%0,62’ye yaklaşırken sabit fiziksel B/A etkisi −%16,18 oldu. Bu ayrışma, rol isimlerinin kopyaya özgü farkı ortalamada gizleyebildiğini gösterdi. 5B.2, aynı dört kollu blok içinde iki fiziksel ikiz arasında geçmenin ve aynı fiziksel hedefte kalmanın A/A farkını ne kadar değiştirdiğini ölçer. [Aşama 5B](STAGE_5B_REPORT.md) · [Aşama 5B.1](STAGE_5B1_REPORT.md)

## Protokol ve güvenlik

Her blokta dört istemcili `90/5/5` okuma/ekleme/güncelleme yükü çalıştı. İki ikiz yöntemi A→B veya B→A, tek hedef yöntemi A→A veya B→B kullandı. İki yöntemin aynı blokta dört kolu art arda yürütüldü. Fiziksel ikiz başlangıcı, tek hedefin kimliği ve önce çalıştırılan yöntem dörder blokluk gruplarda dengelendi. Sekiz blokta üç faktörün bütün kombinasyonları görüldü. Bir bloktaki dört kol aynı sorgu tarifini, parametreleri, işlem sırasını, ısınmayı ve SQL etiketini kullandı. Her etkin sorgu şablonu her istemcide 24 çağrı ile ısıtıldı. Pencere başlamadan yeni doğrulanmış SQL oturumları açıldı. Okunan sonuçlar ve değişen satır sayıları her çağrıda doğrulandı. Yazma işlemleri geri alındı.

Oturum doğrulaması, SQL grubu içindeki hedef ve sahiplik koruması, son işçinin bitişinden sonra yazılan 38 baytlık ikili günlük ve kısmi kanıt davranışı 5B.1 yürütücüsünden devralındı. Yazma kapsamı `DBPilot_5B2_Lab_A/B` ve `DBPilot_5B2_AW_A/B` ikizleriyle sınırlıydı. Kopyalar aynı `COPY_ONLY, CHECKSUM` yedekten oluşturuldu. Kaynak, A ve B için satır sayısı, sıralı veri özeti, şema, ayarlar ve indeks tanımı başlangıçta ve profil bitiminde karşılaştırıldı. Ana kıyaslama sırasında fiziksel geri yükleme yapılmadı. Ölçüm öncesi SQL tampon sayfası sayısı kaydedildi. Tek hedef, yeniden açılmış bağlantılar arasında aynı veritabanı ve aynı MDF/LDF yollarını kullandı. [Çapraz deney yürütücüsü](lab/twin_engine/dbpilot_twin/scientific/crossover.py) · [Ölçüm ve sahiplik kontrolleri](lab/twin_engine/dbpilot_twin/scientific/runner.py)

| Araştırılan etken | Deneyde nasıl ele alındı |
| --- | --- |
| Fiziksel kimlik | İki ikiz için ayrıca sabit `B/A` oranı, her iki yöntem için `ikinci/ilk` oranı raporlandı. Tek hedef A ve B arasında blok düzeyinde dengelendi. |
| Başlangıç sırası | Fiziksel sıra ve hangi yöntemin önce çalıştığı bağımsız olarak dengelendi. Blok içi istemci çağrıları eşleşirken sistemin eşzamanlı yürütme sırası serbestti. |
| Geri yükleme | Ayrı tanıda birinci kollar aynı yedekten başlatıldı. İkinci kolda geri yüklemenin uygulandığı ve uygulanmadığı çiftler, aynı A ikizinde karşılaştırıldı. Dosya adı ve ölçüm sırası kayıt altına alındı. |
| Önbellek ve ısınma | Ayrı tanıda iki kol da aynı A ikizine ve aynı yedeğe döndürüldü. 24 ve 48 çağrı/şablon ısınması karşılaştırıldı. Geri yükleme öncesi ve ısınma öncesi tampon sayfaları ile ölçüm aralığındaki fiziksel okuma sayacı ayrı saklandı. |
| Dosya yerleşimi | Dosya kimliği, yol, SQL sayfa boyutu, büyüme ayarı, Windows birimi ve çalışma tablosunun SQL indeks yaprak istatistikleri öncesi ve sonrası kaydedildi. NTFS tahsis extenti, SSD denetleyici yerleşimi ve depolama gecikmesinin dolaysız izi ölçülmedi. |

Geri yükleme SQL Server yerel önbellek durumunu ve veritabanı yaşam döngüsünü birlikte etkileyebilir. Tanılarda sunucu genelindeki önbellek temizlenmedi. Taşıma katmanı, işletim sistemi önbelleği ve SSD önbelleği gözlem dışında kaldı. `LIMITED` indeks istatistikleri SQL sayfalarının düzeni hakkında bilgi verir. Bunlar disk üzerindeki fiziksel sektör adresi değildir. [SQL Server fiziksel indeks istatistikleri](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-db-index-physical-stats-transact-sql?view=sql-server-ver16) · [SQL Server tampon sayfaları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-views/sys-dm-os-buffer-descriptors-transact-sql?view=sql-server-ver16) · [SQL Server dosyaları ve dosya grupları](https://learn.microsoft.com/en-us/sql/relational-databases/databases/database-files-and-filegroups?view=sql-server-ver16)

## Ön kayıt ve karar ölçütü

Pilot başına sekiz dakika, veritabanı başına dört blok ve istemci başına 160 çağrı önceden sabitlendi. Pilot, onay kapsamını seçmek için kullanıldı ve onay etkisine katılmadı. Yürütücü, pilotun çağrı hızından yaklaşık 3,5 saniyelik kol hedefini, toplam blok süresinden ve hazırlık/doğrulama maliyetinden onay bütçesini hesapladı. Veritabanı başına en az sekiz blok planlandı ve bütçeye göre en fazla on altı blok seçilebildi. Pilot log oranı değişkenliğinden yaklaşık tekrar ihtiyacı `ceil((1,96 × s / hedef)²)` ile hesaplandı. Eşdeğerlik hedefi `log(1,05)`, yöntemler arası mutlak log farkı için planlama hassasiyeti 0,025’tir. Bu yaklaşım dört pilot blokla bir güç garantisi vermez. Doğrulama bütçesi 17 dakika üst sınırla kilitlendi. Bütçe dolduğunda yeni ölçüm çağrıları durur. Geri alma, kanıtı kapatma ve son veri kontrolü ek süre alabilir.

Birincil gürültü büyüklüğü, her yöntemde `abs(log(ikinci aktarım / ilk aktarım))` değeridir. Dört kollu bloktan `iki ikiz − tek hedef` farkı alınır. Pozitif ortalama fark, tek hedefte daha küçük gözlenen A/A ayrımına işaret eder. %95 aralık için aynı bloğun dört kolu birlikte 10.000 kez yeniden örneklenir. Log oranlarının standart sapması ayrıca raporlanır. Mutlak log farkı sistematik fiziksel kaymayı ve rastlantısal oynaklığı birlikte yansıtır. Tek hedefin kabulü için farkın %95 aralığı sıfırın üstünde, tek hedefin `ikinci/ilk` aktarım oranı için eşleştirilmiş %95 aralık tamamen `[0,95, 1,05]` içinde ve bütün onay kolları en az iki saniye olmalıdır. ±%5 eşdeğerlik sınırı korundu. Pilot ve tanı çiftlerinin sonuçları keşif amaçlıdır. [Blok düzeyinde etki ve güven aralıkları](https://www.cs.kent.ac.uk/pubs/2012/3233/content.pdf)

## Pilot ve kilitlenen onay planı

Pilot 11 Aralık 2026’da 00:04:41–00:09:10 arasında tamamlandı. İki yöntem, dört kollu sekiz eşleştirilmiş blokta toplam 20.480 ölçüm çağrısı çalıştırdı. Bu sayı ısınma ve tanı çağrılarını içermez. Hazırlık, doğrulama ve tanı süreleri plana dahil edildi. Yürütücü yaklaşık 12 dk 31 sn iş ve %25 süre payı öngördü. Onay bütçesini 30 saniyelik dilime yukarı yuvarlayıp 16 dakikaya kilitledi. [Pilot kanıtı](.dbpilot-stage5b2/pilot-01ed8bf11c9c4060b04f499d63abba00/study.json) · [Onay ön kaydı](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/preregistration.json)

| Veri tabanı | İki ikiz mutlak log farkı ortalaması | Tek hedef mutlak log farkı ortalaması | Pilotun yaklaşık blok ihtiyacı | Kilitlenen blok / çağrı-istemci |
| --- | ---: | ---: | ---: | ---: |
| DBPilot_Lab | 0,01933 | 0,03677 | 6 | 8 / 400 |
| AdventureWorks2022 | 0,16621 | 0,11003 | 35 | 16 / 200 |

Pilot iki veritabanında zıt yönler gösterdi. AdventureWorks’te yaklaşık tekrar ihtiyacı 16 blok üst sınırının üzerindeydi. Bu nedenle onay planı ±%5 eşdeğerlik sınırı değişmeden kaydedildi ve güven aralığı karar vermeye yetmezse sonuç belirsiz değerlendirildi.

## Onay sonuçları

Ana onayda 24 eşleştirilmiş blok, 96 ölçüm kolu ve 102.400 çağrı tamamlandı. Her iki veritabanında da bütün ana ölçüm kolları iki saniye alt sınırını geçti. Isınma ve ayrı tanılar bu sayıların dışındadır.

| Veri tabanı | İki ikiz ikinci/ilk % [%95 GA] | Tek hedef ikinci/ilk % [%95 GA] | Fiziksel B/A % [%95 GA] | Ölçüm kolu min–maks. |
| --- | ---: | ---: | ---: | ---: |
| DBPilot_Lab | −4,25 [−22,01, +14,96] | +6,40 [−10,71, +31,19] | −10,74 [−26,66, +4,27] | 3,13–6,95 sn |
| AdventureWorks2022 | −3,02 [−6,08, +0,19] | −2,24 [−7,79, +5,17] | +0,02 [−3,63, +3,54] | 2,13–4,67 sn |

| Veri tabanı | Ortalama mutlak log farkı, iki ikiz / tek hedef | Eşleştirilmiş azalma [%95 GA] | Log oranı standart sapması, iki ikiz / tek hedef |
| --- | ---: | ---: | ---: |
| DBPilot_Lab | 0,17296 / 0,19844 | −0,02548 [−0,22152, +0,17073] | 0,29463 / 0,30009 |
| AdventureWorks2022 | 0,05655 / 0,08757 | −0,03102 [−0,09626, +0,02245] | 0,06773 / 0,13750 |

DBPilot_Lab’da sabit fiziksel B/A farkı 5B.1’dekiyle aynı yöndeydi. Bu kez güven aralığı sıfırı da içerdi. Aynı fiziksel hedefte art arda çalışma, önceki koşuldan taşınan SQL ve istemci durumunu ortadan kaldırmadı. [Lab onay blokları](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/lab/main/summary.json)

AdventureWorks’te fiziksel kopyaların B/A güven aralığı ±%5 içinde kaldı. Kollar yürütme sırasına göre ikinci/ilk biçiminde karşılaştırıldığında iki yöntemin de aralığı eşdeğerlik sınırını aştı. İki veritabanında da eşleştirilmiş gürültü azalması aralığı sıfırı içerdi. Veriler, tek hedefin daha kararlı olduğuna karar vermek için yetersiz. [AdventureWorks onay blokları](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/adventureworks/main/summary.json)

Başlangıç sırasına göre ayrılan AdventureWorks iki-ikiz bloklarında, A önceyken ikinci/ilk geometrik fark −%3,00, B önceyken −%3,05 oldu. Fiziksel sıra tersine çevrilince ikinci kolun farkı benzer kaldı. Lab’da A önceyken −%14,54, B önceyken +%7,27 gözlendi. Alt gruplar Lab’da dörder, AdventureWorks’te sekizer bloktan oluştu ve betimsel olarak incelendi. Her yöntemin ortalama kayması çıkarıldığında log oranı standart sapmalarının eşleştirilmiş farkı için keşif aralıkları Lab’da [−0,283, +0,233] ve AdventureWorks’te [−0,153, +0,022] oldu. Rastlantısal oynaklıkta ayrı bir azalma da gösterilemedi. [Blok ve sıra özeti](.dbpilot-stage5b2/verified-summary.txt)

## Fiziksel dosya ve küçük tanılar

Lab ikizleri başlangıçta aynı NTFS biriminde ayrı dosya yollarına, aynı veri ve günlük boyutuna ve çalışma tablosunda aynı SQL indeks yaprağı düzenine sahipti. Her iki ikizde başlangıçta 156 yaprak sayfası ve %0,64 parçalanma görüldü. Profil sonunda B ikizinde 157 sayfa ve %1,27 parçalanma kaydedildi. Mantıksal satır, şema ve indeks özeti eşleşti. Son ölçümde A ikizi geri yükleme tanılarından geçmişti. Bu nedenle son A/B farkı, ölçüm sırasında fiziksel kopyalardan birinin neden daha hızlı veya daha yavaş olduğuna ilişkin bir neden kanıtı değildir. [Fiziksel ve mantıksal başlangıç/bitiş kayıtları](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/study.json)

Lab’da aynı hedefte ikinci kol öncesi geri yükleme uygulanmayan çiftlerin aktarım farkları +%9,29 ve −%6,32, ikinci kolu yeniden yüklenen çiftlerin farkları −%3,04 ve +%3,35 oldu. Isınmayı 24’ten 48 çağrıya çıkaran eşleşmeler +%3,38 ve +%2,62 verdi. İki çift her müdahalenin etkisini doğrulamak için yetersiz. Ayrıca bir geri yüklemesiz kolda arka arkaya iki tampon sayımı 64 ve 0 sayfa verdi. Anlık DMV sayımı, tek başına işletim sistemi veya diskin soğuk olduğunu kanıtlamaz. [Lab geri yükleme tanısı](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/lab/diagnostic/restore) · [Lab ısınma tanısı](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/lab/diagnostic/warmup)

AdventureWorks ikizleri aynı NTFS biriminde ayrı yollar ve eşit dosya boyutlarıyla başladı. Dosya kimliği, yol ve boyut değişmedi. Çalışma tablosundaki bir ikincil indeksin yaprak sayfası 102’den 150’ye çıktı ve her iki ikizde de %64 parçalanma ölçüldü. Bu değişim, mantıksal şema ve satır özetleri eşitken de fiziksel SQL sayfa düzeninin değişebildiğini gösteriyor. İşletim sistemindeki dosya extent’leri gözlenmedi. [Dosya ve yaprak sayısı kanıtı](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/study.json)

AdventureWorks’te öncesinde geri yükleme yapılmayan ikinci kolların farkları −%11,68 ve −%7,06, geri yüklenen ikinci kolların farkları +%3,21 ve −%2,49 oldu. Geri yükleme sonrası ısınma öncesi SQL tampon sayısı örneğin 12.545’ten 223’e düştü. Tanı kollarının ölçüm penceresinde fiziksel okuma sayacı sıfırdı ve ısınma bu pencerenin önündeydi. İki ayrı 24/48 ısınma eşleşmesinde fark −%2,76 ve +%60,42 idi. Gözlenen yönler tutarlı bir geri yükleme veya ek ısınma kazanımı belirlemeye yetmedi. [AdventureWorks geri yükleme tanısı](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/adventureworks/diagnostic/restore) · [AdventureWorks ısınma tanısı](.dbpilot-stage5b2/study-f5d12d0482414abebba5d712b65f0821/adventureworks/diagnostic/warmup)

## Bütünlük ve kabul durumu

Onay 11 Aralık 2026’da 00:09:22–00:21:22 arasında çalıştı. Her iki kaynak veritabanının bitiş özeti başlangıçla eşleşti. Dört deney ikizinin tamamı kendi kaynağıyla mantıksal olarak eşleşti. Panel toplayıcılarının koşu öncesi durumu geri yüklendi. 56 ikiz motoru ve 12 deneyim hafızası testi geçti. Pilot ve onaya ait 754 dosyanın, önceki 5B/5B.1’e ait 2.974 dosyanın ve SQLite’ta kayıtlı 431 farklı kanıt özeti girişinin hash değerleri doğrulandı. SQLite dosyasının SHA-256 değeri aynı kaldı ve 5B.2 eğitim protokolü oluşturulmadı. [Doğrulanmış sonuç ve arşiv özeti](.dbpilot-stage5b2/verified-summary.txt)

| Kabul alanı | Sonuç |
| --- | --- |
| Aynı fiziksel hedefte sıralı A/A ve iki ikizle blok düzeyinde karşılaştırma | Tamamlandı |
| Güvenlik, mantıksal veri eşitliği, regresyon ve kanıt bütünlüğü | Doğrulandı |
| Tek hedefte ±%5 pratik eşdeğerlik ve daha düşük A/A gürültüsü | Her iki veri tabanında belirsiz |
| Sapmanın depolama yerleşimi, önbellek veya zamanlayıcıya nedensel olarak atanması | Açık |
| Bağımsız bilgisayarda doğrulama | Paket yerelde doğrulandı, ikinci bilgisayarda henüz yürütülmedi |

## Yöntem sınırları

- Tek hedef yöntemi ana A/A karşılaştırmasında MDF/LDF değişimini kontrol ediyor. Birinci kolun tampon sayfaları, önceki işlemleri ve planı ikinci kolu etkileyebilir. Aynı dosya adında geri yükleme de NTFS tahsis yerleşiminin veya depolama önbelleğinin aynı kalmasını garanti etmez.
- Yöntemler yerel bir Express örneğinin zamanlayıcılarını, tampon havuzunu ve depolamasını paylaştı. SSD/NTFS yerleşiminin nedensel etkisi için işletim sistemi düzeyinde disk gözlemi gerekir. Başka makineler veya eşzamanlılık düzeyleri için bağımsız tekrar gerekir.
- Tanıda iki blok/koşul vardır. Geri yükleme veri dosyasını yeniden açmayı ve SQL tampon başlangıcını değiştirmeyi birlikte içerir. Isınma denemesi aynı dosya ve aynı yedekten başlayan kollarda ısınma uzunluğunu ayrı değiştirir. Kalan depolama ve zamanlayıcı etkilerini ayırmak için farklı zaman dilimleri, ikinci bilgisayar ve karşılaştırılabilir disk gözlemleri gerekir.
- Eşleştirilmiş bootstrap bir bloktaki dört kolu korur. Aynı oturum ve aynı bilgisayardaki bloklar ortak altyapıyı paylaşır. Güven aralıkları bu yerel koşula aittir. Eski A/A ve bu çalışmanın sonuçları tek bir örnekleme havuzunda birleştirilmedi.

## İkinci bilgisayarda doğrulama

Bağımsız paket 45 dosya içerir. Paket SHA-256 manifesti doğrulandı ve açılan paketteki 56 ikiz motoru testi bu bilgisayarda yeniden geçti. Yeni makine kendi pilotunu ve ön kaydını üretir. Kaynak verisi ve bağımsız koşu dosyaları her makinede ayrı doğrulanır. [Yeniden üretim paketi](.dbpilot-stage5b2/DBPilot-5B2-Yeniden-Uretim.zip) · [Paket SHA-256](.dbpilot-stage5b2/DBPilot-5B2-Yeniden-Uretim.sha256) · [Türkçe yeniden üretim kılavuzu](STAGE_5B2_REPRODUCTION.md)
