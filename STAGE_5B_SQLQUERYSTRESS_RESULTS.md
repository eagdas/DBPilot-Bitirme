# DBPilot 5B — SQLQueryStress karşılaştırma tanısının sonuçları

**Tanı, ilk ölçüm kolunda ön kayıtlı sayaç denetimi nedeniyle durdu.** Tek istemcili iki araç ön denetimi geçti. Ardından ilk Python kolunda 1.200 çağrı tamamlandı, ancak başlangıç anında sorgunun SQL plan sayacı yoktu. Dolayısıyla geçerli ölçüm bloku sayısı **0/6** kaldı. SQLQueryStress’in ölçüm koluna geçilmedi. İstemciler arası fark ve her aracın kendi tekrarlarındaki dalgalanma ölçülemedi. [Ön kayıtlı tanı planı](STAGE_5B_SQLQUERYSTRESS_DIAGNOSTIC.md) · [Kapanış kaydı](.dbpilot-validation/sqlstress-diagnostic/run-c4c6dd0371484c7eaa98298e4f6230b9/session.json)

## Ortam ve zaman çizelgesi

- 11 Aralık 2026, Türkiye saatiyle **18:35:58–18:40:09**. İlk canlı ön denetim ile son koşunun kapanışı arasında **4 dk 10 sn** geçti. 30 dakikalık üst sınır aşılmadı. Ön denetimdeki iki başarısız girişim saklandı. Ölçüm başladıktan sonra yeni koşu açılmadı.
- SQL Server `16.0.1000.6` Express, `lpc:.\DBPILOTLAB`. Tek fiziksel hedef `DBPilot_5B3_Lab_B`. Bağlantılar Shared Memory ve Windows bütünleşik kimliğiyle (`NTLM`) açıldı. Bir Python/ODBC 17 ya da `sqlstresscmd` 0.9.23/Microsoft.Data.SqlClient 6.1.5 işçisi sırayla çalıştı. Hedefi açık tutmak için yük üretmeyen ayrı bir oturum, iki aracın ortak koşulu olarak tutuldu.
- İki araç aynı salt okunur `siparis_okuma` sorgusunu ve tipli parametreleri kullandı. Python beklenen `(14, 21)` sonucunu doğruladı. Düzeltilmiş SQLQueryStress ön denetiminin etiketli SQL ifadesi için bir yürütme ve bir dönüş satırı sayaçla doğrulandı. Her iki araç aynı sorgu özeti `0x2746EEEBF510C0F4`, plan özeti `0xE9AB60C9233E00C8` ve `set_options=4347` ile ön denetimi geçti. [Python ön denetimi](.dbpilot-validation/sqlstress-diagnostic/run-c4c6dd0371484c7eaa98298e4f6230b9/verify-A/summary.json) · [SQLQueryStress ön denetimi](.dbpilot-validation/sqlstress-diagnostic/run-c4c6dd0371484c7eaa98298e4f6230b9/verify-B/summary.json)

## Doğrulanan bulgular

| Gözlem | Kanıt ve anlamı |
| --- | --- |
| **SQLQueryStress’in çağrı sayacı tek başına başarı kanıtı vermiyor.** | İlk iki B ön denetiminde CSV bir tamamlanan çağrı bildirdi. Başlangıçta görülen bir SQL plan kaydı, süreç kapandıktan sonra iki girişimde de gözlemden kayboldu. Bu çağrılar kıyaslamaya alınmadı. [İlk ön denetim](.dbpilot-validation/sqlstress-diagnostic/run-aa02bef09f0a4794a9c1da6f87eab2c9/verify-B) · [İkinci ön denetim](.dbpilot-validation/sqlstress-diagnostic/run-2817a90c491946c3b246890507a9fe67/verify-B) |
| **Hedefte `AUTO_CLOSE` açık ve ön denetimlerde ikiz tekrar açıldı.** | SQL Server günlüğü ilk iki B ön denetimi çevresinde ikizin tekrar açıldığını kaydetti. Boşta açık bağlantı tutulduğunda her iki aracın birer çağrısının plan ve sayaç farkı doğrulandı. SQL yapılandırması değiştirilmedi. Microsoft, otomatik kapanmanın plan önbelleğini silebildiğini belgeliyor. [Süzülmüş SQL Server günlüğü](.dbpilot-validation/sqlstress-diagnostic/preflight-server-log.json) · [Microsoft `AUTO_CLOSE` belgesi](https://learn.microsoft.com/en-us/sql/relational-databases/policy-based-management/set-the-auto-close-database-option-to-off?view=sql-server-ver17) |
| **İstemcilerde oturum ayarları uygulamada farklı başladı.** | SQLQueryStress’in canlı oturum yoklamasında `LOCK_TIMEOUT=-1` görüldü. Python `5000` ms kullandı. Hedef koruması sonrasında SQLQueryStress sorgusunun dış paketinde oturum seçenekleri açıkça uygulandı ve ön denetim geçti. Bu `SET` komutlarının süresi SQLQueryStress istemci kronometresine girebilir. Ortak SQL ölçüsünün izlediği iç ifade aynı kaldı. [Bağlantı tanısı](.dbpilot-validation/sqlstress-diagnostic/live-preflight-context/context.json) · [Tanı girdisi](scripts/Prepare-DBPilotSqlStressDiagnostic.py) |
| **Hedefi açık tutmak ölçüm öncesindeki plan yokluğunu bütünüyle önlemedi.** | İlk ölçüm kolu 48 ısınma çağrısı ve 1.200 ölçüm çağrısı yürüttü. Başlangıç yoklamasında etiketli plan yoktu. Bitişte bir plan, 1.200 yürütme ve 1.200 satır görüldü. Başlangıç ve bitişte aynı plan kaydının sayaç farkı doğrulanamadığı için kol geçersiz sayıldı. Günlükte ilk ölçüm kolu esnasında hedef ikizin tekrar açıldığına ilişkin kayıt yok. [Sayaç sınırları](.dbpilot-validation/sqlstress-diagnostic/run-c4c6dd0371484c7eaa98298e4f6230b9/block-01-1-A/boundaries.json) · [Microsoft plan sayaç kapsamı](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16) |

## Yarım kalan Python kolunun ham ölçüleri

| Ölçüm kapsamı | Kaydedilen değer |
| --- | ---: |
| Tamamlanan ve sonucu doğrulanan Python çağrısı | 1.200 |
| Ölçüm döngüsü duvar süresi | 8,443 sn |
| Python istemci ortalaması / medyan / p95 | 7,015 / 7,025 / 8,969 ms |
| Başlangıç SQL plan kaydı / bitiş SQL plan kaydı | 0 / 1 |
| Yalnız bitiş planındaki SQL toplam süre / CPU | 7,518 / 7,472 sn |
| Yalnız bitiş planındaki mantıksal / fiziksel okuma | 197.264 / 0 |
| Python oturumundaki beklemeler | `SOS_SCHEDULER_YIELD` 53 ms, `MEMORY_ALLOCATION_EXT` 7 ms, kilit beklemesi 0 ms |

Python gecikmeleri tek ölçüm kolundaki çağrıların dağılımını gösterir. Tekrarlar arasındaki dalgalanmayı ölçmek için önceden planlanan bağımsız karşılaştırma blokları gerekir. Bitiş planından aritmetik olarak 6,265 ms/yürütme hesaplanabilir, ancak başlangıç planı eksik olduğundan bu sayı doğrulanmış SQL ölçüsü veya istemciyle zaman farkı olarak kullanılmadı. SQLQueryStress’in tek çağrılık ön denetimleri 1.200 çağrılık Python ölçümüyle kıyaslanmadı. [Python ham kayıt özeti](.dbpilot-validation/sqlstress-diagnostic/run-c4c6dd0371484c7eaa98298e4f6230b9/block-01-1-A/python.json)

## Kök neden, belirsizlik ve akademik durum

Hedefin açılıp kapanması, bu deneyin ilk ön denetimlerinde plan gözlemini etkiledi. SQLQueryStress’in kısa ömürlü işlemleri nedeniyle uç ölçümün SQL planının ömrüne bağımlı olduğu görüldü. Bu, önceki 5B.5 A/A dalgalanmasının kök nedenini belirlemiyor. Hedef açık tutulduğu sırada meydana gelen plan yokluğunun nedeni doğrulanamadı. Planın dışarı atılması, başka önbellek olayları veya gözlem zamanlaması olası açıklamalar olarak kaldı. Olay sırasında sorgu planının şeklinin değiştiğini veya Express’in kaynak tavanına ulaşıldığını gösteren veri yok.

İki araç arasında süre veya değişkenlik üstünlüğü, ±%5 A/A eşdeğerliği ve %5 ölçüm ek yükü için karar verilemedi. Ölçümden eğitim etiketi üretilmedi. Yeni bir karşılaştırmanın ön koşulu, ısınma sonunda planın hazır olduğunu ölçüm başlamadan doğrulayan ve sınır yoklaması sırasında plan kaybını kayda alan bir ön denetimdir. İstemci saati ile SQL motor sayacının kapsamları ayrı kalmalıdır.

## Bütünlük ve yeniden üretim

İkizin veri, şema ve indeks özetleri başlangıç ve bitişte eşleşti. 5B.5’in ilk oturumundaki **23 kanıt dosyası**, ön kayıt altındaki **35 kaynak dosyası**, pilot ön kaydı ve SQLite deneyim hafızası önce ve sonra SHA-256 ile doğrulandı. Kapanışta 5B–5B.5 arşivlerindeki toplam **5.176 dosya** mevcut manifestlerle yeniden eşleştirildi. 5B.5’in sonraki oturumları açılmadı. Kaynak veri tabanlarına ve kişisel `SQLEXPRESS` örneğine bağlanılmadı. Oturumlar normal kapandı.

Üç girişimin **43 yeni kanıt dosyasının** manifesti doğrulandı. Ayrıca 74 dijital ikiz ve 12 deneyim hafızası testi geçti. Ölçüm ve ham günlükler yerel Git dışlama alanında duruyor. [Kullanılan yürütme betiği](scripts/Invoke-DBPilotSqlStressDiagnostic.py) · [Ölçüm kanıt manifesti](.dbpilot-validation/sqlstress-diagnostic/run-c4c6dd0371484c7eaa98298e4f6230b9/sha256.json) · [Bağlantı ve SQL günlükleri manifesti](.dbpilot-validation/sqlstress-diagnostic/forensic-evidence-sha256.json)

Çevrimdışı özetleme, mevcut koşunun dosyalarını doğrular ve tam blok yoksa karşılaştırma istatistiği üretmez. [Özetleme betiği](scripts/Summarize-DBPilotSqlStressDiagnostic.py)

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
& $python -X utf8 .\scripts\Summarize-DBPilotSqlStressDiagnostic.py `
    .\.dbpilot-validation\sqlstress-diagnostic\run-c4c6dd0371484c7eaa98298e4f6230b9
```
