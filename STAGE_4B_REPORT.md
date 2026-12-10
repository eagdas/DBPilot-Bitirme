# DBPilot – Aşama 4B · Otomatik senaryo ve iş yükü motoru

**Tarih** · 10 Aralık 2026

**Kabul durumu** · Pilot ve 12 koşuluk standart matris çalıştı. **Akademik kabul açık.** Sonraki kalibrasyonda mevcut DMV ölçüm yolunun aynı okumaları yaklaşık 22–29 kat uzattığı görüldü. Matris, ölçüm araçlarının açık olduğu protokolün betimsel sonuçlarını sunuyor. Aktarım hızı hakkında genellenebilir bir çıkarım için aşağıdaki kabul koşulları henüz karşılanmadı.

## Deney protokolü

| Senaryo | Okuma | Ekleme | Güncelleme |
| --- | ---: | ---: | ---: |
| Normal | %70 | %15 | %15 |
| Yoğun okuma | %90 | %5 | %5 |
| Karma | %50 | %25 | %25 |
| Yoğun yazma | %10 | %45 | %45 |

Oranlar **sorgu çağrısı** üzerinden uygulanır. Ekleme ve güncellemenin her çağrısı 16 satırı hedefler. Bir okumanın döndürdüğü sipariş sayısı sorguya ve parametrelere bağlıdır. Her istemci her koşuda dört ayrı ısınma çağrısı ve 20 ölçüm çağrısı yapar. Okumalar her kaynağın iki sorgusuna paylaştırılır.

Motor sabit `20261210` tohumu ile istemci başına plan üretir. Her iki kopya aynı dalga numarası, işlem, bağlanan parametre ve istemci kimliğini kullanır. Her dalgada 1, 4 veya 8 açık SQL oturumuna birer çağrı verilir. SQL Server dalga içindeki gerçek işlem sırasını belirler. Baseline ve Candidate ayrı zaman aralıklarında çalışır. Kopyaların başlatılma sırası koşular arasında değiştirilir. Isınma örnekleri özetlerden çıkarılır.

**Aktarım hızı**, istemcilerin ölçüm aralığında tamamladığı geri alınan çağrı sayısıdır. Dalga bariyeri, sayaç sorguları, hata denetimi, geri alma ve ham kaydın yazılması bu aralığa dâhildir. Sorgu gecikmesi, ODBC çağrısının ve sonuç tüketiminin süresini ölçer. Motor CPU süresini, mantıksal ve fiziksel okumaları ve mantıksal yazmaları SQL Server’ın ifade sayaçlarından alır. İş yükü türü ve sorgu bazında ortalama, medyan ve p95 ayrı hesaplanır. Kilit bekleme sayısı ve süresi oturum düzeyindeki `LCK_M_*` sayaç farkından gelir. Kalıcı işlem veya `COMMIT` aktarım hızı bu aşamada ölçülmedi. [SQL Server oturum bekleme sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-session-wait-stats-transact-sql?view=sql-server-ver16)

## SQL Server sınırları ve güvenlik

Kapsam `lpc:.\DBPILOTLAB` üzerindeki `DBPilot_Lab` ve `AdventureWorks2022`. Ayrı `DBPilot_4B_Lab_Baseline`, `DBPilot_4B_Lab_Candidate`, `DBPilot_4B_AW_Baseline` ve `DBPilot_4B_AW_Candidate` ikizleri kullanılır. Hazırlıkta üretim dışı kaynakların `COPY_ONLY, CHECKSUM` yedeği doğrulanır. Fiziksel dosya yolu, sahiplik işareti ve açık oturum denetimleri geçmeden mevcut 4B ikizleri sıfırlanmaz. Motor yeni aday grubunu her zaman kaynak yedeğinden hazırlar. DDL yalnız ilgili Candidate üzerinde çalışır. Sunucu genelindeki önbellek temizlenmedi.

Artırılmış hacimde `DBPilot_Lab` ikizlerine 15.000 sipariş ve bu siparişlere bağlı 45.000 detay eklenir. AdventureWorks ikizlerine mevcut müşteri, adres ve satış ilişkilerini kullanan 4.096 bekleyen sipariş başlığı eklenir. Bu ek başlıklarda detay bulunmaz. DML sırasında mevcut yabancı anahtar ve tablo kısıtları etkin kalır. Üretim ve laboratuvar dışındaki veri tabanları bağlantı izin listesinde yer almaz.

Motor disk için en az 4 GiB boş alan arar ve büyütme öncesi veri dosyasını 2 GiB’lık deney bütçesiyle sınırlar. SQL Server 2022 Express’in ilişkisel veri tabanı sınırı 10 GB, tampon havuzu sınırı 1.410 MB ve işlemci sınırı bir soket veya dört çekirdeğin düşük olanıdır. İki ikiz aynı örneğin bellek, işlemci ve disk kaynaklarını paylaşır. Başlatıcı DBPilot toplayıcılarını deney süresince kapatır ve önceki duruma döndürür. [SQL Server Express sınırları](https://learn.microsoft.com/en-us/sql/sql-server/editions-and-components-of-sql-server-2022)

## Adaylar

| Kaynak | Aday | Anahtarlar | Kapsanan sütunlar | SQL Server tahmini |
| --- | --- | --- | --- | ---: |
| DBPilot_Lab | `IX_S4B_SQL_Orders` · DMV | `CustomerId`, `OrderDate` | — | %97,22 |
| DBPilot_Lab | `IX_S4B_Orders_Status_Date` · elle | `OrderStatus`, `OrderDate` | `CustomerId` | — |
| AdventureWorks2022 | `IX_S4B_SQL_SalesOrderHeader` · DMV | `TerritoryID`, `OrderDate` | `TotalDue` | %97,58 |
| AdventureWorks2022 | `IX_S4B_Header_Channel_Date` · elle | `OnlineOrderFlag`, `OrderDate` | `TotalDue` | %91,38, eşdeğer DMV önerisi |

Elle tanımlanan adayın hedef tablosu ve sütunları katalogdan doğrulanır. Motor etkin ve filtresiz satır depolu indekslerde öndeki anahtarları ve kapsanan sütunları karşılaştırır. Öneriler arasında aynı anahtar ve kapsama sahip olanları tekilleştirir. AdventureWorks satış kanalı önerisi elle tanımlanan adayla eşleştiği için ikinci aday sayılmadı. SQL Server yüzdeleri sorgu iyileştiricisinin tahminleridir. Ölçülen kazançlar sonraki tablodadır. Her Candidate üzerinde deney açısından tek bir ek indeks bulunur. [Aday keşfi ve matris üstverisi](.dbpilot-stage4b/6bd6d4d8eb594abe9217f40eaf8773ab/matrix.json)

## Pilot ve matris seçimi

İlk girişimde sadeleştirilmiş `DBPilot_Lab` sipariş sorgusu eksik indeks önerisi üretmedi. Otomatik aday doğrulanamadığı için motor ikiz hazırlığına ve ölçüme başlamadı. Aşama 3B’de kullanılan müşteri–sipariş birleştirmeli sorgu geri alınarak DMV önerisi doğrulandı. Tek istemcili normal pilot iki kopyada 40 ölçüm ve 8 ısınma çağrısıyla **26,98 saniyede** tamamlandı. Pilotun medyan istemci gecikmesi %87,73, aktarım hızı %3,21 iyileşti. Pilot ile standart matrisin aynı koşuldaki denemesi tek koşul kimliğini paylaşır. [Aday bulunamayan girişim](.dbpilot-stage4b/8953b4ad02a04ff5b712d51674e3d688/matrix.json) · [Başarılı pilot](.dbpilot-stage4b/377f7dbeff604dbdbfefe14dd680ba84/matrix.csv)

Matris kaynak maliyetine göre azaltıldı. `DBPilot_Lab` normal senaryosu istemci sayısı için 1, 4 ve 8 seviyesini karşılaştırır. Dört istemcide senaryo oranları değiştirilir. İki veri tabanında dört istemcili karma koşu, aday değişimi ve hacim değişimi için ortak karşılaştırma noktasıdır. AdventureWorks’te ayrıca 8 istemcili yoğun okuma deneyi bulunur. Bu tasarım her aday–hacim–sorgu–eşzamanlılık birleşimini kapsamaz.

## Standart matris sonuçları

Medyan ve aktarım değişimleri Baseline’a göredir. Pozitif değer ilgili ölçümde iyileşmeyi gösterir. Hacim büyütme `DBPilot_Lab` sipariş sayısını **60.000 → 75.000**, sipariş detayını **180.000 → 225.000** çıkardı. AdventureWorks satış başlığı sayısı **31.465 → 35.561** oldu. Her hacimde iki kopyanın başlangıç verileri eşleşti.

| Veri tabanı | Aday | Hacim | Senaryo | İstemci | Medyan ms Baseline → Candidate | Medyan kazanımı | Aktarım değişimi |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| DBPilot_Lab | DMV | Temel | Normal | 1 | 7,611 → 0,893 | +%88,27 | +%0,45 |
| DBPilot_Lab | DMV | Temel | Normal | 4 | 9,597 → 0,756 | +%92,13 | +%49,66 |
| DBPilot_Lab | DMV | Temel | Normal | 8 | 16,986 → 1,472 | +%91,33 | +%17,37 |
| DBPilot_Lab | DMV | Temel | Yoğun okuma | 4 | 9,691 → 4,599 | +%52,54 | **−%32,59** |
| DBPilot_Lab | DMV | Temel | Karma | 4 | 8,053 → 0,759 | +%90,57 | +%7,17 |
| DBPilot_Lab | DMV | Temel | Yoğun yazma | 4 | 1,007 → 0,942 | +%6,44 | +%1,26 |
| DBPilot_Lab | DMV | Artırılmış | Karma | 4 | 8,325 → 1,151 | +%86,17 | +%2,22 |
| DBPilot_Lab | Elle | Temel | Karma | 4 | 5,441 → 2,566 | +%52,85 | −%1,01 |
| AdventureWorks2022 | DMV | Temel | Karma | 4 | 6,195 → 2,106 | +%66,00 | −%2,74 |
| AdventureWorks2022 | DMV | Temel | Yoğun okuma | 8 | 11,066 → 6,049 | +%45,33 | +%10,41 |
| AdventureWorks2022 | DMV | Artırılmış | Karma | 4 | 8,325 → 3,664 | +%55,98 | −%4,34 |
| AdventureWorks2022 | Elle | Temel | Karma | 4 | 7,009 → 4,763 | +%32,04 | +%6,91 |

Standart matris toplam **594,24 saniye** sürdü. Her koşunun duvar saati kaydı, iki ölçüm kolunu ve başlangıç/bitiş doğrulamalarını içerir. Bir aday grubu birden çok koşu tarafından kullanıldığında hazırlık ve indeks oluşturma maliyeti grup başına bir kez oluştu. Disk denetiminde 83.989.168.128 bayt boştu. [Matris özeti](.dbpilot-stage4b/6bd6d4d8eb594abe9217f40eaf8773ab/matrix.csv) · [Matris üstverisi ve koşu dizinleri](.dbpilot-stage4b/6bd6d4d8eb594abe9217f40eaf8773ab/matrix.json)

| Veri tabanı | Aday | Hacim | Hazırlık (sn) | İndeks oluşturma (ms) | Kullanılan / ayrılan (bayt) |
| --- | --- | --- | ---: | ---: | ---: |
| DBPilot_Lab | DMV | Temel | 10,17 | 81,64 | 1.056.768 / 1.122.304 |
| DBPilot_Lab | DMV | Artırılmış | 12,29 | 98,62 | 1.310.720 / 1.384.448 |
| DBPilot_Lab | Elle | Temel | 9,45 | 113,38 | 1.114.112 / 1.187.840 |
| AdventureWorks2022 | DMV | Temel | 46,86 | 49,28 | 974.848 / 1.056.768 |
| AdventureWorks2022 | DMV | Artırılmış | 52,70 | 60,03 | 1.105.920 / 1.187.840 |
| AdventureWorks2022 | Elle | Temel | 45,87 | 58,82 | 884.736 / 991.232 |

## Karma iş yükünde okuma ve yazmalar

Tablo, iki veri tabanının temel hacimdeki dört istemcili karma koşularında DMV adayını gösteriyor. Gecikme hücrelerinde istemci **ortalaması / medyanı / p95’i** yer alıyor. Okuma grubu her kopyada 40, ekleme ve güncelleme grupları 20’şer gerçek çağrı içeriyor.

| Veri tabanı | İşlem | Baseline (ms) | Candidate (ms) | Medyan CPU (ms) | Medyan mantıksal okuma |
| --- | --- | ---: | ---: | ---: | ---: |
| DBPilot_Lab | Okuma | 75,063 / 82,608 / 100,592 | 43,644 / 4,138 / 96,790 | 8,020 → 3,383 | 160,5 → 95,5 |
| DBPilot_Lab | Ekleme | 1,209 / 1,183 / 1,987 | 7,385 / 1,275 / 63,821 | 0,703 → 0,918 | 41 → 74 |
| DBPilot_Lab | Güncelleme | 7,298 / 0,373 / 65,661 | 4,577 / 0,605 / 5,663 | 0,103 → 0,325 | 2 → 66,5 |
| AdventureWorks2022 | Okuma | 12,186 / 10,175 / 22,510 | 8,475 / 6,054 / 26,875 | 8,079 → 4,124 | 690 → 351 |
| AdventureWorks2022 | Ekleme | 2,575 / 1,760 / 5,602 | 3,047 / 2,264 / 6,398 | 1,280 → 1,689 | 433 → 499,5 |
| AdventureWorks2022 | Güncelleme | 1,036 / 0,684 / 4,703 | 1,490 / 1,065 / 4,987 | 0,370 → 0,725 | 86 → 157 |

Her iki veri tabanında da indeks okuma CPU’sunu ve mantıksal okumayı düşürürken ekleme ve güncelleme medyanlarını artırdı. Bazı p95 değerleri medyanla aynı yönde değişmedi. Isınma hariç az sayıda gerçekleşen işlem türlerinin p95 tahmini sınırlı duyarlılığa sahiptir. Fiziksel okuma ve mantıksal yazma dağılımları dâhil tüm ölçümler her koşunun `result.json` dosyasında bulunur.

## Kilit beklemeleri, doğrulama ve kayıtlar

- Pilot ve matris birlikte **2.160 ölçüm** ve **432 ısınma** kaydı üretti. Ölçülen çağrılarda SQL hatası veya zaman aşımı görülmedi. Oturumlarda **354 kilit beklemesi** ve toplam **23.385 ms** bekleme kaydedildi. Bu toplam, ayrı oturum sayaçlarının toplamıdır. Sekiz istemcili `DBPilot_Lab` normal koşusunda Baseline’da 88 bekleme ve 7.653 ms, Candidate’ta 46 bekleme ve 3.331 ms görüldü.
- Dört istemcili `DBPilot_Lab` yoğun okuma koşusunda ölçümlü aktarım hızı **18,63 → 12,56 çağrı/sn** düştü. Aynı koşuda kilit bekleme süresi **1.199 → 223 ms** azaldı. Bu gözlem tek başına aktarım düşüşünün nedenini belirlemiyor. Bariyer bekleme süresi, yönetim sorguları, kopyaların sırayla ölçülmesi ve kısa örnek penceresi sonuçları etkileyebilir.
- **25/25 otomatik test geçti.** Ham kayıtlarda her iki kolun istemci, dalga, sorgu, parametre ve sorgu sonucu eşleşti. Başlangıç ve bitiş veri/şema parmak izleri doğrulandı. Önceki 31 deney ve kanıt dosyasının SHA-256 değerleri, iki kaynak ve Aşama 3B/4A ikizleri eşleşti. Mevcut birincil anahtarları kapsayan iki deneme adayı DDL çalıştırmadan elendi. Panel toplayıcıları eski durumuna döndü. [Bağımsız doğrulama](.dbpilot-stage4b/verification.json) · [Başlatıcı ve toplayıcı kaydı](.dbpilot-experiments/panel-fd495240bcf14e438fba4ec37fef8a6a.json)

Ham gözlem her çağrıda `samples.jsonl` dosyasına eklenir. Ölçüm hatası, SQL hatası, zaman aşımı veya güvenlik engeli durumunda eldeki kayıtlar korunur. Başlangıç ve bitiş denetimlerinden geçmeyen bir koşu karşılaştırmalı performans etiketi üretmez. İlk aday keşfi engelinde henüz çağrı yapılmadığı için yalnız matris hata kaydı vardır.

Yerel koşul dosyasında **13 tamamlanmış deneme 12 benzersiz koşul** altında yer alıyor. Genel medyan, işlem türü medyanları ve aktarım hızı için %5 eşik ayrı uygulanıyor. Bu ölçümlerin en az birinde **10 koşul** performans kaybı gösterdi. Aynı koşuldaki kazanım ve kayıp birlikte tutuluyor. Ham matris CSV’sindeki `outcome` alanı genel medyanı, koşul dosyasındaki ayrı etiketler aktarım ve işlem türlerini gösteriyor. AdventureWorks elle tanımlanan adayın %91,38 tahmini eşdeğer SQL önerisinden eşlendi. Model eğitimi yapılmadı ve koşul dosyası yerel olarak saklandı. [Tekilleştirilmiş JSONL](.dbpilot-stage4b/conditions-29a23171058d4010a2045ea937f1d757.jsonl)

## Yeniden çalıştırma

Mevcut sanal ortamla proje kökünde önce pilotu, sonra standart matrisi çalıştırın. `-ScenarioProfile lab` veya `-ScenarioProfile adventureworks` ile standart matrisin ilgili kısmı çalıştırılabilir. Çıktı her seferinde `.dbpilot-stage4b/` altında ayrı dizine yazılır. Önceki Aşama 3B ve 4A komutları aynı başlatıcı üzerinden kullanılabilir.

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScenarioMatrix pilot -Calls 20
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ScenarioMatrix standard -Calls 20

Push-Location .\lab\twin_engine
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
& .\.venv\Scripts\python.exe -m dbpilot_twin.scenario_dataset 377f7dbeff604dbdbfefe14dd680ba84 6bd6d4d8eb594abe9217f40eaf8773ab
Pop-Location
```

Motor [senaryo hazırlığı ve koşu](lab/twin_engine/dbpilot_twin/scenario.py), [iş yükü ve aday tanımları](lab/twin_engine/dbpilot_twin/scenario_cases.py), [eşzamanlı yürütme](lab/twin_engine/dbpilot_twin/scenario_run.py) ve [koşul birleştirme](lab/twin_engine/dbpilot_twin/scenario_dataset.py) modüllerinden oluşur. Modele dönük kayıtta `features_before`, çalışma koşulları, ön Baseline okumaları ve aday üstverisini içerir. Ölçüm sonuçları `outcomes_after` altında tutulur. Aynı veri özeti, indeks yapısı, senaryo ve istemci sayısına sahip tekrarların `condition_id` değeri ortaktır. Dışa aktarım her koşulu tek kayda indirir ve denemeleri bu kaydın altında tutar. Altyapı ve ölçüm hataları performans etiketi üretmez.

## Eleştirel teknik değerlendirme

### Hazır altyapı ve özgün katkı

| Kaynak | Bu projedeki rolü |
| --- | --- |
| Hazır DBPilot 0.5.5 | SQL Server izleme paneli, Top SQL, indeks anlık görüntüleri ve panelin SQLite üstverisi. Türkçeleştirme proje sırasında yapıldı. |
| SQL Server ve AdventureWorks | SQL Server yedekleme, geri yükleme, sorgu iyileştirme ve DMV sayaçlarını sağlar. AdventureWorks Microsoft’un örnek veri tabanıdır. |
| Projenin özgün bileşenleri | Sahiplik denetimli ikiz yaşam döngüsü, veri ve şema eşdeğerliği denetimi, senaryo planı, güvenli aday yürütümü, ham kanıt günlüğü ve aynı koşulun tekrarlarını birleştiren veri şeması. |

Sayaçlar ve eksik indeks adayları SQL Server’a aittir. Özgün katkı bu adayların ayrı kopyalarda uygulanan deney protokolüyle ölçülmesi ve sonuçlarının izlenebilmesidir. [Hazır bileşenler ve lisanslar](REPO_ANALYSIS.md) · [Türkçeleştirme](STAGE_3A_REPORT.md)

### Mimari, güvenlik ve algoritma kararları

| Karar | Gerekçe ve gözlenen sınır | Değerlendirilen alternatif |
| --- | --- | --- |
| Ortak Python motoru ve iki sabit veri profili | SQL Server erişimini ve deney kurallarını panelden ayrı test etmeyi sağlıyor. Hazırlama, ölçüm ve dosya yazma mantığı `scenario.py` içinde birbirine yakın. Yeni profil eklemek güvenlik listesi, tablo doğrulaması ve senaryo tarifinin birlikte incelenmesini gerektiriyor. | Yeni profil sayısı artarsa veri tarifini, yetki politikasını ve ölçüm yürütücüsünü ayrı sözleşmelerle tanımlamak. |
| Yedekten iki ikiz ve sahiplikli sıfırlama | Kaynaklardan ortak başlangıç sağlar. Windows kimlik doğrulaması, sabit örnek adı, `Shared memory`, sahiplik işareti, dosya yolları ve SQL uygulama kilidi kazara yanlış hedefe yazma riskini azaltıyor. SQL uygulama kilidi iş birliği yapan süreçleri kapsıyor. Yedekleme ve geri yükleme oturumu geniş yetkili. | Ölçüm kullanıcılarını yalnız ikizlerde sınırlamak ve yedekleme ile geri yüklemeyi ayrı yetkili adımlara bölmek. Kaynak gürültüsünü azaltmak için bağımsız SQL örnekleri veya ikinci bir ana makine kullanmak. |
| Satır ve şema parmak izi | Dört sentetik tablo ve AdventureWorks kullanıcı tablolarını birincil anahtar sırasıyla karşılaştırıyor. Kimlik sayaçları ve hedeflenen indeks farkı da denetleniyor. Kullanıcı yetkileri, istatistik geçmişi, önbellek durumu ve tüm sunucu nesneleri bu özetin dışında. Tam tarama ayrıca sonraki ölçümü ısıtabilir. | Veri eşdeğerliğini daha erken bir doğrulama evresine almak ve ölçümü ayrı bir ısınma protokolünden sonra başlatmak. |
| Sabit tohum ve istemci dalgaları | Çağrılar ile parametreler tekrar oynatılabiliyor. Dalga bariyeri SQL zamanlayıcısının sırasını sabitlemiyor ve en yavaş istemci sonraki dalgayı geciktiriyor. Üretime özgü geliş hızı veya uzun bekleme patlamaları modellenmiyor. | Dalga protokolünü denetlenebilir bir sentetik kıyas olarak tutup ayrıca açık döngü geliş zamanları veya yetkili iş yükü izi ile gerçekçilik deneyi yürütmek. |
| Yazmaları geri alma | Çağrılar arasında kalıcı satır farkı oluşmasını engelliyor. SQL Server’ın günlük, tetikleyici, kilit ve geri alma davranışı çalışıyor. Uzun süreli büyüme ve kalıcı `COMMIT` maliyeti kapsama girmiyor. | Kalıcı işlem testini bağımsız protokol olarak, yalnız ikizlerde ve her koşu arasında geri yükleyerek yürütmek. |
| Yürütme başına DMV ve etiketli SQL | İfade bazında CPU ve G/Ç sayaçlarını alıyor. Plan önbelleği tahliyesi ölçüm kaybına yol açabilir. Etiketler ve iki geniş plan sorgusu ölçümün kendisini değiştiriyor. | Öncelikle düşük ek yüklü faz sonu oturum sayaçlarını denemek. İfade ayrıntısı gerekiyorsa ayrı onay ve ölçümle dar filtreli Extended Events veya seçilmiş plan tanıtıcıları üzerinden örnekleme değerlendirmek. [SQL Server sorgu sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16) |
| Bağımsız tek indeks ve yapısal tekilleştirme | Kapsanan sütunları ve öndeki anahtarları karşılaştırmak gereksiz denemeyi azaltıyor. Filtrelenmiş indeksleri, plan seçimi eşdeğerliğini ve birden çok indeksin etkileşimini çözmüyor. | Aynı sorgunun yürütme planını ek kanıt olarak karşılaştırmak. İndeks bileşimleri için ayrı faktöriyel araştırma tasarlamak. [Microsoft eksik indeks önerilerinin sınırları](https://learn.microsoft.com/en-us/sql/relational-databases/indexes/tune-nonclustered-missing-index-suggestions?view=sql-server-ver16) |
| Çağrı günlüğü ve son doğrulama | Tamamlanan olaylar JSONL’ye tek tek yazılıyor, kapanışta diske aktarılıyor. Kesinti en son satır ve döküm özetini eksik bırakabilir. Geçersiz koşuların performans etiketi olmaması gerekir. | Kesinti testiyle kısmi günlük kurtarmasını doğrulamak. Sonuç etiketini ancak ham kayıt, plan ve bitiş denetimi birlikte doğrulandıktan sonra yayınlamak. |

İnceleme üç kayıt ve doğruluk açığını kapattı. Bir yürütme artışıyla birlikte başka bir planın sayacı da değişirse gözlem artık reddediliyor. SQL çağrısı bitip DMV doğrulaması başarısız olursa istemci süresi ve gözlenen sonuç kısmi kanıt olarak saklanıyor. Son durum denetimi başarısız olan koşuda karşılaştırma etiketi yayımlanmıyor. Aynı `experiment_id` ikinci kez içe aktarılırsa koşul birleştirme duruyor. Altı ek hata ve sınır testiyle toplam **31 test** geçti. Aşama 4B’nin önceki ham kayıtları yeniden yazılmadı. [Sayaç ve hata testleri](lab/twin_engine/tests/test_academic_audit.py)

İki izinli Baseline’da ayrıca başarılı bir ekleme ve kasıtlı beklenen satır sayısı uyuşmazlığı oluşturuldu. Her işlem 16 satıra ulaştı. Uyuşmazlıkta yürütülen güncellemenin istemci sonucu kısmi kanıta yazıldı. Geri alma sonrasında iki oturumun da işlem sayacı sıfırdı. Başlangıç ve bitiş veri ile şema özetleri eşleşti. Bu koşular hata yolu doğrulamasıdır ve performans matrisine katılmadı. [Canlı geri alma testi](.dbpilot-stage4b/overhead-6fdac2a86a8540889f279d3e91efe82b/rollback-regression.json)

### Ölçüm motorunun ek yükü

Her yapılandırmada aynı Baseline üzerinde dört eşleştirilmiş blok çalıştı. Blok başlangıçları iki kez yalın, iki kez DMV olacak biçimde dengelendi. Her blok ve her kolda 12 ölçüm ve dört ısınma çağrısı istemci başına tekrarlandı. İki kol aynı parametre, sorgu etiketi, bariyer ve günlük yazımı kullandı. Yalın kol oturum sahipliğini başta doğruladı. DMV kolu her çağrıda sahipliği tekrar doğrulayıp iki sayaç sorgusu çalıştırdı. İki izinli Baseline üzerinde toplam **1.632 ölçüm**, **544 ısınma** ve **16 geçerli eşleştirilmiş blok** bulundu. Başlangıç ve bitiş parmak izleri ve iki kolun tüm okuma sonuçları eşleşti. [Kalibrasyon ve çalışma ortamı](.dbpilot-stage4b/overhead-6fdac2a86a8540889f279d3e91efe82b/audit.json) · [Ham kayıt denetimi](.dbpilot-stage4b/overhead-6fdac2a86a8540889f279d3e91efe82b/validation.json)

| Veri tabanı | İstemci | Yalın blok medyanı (sn) | DMV blok medyanı (sn) | Eşleştirilmiş süre katsayısı medyanı | DMV kolunda istemci zamanlayıcısı dışındaki çağrı süresi medyanı |
| --- | ---: | ---: | ---: | ---: | ---: |
| DBPilot_Lab | 1 | 0,099 | 2,708 | 27,15× | 216,78 ms |
| DBPilot_Lab | 4 | 0,204 | 5,938 | 28,00× | 282,13 ms |
| DBPilot_Lab | 8 | 0,251 | 7,183 | 28,66× | 547,70 ms |
| AdventureWorks2022 | 4 | 0,244 | 5,833 | 22,10× | 269,74 ms |

Süre katsayısı her blokta `DMV süre / yalın süre` olarak hesaplanıp dört blok üzerinden özetlendi. Örneğin dört istemcili `DBPilot_Lab` bloklarında katsayı **17,35–31,28×** aralığına yayıldı. Kalibrasyon okuma yükünde ve aynı makinede yapıldı. Bu katsayı, önceki karma veya yazma sonuçlarına düzeltme çarpanı olarak uygulanamaz. Gelecek ölçümde düşük ek yüklü kolun davranışı aynı deney tasarımıyla ayrıca doğrulanmalı.

Ayrı tek istemcili bileşen yoklamasında her Baseline’da üç ısınma ve 24 ölçüm yapıldı. Sahiplik denetiminin medyanı `DBPilot_Lab` ve AdventureWorks için sırasıyla **0,72** ve **0,58 ms** oldu. Sorgu öncesi ve sonrası DMV okumalarının medyanları **109,77 / 109,34 ms** ve **104,23 / 105,99 ms** idi. Bu yoklama sırasında panel normal ayarındaydı ve başta ve sonda iki DBPilot SQL oturumu görüldü. Ayrı yoklamada ek yükün büyük bölümü sayaç okumalarındaydı. [Bileşen ölçümleri](.dbpilot-stage4b/overhead-6fdac2a86a8540889f279d3e91efe82b/component-probe.json)

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -OverheadAudit
```

### İstatistiksel geçerlilik ve model verisi

- **Bağımsız örnek birimi.** 2.160 ölçüm çağrısı, aynı süreçte ve aynı veritabanlarında kümelenen gözlemlerdir. İlk matris ve pilot 12 koşulu temsil ediyor. 11 koşulun bir, bir koşulun iki tekrarı var. Kopya sırası koşullar arasında değiştirildi. Aynı koşulun ters başlangıç sırasıyla yeterli tekrarı ve güven aralığı yok. Çağrıları bağımsız sayarak anlamlılık testi yapmak belirsizliği olduğundan küçük gösterir. [Kalibera ve Jones, 2013](https://kar.kent.ac.uk/33611/)
- **Ölçüm yanlılığı.** Ortak CPU ve disk, tam tablo taramasıyla yapılan doğrulama, önbellek ve plan derleme durumu, istemci bariyeri ve ölçüm ek yükü birlikte etkili. Sabit dört ısınma çağrısı kararlı çalışma düzeyini kanıtlamıyor. Nadir işlem türlerinde p95 birkaç çağrıya dayanıyor. Yüzdeler keşif amaçlıdır. Gecikme ve aktarım hızı birbirinden ayrı raporlanmalı. [Georges, Buytaert ve Eeckhout, 2007](https://biblio.ugent.be/publication/417084)
- **Veri sızıntısı.** Candidate süreleri, gerçekleşen CPU/G/Ç, indeks oluşturma maliyetinin gerçekleşen değeri, sonuç durumları ve etiketler tahmin girdisi olamaz. Ön Baseline okumaları ancak tahmin anında aynı ön ölçüm erişilebilir olacaksa özellik sayılabilir. `condition_id`, çalışma kimliği, dosya yolu ve veri özeti gruplama veya izleme amaçlıdır. Bölme, dönüşüm ve öznitelik seçimi öncesinde yapılmalı. [Scikit-learn veri sızıntısı rehberi](https://scikit-learn.org/stable/common_pitfalls.html)
- **Sınıf dengesizliği ve aşırı öğrenme.** Genel medyana göre 12 koşulun tamamı `kazanım`. İşlem türlerinden veya aktarım hızından en az birinde kayıp etiketi 10 koşulda var. İki etiket farklı araştırma sorularına yanıt veriyor. Bu örneklemle güvenilir F1, precision, recall veya accuracy raporlanamaz. Aynı kaynak yedeğinin büyütülmüş verileri ve aynı indeksin yakın koşulları farklı katlara rastgele dağıtılırsa model kaynağı ezberleyebilir. Veri genişledikten sonra aynı kaynak/veri ailesi ve tekrarlanan adaylar birlikte tutulmalı. Gruplu dış doğrulama ve kat içinde özellik işleme değerlendirilmeli. [Scikit-learn gruplanmış çapraz doğrulama](https://scikit-learn.org/stable/modules/cross_validation.html)

## Açık problemler ve kabul kapıları

| Kabul alanı | Durum | Kapatmak için gereken kanıt |
| --- | --- | --- |
| Laboratuvar güvenliği ve işlev | Bu örnekte doğrulandı | Başlangıç/bitiş özetleri ve sahiplik denetimleri geçiyor. Yedekleme ve deney rollerinin yetki ayrımı açık. |
| Ham kayıt bütünlüğü | Kısmen doğrulandı | Sayaç ve son doğrulama hataları test edildi. Canlı kilit zaman aşımı, zorla işlem kesilmesi, disk yazma hatası, önbellek tahliyesi ve temizliğin hata durumunda çalışması ayrı entegrasyon testleri gerektiriyor. |
| Ölçüm geçerliliği | Açık | Düşük ek yüklü bir ölçüm yolu, aynı iş yükünde yalın kontrol ve aynı yapılandırmanın kendiyle kıyaslandığı bir A/A deneyiyle doğrulanmalı. Okuma ve geri alınan yazma için ek yük ayrı ölçülmeli. |
| Tekrarlanabilir deney tasarımı | Açık | Ana metrik, pratik etki eşiği ve belirsizlik hedefi önceden belirlenmeli. Aynı koşulda dengeli A/B ve B/A blokları, farklı zaman dilimleri ve blok düzeyinde güven aralığıyla yeniden ölçülmeli. Yeniden çalıştırma paketinde tam kod sürümü, bağımlılıklar, SQL Server ayarları ve kaynak özetleri kayıtlı olmalı. |
| İş yükü ve sonuç doğruluğu | Kısmen doğrulandı | Eski aşamalardan bilinen iki okuma sonucu kalibrasyonda tekrar doğrulandı. Yeni parametre ve hacimler için bağımsız referans sorguları eklenmeli. Sürdürülebilir yük sorusu için geliş hızı ve kalıcı yazma ayrı protokollerle değerlendirilmelidir. |
| Model için bağımsız veri | Açık | Daha çeşitli kaynak aileleri ve bağımsız tekrarlar toplanmalı. Hedef, kabul eşiği ve grup bölmesi eğitimden önce kararlaştırılmalı. Değişik kazanım, kayıp ve hata sınıflarının kapsamı doğrulanmalı. |

Akademik kabul, açık kapılar kapatılana kadar verilmedi. Çok sayıdaki çağrı veya geçen test sayısı bu kararı tek başına değiştirmiyor.
