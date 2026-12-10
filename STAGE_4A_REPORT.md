# DBPilot – Aşama 4A · AdventureWorks2022 entegrasyonu

**Tarih** · 10 Aralık 2026

**Sonuç** · AdventureWorks2022, SQL Server 2022 Express üzerindeki ayrı `DBPILOTLAB` örneğine geri yüklendi. Türkçe DBPilot paneli veritabanını ve performans verilerini okudu. Ayrı AdventureWorks ikizlerinde 96 ölçüm ve 24 ısınma çalıştırması kaydedildi. Aday indeks bölgesel satış sorgusunu hızlandırdı. Ekleme ve güncellemenin medyan SQL süresi arttı. `DBPilot_Lab`, önceki ikizlerin içeriği ve 16 önceki deney dosyası doğrulandı.

## Yedek ve geri yükleme

| Denetim | Sonuç |
| --- | --- |
| Yerel dosya | `AdventureWorks2022.bak`, **209.838.080 bayt**. Adı ve boyutu Microsoft’un yayımladığı OLTP varlığıyla eşleşti. Sürüm kaydında yayımlanmış SHA-256 değeri bulunmadı. |
| Yerel SHA-256 | `d17567adb1521f972e1dc183a7216cea869c4580b5d75632425bcadbaf82ce5e` |
| Yedek başlığı | AdventureWorks2022 tam yedeği, başlık konumu 1, SQL Server ana sürümü 16, iç veritabanı sürümü 957, uyumluluk düzeyi 160, sağlama toplamı etkin. |
| Hedef | Windows Shared Memory ile `lpc:.\DBPILOTLAB`, SQL Server Express x64 `16.0.1000.6`. |
| Disk | Yedekteki veri dosyası **200 MiB**, günlük **72 MiB**. Kaynak için **272 MiB** gerekliydi. Kaynak ve iki ikizin başlangıç tahsisi toplam **816 MiB**. Denetim sırasında `C:` üzerinde **90.651.688.960 bayt** boş alan vardı. Deney yedekleri bu toplama dâhil değil. |
| Erişim ve bütünlük | SQL Server servisinin proje klasöründeki yedeğe erişimi `HEADERONLY`, `FILELISTONLY` ve `VERIFYONLY WITH CHECKSUM` ile doğrulandı. Hedef dosya dizinine ilişkin izin yeterliydi. Windows klasör izinleri değiştirilmedi. Geri yükleme sonrasında `DBCC CHECKDB WITH NO_INFOMSGS, DATA_PURITY` tamamlandı. |

Hedef veritabanı ve fiziksel dosya adları boşken `RESTORE ... WITH MOVE, CHECKSUM, RECOVERY` kullanıldı. Kaynak kurulum betiği aynı adla bir veritabanı mevcutsa durur. MDF ve LDF yalnız `MSSQL16.DBPILOTLAB` örneğinin veri dizinine yazıldı. İkizler, kaynak geri yüklendikten sonra ayrı bir `COPY_ONLY, CHECKSUM` yedeğinden oluşturuldu. [Microsoft AdventureWorks örnekleri](https://learn.microsoft.com/en-us/sql/samples/adventureworks-install-configure?view=sql-server-ver16) · [Microsoft’un sürüm varlıkları](https://github.com/microsoft/sql-server-samples/releases/tag/adventureworks) · [Yerel geri yükleme kanıtı](.dbpilot-stage4a/restore.json)

## Veritabanı envanteri

AdventureWorks2022’de **71 kullanıcı tablosu**, **760.837 satır**, **90 yabancı anahtar** ve `sys.indexes` üzerinde **173 indeks** saptandı. Kullanıcı tablolarında birincil anahtarı bulunmayan tablo yoktu. Boyutlar tablo verisi ve indekslerinin kullandığı sayfalardır. Veritabanı dosyasının tahsis edilen alanı ile kullanım toplamı farklı ölçümlerdir.

| Şema | Tablo | Satır | Kullanım (MiB) |
| --- | ---: | ---: | ---: |
| `dbo` | 3 | 1.597 | 6,44 |
| `HumanResources` | 6 | 934 | 0,52 |
| `Person` | 13 | 141.250 | 47,84 |
| `Production` | 25 | 349.895 | 34,27 |
| `Purchasing` | 5 | 13.426 | 1,37 |
| `Sales` | 19 | 253.735 | 31,46 |

`Sales.SalesOrderHeader` 31.465 satır ve 5 indeksle deneyin hedef tablosu oldu. `Sales.SalesOrderDetail` 121.317 satırla en büyük tablo ve sipariş başlıklarına `SalesOrderID` üzerinden bağlı. Sipariş başlığı müşteri, satış bölgesi, adres ve sevkiyat yöntemi ilişkilerini içeriyor. `Production.TransactionHistory` 113.443, arşiv tablosu 89.253 satır içeriyor. Envanter kaydı tüm tabloları, yabancı anahtarları, indeks sütunlarını ve kullanılan/tahsis edilen boyutları içeriyor. [Envanter](.dbpilot-stage4a/inventory.json)

## Türkçe DBPilot paneli ve indeks önerisi

- Veritabanı seçicisinde `AdventureWorks2022` bulundu. İşaretli satış sorgusu gerçek zamanlı Top SQL API’sinde **45 çalıştırma**, **30.870 mantıksal okuma** ve **314,256 ms toplam süre** ile eşleşti. Bunlar panelde gözlenen kümülatif sayaçlardır. Sunucu düzeyindeki metrik uç noktasında CPU ve bağlantılar için 22 dolu zaman aralığı okundu. [Panel API kanıtı](.dbpilot-stage4a/panel-api.json)
- Edge’de uygulama dili `tr`, seçilen veritabanı `AdventureWorks2022` idi. Türkçe Top SQL geçmişinde dört AdventureWorks satırı görüldü. Satış sorgusu canlı veriyle aynı `ed488d3cbb999e21` parmak izinden doğrulandı. [Türkçe Top SQL ekranı](.dbpilot-stage4a/panel-aw-topsql.png) · [Tarayıcı doğrulaması](.dbpilot-stage4a/browser.json)
- İlk indeks anlık görüntüsü isteğinde mevcut izleme hesabı AdventureWorks2022’ye giremedi. Onayla yalnız bu veritabanında mevcut hesaba `CONNECT`, `VIEW DATABASE PERFORMANCE STATE`, `VIEW DEFINITION` ve `VIEW SECURITY DEFINITION` verildi. Hesabın `Sales.SalesOrderHeader` tablosunda `SELECT`, `INSERT`, `UPDATE` ve `DELETE` yetkilerinin olmadığını doğruladım. Sonrasında anlık görüntüden aday okundu. [Yetki doğrulaması](.dbpilot-stage4a/monitor-permissions.json)
- SQL Server, `TerritoryID` eşitlik, `OrderDate` aralık ve `TotalDue` kapsanan sütun olacak şekilde bir indeks önerdi. SQL Server’ın bildirdiği **%97,58** sorgu iyileştiricisi tahminidir. Panelde **İndeks ≥ 100 arama** filtresi kapatıldığında öneri görüntülendi. Kaynakta çalıştırılan okuma aynı **1.675** sipariş ve **3.687.186,5903** `TotalDue` toplamını verdi. [Kaynak sorgu kanıtı](.dbpilot-stage4a/source-read.json) · [Türkçe indeks ekranı](.dbpilot-stage4a/panel-aw-missing-index.png)

## Deney motoru ve güvenlik

| Bileşen | Değişiklik |
| --- | --- |
| `profiles/lab.py` ve `profiles/adventureworks.py` | Kaynaklar, ikiz hedefleri, iş yükleri, parametreler ve indeks adayları ayrı tanımlandı. Varsayılan profil `lab`. |
| `safety.py` ve `twins.py` | Sabit yerel örnek ve veritabanı izin listesi genişletildi. Profil ile hedef eşleşmesi, ikiz sahipliği, dosya yolları, açık oturum ve uygulama kilidi denetleniyor. |
| `adventureworks_setup.py` | Yerel yedeğin üstverisini, diski ve boş hedefi denetleyen ilk kurulum komutu. |
| `benchmark.py` ve `results.py` | Aynı dönüşümlü deney döngüsü iki profili de çalıştırıyor. Plan sayaçları ifade ofseti, plan nesli ve oluşturma zamanı ile eşleştiriliyor. Raporlayıcı her profilin Baseline ve Candidate ölçümlerini eşleştiriyor. |

`DBPilot_AW2022_Twin_Baseline` ve `DBPilot_AW2022_Twin_Candidate` yalnız proje deneylerine ayrıldı. Kaynak ve ikizlerin **71 tablosu** birincil anahtar sırasıyla okunup satır sayıları ve SHA-256 özetleri karşılaştırıldı. `geography` ve `hierarchyid` değerleri ikili gösterimle karşılaştırıldı. Kolonlar, yabancı anahtarlar, kısıtlar, standart indeksler, tablo tetikleyicileri, kimlik sayaçları ve seçilen veritabanı ayarları eşleşti. Deney sonunda kaynak ve Baseline ilk durumuyla eşleşti. Candidate’ta veri ve kimlik sayaçları eşleşti ve tek indeks farkı aşağıdaki aday oldu. [Profil tanımları](lab/twin_engine/dbpilot_twin/profiles) · [Deney doğrulaması](.dbpilot-stage4a/experiment-validation.json)

```sql
CREATE INDEX [IX_AW2022_SalesOrderHeader_TerritoryID_OrderDate]
ON [Sales].[SalesOrderHeader] ([TerritoryID], [OrderDate]) INCLUDE ([TotalDue]);
```

Son salt okunur SQL kontrolünde kaynak, Baseline ve Candidate’ta bu indeksin sayısı sırasıyla `0 / 0 / 1` oldu. Başarılı koşudan sonra ayrıca incelenen örnek okuma planında Candidate bu indeksi kullandı. İndeks oluşturma süresi istemci ölçümünde **55,68 ms**, kullanılan alan **974.848 bayt**, ayrılan alan **1.056.768 bayt** oldu. [Regresyon ve indeks konumu](.dbpilot-stage4a/regression.json) · [Plan denetimi](.dbpilot-stage4a/experiment-validation.json)

## İlk karşılaştırmalı AdventureWorks deneyi

| İş yükü | Deney işlemi ve doğrulama |
| --- | --- |
| Okuma | Bölge `6` için `2013-07-01` dâhil, `2014-01-01` hariç, sipariş sayısı ve brüt toplam. Her ölçümde `1675` ve `3687186.5903`. |
| Ekleme | 256 mevcut siparişin müşteri, adres, sevk yöntemi ve tutarlarıyla yeni sipariş başlıkları. Deneyde boş `1–256` kimlik aralığı kullanıldı. Açık kimlik girişi oturumla sınırlı kaldı. Yazma geri alındı ve kimlik sayacı eşleşti. |
| Güncelleme | `60000–60255` aralığındaki 256 siparişin sipariş tarihi bir gün geriye alındı. Mevcut revizyon tetikleyicisi çalışır durumda kaldı. Yazma geri alındı. |

Dört ısınma sonrası her iş yükü için 16 çift çalıştırıldı ve Baseline/Candidate sırası dönüşümlü değiştirildi. Deney sırasında panel toplayıcıları geçici kapatıldı ve ardından geri açıldı. SQL Server genel önbelleği temizlenmedi. Aşağıdaki rakamlar izole kopyalardaki ölçümlerdir. [Toplayıcı durum kaydı](.dbpilot-experiments/panel-048e1163270945ab8e2dcf2ed037582f.json)

| İş yükü | SQL süresi Baseline medyan / p95 | SQL süresi Candidate medyan / p95 | CPU medyanı Baseline → Candidate | Mantıksal okuma medyanı Baseline → Candidate |
| --- | ---: | ---: | ---: | ---: |
| Okuma | 8,108 / 9,040 ms | 1,061 / 1,256 ms | 8,106 → 1,061 ms | 686 → 10 |
| Ekleme | 24,922 / 26,787 ms | 26,700 / 30,387 ms | 24,919 → 26,697 ms | 5.037 → 5.624 |
| Güncelleme | 15,713 / 17,589 ms | 20,635 / 22,350 ms | 15,713 → 20,634 ms | 950 → 2.077,5 |

Okuma medyan SQL süresi **%86,92** kısaldı, mantıksal okumalar **%98,54** azaldı. Ekleme medyanı **%7,13**, güncelleme medyanı **%31,32** uzadı. Yazma süreleri yalnız ifade yürütmesini içerir. Kalıcı işlemin `COMMIT` süresi ölçülmedi. İki ikiz aynı örneğin bellek, işlemci ve disk kaynaklarını paylaşıyor. İstemci süreleri ve kalıcı disk yazma ölçümleri farklı bir test protokolü gerektirebilir. Bu sonuçlar seçilen sorgulara ve 16 ölçüm çiftine aittir. [Tam koşu JSON](.dbpilot-experiments/a2366a005c074b1988940ed3be4defeb/results.json) · [Ham ölçümler](.dbpilot-experiments/a2366a005c074b1988940ed3be4defeb/samples.csv) · [Özet ve ortalamalar](.dbpilot-experiments/a2366a005c074b1988940ed3be4defeb/comparison.csv)

## Regresyon ve karşılaşılan sorunlar

- **16/16 Python testi geçti.** Kapsamda yanlış örnek/veritabanı, profiller arası indeks hedefi, mevcut AdventureWorks kaynağının üzerine yazma engeli, ikiz sahipliği, açık oturum ve iki profilin karşılaştırma çıktısı var.
- `DBPilot_Lab` için mevcut, sahipliği doğrulanmış iki ikizde üç iş yükü yeniden çalıştı. İki ölçüm çifti ve bir ısınma çiftiyle toplam **18 yürütme** doğrulandı. Bu regresyonda ikizler geri yüklenmedi. Kaynak, iki ikizin başlangıç ve son veri/şema/indeks özetleri ve 16 eski JSON/CSV dosyasının SHA-256 değerleri eşleşti. SQLEXPRESS’e bağlantı açılmadı. [Canlı regresyon kaydı](.dbpilot-stage4a/regression.json)
- İlk AdventureWorks koşusunda plan önbelleği sayacı doğrulanamadı. Ayrıca özetlemede hedef değişkeninin üzerine yazıldığı için ilk koşunun ayrıntıları son JSON/CSV dosyalarına aktarılamadı. İlk koşu sonuç karşılaştırmasına alınmadı. Sayaç eşleştirmesi genişletildi, özetleme hatası düzeltildi ve iki profil için regresyon testi eklendi. İkinci koşu 120 kayıtla tamamlandı. [İlk koşunun hata kaydı](.dbpilot-stage4a/first-experiment-failure.json)
- Türkçe Top SQL ekranı dakikalık farkların saklandığı geçmişi kullanır. Yeniden başlatma sonrasındaki ilk tur referans oluşturur. Gerçek zamanlı API sorguyu göstermişken geçmiş tablosunun dolması için yeni okuma yürütmeleri ve bir toplama turu gerekti.

## Yeniden çalıştırma

Tam AdventureWorks deneyi proje kökünden çalıştırılır. Betik önce hedef ikizlerin sahipliğini ve dosyalarını doğrular. Başka bir veritabanı aynı isimdeyse durur. `-Command prepare` yalnız başlangıç kopyalarını hazırlar. Varsayılan `lab` profili önceki sentetik iş yükünü korur. İlk kaynak kurulum komutu sanal ortamdan `python -m dbpilot_twin.adventureworks_setup` olarak çalıştırılabilir. Bu bilgisayarda kaynak zaten kurulu.

```powershell
& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -Profile adventureworks -Repetitions 16 -Warmups 4
```

Türkçe arayüzde `DBPILOTLAB` ve `AdventureWorks2022` seçildiğinde **Top SQL** ve **Eksik İndeksler** ekranları kullanılabilir. Adayın arama sayısı 100’ün altındaysa ilgili filtreyi kapatın. Yedek `*.bak`, yerel kanıtlar `.dbpilot-stage4a/` ve deney çıktıları `.dbpilot-experiments/` Git dışlamasına tabi. [Yerel panel](http://127.0.0.1:5275/login) · [Top SQL](http://127.0.0.1:5275/performance/topsql) · [Eksik İndeksler](http://127.0.0.1:5275/performance/missing-index)
