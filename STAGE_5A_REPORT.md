# DBPilot – Aşama 5A · Kalıcı deneyim hafızası ve veri kalitesi

**Tarih** · 10 Aralık 2026

**Sonuç** · Bağımsız SQLite hafızası ve protokol bazlı JSONL dışa aktarımı doğrulandı. Arşivde **25 deneme, 16 koşul ve 4 yapısal indeks adayı** var. Bunların 15 koşulunda tamamlanmış performans kanıtı bulunuyor. **Veri seti model eğitimi ve güvenilir model karşılaştırması için hazır değil.** Dört istemcili yoğun okuma doğrulaması, önceki aktarım kaybının ölçüm yoluna ve koşu bloğuna duyarlı olduğunu gösterdi.

## Mimari ve şema

Hafıza, `lab/experience_memory/dbpilot_memory` paketinde Python standart kütüphanesi ve SQLite **3.50.4** ile çalışıyor. İçe aktarım SQL Server’a bağlantı açmıyor. Yerel `.dbpilot-stage5a/memory/experience.sqlite3` dosyası ayrı bir uygulama kimliği ve şema sürümü taşıyor. Yabancı anahtarlar her bağlantıda açık. Var olan bir SQLite dosyası önce salt okunur tanınıyor. Uygulama kimliği veya şema sürümü uyuşmazsa yazma bağlantısı açılmıyor. [SQLite yabancı anahtarları](https://sqlite.org/foreignkeys.html) · [Şema](lab/experience_memory/dbpilot_memory/schema.sql) · [Yerel deneyim hafızası](.dbpilot-stage5a/memory/experience.sqlite3)

| Tablolar | Sorumluluk |
| --- | --- |
| `protocols`, `candidates`, `conditions` | Ölçüm yöntemi, adayın yapısal imzası ve deney koşulu. Koşul anahtarı `(protocol_id, condition_id)`. |
| `experiments`, `features_before`, `evidence` | Benzersiz `experiment_id`, deneme durumu, deneyden önce bilinen aday özellikleri, özgün kanıt yolları ve SHA-256. |
| `results_after`, `costs_after` | Kapsam, metrik, istatistik ve birime göre Baseline/Candidate sonuçları. İndeks maliyeti ayrı. |
| `failures`, `non_training_events` | Hata sınıfı, SQLSTATE, zaman aşımı ve hata kanıtı. Aday hazırlığını durduran olaylar, ek yük kalibrasyonları ve eski koşul etiketleri bağımsız kayıtlarda. |
| `label_policies`, `labels` | Değişmez politika sürümü ve o sürümle ölçüm başına oluşturulan etiketler. |

Yapısal imza veri tabanı, şema, tablo, sıralı anahtarlar ve kapsanan sütunları kullanıyor. Örneğin 3B ve 4B’de farklı adlarla kullanılan `Orders(CustomerId, OrderDate)` aynı yapısal aday olarak saklanıyor. Denemeleri birleştirme anahtarı farklı. Aynı aday ayrı ölçüm protokollerinde ayrı koşullara bağlı. Kaynak ailesi ve indeksin ilk anahtar sütunu, aday ailesi gruplamasında tutuluyor. [Normalleştirme](lab/experience_memory/dbpilot_memory/sources.py) · [SQLite kayıt işlemleri](lab/experience_memory/dbpilot_memory/store.py)

İçe aktarım tek SQLite işlemi içinde gerçekleşiyor. Aynı içerik ikinci kez geldiğinde mevcut deneme tekrar kullanılabiliyor. Kimlik aynı kalıp içerik değişirse bütün aktarım geri alınıyor. Sıfır Baseline değerinde yüzde değişim boş. Ekleme, güncelleme, okuma, genel medyan, p95 ve aktarım hızı ayrı metriklerdir. İfade bazında eski DMV ölçümleri, yeni hafif protokolde ölçülmeyen CPU ve G/Ç için doldurulmadı.

## Aktarılan gerçek kayıtlar

| Protokol | Koşul | Tamamlanan / toplam deneme | JSONL koşul satırı |
| --- | ---: | ---: | ---: |
| `s3b-sequential-dmv-v1` | 1 | 3 / 4 | 1 |
| `s4a-sequential-dmv-v1` | 2 | 1 / 2 | 1 |
| `s4b-mixed-dmv-v1` | 12 | 13 / 13 | 12 |
| `s5a-read-mixed-paired-light-v1` | 1 | 6 / 6 | 1 |
| Toplam | **16** | **23 / 25** | **15** |

- Aşama 3B’nin `HYT00` zaman aşımı altyapı hatası olarak saklandı. Aynı koşulun üç tamamlanmış denemesi duruyor.
- Aşama 4A’nın ilk koşusunda özgün dosya durumu `başladı` olarak korunuyor. Sonraki hata kanıtı bu denemeyi `ölçüm_hatası` olarak sınıflandırıyor. Kurtarılamayan ölçümler ve bilinmeyen başlangıç özeti doldurulmadı. Bu nedenle tamamlanmış Aşama 4A koşuluyla birleştirilmedi.
- Aşama 4B’nin matris CSV’si ile ham `result.json` kayıtları karşılaştırıldı. Tekilleştirilmiş arşivden aynı denemeler yeniden eklenmedi. 12 özgün koşul etiketi ayrıca saklandı. Aday bulunamadığı için ölçüm başlamayan pilot bir grup olayıdır. Önceki okuma ek yükü kalibrasyonu ve dört yeni kontrol bloğu da olay olarak duruyor.
- SQLite’ta **2.575 sonuç satırı, 2 hata, 1.823 metrik etiketi ve 133 kanıt bağlantısı** var. Son içe aktarım **0 ekleme ve 25 tekrar** bildirdi. Eski 31 dosyanın ve içe alınan kanıtların SHA-256 değerleri doğrulandı. [SQLite ve ham kanıt doğrulaması](.dbpilot-stage5a/verification.json)

## Etiket ve dışa aktarım

`v1-5pct` politikasında yönü iyileşmeye çevrilmiş değişim `≥ %5` ise kazanım, `≤ −%5` ise performans kaybı, aradaysa yakın olarak kaydedilir. Gecikme ve kaynak tüketiminin düşmesi, aktarım hızının artması iyileşmedir. Etiketler her metrik ve istatistik için ayrı tutulur. Başarısız deneme sonuçlarında performans etiketi oluşmaz. Yeni bir eşik yeni politika kimliğiyle eklenir. Aynı kimliğin eşiği veya açıklaması değiştirilemez. Beşlik eşik bu veri setinde keşif etiketidir. Deneysel anlamlılık sınırı olarak doğrulanmadı.

Her protokolün `features.jsonl`, `targets.jsonl`, `groups.jsonl` ve `manifest.json` dosyası ayrıdır. Koşul başına bir satır çıkar. Tekrarlarda koşul hedefi, geçerli denemelerin aynı metrik için eşleştirilmiş değişimlerinin medyanıdır. `attempt_support` o metriği destekleyen deneme sayısını gösterir. Eski seri protokollerde gerçek karma genel medyan ve gerçek aktarım hızı yoktur. Bu alanlar dışa aktarımda yoktur. [Protokol bazlı JSONL dosyaları](.dbpilot-stage5a/exports)

Özellik dosyası açık bir alan listesi kullanır. Gerçekleşen CPU ve G/Ç, Candidate süresi, indeks oluşturma maliyeti, sonuç etiketi, yol, zaman damgası ve deneme kimliği girdi alanlarına girmez. Ön Baseline yoklama süreleri saklanır ve varsayılan dışa aktarımdan çıkarılır. Bunların kullanımı gelecekte tahmin anında aynı ölçümün mevcut olduğunun kanıtlanmasına bağlıdır. `row_id` birleştirme anahtarıdır. Aday ve kaynak ailesi `groups.jsonl` içinde bölme için tutulur. [Dışa aktarım kodu](lab/experience_memory/dbpilot_memory/views.py) · [Veri sızıntısı rehberi](https://scikit-learn.org/stable/common_pitfalls.html)

## Dört istemcili yoğun okuma doğrulaması

Aynı `DBPilot_Lab` kaynak özeti ile iki yeni sahiplikli 5A ikizi oluşturuldu. Candidate, önceki DMV adayının yapısıyla aynı `(CustomerId, OrderDate)` indeksini aldı. Dört istemci her kolda **1.200 çağrı** yaptı. Her kol **%90 okuma, %5 ekleme, %5 güncelleme** içerdi ve yazmalar geri alındı. Altı blokta tohumdan üretilen plan her çiftin iki tarafında aynıydı. Üç blok Baseline, üç blok Candidate ile başladı. Her blokta veri, şema, indeks ve sonuç eşleşmesi denetlendi. **57.600 ölçüm** ve **192 ısınma** kanıtı doğrulandı. İfade başına DMV bu uzun testte kapalıydı. Sahiplik denetimi, sonuç tüketimi, geri alma, dalga bariyeri ve günlük yazımı iki kolda ortaktı. [Uzun koşuların üstverisi](.dbpilot-stage5a/confirmation-a40babc9588d44a8ba1c0e608c2899ab/confirmation.json) · [Bağımsız blok denetimi](.dbpilot-stage5a/verification.json)

| Blok | İlk kol | Baseline (sn) | Candidate (sn) | Aktarım hızı değişimi |
| --- | --- | ---: | ---: | ---: |
| 1 | Baseline | 12,00 | 11,47 | +%4,61 |
| 2 | Baseline | 12,86 | 12,63 | +%1,76 |
| 3 | Candidate | 18,22 | 13,38 | +%36,15 |
| 4 | Baseline | 18,86 | 11,50 | +%63,95 |
| 5 | Candidate | 12,56 | 13,71 | −%8,43 |
| 6 | Candidate | 18,61 | 13,42 | +%38,69 |

Eşleştirilmiş aktarım değişiminin medyanı **+%20,38**, gözlenen aralığı **−%8,43 ile +%63,95** oldu. Genel medyan gecikme medyan kazanımı **%69,42**, p95 gecikme medyan kazanımı **%5,01**. Baseline ve Candidate kol hızlarının ayrı medyanları **318,38** ve **369,29 çağrı/sn**. Aşama 4B’deki **−%32,59** değeri uzun hafif bloklarda tekrarlanmadı. Altı blok aynı örnek ve veri setinde art arda çalıştı. Bu değişim bağımsız makinelerde doğrulanmış bir etki olarak yorumlanamaz.

Ek yük için ayrıca dört kısa eşleştirilmiş blokta, her kolda istemci başına 60 çağrıyla aynı iş yükü DMV açık ve kapalı olarak çalıştırıldı. Ölçüm yolu ile Baseline/Candidate sıraları dengelendi. **3.840** geçerli kontrol çağrısı kaydedildi. Hafif yöntemde aday aktarım değişiminin medyanı **+%36,10**, DMV yönteminde **−%3,22** oldu. DMV kolunun en kötü bloğunda **−%35,42** gözlendi. DMV, eşleştirilmiş blok denetiminde Baseline duvar süresini medyanda **23,43 katına**, Candidate süresini **40,31 katına** çıkardı. Bu koşullarda iki koldaki ek yük farklıydı. Önceki matrisin değerlerine tek bir düzeltme katsayısı uygulanmadı. [Ayrı ek yük denemeleri](.dbpilot-stage5a/confirmation-a40babc9588d44a8ba1c0e608c2899ab)

## Veri kalitesi ve aday ailesi bölmesi

| Protokol | Genel medyan etiketi | Aktarım etiketi | İşlem türü veya aktarım dâhil herhangi bir kayıp |
| --- | --- | --- | --- |
| 3B | 1 ölçülmedi | 1 ölçülmedi | 1 kayıp |
| 4A | 1 ölçülmedi | 1 ölçülmedi | 1 kayıp |
| 4B | 12 kazanım | 5 kazanım, 6 yakın, 1 kayıp | 10 kayıp, 2 kayıp yok |
| 5A | 1 kazanım | 1 kazanım | 1 kayıp |

4B dışa aktarımında **dört aday ailesi** var. Aktarım kaybı sınıfı yalnız bir ailede. `Herhangi bir kayıp` hedefindeki iki kayıpsız koşul da tek ailede. Bu hedeflerde her iki sınıfı koruyan ve aileleri sızdırmayan eğitim/test bölmesi bulunamadı. Genel medyan hedefi 4B’de tek sınıf. 3B, 4A ve 5A protokollerinin her birinde yalnız bir kullanılabilir aile var. Eski protokolleri birleştirmek bu yapısal veri eksikliğini çözmez. [Veri kalitesi ve bölme denetimi](.dbpilot-stage5a/data-quality.json) · [Gruplu çapraz doğrulama](https://scikit-learn.org/stable/modules/cross_validation.html)

3B ve 4A arşivinde kaynak aday türü, SQL tahmini, deney öncesi dosya ve tablo boyutu, mevcut indeks sayısı ve çağrı oranı eksik. 4B’de elle tanımlanan sentetik adayın SQL tahmini eksik. 5A’da yeni bir SQL tahmini ve başlangıç fiziksel boyut alanları üretilmedi. Eksikler `null` olarak kalır. Yakın koşullar aynı yedekten türediği için aile bazında bölme, kaynak ailesi bağımlılığını tek başına çözmez. İleride kaynak ailesi ve aday soy ağacı birlikte dikkate alınmalı. Model eğitimi, hiperparametre araması ve F1/precision/recall/accuracy hesaplanmadı.

## Daha çeşitli deney planı

| Adım | Önerilen kapsam | Karşılaştırma kuralı |
| --- | --- | --- |
| Aday taraması | `DBPilot_Lab` için sipariş detayı ürün satışları ve bölge–müşteri sorguları. AdventureWorks için ürün–sipariş detayı, tedarikçi–satın alma tarihi ve sevkiyat yöntemi aileleri. İlk taramada sekiz civarı farklı öncü anahtar ailesi hedeflenebilir. | DMV ve elle tanımlanan adayları mevcut indeks ve kapsama açısından doğrula. Örnek adayları gerçek ölçüm yapılmadan arşive yazma. |
| Ayırt edici pilotlar | Dar ve geniş tarih aralıkları, seçiciliği farklı parametreler, yazma yoğunluğu ve referans A/A koşusu. Temel hacim ve dört istemci ortak taban olabilir. | Ana metrik, kabul edilebilir ek yük, pratik etki eşiği ve örnek penceresi pilot sonuçları görülmeden önce kaydedilsin. |
| Onay deneyleri | Yararlı, zararlı ve sınırdaki adayları ikinci veri hacminde ve 1/4/8 istemciden seçilen eşleştirilmiş koşullarda ölç. Düşük ek yüklü ana ölçüm penceresini pilot gürültüsüne göre uzat. | Her koşulda dengeli AB/BA, farklı saat aralıkları, eşit yük planı ve blok düzeyinde belirsizlik raporu. Ham çağrılar bağımsız örnek sayılmaz. [Kalibera ve Jones, 2013](https://kar.kent.ac.uk/33611/) |
| Veri kümesi kabulü | Her hedefte birden fazla kaynak ve aday ailesinde hem kayıp hem kazanım gözle. Sınıf desteğini, p95 örnek sayısını ve eksik alanları tekrar denetle. | Eğitim/test ailesi kesişmesin. Dönüşümler her eğitim katı içinde kurulmalı. Çoğunluk tabanı ve sınıf bazlı ölçümler önceden tanımlanmalı. |

## Eleştirel değerlendirme ve açık problemler

- Tek SQLite dosyasında ilişkisel anahtarlar ve işlemler çakışmalı içe aktarımı önlüyor. SQLite protokol metadatasını saklıyor, fiziksel deney ortamını yeniden kurmuyor. Ham dosyalar ve kayıtlı özetleri denetlenebilir kalmalı. Şema sürümü 1 için sonraki sürüm geçişi henüz uygulanmadı.
- Değişmez veri kimliği ile protokol ve aday imzası aynı koşuldaki tekrarları tek satırda tutuyor. Dışa aktarımda ham performans verileri hedefler altında. Çok küçük ve ilişkili gruplar, model performansı için yeterli gözlem sağlamıyor.
- Uzun okuma bloklarında ek yükün belirgin biçimde değiştiği görüldü. Hafif yolun sahiplik, bariyer ve günlük maliyetini dışlayan bir A/A taban deneyi henüz yok. Kalıcı `COMMIT` iş yükü ve bağımsız ana makine tekrarı açık. Düşük ek yüklü protokol, eski DMV protokolünün yerine geriye dönük etiket olarak geçirilmedi.
- **10 hafıza testi ve 33 ikiz motoru regresyon testi geçti.** Yabancı anahtar denetimi ve `quick_check` geçti. Windows’ta ilk test çalıştırmasında geçici SQLite test bağlantısı açık kaldığı için temizleme hatası oluştu. Bağlantı kapatıldı ve test takımı yeniden doğrulandı. Kaynak veritabanları, eski ikizler ve geçmiş JSON/CSV dosyaları korunuyor. [Hafıza testleri](lab/experience_memory/tests/test_memory.py) · [İkiz regresyonları](lab/twin_engine/tests) · [Bağımsız kanıt denetimi](.dbpilot-stage5a/verification.json)

## Komutlar

Proje kökünden çalıştırın. `add-policy` örneği yeni bir politika sürümü açar. Mevcut arşivde varsayılan tarihsel `v1-5pct` korunuyor. Yeni bir çıktı dizini seçin.

```powershell
$python = (Resolve-Path .\lab\twin_engine\.venv\Scripts\python.exe).Path
$env:PYTHONUTF8 = '1'
Push-Location .\lab\experience_memory
& $python -m dbpilot_memory import
& $python -m dbpilot_memory query --database DBPilot_Lab --table Orders --keys CustomerId OrderDate --volume base --workload okuma --clients 4
& $python -m dbpilot_memory query --status altyapı_hatası --details
& $python -m dbpilot_memory audit
& $python -m dbpilot_memory export --protocol s4b-mixed-dmv-v1 --policy v1-5pct --out ..\..\.dbpilot-stage5a\exports\s4b-review
# Yeni bir eşik gerektiğinde örnek komut
# & $python -m dbpilot_memory add-policy v2-8pct 8 --note 'Duyarlılık analizi'
& $python -m unittest discover -s tests -v
Pop-Location

& .\scripts\Invoke-DBPilotTwinExperiment.ps1 -ConfirmReadThroughput
```
