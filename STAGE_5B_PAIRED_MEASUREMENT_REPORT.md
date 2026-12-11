# DBPilot 5B — Python ve C# eşleştirilmiş ölçüm aracı

**Canlı Python/C# tanısı tamamlandı.** İki araç da ±%5 A/A eşdeğerlik ve %5 XE ek yükü kapılarını geçti. İki karşılaştırma blokunda SQL motoru ve istemci ortalamaları yakın seyretti. Çalışma 11 Aralık 2026’da Türkiye saatiyle **21:23:44–21:44:22** arasında, başlatma düzeltmesi dâhil **20 dk 39 sn** sürdü. Geçici XE oturumları kaldırıldı. [Canlı koşu ve kapanış](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/session.json) · [Önceki keşifsel analiz](STAGE_5B_XE_EXPLORATORY_REPORT.md)

## Uygulanan araç

Bağımsız C# işçisi `net10.0` hedefiyle mevcut SDK `10.0.404` ve yerel `Microsoft.Data.SqlClient` paketi `6.1.5` kullanılarak derlendi. NuGet kaynakları kapalı tutuldu. Program veya paket kurulumu yapılmadı. C# ve bağımsız Python tanı işçisi aynı salt okunur `siparis_okuma` SQL dosyasını, oturum `SET` dosyasını ve sahiplik kontrolünü kullanıyor. Bu kod mevcut Python ölçüm motorunun dışında. [C# işçisi](lab/paired_measurement/Program.cs) · [Python tanı işçisi](lab/paired_measurement/python_worker.py) · [Ortak sorgu sarmalayıcısı](lab/paired_measurement/measure.sql)

| Konu | Her iki araç için ölçüm kuralı |
| --- | --- |
| Hedef | Yalnız `lpc:.\DBPILOTLAB` ve sahipliği doğrulanan `DBPilot_5B_AutoClose_Lab`. SQL Server 16 Express, Shared Memory ve `AUTO_CLOSE OFF` bağlantı sırasında doğrulanır. |
| Bağlantı ömrü | Kol başına bir Windows kimlikli bağlantı. Havuzlama kapalı. Aynı açık oturumda 48 ısınma çağrısı, `GO` sinyalinin ardından ölçüm ve sonunda normal kapanış. İki sağlayıcının oturum seçenekleri ve bağlantı nitelikleri ön denetimde karşılaştırılır. |
| İş yükü | `1372`, `2024-01-01`, `2025-01-01`, `NL` değerleri. SQL iç ifadesindeki türler `int`, `date`, `date`, `char(2)`. Her çağrı `(14, 21)` sonucu için doğrulanır ve aynı sonuç kümesi tüketme kuralı kullanılır. |
| Zamanlama | İşçi içinde monoton saatle ölçüm döngüsü ve çağrı gecikmesi kaydedilir. Bağlantı açma, hazırlık, ısınma, kapanış, süreç süresi ve dosya yazımı ayrı tutulur. Ayrıntılı `execute` ve sonuç tüketimi zamanlaması yalnız kısa ön koşuda yapılır. |
| Motor ölçüsü | Yalnız hedef ikiz ve koşuya ait etiketli `SELECT` çağrıları XE ile yakalanır. Motor süresi ve CPU, istemci gecikmesinden ayrı kalır. Kayıp veya mükerrer olay denetimi ve oluşturulan XE oturumunun normal kapanışta kaldırılması yürütücüye bağlıdır. |

## Canlı tanı ön kaydı

Yürütücü canlı bağlantıdan önce derleme özetini, çağrı sayılarını, kol sırasını ve durdurma kurallarını ayrı bir koşu klasörüne yazdı. [Ön kayıt](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/preregistration.json) · [Yürütme kodu](scripts/Invoke-DBPilotPairedMeasurement.py)

| Aşama | Önceden belirlenen kapsam |
| --- | --- |
| Ön denetim | İki işçide 48 ısınma ve 160 ayrıntılı ölçüm çağrısı. Ortak oturum kuralları, beklenen sonuç, XE olay türü ve çağrı sayısı doğrulanır. |
| Kalibrasyon | 3, 5, 8, 10, 13 ve 15. dakikalarda altı blok. Her blokta araç başına bir XE kapalı ve iki XE açık kol. Ölçüm başına 1.200 çağrı. Araç ve kol sıraları dengeli. |
| Kabul | Aynı araçta iki XE açık kolun aktarım oranı ve XE açık/kapalı süre oranı ayrı değerlendirilir. A/A için %95 güven aralığının tamamı ±%5 içinde, XE ek yükü için üst sınır en çok +%5 olmalıdır. Yeniden örnekleme birimi bloktur. |
| Koşullu kıyas | Yalnız iki aracın da iki kapısı geçerse 18. ve 20. dakikalarda `ABBA` ve `BAAB` blokları. Aynı sınır koşullarıyla SQL motoru ve istemci ölçüleri ayrı raporlanır. |
| Durdurma | En fazla 30 dakika. Kayıp olay, eksik çağrı veya oturum kapsamı hatasında yeni kol açılmaz. Yalnız bu koşunun geçici XE oturumu kaldırılır. |

## Başlangıç kontrolleri

- C# derlemesi sıfır hata ve sıfır uyarıyla tamamlandı. Yerel SqlClient derlemesi çevrimdışı başlangıç kontrolünde yüklendi. Geçersiz koşu kimliği SQL bağlantısı aşamasından önce reddedildi. [Yerel C# derleme çıktısı](.dbpilot-validation/paired-measurement/build/bin/PairedMeasure/release/PairedMeasure.dll)
- Önceki oturumun kredi engeli sonrasında eksik Python başlangıç kontrolü tamamlandı. `pyodbc 5.5.0` yüklendi ve Python kaynakları sözdizimi denetiminden geçti. Yerel C# derlemesinin SHA-256 değeri eşleşti ve derleme tekrarlanmadı.
- Ortak `SELECT` ifadesi mevcut laboratuvar sorgusuyla bire bir eşleşti. 5B.5 ön kaydına bağlı 35 kaynak dosyası ve SQLite deneyim hafızasının özeti karşılaştırıldı. [Ortak sorgu](lab/paired_measurement/siparis_okuma.sql) · [Önceki pilot](STAGE_5B5_REPORT.md)
- İlk canlı girişimde Windows sanal ortam başlatıcısının süreç kimliği, SQL Server'a bağlanan CPython işçisinin süreç kimliğinden farklıydı. Durdurma denetimi ölçüm başlamadan devreye girdi. İşçinin aktardığı gerçek süreç kimliği, SQL oturum kimliği, uygulama adı ve açık işlem sayısıyla birlikte eşleştirildi. İlk girişimin geçici XE oturumu kaldırıldı. Kalan doğrulama, ilk başlatmanın **21:23:44** bütçe başlangıcını kullandı. İlk girişimde ölçüm kolu çalışmadı. [İlk girişim ve kapanış](.dbpilot-validation/paired-measurement/run-4998e03d90714ab0bbb58f170145e688/session.json)
- Devam oturumunda iki işçi aynı `Shared memory`, `NTLM`, `READ COMMITTED`, `@@OPTIONS=21880`, 4.096 bayt paket ve 5.000 ms kilit zaman aşımı değerleriyle bağlandı. Her işçi 48 ısınma ve 160 ölçüm çağrısı yürüttü. Her 160 çağrı, 160 `sp_statement_completed` olayıyla eşleşti. [Python ön koşusu](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/preflight-A/result.json) · [C# ön koşusu](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/preflight-B/result.json)

| Ayrıntılı ön koşu | SQL ifade ortalaması | İstemci ortalaması | Bağlantı açma | Bağlantı kapatma | Ham dosya yazımı |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python / ODBC 17 | 6,395 ms | 7,035 ms | 27,921 ms | 1,336 ms | 2,632 ms |
| C# / SqlClient | 6,306 ms | 7,242 ms | 85,362 ms | 3,616 ms | 7,877 ms |

`execute` ortalamaları Python için 7,011 ms, C# için 7,235 ms oldu. Sonucun tüketilmesi olarak kaydedilen bölüm sırasıyla 0,025 ve 0,007 ms idi. Sağlayıcılar ilk satırı farklı aşamalarda arabelleğe alabilir. Bu ayrıntılı ön koşu, iki sağlayıcının `execute` ve sonuç tüketimi sürelerini ayrı ayrı kıyaslamak için yeterli değil. Ana istemci saati iki bölümün toplamını kapsıyor. [Ön koşu ham dosyaları](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a)

## A/A ve XE ek yükü

Altı kalibrasyon bloku toplam **43.200 ölçüm çağrısı** içerdi. Her araç, her blokta bir XE kapalı ve iki XE açık kol çalıştırdı. XE açık kollardaki 28.800 çağrı motor olaylarıyla eşleşti. Isınma çağrıları ölçüme alınmadı. Güven aralıkları, 10.000 yeniden örneklemede çağrılar yerine altı deney blokunu kullandı. [Bloklar ve ham kabul hesapları](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/session.json)

| Araç | A/A aktarım farkı | A/A %95 güven aralığı | XE ek yükü | XE ek yükü %95 güven aralığı |
| --- | ---: | ---: | ---: | ---: |
| Python / ODBC 17 | −%1,00 | [−%2,78, +%0,69] | −%0,12 | [−%2,51, +%1,87] |
| C# / SqlClient | +%0,16 | [−%2,82, +%2,57] | +%0,70 | [−%1,22, +%2,32] |

A/A aktarım oranı, çağrı sayıları eşit olan iki XE açık kolun aktarım hızlarından hesaplandı. XE ek yükü için iki açık kolun döngü süresinin geometrik ortalaması, aynı bloktaki kapalı kolun döngü süresine bölündü. İki araçta A/A aralığı da ±%5 içinde ve XE ek yükü aralığının üst sınırı +%5 altında kaldı. C#’ın bir A/A bloğu **−%6,32** ölçüldü. Kabul kararı ön kayıttaki blok düzeyi güven aralığına dayandı. Bu kapılar mevcut oturumun koşulları için geçildi. Önceki SQLQueryStress karşılaştırmasının sonucu değişmedi. [Ön kayıt](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/preregistration.json) · [Önceki XE sonucu](STAGE_5B_XE_VALIDATION_REPORT.md)

## İstemciler arası karşılaştırma

`ABBA` ve `BAAB` blokları sırasıyla 21:41:44 ve 21:43:44 için planlandı. İki blokta araç başına dört kol ve **4.800** ölçüm çağrısı tamamlandı. Tablodaki p95 değerleri, eşit çağrı sayılı kolların p95 değerlerinin ortalamasıdır. C#/Python farkı, blok içi araç oranlarının geometrik birleşimidir. [Karşılaştırma kolları](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/session.json) · [Blok düzeyi sayısal özet](.dbpilot-validation/paired-measurement/analysis/summary.json)

| Ölçüm | Python | C# | C#/Python farkı |
| --- | ---: | ---: | ---: |
| SQL ifade süresi ortalaması | 6,420 ms | 6,502 ms | +%1,27 |
| SQL CPU süresi ortalaması | 5,663 ms | 5,648 ms | −%0,32 |
| İstemci gecikmesi ortalaması | 7,034 ms | 7,091 ms | +%0,81 |
| İstemci p95 | 8,018 ms | 8,436 ms | +%5,19 |
| Çağrı başına mantıksal sayfa okuması | 160,00 | 162,43 | +%1,52 |

C# istemci ortalaması `ABBA` blokunda Python’dan 0,134 ms uzundu. `BAAB` blokunda 0,019 ms kısaydı. Ortalama istemci farkının yönü blok sırasıyla değişti. Her iki araçta da fiziksel okuma ve yazma sayacı sıfırdı. C# istemci p95’i bu iki blokta daha yüksekti. İki blok, bir sağlayıcının genel hız üstünlüğünü veya iki sağlayıcı arasında ±%5 eşdeğerliği değerlendirmek için yetersizdir. Yukarıdaki %5 kapıları her aracın kendi A/A ve XE ek yükü ölçümlerine aittir. [İki blokun ayrı değerleri](.dbpilot-validation/paired-measurement/analysis/summary.json)

## Tekrar değişkenliği ve ölçüm sınırları

Altı kalibrasyon blokunun her birindeki iki XE açık kolun ortalaması alındı. Aşağıdaki değişim katsayısı, bu altı blok ortalamasının örnek standart sapmasının kendi genel ortalamasına oranıdır. Çağrılar ayrı deney tekrarı olarak sayılmadı. [Kalibrasyon verileri ve türetim](.dbpilot-validation/paired-measurement/analysis/summary.json) · [Çevrimdışı özet betiği](.dbpilot-validation/paired-measurement/analysis/summarize.py)

| Ölçüm | Python değişim katsayısı | C# değişim katsayısı |
| --- | ---: | ---: |
| SQL ifade ortalaması | %0,77 | %1,27 |
| SQL CPU ortalaması | %2,24 | %2,30 |
| Mantıksal okuma ortalaması | %0,77 | %1,09 |
| İstemci ortalaması | %0,99 | %1,79 |
| İstemci p95 | %3,07 | %4,33 |

Bu oturumda C# blok ortalamaları daha çok değişti. CPU değerleri çağrı başına 0, 15.000 ve 16.000 µs basamaklarında görüldü. CPU sonuçları blok toplamları üzerinden yorumlandı. Tek bilgisayar, tek sorgu ve yakın zaman dilimleri genel sürücü performansı konusunda sınırlı kanıt sağlar. Isınma ve ölçüm bağlantısı korunmuş olsa da sürücüler yürütme ve sonuç arabellekleme işini farklı yapabilir.

| Karşılaştırma kollarındaki ayrı sürelerin ortalaması | Python | C# |
| --- | ---: | ---: |
| Bağlantı açma | 62,017 ms | 72,358 ms |
| Bağlantı kapatma | 1,092 ms | 4,063 ms |
| Ham dosya yazımı | 5,425 ms | 7,907 ms |
| 1.200 çağrılık ana ölçüm döngüsü | 8,455 sn | 8,516 sn |
| Toplam dış süreç süresi | 9,063 sn | 9,234 sn |

Ana ölçüm saati, işçiye `GO` gönderildikten sonra çalıştı. Bağlantı açma, kapanış ve çıktı yazma süreleri ana döngü zamanına dâhil edilmedi. Önceki XE incelemesinde görülen CLI süreç ömrü farkının ana kıyasa girmesi bu tasarımla engellendi. [İşçi ve dış süreç zamanları](.dbpilot-validation/paired-measurement/analysis/summary.json) · [Önceki CLI zamanlama incelemesi](STAGE_5B_XE_EXPLORATORY_REPORT.md)

## Kapanış ve bütünlük

34 XE başlatma döneminde **38.720** motor olayı okundu. Bu toplam 320 ön koşu, 28.800 XE açık kalibrasyon ve 9.600 karşılaştırma çağrısını kapsar. Mükerrer olay sırası ve sıfırdan farklı XE kayıp sayacı görülmedi. İki girişime ait geçici XE oturumu adlarından sunucu kataloğunda ve etkin listede kayıt kalmadığı ayrı salt okunur sorguyla doğrulandı. `DBPilot_5B_AutoClose_Lab` çevrimiçi kaldı ve `AUTO_CLOSE OFF` ayarı korundu. İkizin veri, sütun ve indeks özetleri ile eski veri tabanı ve XE envanteri eşleşti. [Ana koşunun SHA-256 manifesti](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/sha256.json)

Önceki 5B, AUTO_CLOSE ve XE arşivlerindeki **5.435** dosya ile bu tanının iki girişimindeki **364** dosyanın SHA-256 özetleri doğrulandı. 5B.5 ön kaydı, bağlı kaynakları ve SQLite deneyim hafızası korundu. Yeni program veya paket kurulmadı, sistem ayarı değiştirilmedi, kaynak veri tabanlarına ve kişisel `SQLEXPRESS` örneğine bağlanılmadı. Eğitim etiketi üretilmedi. [Kapanış ve bütünlük alanları](.dbpilot-validation/paired-measurement/run-47f40ac37998467da241549fa223038a/session.json)
