# DBPilot Aşama 5B.4 — Kararlı Ölçüm Protokolü

**Sabit süre uygulaması doğrulandı. Akademik A/A eşdeğerliği iki koşulda da belirsiz kaldı.** Tek istemcide kayıt kalibrasyonu geçti. Dört istemcide kalibrasyonun üst sınırı %5’i aştı. Ön kayıtlı onay 15 dk 26 sn içinde kapandı. İndeks A/B kapısı açılmadı.

## Amaç ve önceki kanıt

5B.3’te tek istemcili uzun okuma A/A eşdeğerliğini ve ikili kayıt kalibrasyonunu sağladı. Dört istemcili okumada A/A aralığı −%3,18 ile +%1,18 arasındaydı, ancak kayıt ek yükünün güven aralığının üst sınırı +%15,76 oldu. Önceki A/B’de eşit sayıda çağrı aday kolunu bazen 0,2 saniyeden kısa bıraktı. Adaya özgü tam veri taraması iki kolun önbellek geçmişini de farklılaştırıyordu. 5B.4 aynı sorgunun iki istemci seviyesini inceler. [5B.3 raporu](STAGE_5B3_REPORT.md)

## Sabit süre protokolü

Her blok 5B.3’teki tek `siparis_okuma` şablonunu ve aynı müşteri, tarih aralığı ve bölgeyi kullanır. Her işçi aynı sonucu doğrular. Bütün işçiler ölçüme hazır olduğunda ortak bir monotonik başlangıç ve bitiş belirlenir. Süre dolduktan sonra yeni çağrı başlatılmaz. Pencere içinde sonuçlanan ve doğrulanan çağrılar aktarım hızı payına, planlanan süre paydasına girer. Pencereyi aşan son çağrı ayrı kaydedilir. Başlangıç gecikmesi ve son çağrının taşması 50 ms veya pencerenin %2’sinden büyük olan toleransı aşarsa blok kaydı korunur ve koşulun süre kapısı geçilemez. Bu yöntem, hızlı adayın aynı çağrı sayısını çok daha kısa bir süre içinde bitirmesinden kaynaklanan asimetriyi kaldırır. Eşit süre farklı toplam çağrı sayıları demektir. [Pencere yürütücüsü](lab/twin_engine/dbpilot_twin/scientific/runner.py)

Her kol yeni ve sahipliği doğrulanmış tek fiziksel B ikizine aynı sağlama toplamlı yedek geri yüklenerek başlar. `DBPilot_5B4_Lab_A` başlangıç ve bitiş eşdeğerliğine dâhil edilen ikinci kopyadır. Başlangıçta ve ölçüm bitiminde her iki durumda da bütün tabloların aynı kümelenmiş indeks üzerinden taraması yapılır. Satır, şema, indeks ve ayar özetleri doğrulanır. İndeksli durumda izin verilen tek fark `IX_Orders_CustomerId_OrderDate` indeksidir. Tarama ve istemci başına 48 doğrulanmış ısınma çağrısı her kolda aynıdır. Aday indeksin sayfaları ve sorgu planının hazırlığı yapısal olarak farklı olabilir. SQL Server’ın genel önbelleği temizlenmez.

Yalın ve ikili kayıt kollarının ikisi de sonuç doğrulaması, güvenlik kontrolü, pencere sınırı kontrolü ve aynı oturum düzeyi sayaçlarını kullanır. İkili kol sorgu süresini ölçer ve ham kaydı bellekten pencere sonrasında diske yazar. Ayrı kaydedilen zamanlar arasında geri yükleme, başlangıç ve bitiş veri taramaları, ölçüm kolunun uçtan uca süresi, ısınma çağrıları ve ham kayıt boşaltma süresi bulunur. Çağrı sonucu doğrulaması ölçüm içinde ve iki kolda ortaktır. Özel olarak açılıp kapatılan bir kalibrasyon faktörü değildir.

## Ön kayıt ve karar kuralları

Pilot, 4 ve 8 saniyelik pencerelerde 1 ve 4 istemciyle küçük bloklar çalıştırır. Pilot bloklarındaki oynaklık ve ölçüm dışı gerçek maliyet onay süresini ve tekrar sayısını seçmek için kullanılır. Pilot gözlemleri onay güven aralıklarına katılmaz. Onayda bir zaman diliminde art arda bloklar çalışır ve ikinci zaman diliminden önce 60 saniyelik sabit ara verilir. Kol sırası önceden belirlenir. Her eşleştirilmiş blok tek istatistiksel tekrardır. %95 aralıklar 10.000 blok bootstrap örneklemesinden hesaplanır.

- A/A kapısı için kayıtlı B/A aktarım oranının tamamı [0,95, 1,05] içinde olmalıdır.
- Kalibrasyonda aynı süre içindeki yalın aktarım hızının kayıtlı hıza oranı, eşit iş miktarı için süre ek yükünü tahmin eder. Blok yüzdelerinin medyanı ve geometrik oranın %95 üst sınırı en fazla +%5 olmalıdır.
- Tek istemcide iki kapı geçilirse, taze geri yüklemeli koşuda dört kol aynı pencereye girer. Temel ve indeksli durumlar kendi yalın ve kayıtlı kollarına sahiptir. İndeks etkisi iki kayıtlı kol arasında hesaplanır. Pencere ve kalibrasyon kapıları indeksli durumda tekrar aranır.
- Dört istemcili okuma aynı kapılarla incelenir. Kapsam salt okumadır. Sonuçlar eğitim etiketi olarak işaretlenmez. [Ön kayıt ve protokol kodu](lab/twin_engine/dbpilot_twin/scientific/fixed_window.py)

## Pilot sonucu ve onay bütçesi

11 Aralık 2026’daki pilotun 350 saniyelik ölçüm bütçesinde sekiz planlı bloktan yedisi tamamlandı. Dört istemcili 8 saniye hücresinin ikinci bloğunda iki kol tamamlandı. Yalın kola yeni pencere açmak bütçe denetiminde reddedildi. Ham dosyalar ve kısmi blok saklandı. Çalışma sonu bütünlük denetimi ve dosyaların kapatılmasıyla pilotun toplam duvar süresi 357,71 saniye oldu. Eksik blok yeniden başlatılmadı.

Tek istemcili 4 ve 8 saniye hücrelerinde A/A ve kalibrasyon log oranı standart sapmalarının büyüğü sırasıyla 0,0725 ve 0,0393 oldu. Dört istemcili kısa hücrede bu değer 0,1856 idi. Dört istemcili uzun hücrede tek tam blok kaldığından oynaklık tahmini yok. İki bloklu pilot istatistikleri pencere ve maliyet seçimi içindir.

Onaydan önce, bütçede duran pilotun hangi durumda kullanılabileceği açıkça kodlandı. Bu kural yalnız süre sınırına, eşleşen bütünlük özetlerine ve her koşulda yeterli tam blok bulunmasına izin verir. Eksik uzun hücre için 12 saniye, iki geçerli uzun bloğu bulunan tek istemcili hücre için 8 saniye kilitlendi. Tam doğrulama taramalarının tahmini kol maliyeti tek ve dört istemcide sırasıyla 8,34 ve 9,27 saniyeydi. İlk öngörüdeki 28 dakikalık tavan, bu maliyetlerle en küçük onay matrisine yetmedi. Onay bütçesi **1.912 saniye (31 dk 52 sn)** olarak sabitlendi ve blok sayısı iki koşulda da sekizde tutuldu. Dört istemcili kısa pilot oynaklığından çıkan 56 blokluk yaklaşık ihtiyaç bu bütçeyle karşılanmıyor. Ölçüm eşikleri aynı kaldı. [Pilot ve kısmi ham kanıt](.dbpilot-stage5b4/pilot-aa312e5c56e24e5a88bf2b5961878b85) · [Onay ön kaydı](.dbpilot-stage5b4/study-0c99d02ca1d34af5be7758b041571b43/preregistration.json)

## Onay sonuçları

Onay 11 Aralık 2026’da 16:50:00–17:05:26 arasında Türkiye saatiyle çalıştı. 16 blok, 48 kol ve pencere içinde tamamlanan 166.142 çağrı kaydedildi. A/A etki sütunu geometrik aktarım oranını, ek yük sütunu blok yüzdelerinin medyanını gösterir. Her iki güven aralığı geometrik blok oranına aittir.

| Koşul | Pencere ve tam blok | Pencere içi çağrı | A/A etki ve %95 GA | Kayıt ek yükü medyanı ve %95 GA | Karar |
| --- | ---: | ---: | ---: | ---: | --- |
| Tek istemci | 8 sn × 8 | 27.027 | −%2,54 [−%8,06, +%2,78] | −%0,22 [−%3,56, +%3,07] | Kalibrasyon geçti, A/A belirsiz |
| Dört istemci | 12 sn × 8 | 139.115 | +%2,81 [−%15,51, +%27,56] | +%3,02 [−%10,75, +%22,70] | Her iki kapı belirsiz |

Tüm kollar süre kapısını geçti. Tek istemcili kollarda en büyük başlangıç gecikmesi 0,024 ms’nin, en büyük bitiş taşması 7,29 ms’nin altındaydı. Dört istemcili kollarda bu değerler en çok 0,51 ve 11,93 ms oldu. Pencereyi aşan 120 doğrulanmış çağrı aktarım ve gecikme özetlerinin dışında bırakıldı. Kayıtlı A kolunun medyan aktarım hızı sırasıyla 141,63 ve 513,88 çağrı/sn oldu. Aynı kolda blok p95 gecikmelerinin medyanı 8,38 ve 9,78 ms idi. [Tek istemci ham blokları](.dbpilot-stage5b4/study-0c99d02ca1d34af5be7758b041571b43/read1) · [Dört istemci ham blokları](.dbpilot-stage5b4/study-0c99d02ca1d34af5be7758b041571b43/read4)

### Zaman dilimlerinin etkisi

| Koşul | Dilim başlangıçları (Türkiye saati) | A/A geometrik etkisi, ilk ve ikinci dilim | Kayıt ek yükü geometrik etkisi, ilk ve ikinci dilim |
| --- | --- | ---: | ---: |
| Tek istemci | 16:50:10 ve 16:54:11 | −%2,63 ve −%2,45 | −%3,18 ve +%2,68 |
| Dört istemci | 16:57:13 ve 17:02:12 | +%17,65 ve −%10,15 | +%8,93 ve +%0,76 |

Her dilimde dört blok vardır. Dört istemcide A/A etkisinin yönü değişti. Aynı bloktaki ikinci kayıtlı kol B, kalibrasyonda yalnız keşif amacıyla kullanıldığında iki dilimin geometrik ek yük tahmini −%7,41 ve +%12,14 oldu. Ön kayıtlı karar A kolunu kullanır. Bu duyarlılık, %3,02’lik medyanın tek başına kabul için neden yetersiz olduğunu gösterir. İncelenen iki dilimde bile doğal kol farkı ölçülmek istenen %5’lik etkiden büyük olabilir. Ortak makine ve saat aralığı nedeniyle dilimler bağımsız donanım tekrarı sayılmaz. [Zaman dilimi ve ham sayaç özeti](.dbpilot-stage5b4/verified-summary.txt)

### Ölçüm ve doğrulama maliyeti

| Medyan süre, kayıtlı A kolu | Tek istemci | Dört istemci |
| --- | ---: | ---: |
| Geri yükleme | 0,63 sn | 0,59 sn |
| Başlangıç veri, şema ve indeks taraması | 3,13 sn | 2,28 sn |
| Ölçüm kolu, bağlantı, ısınma ve özet dâhil | 8,41 sn | 12,59 sn |
| Bitiş veri, şema ve indeks taraması | 2,59 sn | 2,22 sn |
| İşçi başına pencere sonrası ikili kayıt boşaltma | 0,14 ms | 0,20 ms |

Sabit süre, kol başına aynı süre paydasını ve gözlenebilir bir başlatma/bitirme sınırını sağladı. Dört istemcide dosya boşaltma milisaniyenin altında ve pencere dışında kaldı. Dolayısıyla geniş kalibrasyon aralığı doğrudan disk yazma süresiyle açıklanamaz. Pencere içindeki zaman damgası alma ve ikili serileştirmenin maliyeti, sistem gürültüsüyle birlikte kalibrasyon aralığına yansır. Çağrı başı mantıksal okuma medyanları kollarda yaklaşık 162 olarak kaldı. Bu sayaçlar benzer okuma miktarına işaret eder ve SQL veya işletim sistemi zamanlayıcısındaki değişimleri ayrıştırmaz. [Ölçüm ve doğrulama süreleri](.dbpilot-stage5b4/verified-summary.txt)

## Akademik kabul ve açık problemler

Tek istemcili yeni protokolde A/A aralığı −%5’in altına uzandığı için **indeks A/B ve indeksli durumun kalibrasyonu çalıştırılmadı**. 5B.3’teki indeks aktarım etkisinin eşit süreli karşılaştırması açık kaldı. Bu aşamada indeks oluşturma maliyeti veya indeksli gecikme sonucu üretilmedi.

8 ve 12 saniyelik pencerelerde işçi zamanlama sözleşmesi sağlandı. Buna rağmen eşdeğerlik doğrulanmadı. 5B.3 ile pencere biçimi, doğrulama sırası ve çalışma zamanı birlikte değiştiğinden sonuç farkı bunlardan tek birine bağlanamaz. Pilotun kısa hücresindeki iki blok dört istemci için yapılandırma kararı sağlar, güvenilir örneklem büyüklüğü garantisi vermez. Sekiz bloklu bootstrap aralıkları yerel çalışma koşullarının belirsizliğini gösterir ve farklı makineler için genellenemez. Pencere sonundaki en çok bir çağrının işçi başına dışarıda kalması çok uzun gecikme kuyruğunun bir bölümünü p95 ölçümünden çıkarabilir.

Bir sonraki bağımsız doğrulamada aynı sorgu ve hazırlıkla önce yalnız tek istemcili eşdeğerlik sınanabilir. Çalışma farklı saatlerde veya günlerde ayrı ön kayıtla planlanırsa zaman etkisi daha iyi gözlenebilir. Dört istemcide blok düzeyinde kontrollü işletim sistemi ve SQL oturum gözlemi, kollar arasındaki geniş hız farkının kaynaklarını araştırabilir. Böyle bir gözlemin ek yükü ayrı kalibre edilmelidir. Mevcut onayı uzatma veya yeniden çalıştırma yapılmadı.

## Güvenlik ve tekrarlanabilirlik

Yürütücü yalnız yerel `DBPILOTLAB` örneğini, Windows kimlik doğrulamasını ve sahipliği doğrulanan 5B.4 ikizlerini kullanır. Etkin oturum varsa geri yükleme reddedilir. Oturum kimliği, uygulama, istemci PID’si, bağlantı zamanı ve açık işlem sayısı tanıda tutulur. Bağlantılar normal yoldan kapatılır. Kaynak veritabanında yalnız doğrulama ve `COPY_ONLY` yedek okuması yapılır. [İkinci bilgisayarda doğrulama](STAGE_5B4_REPRODUCTION.md)

Onay başlangıcındaki güvenlik denemesinde SPID 58 açıkken geri yükleme reddedildi. Uygulama `DBPilot-Twin-Experiment`, istemci PID’si 17728, bağlantı zamanı 16:50:09,673 ve açık işlem sayısı 0 olarak kaydedildi. Bağlantı normal biçimde kapandığında satır ilk yoklamada kalkmıştı. Pilot tanısında aynı denetim SPID 82 için geçici bir `dormant` satırı gösterdi ve bu kayıt yaklaşık 53 ms sonraki yoklamada kalktı. Kaynak ve iki ikizin başlangıç ve bitiş veri, şema ve indeks özetleri eşleşti. [Canlı güvenlik ve veri bütünlüğü](.dbpilot-stage5b4/verified-summary.txt)

Dijital ikiz paketinde 71, deneyim hafızasında 12 olmak üzere 83 otomatik test geçti. Yeni testler pencereyi aşan çağrının ikili kayda girmemesini, indeksli kalibrasyonun bağımsız kapısını, hedef ve sorgu sınırlarını ve bütçede duran pilot ile bağlantı hatasının farklı ele alınmasını kapsıyor. [Yeni regresyon testleri](lab/twin_engine/tests/test_fixed_window.py)

Pilot ve onayın 174 dosyası SHA-256 ile yeniden denetlendi. Önceki aşamalardan manifestli 4.979 deney dosyası ve SQLite deneyim hafızası da çalışma öncesindeki değerlerle doğrulandı. Ham kayıtlar, ortam bilgileri, çalışma anındaki kaynak kopyası ve ön kayıtlar yerelde saklandı. 5C veya model eğitimine geçilmedi. [Pilot SHA-256](.dbpilot-stage5b4/pilot-aa312e5c56e24e5a88bf2b5961878b85/sha256.json) · [Onay SHA-256](.dbpilot-stage5b4/study-0c99d02ca1d34af5be7758b041571b43/sha256.json) · [Kaynak ve ortam](.dbpilot-stage5b4/study-0c99d02ca1d34af5be7758b041571b43)
