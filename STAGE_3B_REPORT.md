# DBPilot – Aşama 3B · Dijital ikiz ve performans deney motoru

**Tarih** · 8 Aralık 2026

**Sonuç** · Ayrı `DBPILOTLAB` örneğinde iki ikiz oluşturuldu ve daha sonra sahiplikleri doğrulanarak iki kez sıfırlandı. Üç tam deneyde de aday indeks aynı okuma sorgusunun mantıksal okumalarını **160’tan 32’ye** düşürdü. Buna karşılık 256 siparişlik ekleme ve indeks anahtarını değiştiren 256 satırlık güncelleme yavaşladı. Kaynak veriler ve kaynak indeksleri her koşuda doğrulandı.

## Proje durumu ve ortam

Aşama 1’de seçilen DBPilot altyapısı ve Aşama 2’de hazırlanan sentetik `DBPilot_Lab` kullanıldı. Aşama 3A’daki Türkçeleştirme `ca9e206` commit’inde duruyor. `dbpilot-0.5.5-baseline` etiketi `70cbd73` başlangıç commit’ine işaret ediyor. Hazır DBPilot kaynakları ve lisans dosyaları bu aşamada düzenlenmedi. Python ortamı, deney çıktıları ve yerel sahiplik dosyası Git dışında. [Aşama 1](REPO_ANALYSIS.md) · [Aşama 2](STAGE_2_REPORT.md) · [Aşama 3A](STAGE_3A_REPORT.md) · [Git dışlama kuralları](.gitignore)

| Bileşen | Doğrulama |
| --- | --- |
| Python | Windows x64 Python 3.14.2, `lab/twin_engine/.venv` içinde. |
| ODBC | `pyodbc 5.5.0` ve mevcut `ODBC Driver 17 for SQL Server` ile gerçek bağlantı kuruldu. Windows kimlik doğrulaması ve `Shared memory` kullanıldı. |
| SQL Server | SQL Server 2022 Express `16.0.1000.6`, `lpc:.\DBPILOTLAB`. |
| ML bağımlılıkları | `pip --dry-run --only-binary :all:` ile scikit-learn `1.9.1` ve XGBoost `3.4.1` Windows x64 üzerinde çözümlendi. Çözümlenen NumPy ve SciPy sürümleri `2.5.5` ve `1.18.1`. Bu paketler kurulmadı, içe aktarım ve eğitim çalıştırılmadı. |

[Deney bağımlılığı](lab/twin_engine/requirements.txt) · [PyPI pyodbc 5.5.0](https://pypi.org/project/pyodbc/5.5.0/) · [Bağımlılık çözümleme kaydı](.dbpilot-experiments/dependency-compatibility.json)

## Modüller ve ikiz oluşturma

| Dosya | Sorumluluk |
| --- | --- |
| [`__main__.py`](lab/twin_engine/dbpilot_twin/__main__.py) | Deney kimliği, `prepare` ve `run` komutları, ön ve son kontroller, hata kaydı. |
| [`safety.py`](lab/twin_engine/dbpilot_twin/safety.py) | Sabit yerel hedefler, Windows kimlik doğrulaması, SQL oturumu ve sahiplik doğrulaması, uygulama kilidi. |
| [`twins.py`](lab/twin_engine/dbpilot_twin/twins.py) | Tam yedek, geri yükleme ve sıfırlama, SHA-256 veri özeti, şema ve indeks denetimi, Candidate indeksinin oluşturulması. |
| [`benchmark.py`](lab/twin_engine/dbpilot_twin/benchmark.py) | Parametreli okuma ve yazma iş yükleri, dönüşümlü yürütme, SQL Server ölçümleri, yazma işlemlerinin geri alınması. |
| [`results.py`](lab/twin_engine/dbpilot_twin/results.py) | JSON, deney özeti CSV’si, ham ölçüm ve karşılaştırma CSV’leri. |
| [`Invoke-DBPilotTwinExperiment.ps1`](scripts/Invoke-DBPilotTwinExperiment.ps1) | Deneyin yerel başlatılması, izinli panel sürecinde toplayıcıların geçici kapatılması ve eski durumun geri yüklenmesi. |
| [`test_engine.py`](lab/twin_engine/tests/test_engine.py) | Hedef, sahiplik, sıfırlama, ölçüm sırası, hata ve sayı biçimi testleri. |

1. Bağlantı adresi koda sabitlenmiştir. SQL Server’ın döndürdüğü makine adı, örnek adı, etkin veritabanı, ana sürüm ve bağlantı taşıması doğrulanır. Oturumlar yalnız `master`, `DBPilot_Lab`, `DBPilot_Twin_Baseline` ve `DBPilot_Twin_Candidate` hedeflerine açılır. Çalıştırıcı, eşzamanlı ikinci deney için dosya kilidi ve örneğe özgü SQL uygulama kilidi kullanır.
2. `DBPilot_Lab` için ayrı bir `COPY_ONLY, CHECKSUM` tam yedeği alınır. Başlık, veritabanı adı ve yedek türü kontrol edilir. `VERIFYONLY` ve `FILELISTONLY` sonrasında aynı dosya iki kopyaya `RESTORE DATABASE ... WITH MOVE` ile geri yüklenir. SQL Server, yedekleme geçmişini kendi laboratuvar örneğinde tutar. [COPY_ONLY yedekleri](https://learn.microsoft.com/en-us/sql/relational-databases/backup-restore/copy-only-backups-sql-server?view=sql-server-ver17) · [Yeni konuma geri yükleme](https://learn.microsoft.com/en-us/sql/relational-databases/backup-restore/restore-a-database-to-a-new-location-sql-server?view=sql-server-ver16)
3. Var olan iki ikiz için veritabanının çevrimiçi olması, çalışma klasöründeki UUID ile eşleşen sahiplik işareti, beklenen fiziksel dosyalar ve hedefte açık kullanıcı oturumu bulunmaması aranır. Üzerine geri yükleme yalnız bu kontrollerden sonra yapılır. Oturumları zorla sonlandıran, veritabanı silen veya sunucu genelindeki önbelleği temizleyen komut kullanılmadı.
4. Kaynak ve kopyalar `Customers` 2.000, `Products` 200, `Orders` 60.000 ve `OrderDetails` 180.000 satırla eşleşti. Anahtar sırasındaki tüm satırların SHA-256 özetleri, kolonlar, kısıtlar, indeksler ve seçilen veritabanı ayarları karşılaştırıldı. Geri yükleme tamamlandığında iki ikiz de indeks öncesi eşdeğerdi. Deney sonunda geri alınan yazmaların ardından bu doğrulama tekrarlandı. Candidate’taki tek indeks farkı `dbo.Orders (CustomerId, OrderDate)` oldu.

Bu prototip her deney için yedekten oluşturulan bir anlık kopya kullanır. Sürekli senkronizasyon uygulanmadı. İki kopya aynı SQL Server Express örneğinin CPU, bellek, plan önbelleği ve disk kaynaklarını paylaşır.

## Deney yöntemi

| İş yükü | Parametre ve doğrulama |
| --- | --- |
| Sipariş okuma | Müşteri `1372`, bölge `NL`, `2024-01-01 ≤ OrderDate < 2025-01-01`. Her çalıştırmada 14 sipariş ve `OrderStatus` toplamı 21. |
| Sipariş ekleme | Müşteri `501–756`, 256 yeni sipariş. Tarih `2024-06-01`, sipariş kimliği `1.000.000 + CustomerId`. Her çalıştırmada 256 etkilenen satır. |
| Sipariş güncelleme | Sipariş `10001–10256`, `OrderDate` değerine bir gün ekleme. Her çalıştırmada 256 etkilenen satır. Bu kolon aday indeksin anahtarında. |

- Her iş yükü için kopya başına dört ısınma ve 16 ölçüm yapıldı. Çiftler Baseline–Candidate ve Candidate–Baseline sıralarıyla dönüşümlü çalıştı. Bir koşuda 96 ölçüm ve 24 ısınma kaydı üretildi. Özetlere yalnız başarılı tam ölçüm çiftleri alındı.
- Her yazma ayrı bir işlemde yürütüldü ve ölçümden sonra geri alındı. SQL yürütme ve istemci sürelerine `COMMIT` veya `ROLLBACK` süresi dâhil edilmedi. İstemci süresi yerel ODBC gidiş dönüşünü ve sonuç tüketimini içerir.
- SQL yürütme süresi, CPU ve mantıksal G/Ç, etiketli sorgunun `sys.dm_exec_query_stats` sayaçlarından alındı. Yürütme sayısının bir arttığı doğrulandı. Süreler DMV’nin mikrosaniye cinsinden döndürdüğü değerlerdir. Alt milisaniye farkları için sayaç duyarlılığı sınırlıdır. [SQL Server DMV alanları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16)
- Panel deney sırasında yalnız web rolüyle çalıştı. SQL’de deney başında ve sonunda `DBPilot` uygulama adlı oturum sayısı 0 oldu. Başlatıcı önceki toplayıcı ayarını geri yükledi. Son kontrolde `DBPilot_SlowSql` ve `DBPilot_Deadlock` Extended Events oturumu sayısı 0, panelin `/health` yanıtı `ok` idi. [Başlatıcı kanıtı](.dbpilot-experiments/panel-15239a085a9f4b4283a98dc3a87ab56a.json) · [SQL son durum kaydı](.dbpilot-experiments/sql-verification.log) · [Yerel panel](http://127.0.0.1:5275/login)

## Gerçek sonuçlar

Tablo son başarılı koşuyu (`bbe128d0…`) gösteriyor. Her hücre sırasıyla **ortalama / medyan / p95** değerlerini içeriyor. Yüzde, medyanın Baseline’a göre iyileşmesidir. Eksi işaret maliyet artışını gösterir. CSV dosyalarında üç istatistiğin de yüzdesi bulunur. Sıfır Baseline için yüzde boş bırakılır.

| İş yükü | Ölçüm | Baseline | Candidate | Medyan değişimi |
| --- | --- | ---: | ---: | ---: |
| Okuma | SQL süresi (ms) | 6,797 / 6,982 / 7,872 | 0,128 / 0,131 / 0,177 | +%98,13 |
| Okuma | CPU (ms) | 6,796 / 6,981 / 7,871 | 0,128 / 0,131 / 0,177 | +%98,13 |
| Okuma | Mantıksal okuma | 160 / 160 / 160 | 32 / 32 / 32 | +%80,00 |
| Ekleme | SQL süresi (ms) | 3,541 / 3,590 / 4,201 | 5,321 / 5,337 / 6,344 | −%48,68 |
| Ekleme | CPU (ms) | 3,540 / 3,589 / 4,201 | 5,321 / 5,336 / 6,343 | −%48,68 |
| Ekleme | Mantıksal okuma | 1.079 / 1.079 / 1.079 | 1.162 / 1.162 / 1.162 | −%7,69 |
| Güncelleme | SQL süresi (ms) | 0,591 / 0,643 / 0,841 | 3,858 / 3,918 / 4,685 | −%509,25 |
| Güncelleme | CPU (ms) | 0,591 / 0,643 / 0,841 | 3,857 / 3,917 / 4,684 | −%509,10 |
| Güncelleme | Mantıksal okuma | 3 / 3 / 3 | 1.028 / 1.028 / 1.028 | −%34.166,67 |

Son koşuda istemci medyanları okuma için **7,886 → 0,587 ms**, ekleme için **4,119 → 5,813 ms**, güncelleme için **1,027 → 4,485 ms** oldu. Aday indeksin tahsis ettiği alan tüm başarılı koşularda **1.122.304 bayt**, kullanılan alan **1.056.768 bayt** oldu. İndeksin istemci tarafından ölçülen oluşturma süresi **90,48–94,12 ms** aralığında kaldı. Baseline ve kaynakta bu ek indeks yok.

Üç başarılı koşuda sonuç yönü değişmedi. Okumanın SQL medyanı %97,75–%98,78 kısaldı ve okumalar her koşuda %80 azaldı. Eklemenin SQL medyanı %39,45–%48,68 uzadı. Güncelleme kopyalar arasında 3.589–3.917,5 µs Candidate ve 302,5–674 µs Baseline medyanları verdi. Küçük Baseline süresi güncellemenin göreli yüzdesini oynak kılıyor. Mutlak medyan farkı üç koşuda 3,146–3,287 ms. Aşama 2’de DBPilot’un gösterdiği %97,22, sorgu iyileştiricisinin eksik indeks tahmini olarak kayıtlarda duruyor. Bu tablodaki karşılaştırmalar etiketli sorgu yürütmelerinden hesaplandı.

| Koşu | Durum | Dosyalar |
| --- | --- | --- |
| `71b692f8…` | İlk oluşturma ve tam ölçüm. | [JSON](.dbpilot-experiments/71b692f8afc342858e54ec0aa988247b/results.json) · [Deney CSV](.dbpilot-experiments/71b692f8afc342858e54ec0aa988247b/experiment.csv) · [Ölçümler](.dbpilot-experiments/71b692f8afc342858e54ec0aa988247b/samples.csv) · [Karşılaştırma](.dbpilot-experiments/71b692f8afc342858e54ec0aa988247b/comparison.csv) |
| `0bbe6746…` | Geri yüklemede ODBC `HYT00`. Ölçüm başlamadı. | [JSON](.dbpilot-experiments/0bbe6746c74a4d17890ad9fda2227f57/results.json) · [Deney CSV](.dbpilot-experiments/0bbe6746c74a4d17890ad9fda2227f57/experiment.csv) |
| `ed497e70…` | Sahiplik kontrolüyle sıfırlama ve tam ölçüm. | [JSON](.dbpilot-experiments/ed497e7029de4de685caedb3867db167/results.json) · [Deney CSV](.dbpilot-experiments/ed497e7029de4de685caedb3867db167/experiment.csv) · [Ölçümler](.dbpilot-experiments/ed497e7029de4de685caedb3867db167/samples.csv) · [Karşılaştırma](.dbpilot-experiments/ed497e7029de4de685caedb3867db167/comparison.csv) |
| `bbe128d0…` | İkinci güvenli sıfırlama ve tam ölçüm. | [JSON](.dbpilot-experiments/bbe128d082de4302a2aaf30bed808540/results.json) · [Deney CSV](.dbpilot-experiments/bbe128d082de4302a2aaf30bed808540/experiment.csv) · [Ölçümler](.dbpilot-experiments/bbe128d082de4302a2aaf30bed808540/samples.csv) · [Karşılaştırma](.dbpilot-experiments/bbe128d082de4302a2aaf30bed808540/comparison.csv) |

## Doğrulama, karşılaşılan problemler ve sınırlar

| Kontrol | Sonuç |
| --- | --- |
| Otomatik Python testleri | **12/12 geçti.** Yanlış sunucu veya veritabanı, izin dışı indeks, yanlış sahiplik, açık ikiz oturumu, dosya yolu, dönüşümlü sıra, ısınma ayrımı, eşleşmemiş ölçüm, zaman aşımı ve Türkçe sayı biçimi kapsandı. |
| Canlı eşdeğerlik ve geri alma | Üç tamamlanmış koşuda başlangıç ve bitiş özetleri denetlendi. Her çalıştırmada aynı okuma sonucu ve her yazmada 256 satır doğrulandı. Başarısız denemede de kaynak özeti değişmedi. |
| Son indeks denetimi | Doğrudan SQL denetimi aday indeks sayısını Kaynak/Baseline/Candidate sırasıyla `0/0/1` döndürdü. Anahtar sırası `CustomerId`, `OrderDate`. Üç veritabanı `ONLINE`. |
| JSON ve CSV | Ham kayıtlar ve ortalama, medyan, p95 ve yüzde değerleri yeniden hesaplanarak doğrulandı. `tr-TR` altında Python testinde `1.5` aynı sayısal değer olarak yazılıp okundu. Python motoru, önceki aşamadaki .NET `TryDouble` yardımcısını çağırmıyor. |

- İlk PowerShell başlatıcısı paneli yeniden başlattıktan sonra takıldı. Yalnız doğrulanan başlatıcı süreci durduruldu ve panelin eski ayarı geri yüklendi. Betik, panel başlatıcısını aynı PowerShell sürecinde çağıracak şekilde düzeltildi.
- İlk sıfırlama denemesinde yedek doğrulandı, ancak ilk ikizi geri yüklerken 20 saniyelik ODBC zaman aşımı oluştu. Kesin neden ayrı olarak yakalanmadı. ODBC bağlantı havuzu kapatıldı, açık ikiz oturumu kontrolü eklendi ve yalnız yedekleme/geri yükleme komutları için süre sınırı 120 saniyeye çıkarıldı. Ardından iki sıfırlama ve iki tam ölçüm tamamlandı. Başarısız kayıt altyapı hatası olarak saklandı.
- Ölçüm anında sorgu önbelleği sayaçları doğrulandı. Sonradan yapılan sorgu planı incelemesinde etiketli okuma planları önbellekte bulunamadı. Plan XML’i bu ölçüm paketinde saklanmadı. Önbellek tahliyesi ölçüm sırasında gerçekleşirse motor geçerli sayaç farkı üretemez ve ilgili örneği ölçüm hatası olarak kaydeder.
- Protokol tek istemcili, seri ve ısınmış iş yükünü ölçüyor. Aynı örnekteki bellek ve disk paylaşımı, kısa süreler ve 16 tekrarın kuyruğa duyarlılığı genellemeyi sınırlar. Yazma işlemleri geri alındığı için sürelerden kalıcı işlem aktarım hızı çıkarılamaz.
- Yedekleme ve geri yükleme mevcut laboratuvar yöneticisi hesabını gerektiriyor. Dosya ve SQL kilitleri diğer başlatıcı koşularını engeller. SQL yöneticilerinin bağımsız işlemlerine karşı işletim sistemi düzeyinde izolasyon sağlamaz. Yarım geri yükleme veya kayıp sahiplik dosyası otomatizmi durdurur. Yedekler `DBPILOTLAB` örneğinin yedek dizininde tutuluyor. Otomatik temizleme uygulanmadı.

## Yeniden çalıştırma

Komutları proje kökünde mevcut laboratuvar yöneticisi Windows hesabıyla çalıştırın. Bu bilgisayarda sanal ortam zaten kurulu. Yeni bir ortamda ilk iki satır Python ve deney bağımlılığını hazırlar.

```powershell
py -3.14 -m venv .\lab\twin_engine\.venv
& .\lab\twin_engine\.venv\Scripts\python.exe -m pip install -r .\lab\twin_engine\requirements.txt

Push-Location .\lab\twin_engine
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
Pop-Location

& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -Runs 2 -Repetitions 16 -Warmups 4
```

Yalnız başlangıç kopyalarına dönmek için `-Command prepare` kullanın. Bu komut, sahipliği doğrulanan ikizleri sıfırlar ve Candidate’ı da kaynak indeks düzenine getirir. Tam koşu Candidate indeksini yeniden oluşturur. Çıktılar `.dbpilot-experiments/<deney-kimliği>/` altında ayrıdır. `results.json` başlangıç ve bitiş kanıtlarını, `experiment.csv` deney durumunu ve kaynak maliyetini, `samples.csv` ham gözlemleri, `comparison.csv` özetleri tutar. `owner-id.txt` ikizlerin yeniden kullanılabilmesi için saklanmalıdır.

## Sonraki aşama

İş yükü tanımlarını senaryo profillerine bağlayarak normal, yoğun okuma, yoğun yazma ve karma profiller eklemek sonraki adımdır. Eşzamanlı istemci sayısı ve veri hacmi değiştirildiğinde ölçüm düzeni ve sıfırlama aynı kontrolleri kullanabilir. Deneyim hafızası, tamamlanmış ölçümleri altyapı ve ölçüm hatalarından ayırarak bu JSON ve CSV kayıtlarını içe aktarabilir. Makine öğrenmesi eğitimi ve arayüz entegrasyonu sonraki aşamaya bırakıldı.
