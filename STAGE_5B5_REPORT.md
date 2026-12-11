# DBPilot 5B.5 — Tek istemcili Express pilotu

**İlk oturum tamamlandı.** 11 Aralık 2026’da Türkiye saatiyle 18:09:13–18:13:30 arasında çalıştı ve 4 dk 17 sn sürdü. Dört ana blok ve ayrı bir tanı bloğu tamamlandı. Üç sonraki oturum henüz açılmadı. [Oturum özeti](.dbpilot-stage5b5/session-01/session.json)

## Ön kayıt ve ölçüm

Ön kayıt dört ayrı zaman dilimi ve toplam **35 dakika** tanımlar. Her oturuma 8 dk 45 sn ayrıldı. Son 30 saniye bütünlük denetimi ve kanıtın kapatılması için ayrıldı. Kullanılmayan süre sonraki oturuma aktarılmaz. Bu çalışmada yalnız birinci oturum açıldı. Pilot herhangi bir kabul kararı, indeks deneyi veya eğitim etiketi üretmez. [Kök neden planı](STAGE_5B_ROOT_CAUSE_ALTERNATIVES.md) · [Kilitlenen ön kayıt](.dbpilot-stage5b5/preregistration.json)

Her ana blokta yalın referans `ref` ve aynı ertelenmiş ikili ölçümü kullanan A/A kolları `a` ve `b` var. Oturumda 8 ve 16 saniyelik pencerelerin her birinden ikişer blok bulunur. Bir çağrı, pencere içinde dönüp doğrulanırsa aktarım hızına girer. Pencereyi aşan son çağrı ayrı kaydedilir. Aktarımda sabit pencere payda olarak kullanılır. A/A oranı `b/a`, ikili kayıt ek yükü oranı `ref/a` olarak hesaplanır. Onay için öngörülen ±%5 eşdeğerlik bandı, +%5 kayıt ek yükü sınırı ve %95 güven aralığı değişmedi. Bir oturumda pencere başına iki blok olduğu için yalnız betimsel oranlar raporlanır.

Tek istemci, sabit parametreli `siparis_okuma` sorgusunu çalıştırır. Sonuç her çağrıda 14 sipariş ve 21 durum sağlama değeriyle doğrulanır. Her kolda aynı B ikizi, aynı yedeğin geri yüklenmesi, kümelenmiş indeks üzerinden aynı tam veri taraması ve 48 ısınma çağrısı kullanılır. Mevcut sabit pencere yürütücüsü her ana kolda Python işçi CPU süresi, Windows toplam CPU doluluğu ve SQL oturumunun CPU, okuma ve bekleme sayaçlarını ölçer. Ham gecikme yalnız kayıtlı kollarda tutulur.

Ayrıntılı tanı ayrı bir bloktur. Aynı süreli üç ikili kayıt kolunun biri gözlemcisiz, ikisi gözlemcilidir. Gözlemci yalnız ölçüm sınırlarında plan kuşağı ve plan özeti, ifade yürütme sayaçları, dosya G/Ç, tampon sayfaları, süreç belleği, bellek tahsisi bekleyen sorgular ve çevrimiçi SQL zamanlayıcılarının kuyruklarını okur. Ana ölçüm kollarında bu gözlemci çalıştırılmaz. SQL ifade süresi, gerçek çağrı sayısı ile plan sayaçları eşleşirse istemci ortalamasıyla karşılaştırılır. Her iki ortalama da tamamlanıp pencereyi aşan son çağrıyı içerir. Bu karşılaştırma, birincil pencere aktarımından ayrıdır. [Mevcut sabit pencere yürütücüsü](lab/twin_engine/dbpilot_twin/scientific/fixed_window.py) · [5B.5 oturum düzeni](lab/twin_engine/dbpilot_twin/scientific/express_pilot.py) · [SQL tanı sayaçları](lab/twin_engine/dbpilot_twin/scientific/reliability_probe.py)

## Birinci oturum sonuçları

Ana blokların 12 kolunda pencere içinde 21.381 çağrı tamamlandı. Ayrı tanının üç kolunda 6.791 çağrı tamamlandı. Bütün kollar saat geçerliliği denetimini geçti. Ana blok pencerelerini aşan 12 son çağrı, birincil aktarım ve gecikme hesaplarına girmedi. [Ana blok özetleri](.dbpilot-stage5b5/session-01/session.json)

| Ana blok | Pencere | Yalın / A / B hızı, çağrı/sn | A/A farkı `B/A − 1` | İkili kayıt ek yükü `yalın/A − 1` |
| --- | ---: | ---: | ---: | ---: |
| 1 | 8 sn | 155,25 / 152,88 / 154,25 | +%0,90 | +%1,55 |
| 2 | 16 sn | 158,31 / 149,00 / 149,88 | +%0,59 | +%6,25 |
| 3 | 16 sn | 143,94 / 144,44 / 151,50 | +%4,89 | −%0,35 |
| 4 | 8 sn | 130,50 / 133,13 / 152,50 | +%14,55 | −%1,97 |

Geometrik A/A farkı 8 saniyede +%7,51, 16 saniyede +%2,72 oldu. İkili kayıt ek yükü medyanı sırasıyla −%0,21 ve +%2,95 idi. İki 16 saniyelik blokta kol sırası aynıydı. İki blok/pencere ve tek zaman dilimi, pencere süresinin kararlılığı iyileştirdiği veya kayıt ek yükünün %5 içinde kaldığı sonucuna yetmez. [Blok sırası ve ham kayıtlar](.dbpilot-stage5b5/session-01)

### İstemci süresi ve SQL ifade süresi

| Tanı kolu | Eşleşen yürütme | Python/ODBC çağrı ortalaması | SQL ifade ortalaması | İstemci ile ifade süresi farkı |
| --- | ---: | ---: | ---: | ---: |
| Gözlemli A | 2.361 / 2.361 | 6,756 ms | 6,110 ms | 0,646 ms |
| Gözlemli B | 2.315 / 2.315 | 6,889 ms | 6,226 ms | 0,663 ms |

İki kolda aynı plan özeti görüldü. Başlangıç ve bitişte birer plan kaydı vardı, plan anahtarı kaybı veya ilavesi gözlenmedi. B kolunda istemci ortalaması 0,133 ms, SQL ifade ortalaması 0,116 ms daha uzundu. Kapsam farkında sonuç tüketimi, ODBC, istemci zamanlaması ve SQL ifade sayacının kapsamadığı işlemler var. Fark, saf Python ek yükü tahmini olarak kullanılamaz. Önbellekteki ifade CPU sayacı ve oturum CPU sayacı farklı toplamlar verdi. Karşılaştırmada sayaç kapsamı ve milisaniye çözünürlüğü ayrı tutuldu. [Tanı ham kaydı](.dbpilot-stage5b5/session-01/diagnostic/block.json) · [Microsoft sorgu sayacı süreleri](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql?view=sql-server-ver16)

En büyük farkın görüldüğü 4. ana blokta A/B için Windows toplam CPU doluluğu %25,53/%14,13, Python işçisi CPU zamanı 484/281 ms ve SQL oturumu CPU zamanı 6.125/6.314 ms oldu. Aynı sürede tamamlanan çağrı sayısı A/B için 1.065/1.220 idi. Böylece hem istemci hem de çağrı başına SQL oturumu CPU’su farklılaştı. Ana kolda ayrıntılı plan izlemesi bulunmadığından bu farkı plan değişimine veya işletim sistemi çekişmesine atamak mümkün değil. Ayrıca 2. blok A kolunda çağrı başına yaklaşık 179 mantıksal okuma görülürken aynı bloğun diğer kollarında yaklaşık 162 okuma vardı. Bu, sonraki zaman dilimlerinde izlenecek bir SQL çalışma miktarı farkıdır. [Dördüncü blok](.dbpilot-stage5b5/session-01/main-04/block.json) · [İkinci blok](.dbpilot-stage5b5/session-01/main-02/block.json)

### Kaynak ve gözlem maliyeti

- Dört ayrıntılı sınır örneğinin tamamında sekiz çevrimiçi SQL kullanıcı zamanlayıcısında hazır işçi ve iş kuyruğu sıfırdı. Gözlemli kollarda `SOS_SCHEDULER_YIELD` 19 ve 17 ms birikti. Ana ölçüm kollarında kilit beklemesi ve oturum fiziksel okuması sıfırdı. Sınır anlık görüntüleri pencere içindeki kısa kuyrukları kapsamaz.
- Sınır örneklerinde SQL bellek taahhüdü yaklaşık 771 MiB düzeyinde sabitti. Bellek tahsisi bekleyen sorgu ve fiziksel bellek baskısı bayrağı görülmedi. İki gözlemli kolda dosya seviyesinde 3 ve 1 veri okuması görüldü. Bu okumalar 14 ve 1 ms dosya beklemesine karşılık geldi. Sorgu ifade sayacında fiziksel okuma sıfırdı. Bu iki kapsam birlikte, tek istemcili bu kısa oturumda sürekli bellek veya disk baskısını desteklemiyor. [Ham kaynak örnekleri](.dbpilot-stage5b5/session-01/diagnostic/block.json) · [Microsoft bellek tahsis sayaçları](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-resource-semaphores-transact-sql)
- SQL, sekiz mantıksal işlemci ve sekiz çevrimiçi zamanlayıcı bildirdi. Oturum sonrasında yapılan salt okunur Windows envanteri bir işlemci paketi, sekiz çekirdek ve on iki mantıksal işlemci gösterdi. SQL’in gördüğü işlemci kümesi Windows envanterindekinden daha dardı. Edisyon, çekirdek eşlemesi ve zamanlayıcı kullanımı ayrı olgulardır. Bu oturumda SQL işlemci tavanına ulaşıldığı gözlenmedi. [SQL ortamı](.dbpilot-stage5b5/session-01/session.json) · [Microsoft işlemci sınırları](https://learn.microsoft.com/en-us/sql/sql-server/compute-capacity-limits-by-edition-of-sql-server)
- Gözlemci sınır çağrıları 38–72 ms sürdü. İki sınırın toplamı gözlemli kol başına 79 ve 128 ms oldu ve nominal 16 saniyenin dışında kaldı. Tek tanı bloğunda gözlemci açıkken aktarım gözlemcisiz koldan yüksekti. Ayrı sırada çalışan üç kol, gözlemcinin aktarım üzerindeki dolaylı etkisini kalibre etmeye yetmez. [Sınır süreleri](.dbpilot-stage5b5/session-01/session.json)

İlk oturum bir kök neden belirlemedi. En belirgin ipuçları, aynı sorgunun SQL ifade süresindeki küçük değişim ve ana kollar arasındaki istemci CPU ve SQL çalışma miktarı farklarıdır. Zamanlayıcı veya bellek doygunluğu bu gözlem noktalarında doğrulanmadı. Diğer üç oturumda ölçümlerin gün ve saat değişimi karşısında tekrarlanıp tekrarlanmadığı incelenecek.

## Güvenlik ve kanıt

Yeni `DBPilot_5B5_Lab_A/B` ikizleri ayrı sahiplik işaretiyle doğrulandı. SPID 62 açıkken geri yükleme engellendi ve bağlantı normal kapandı. Kaynağın ve iki ikizin bitiş özetleri aynıydı. 74 dijital ikiz testi geçti. Önceki aşamalardaki 14 manifestte yer alan 5.153 dosya, ilk oturuma ait 23 dosya ve SQLite deneyim hafızasının SHA-256 değeri doğrulandı. Program kurulmadı, sistem ayarları değiştirilmedi. [Bağlantı ve bütünlük kanıtı](.dbpilot-stage5b5/session-01/session.json) · [Oturum SHA-256 manifesti](.dbpilot-stage5b5/session-01/sha256.json)

## Kalan üç oturum

Saat önerileri Türkiye saatiyle verilmiştir. Komutlar oturumları kendiliğinden planlamaz. En az dört saatlik ara bir önceki oturumun bitişinden itibaren denetlenir. Önceki oturumun kanıt özeti ve ön kayıt eşleşmelidir. Her oturum aynı kod ve SQL/ODBC yapılandırmasıyla, yeni Python süreciyle açılır. Aynı oturum numarası ikinci kez kullanılamaz.

| Oturum | Önerilen zaman dilimi | Ana blok sırası | Ayrı tanı penceresi | Duvar saati tavanı |
| --- | --- | --- | ---: | ---: |
| 2 | 12 Aralık 2026, 10:00–12:00 | 16 / 8 / 8 / 16 sn | 8 sn | 8 dk 45 sn |
| 3 | 13 Aralık 2026, 14:00–16:00 | 8 / 16 / 16 / 8 sn | 16 sn | 8 dk 45 sn |
| 4 | 14 Aralık 2026, 19:00–21:00 | 16 / 8 / 8 / 16 sn | 8 sn | 8 dk 45 sn |

Aşağıdaki komutlarda çalışma klasörü proje köküdür. Her dilimde yalnız ilgili komut çalıştırılır. Windows hesabı ayrı `DBPILOTLAB` örneğinde mevcut laboratuvar yetkilerine sahip olmalıdır. Komut, panel toplayıcısı etkinse durur ve paneli yeniden başlatmaz.

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location lab/twin_engine
try { & $python -X utf8 -m dbpilot_twin.scientific.express_pilot --session 2 } finally { Pop-Location }
```

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location lab/twin_engine
try { & $python -X utf8 -m dbpilot_twin.scientific.express_pilot --session 3 } finally { Pop-Location }
```

```powershell
$python = (Resolve-Path 'lab/twin_engine/.venv/Scripts/python.exe').Path
Push-Location lab/twin_engine
try { & $python -X utf8 -m dbpilot_twin.scientific.express_pilot --session 4 } finally { Pop-Location }
```

Dört oturumun sonunda her pencerenin sekiz ana bloğu ve dört ayrı zaman dilimi birlikte özetlenebilir. Tanı kolları ana bloklara eklenmez. Sonraki karar, yeni bir onayın örneklem ve süre bütçesine sığıp sığmadığıdır. Pilot verileri onay aralığına katılmaz.
