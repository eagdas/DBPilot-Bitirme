# DBPilot 5B — Extended Events doğrulama sonuçları

11 Aralık 2026. Bu çalışma, `AUTO_CLOSE OFF` durumunda dahi kaybolabilen plan önbelleği sayaçlarının yerine, iç SQL ifadesi tamamlandığında oluşan Extended Events kayıtlarını değerlendirdi. Var olan ölçüm motoru ve 5B.5 pilotu bu çalışmadan bağımsız kaldı. [Onaylanan XE planı](STAGE_5B_XE_VALIDATION_PLAN.md) · [AUTO_CLOSE araştırması](STAGE_5B_AUTO_CLOSE_REPORT.md)

**Olay bütünlüğü doğrulandı. %5 ek yük kapısı iki araç birlikte değerlendirildiğinde geçilmedi.** Python’un koşullu %95 güven aralığının üst ucu %5,65 oldu. SQLQueryStress kendi kapısını geçti. Bu nedenle kısa araç kıyası açılmadı. Çalışma Türkiye saatiyle 19:14:47–19:33:50 arasında **19 dk 03 sn** sürdü ve geçici XE oturumu kaldırıldı. [Oturum kapanış kaydı](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/session.json)

## Kapsam ve uygulama

Hedef yalnız SQL Server 2022 Express `DBPILOTLAB` örneğindeki, sahipliği doğrulanan `DBPilot_5B_AutoClose_Lab` ikizidir. Bağlantı yerel Shared Memory ve Windows kimliğiyle kurulur. `AUTO_CLOSE OFF` hedef koşuludur. XE filtresi hedef veri tabanı kimliğini, iki deney istemcisinin uygulama adlarını ve koşuya özgü, `siparis_okuma` iç `SELECT` ifadesindeki etiketi birlikte denetler. [Sorgu sözleşmesi](lab/twin_engine/dbpilot_twin/profiles/lab.py) · [Bağımsız XE doğrulama betiği](scripts/Invoke-DBPilotXeValidation.py)

XE `.xel` dosyaları, var olan laboratuvar örneğinin günlük dizininde, her XE başlatma dönemi için ayrı önekle tutulur. Ölçüm sırasında dosya okunmaz. Normal durdurma sonrasında ham olay XML’i, olay sırası, dosya ofseti ve zaman damgası yerel arşive yazılır. Motor süreleri ve CPU mikrosaniye, okumalar sayfa sayısı olarak ayrıştırılır. Toplam çağrı ve her olayın kimliği ayrı denetlenir. [Microsoft XEL dosyası ve ofset kapsamı](https://learn.microsoft.com/en-us/sql/relational-databases/system-functions/sys-fn-xe-file-target-read-file-transact-sql?view=sql-server-ver16)

İlk oturum tanımı, olay listesi ile `ADD TARGET` arasında kullanılan geçersiz virgül nedeniyle SQL Server tarafından reddedildi. Henüz yük veya olay toplama başlamamıştı. Tanımı düzelttikten sonra aynı 30 dakikalık süre başlangıcıyla ilerledim. İlk girişimin ham kaydı korundu. [İlk tanım girişimi](.dbpilot-validation/sqlstress-xe/run-24988dc7191346e6aba744482d8a3b7a/session.json)

## Olay seçimi ve ön denetim

12 etiketli tek çağrının (araç başına altı) her biri bir `sp_statement_completed` kaydı üretti. `sql_statement_completed` olayı bu çağrılarda filtreye uyan kayıt üretmedi. Etiketsiz çağrı ve farklı uygulama adına sahip etiketli çağrı da dosyada görünmedi. Yük kollarında yalnız `sp_statement_completed` kaldı. [Çağrı kimliği ve olay türü doğrulaması](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/discovery/cardinality.json)

| Ön koşu | Beklenen ve kaydedilen olay | SQL süre ortalaması | SQL CPU ortalaması | İstemci süre ortalaması | Mantıksal / fiziksel sayfa okuması |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python / ODBC 17 | 160 / 160 | 6,559 ms | 5,569 ms | 7,373 ms | 25.600 / 0 |
| SQLQueryStress / SqlClient | 160 / 160 | 6,544 ms | 6,144 ms | 12,800 ms | 25.600 / 0 |

Her kolun 48 ısınma çağrısı XE kapalıyken yapıldı. İki ölçümün tamamlanma olayları istemci kapandıktan sonra dosyadan okundu. Ön denetimlerde yinelenen olay sırası görülmedi. Düşen olay ve tampon sayaçları sıfırdı. Python, 160 çağrının her birinde beklenen `(14, 21)` sonucunu doğruladı. Buna rağmen XE `row_count` toplamı Python için `0`, SQLQueryStress için `160` oldu. Bu alanı iki istemci için eşdeğer başarılı çağrı sayısı olarak kullanmadım. Çağrı sayısı, iç ifadenin tamamlanma olaylarından ve istemci kayıtlarından mutabık kalınarak belirlendi. [Python ön koşu](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/pilot-A/result.json) · [SQLQueryStress ön koşu](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/pilot-B/result.json)

## Altı blokta ölçüm ek yükü

Her blokta her araç için bir XE kapalı ve bir XE açık kol çalıştı. Altı blok, 24 kol ve **28.800 ölçüm çağrısı** tamamlandı. Isınma her kolda 48 ek çağrıydı ve XE kapalıyken yapıldı. Araçların ve XE durumunun başlangıç sırası dengelendi. XE başlatma, durdurma, dosya okuma ve ayrıştırma ölçülen sürenin dışında tutuldu. Her araç kendi monoton duvar saati kapsamında değerlendirildi. Python ölçüm döngüsü, SQLQueryStress ise ölçüm sürecinin duvar saatiyle kıyaslandı. [Blok dizileri ve ham ölçüler](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/session.json)

| Ölçüm aracı | XE açık/kapalı eşleştirilmiş etki | Koşullu %95 güven aralığı | %5 kapısı |
| --- | ---: | ---: | --- |
| Python | +%1,65 | [−%2,99, +%5,65] | Belirsiz. Üst sınır %5’i aştı. |
| SQLQueryStress | −%0,05 | [−%0,19, +%0,14] | Bu oturumda geçti. |

Etki, bloklardaki `açık/kapalı − 1` oranının geometrik birleşiminden hesaplandı. Güven aralıkları altı ayrı bloku yeniden örnekleyen 10.000 çekilişten üretildi. Python blok farkları −%8,42 ile +%8,63, SQLQueryStress blok farkları −%0,22 ile +%0,37 arasındaydı. Her aracın kendi istemci çağrı ortalamasıyla yapılan yardımcı hesap Python’da +%1,63, SQLQueryStress’te −%1,13 verdi. Karar, ön kayıtlı duvar saati ölçüsüne dayandı. [Ek yük hesabı](scripts/Invoke-DBPilotXeValidation.py) · [Altı eşleşmiş blok](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/session.json)

## Olay bütünlüğü ve ölçümlerin sınırı

Altı blokta XE açık 12 kolun her birinde 1.200 çağrı için 1.200 tamamlanma olayı vardı. Tek çağrı denetimleri ve iki ön koşuyla birlikte **15 ayrı XE başlatma döneminden 14.732 olay** okundu. Her dönemde bir XEL dosyası görüldü. Düşen olay ve tampon, en büyük düşen olay boyutu ve tampon beklemesi sayaçları sıfırdı. Aynı dönemde yinelenen `event_sequence` görülmedi. Birden çok olayın aynı dosya ofsetini paylaşması, ofsetin tekilleştirme anahtarı olarak kullanılmamasını doğruladı. [Ham olay ve kayıp sayaçları arşivi](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f) · [XEL tampon granülerliği](https://learn.microsoft.com/en-us/sql/relational-databases/system-functions/sys-fn-xe-file-target-read-file-transact-sql?view=sql-server-ver16)

Olay dosyaları Python ve SQLQueryStress kapandıktan sonra okunabildi. Motor süresi, CPU ve sayfa okumaları için başlangıç/bitiş plan önbelleği sorgusu gerekmedi. Buna rağmen kısa ön deneyin sonekleriyle sağlanan çağrı bazında bire bir doğrulama, aynı etiketi paylaşan uzun koşularda kol düzeyinde kaldı. `row_count` farkı uzun koşularda da sürdü. Python’un 7.200 ölçüm olayı `row_count` toplamı olarak 0, SQLQueryStress’in 7.200 olayı 7.200 bildirdi. Fiziksel okuma iki araçta da sıfırdı. [Uzun kol olay özetleri](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/session.json)

Bu sonuç, Python ek yükünün %5’i aştığını kanıtlamıyor. Altı blokla üst sınırın %5 altında kaldığı gösterilemedi. Güven aralıkları tek oturum, tek sorgu ve tek istemcinin koşullarıyla sınırlı. SQLQueryStress’in süreç süresi başlatma ve bitirme maliyetini içerdiğinden, iki aracın mutlak duvar süreleri doğrudan kıyaslanmadı. Ön kayıtlı ortak kapı geçilmediği için `ABBA` ve `BAAB` araç kıyas blokları çalıştırılmadı. ±%5 A/A eşdeğerlik sınırı değiştirilmedi ve eğitim etiketi üretilmedi.

## Kapanış ve koruma

Yalnız bu çalışmanın geçici XE oturumu kaldırıldı. Ayrı bir salt okunur sorgu, iki girişime ait oturum adlarının hem sunucu kataloğunda hem etkin XE listesinde **0** kayıt verdiğini doğruladı. Diğer XE oturumlarının ad ve başlangıç durumu envanteri eşleşti. Araştırma ikizi `ONLINE` ve `AUTO_CLOSE OFF` durumunda kaldı. Veri, sütun ve indeks özetleri aynıydı. Kaynak veri tabanlarına bağlantı açılmadı. [Kapanış, ikiz bütünlüğü ve envanter](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/session.json)

5B arşivlerinde 5.176, AUTO_CLOSE arşivlerinde 40 ve iki XE girişiminde 219 dosyanın SHA-256 özeti doğrulandı. 5B.5 ön kaydı, bağlı kaynak kodu ve ayrı SQLite deneyim hafızasının özetleri eşleşti. 74 dijital ikiz ve 12 deneyim hafızası testi geçti. [XE kapanış manifesti](.dbpilot-validation/sqlstress-xe/run-ee58109da11d468ab73ac8e75d18e42f/sha256.json)
