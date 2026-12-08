# DBPilot · Aşama 3A — Türkçe yönetim paneli

**Tarih** · 8 Aralık 2026

**İnceleme adresi** · [http://127.0.0.1:5275/login](http://127.0.0.1:5275/login)

**Kullanıcı adı** · `dbpilot-local`

Proje klasöründe, paneli çalıştıran Windows hesabından aşağıdaki komutla parolayı panoya alabilirsiniz. Panel parolası Windows DPAPI ile korunur ve Git dışında saklanır.

```powershell
powershell.exe -NoProfile -File .\scripts\Start-DBPilotLocal.ps1 -CopyPassword
```

## Git başlangıcı ve uygulama kapsamı

`main` dalındaki `70cbd73` başlangıç commit’i, iki açık kaynak projenin mevcut kaynaklarını, lisansları ve Aşama 2 varlıklarını içeriyor. `dbpilot-0.5.5-baseline` etiketi bu commit’e işaret ediyor. Arşivler, derleme çıktıları, `node_modules`, yerel veritabanları, laboratuvar ölçümleri, DPAPI dosyaları ve parola içerebilecek yerel yapılandırmalar `.gitignore` kapsamında. Uzak depo eklenmedi. [Git dışlama kuralları](.gitignore)

Vue giriş ve yönetim ekranları, gezinme, işlem ve kilit teşhisi, Top SQL, indeks sayfaları, grafikler, filtreler, zaman seçimleri ve kullanıcıya gösterilen bildirimler Türkçeleştirildi. API’nin oturum, bağlantı, izin, yapılandırma ve teşhis mesajları ile MCP araç açıklamaları da çevrildi. SQL metinleri, veritabanı ve sunucu adları, API yolları ve programatik alanlar teknik kimliklerini koruyor. Kaynak açıklamaları ve üst proje belgeleri arayüz çevirisinin dışında. [Ortak Türkçe ayarlar](DBPilot-0.5.5/web/src/locales/tr.ts) · [Kimlik doğrulama yanıtı](DBPilot-0.5.5/src/DBPilot.AspNetCore/Controllers/AuthController.cs) · [Bağlantı ve izin mesajları](DBPilot-0.5.5/src/DBPilot.Core/Instances/InstanceService.cs)

`tr.ts` ortak menü, başlık, giriş ve hata metinleri ile tarih ve birim ayarlarını topluyor. Ekrana özgü metinler ilgili Vue bileşenlerinde. Ant Design Vue, Day.js ve ECharts Türkçe ayarla başlatılıyor. Tarihler `GG.AA.YYYY`, saatler 24 saat düzeninde, sayılar `1.234,56`, yüzdeler `%97,22` biçiminde gösteriliyor. Sürelerde `ms`, `sn`, `dk` ve `sa` kullanılıyor. Mevcut düzen korunarak Türkçe etiketler için açık kenar çubuğu ile ilgili tablo sütunları genişletildi. [Biçimlendirme yardımcıları](DBPilot-0.5.5/web/src/utils/format.ts) · [Grafik yerelleştirmesi](DBPilot-0.5.5/web/src/charts/echarts.ts)

## Derleme ve canlı doğrulama

Taşınabilir Node.js ve .NET 10 SDK ile frontend ve backend derlendi. .NET derlemesi 0 hata ile tamamlandı. Vite mevcut büyük JavaScript paketleri için boyut uyarısı verdi. Başlatma betiğinin `.dbpilot-validation/artifacts-stage3a` altındaki SQLite hostunu çalıştırdığı ve gömülü Türkçe web çıktısının sunulduğu doğrulandı. DBPilot `127.0.0.1:5275` üzerinden tek hedef olarak ayrı `DBPILOTLAB` örneğini izliyor. [Frontend derlemesi](.dbpilot-validation/stage3a-frontend.log) · [Backend derlemesi](.dbpilot-validation/stage3a-backend.log) · [Başlatma betiği](scripts/Start-DBPilotLocal.ps1)

| Kontrol | Gözlem |
| --- | --- |
| Tarayıcı | Microsoft Edge’de giriş, örnek yönetimi, Top SQL, eksik indeksler ve performans trendleri sayfaları doğrulandı. Uygulama dili `tr`. Genişletilmiş menüde etiket kesilmesi ve doğrulanan sayfalarda yatay sayfa taşması görülmedi. Geçersiz giriş API’si `Kullanıcı adı veya parola hatalı.` döndürdü. |
| SQL Server ve Top SQL | Kayıtlı `DBPILOTLAB` bağlantı testi geçti. `DBPilot_Lab` sorgusu geçmiş görünümüne 20 çalıştırma ve 3.200 mantıksal okumayla yansıdı. Okuma iş yükü yalnız laboratuvarda çalıştırıldı. |
| Eksik indeksler ve miktar biçimi | `Orders(CustomerId, OrderDate)` önerisi DBPilot’ta `%97,22` olarak görüntülendi. Varsayılan `İndeks ≥ 100 arama` filtresi açıkken 20 aramalı aday gizleniyor. Görmek için filtreyi kapatın. Mevcut filtre davranışı korundu. |
| Metrikler ve tarih biçimi | CPU trendinde 29 dolu örnek aralığı okundu. Edge’de altı grafik kanvası çizildi ve tarih alanı `08.12.2026 19:47` biçiminde görüntülendi. |
| xUnit | 490 testin 489’u geçti. Önceden bilinen `TryDouble` testi `tr-TR` altında `"1.5"` değerini `15` ayrıştırdığı için başarısız oldu. Bu test genel amaçlı backend ayrıştırıcısına ait. Arayüzde Türkçe ondalık gösterimi ayrıca gerçek aday yüzdesiyle doğrulandı. |

Tarayıcı kanıtları [giriş](.dbpilot-validation/stage3a-browser-proof/01-login.png), [örnek yönetimi](.dbpilot-validation/stage3a-browser-proof/02-instances.png), [eksik indeksler](.dbpilot-validation/stage3a-browser-proof/03-indexes.png), [metrikler](.dbpilot-validation/stage3a-browser-proof/04-metrics.png) ve [Top SQL](.dbpilot-validation/stage3a-browser-proof/05-top-sql.png) ekranlarını kapsıyor. [API sonuçları](.dbpilot-validation/stage3a-api-evidence.json) · [Tarayıcı doğrulaması](.dbpilot-validation/stage3a-browser-proof/result.json) · [Test sonuçları](.dbpilot-validation/stage3a-tests/stage3a-final.trx)

Laboratuvar profilinde `TopSqlDelta`, `IndexSnapshot` ve `InstanceMetrics` çalışıyor. Bu işler SQL Server’dan okuyup DBPilot’un SQLite üstverisine yazıyor. Aday indeks kaynak veritabanında uygulanmadı. Mevcut `SQLEXPRESS`, kişisel veritabanları ve XE ayarları korunuyor. Dijital ikiz, yedekleme/geri yükleme ve diğer Aşama 3B işlemleri kullanıcı incelemesi sonrasına bırakıldı.
