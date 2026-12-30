# Labelvion geliştirme yol haritası

Aşama 0–8 ve Labelvion v1.0.0 yerel yayın hazırlığı tamamlandı. Eski denetim kayıtlarında proje OpenLabel adıyla geçer. Ayrı temiz Windows kabulü ve kamuya yayın onayı açık. [RELEASE_PREPARATION.md](docs/audits/RELEASE_PREPARATION.md)

İlk sürümün hedefi, Windows'ta çalışan bir geliştiricinin yerel JPG/PNG koleksiyonunu kutularla etiketleyip denetlenebilir bir YOLO veya COCO nesne tespiti veri setine dönüştürmesidir. Aşama 1–8 (8.1–8.8 dâhil tüm ana aşamalar) tamamlandı. [PROJECT_STATUS.md](PROJECT_STATUS.md)

## Açık kaynak araçların değerlendirmesi

Karşılaştırma, projelerin depoları ve belgeleri üzerinden yapıldı. Kurulum süresi veya etiketleme hızı ölçülmedi.

| Araç ve lisans | Güçlü yönü | Labelvion için çıkarım |
| --- | --- | --- |
| CVAT Community · MIT | Kutular, polygon, görüntü ve video iş akışları, kalite incelemesi ve geniş format desteği. Belgelenen Windows kurulumu Docker tabanlı. | Tek kullanıcının ihtiyaç duyduğu kalite kontrollerini aynı yerel süreçte sun. Ayrı sunucular ve ekip iş akışları gerektirmeyen bir Windows kurulumu hedefle. [Depo lisansı](https://github.com/cvat-ai/cvat/blob/develop/LICENSE), [kurulum](https://docs.cvat.ai/docs/administration/community/basics/installation/), [formatlar](https://docs.cvat.ai/docs/dataset_management/formats/) |
| Label Studio Community · Apache-2.0 | Yerel kurulabilen çok modlu araç. Görüntü ve metin görevleri, duygu analizi şablonu ve göreve göre JSON, CSV, YOLO ve COCO çıktıları. | İlk sürümde hazır nesne tespiti ekranıyla doğrudan başla. Yeni görev türleri eklendiğinde her biri için hazır bir iş akışı sun. [Proje deposu](https://github.com/HumanSignal/label-studio), [kurulum](https://labelstud.io/guide/install.html), [dışa aktarma](https://labelstud.io/guide/export.html), [duygu analizi şablonu](https://labelstud.io/templates/sentiment_analysis.html) |
| Labelme · GPL-3.0 | Yerel Python/Qt editörü. Birden fazla şekil türü, JSON, COCO örnek akışı, Türkçe dahil çok dil ve yapay zekâ destekli araçlar. | Türkçe desteği yerel proje yönetimi, durum takibi ve dışa aktarma ön izlemesiyle birleştir. [Proje deposu](https://github.com/wkentaro/labelme) |
| LabelImg · MIT | Basit yerel kutu editörü. Pascal VOC, YOLO ve CreateML çıktıları. Depo 2024'te arşivlendi. | Kutu çizme ve görüntüler arasında geçişte sadeliği koru. Proje birikimini, sınıf eşlemesini ve tamamlanma durumunu yerel veritabanında yönet. [Arşivlenmiş proje deposu](https://github.com/HumanSignal/labelImg) |

### Farklılaşma hipotezleri

- **Windows'ta düşük kurulum yükü.** Docker, WSL, hesap veya bulut erişimi gerektirmeyen tek makine akışı. Temiz Windows ortamında bağımlılıklar hazırlandıktan sonra ilk projenin kaç komutla ve ne kadar sürede açıldığını ölç.
- **Türkçe ve İngilizce uçtan uca akış.** Menülerin yanı sıra içe alım sonuçları, kalite uyarıları ve dışa aktarma ön izlemesi de çevrilecek. Aynı kabul senaryosunu iki dilde çalıştır.
- **Dışa aktarmadan önce veri setini anlama.** Sınıf ve küme dağılımını, negatif örnekleri ve dışarıda kalacak görüntüleri göster. Aynı proje görünümünden iki kez üretilen çıktıların dosya içeriklerini ve sınıf eşlemesini karşılaştır.

## İlk MVP kapsamı ve kabul ölçütleri

| Alan | Kapsam | Kabul ölçütü |
| --- | --- | --- |
| Proje | Proje oluşturma, listeleme ve sınıf yönetimi. | Proje ve sınıflar servis yeniden başlatıldığında bulunur. Kullanımdaki sınıfın silinmesi anlaşılır hata üretir. |
| İçe alım | Yerel JPG/PNG seçimi, çoklu yükleme, küçük önizlemeler ve dosya bazlı sonuç. | Bozuk dosya veya özdeş tekrar, geçerli dosyaların kaydını engellemez. Unicode ve boşluk içeren dosya adları çalışır. |
| Etiketleme | Kutu çizme, seçme, taşıma, boyutlandırma, silme, sınıf değiştirme, yakınlaştırma ve önceki/sonraki görüntü. Açık kaydetme, otomatik kaydetme, kayıt durumu, geri alma/yineleme (Undo/Redo) ve yerel taslak kurtarma. | Yakınlaştırma değiştiğinde kutular doğru piksellerde kalır. Başarılı kayıt yeniden açıldığında görünür. Sekme kapanınca kaydedilmemiş taslak kurtarılabilir. Eski revizyon `409 Conflict` üretir ve taslağı korur. Geri alma ve yineleme mevcut revizyon üzerinden yeni kayıt olarak gönderilir. |
| Kalite ve kümeler | Bekleyen, etiketli ve negatif durumları, sınıf dağılımı ve etiketleme ilerlemesi grafikleri, eksik medya denetimi, elle atama ve oranlara göre tekrarlanabilir eğitim/doğrulama/isteğe bağlı test bölmesi. | Kutusuz negatif örnek tamamlanabilir. Grafikler kayıtlı sonuçları yansıtır. Aynı aday görüntüler, oranlar ve seed aynı atamaları üretir. Her görüntü en çok bir kümeye girer. Bekleyen ve atanmamış görüntüler ön izlemede sayılır. Eksik medya için ilgili çıktı engellenir. |
| Dışa aktarma | YOLO Detection ve COCO Detection ZIP arşivi. | Aynı sentetik veri setinden üretilen iki formatta görüntüler, negatif örnekler ve kutular beklenen kümelere gider. Koordinatlar ve sınıf eşlemesi format kontrolünü geçer. |
| Windows ve çevrim dışı çalışma | Yerel adres, Türkçe/İngilizce arayüz, açık tema ve yerel saklama. | 6.6’da ayrı temiz Windows’ta kurulum sonrası sistem ağı kapalıyken proje oluşturma, içe alım, çizim, yeniden başlatma ve dışa aktarma tamamlanır. Dil değiştirildiğinde kullanıcı etiket adları korunur. |

Bu tablo ilk MVP sınırını kaydeder. Polygon segmentasyonu, görüntü sınıflandırma, metin etiketleme, duygu analizi, yerel yapay zekâ, YOLO/COCO içe aktarımı, gelişmiş kalite kontrolleri, CSV ve Labelvion JSON, koyu tema ve Windows paketi sonraki tamamlanan aşamalara dahildir.

## Tamamlanan geliştirme aşamaları (0–8)

Tablo geliştirme sırasında kullanılan teslim ve kabul ölçütlerini kaydeder. Güncel yayın doğrulaması ayrı belgelenir. [Yayın hazırlığı](docs/audits/RELEASE_PREPARATION.md)

| Aşama | Teslimat | Tamamlanma koşulu |
| --- | --- | --- |
| 0 · Plan ve onay | Ortam envanteri, araç karşılaştırması, MVP ve mimari. | Dört plan belgesi kontrol edilir ve proje sahibinin uygulama onayı alınır. |
| 1 · Windows altyapısı | Git ve MIT lisansı, bağımlılık kilitleri, Python sanal ortamı, FastAPI sağlık ucu, SQLite ilk göçü, Vite geliştirme proxy'si, Türkçe/İngilizce dil altyapısı ve PowerShell başlatma/durdurma komutları. | İzole Windows x64 ortamında OpenCV, NumPy ve SQLite uyumu doğrulanır. Frontend derlenir ve proxy üzerinden sağlık ucu yanıt verir. Göç boş veritabanında ve ikinci başlatmada başarılı olur. |
| 2 · Proje ve medya | Düzeltmeli SQLite çalışma zamanı, proje detay ve sınıf yönetimi, çoklu ve sürükle-bırak JPEG/PNG içe alımı, yönetilen görüntü, önizleme ve filtrelenebilir sayfalı galeri. | Bozuk, büyük, yön bilgili, saydam ve eşzamanlı tekrarlanan örneklerle içe alım sınanır. Kayıt hatası ve yeniden başlatma sonrasında medya ile SQLite kayıtları tutarlı kalır. Yazma isteklerinin güvenliği ve iki modda tarayıcı akışı doğrulanır. |
| 3 · Kutu etiketleyici | Geometri, sınıf seçici, klavye gezinmesi, durumlar, revizyon denetimli otomatik kayıt, kayıt göstergesi, Undo/Redo ve taslak kurtarma. | Geometri birim testleri, API kayıt testleri ve Windows tarayıcı akışı sınır kutularını, bağlantı veya kayıt hatasını, sekmenin kapanmasını ve eski revizyonla `409 Conflict` senaryosunu kapsar. |
| 4 · Kalite ve çıktı | Sınıf dağılımı ve ilerleme grafikleri, elle atama, oran ve seed ile eğitim/doğrulama/isteğe bağlı test bölmesi, iki ZIP dönüştürücü ve dışa aktarma ön izlemesi. | Sentetik veri üzerinde iki formatı karşılaştır. Aynı seed ile yeniden bölmeyi, küçük kümeleri ve küme çakışmalarını sına. Negatif, bekleyen ve eksik medya senaryolarını doğrula. Çıktıları uyumlu okuyucularla aç. |
| 5 · MVP yayın hazırlığı | Yerel Türkçe/İngilizce uçtan uca doğrulama, erişilebilirlik, kurulum ve kullanım belgesi, yedek ve geri yükleme, performans ile ad ve lisans incelemesi. | Windows’ta yeni çalışma alanı, uygulama süreçleri ağ kısıtlıyken iki dilli akış, yedekten dönme ve 500 sentetik görüntü ölçümü. Ad bulguları yayın öncesi değerlendirilir. [MVP_RELEASE.md](docs/audits/MVP_RELEASE.md) |
| 6.1 · Etiketli veri seti içe aktarımı | YOLO Detection ve COCO Detection ZIP seçimi, doğrulama, ön izleme ve yeni projeye aktarım. | Aşama 4 sentetik paketlerinden sınıflar, görüntüler, kutular, negatif örnekler ve kümeler doğru aktarılır. Hatalı ZIP ve etiketler kalıcı kayıt bırakmaz. |
| 6.2 · Gelişmiş kalite kontrolü | Algısal karma ile benzer görüntü tespiti, kümeler arası veri sızıntısı, sınıf dengesizliği ve olası tutarsız etiket uyarıları. | Ölçümler benzer ve farklı görüntüleri, dengeli ve dengesiz sınıfları ve geçerli karşı örnekleri ayırt eder. |
| 6.3 · Polygon segmentasyonu | Çokgen çizme, seçme, düzenleme, silme; zoom/pan, Undo/Redo, otomatik kayıt uyumu; YOLO/COCO Segmentation dışa aktarımı. | Çokgen geometrisi ve `yolo_seg`/`coco_seg` çıktıları birim testleri ve bağımsız okuyucularla doğrulanır. |
| 6.4 · Görüntü sınıflandırma | Sınıflandırma projesi oluşturma, sınıf atama, görev türüne uygun istatistikler, küme bölme ve ImageFolder/CSV dışa aktarma. | Mevcut nesne tespiti projeleri korunur; sınıflandırma akışı ve çıktıları sentetik örnekle doğrulanır. |
| 6.5 · Arayüz geliştirmeleri | Açık/koyu tema, kalıcı tema tercihi, galeri ve editörde sınıfa göre filtreleme, TR/EN dil uyumu. | Tema tercihi yeniden yüklemede korunur; sınıf filtresi tespit ve sınıflandırma projelerinde çalışır. |
| 6.6 · Windows kurulum paketi ve yayın | PowerShell 5.1/7+ uyumlu kurulum/yükseltme/paketleme, çift tıkla başlatma, İngilizce README, Türkçe kılavuz, katkı/issue şablonları, üçüncü taraf lisans bildirimleri ve açık Windows kabul kayıtları. | PowerShell 5.1 ve 7’de temiz kurulum, v1→v4 yükseltme ve ön yedekleme doğrulanır; ayrı temiz Windows/VM ve sistem ağı kapalı kabul durumu açıkça kaydedilir. |
| 7.1 · Metin projesi altyapısı | Metin sınıflandırma (`text_classification`) ve metin parçası etiketleme (`span_annotation`) proje türleri, sürümlü SQLite göçü (`005_text_projects.sql`), mevcut görüntü projelerinin korunması ve temel API/arayüz yönlendirmesi. | Mevcut görüntü projeleri bozulmaz; yeni metin proje türleri oluşturulur, listelenir ve açılır. |
| 7.2 · Metin içe aktarma | UTF-8 TXT ve CSV dosyalarından çoklu seçim ve sürükle-bırak ile metin içe aktarma, ön izleme, dosya bazlı hata bildirimleri, satır sonu normalleştirme ve yinelenen girdi yönetimi. | Türkçe karakterler, emojiler, CRLF/LF satır sonları, bozuk UTF-8 ve tekrarlar güvenle işlenir. |
| 7.3 · Metin sınıflandırma | Metin sınıflandırma editörü, sınıf atama, önceki/sonraki gezinme, klavye kısayolları, durum/küme/sınıf filtresi, revizyonlu otomatik kayıt, Undo/Redo, taslak kurtarma ve istatistikler. | Revizyon çakışması (`409`), taslak kurtarma, ilerleme ve sınıf dağılımı iki dilde çalışır. |
| 7.4 · Metin parçası etiketleme | Metin içinden kelime/ifade seçerek sınıf renkli span etiketleme, oluşturma/düzenleme/silme, Python–JavaScript Unicode kod noktası konum uyumu ve aralık sözleşmesi belgesi. | Türkçe karakter, emoji, birleşik Unicode ve çok satırlı metinlerde aralık konumları Python ve tarayıcıda bire bir eşleşir. |
| 7.5 · Duygu analizi | Hazır duygu analizi proje şablonu (`Positive`, `Negative`, `Neutral`; Türkçe arayüzde `Olumlu`, `Olumsuz`, `Nötr`), sınıf özelleştirme, ilerleme, sınıf dağılımı ve kalite kontrolleri (yapay zekâ modeli olmadan). | Şablon projesi varsayılan sınıflarla açılır; özelleştirme, istatistikler ve kalite uyarıları çalışır. |
| 7.6 · Metin dışa aktarma | Metin projeleri için formül enjeksiyonuna karşı güvenli CSV ve sürümlendirilmiş Labelvion JSON (`v1.0`) dışa aktarımı, ön izleme ve doğrulama; mevcut görüntü dışa aktarma uyumu. | Formül enjeksiyonu karşı örnekleri güvenli çıkar; metinler, sınıflar, aralıklar ve kümeler korunur. |
| 7.7 · Test ve dokümantasyon | Backend/frontend birim ve göç testleri, tüm regresyonlar, gerçek Chrome TR/EN ve açık/koyu tema doğrulaması, `.run/stage7-review/` ekran görüntüleri ve belgelerin güncellenmesi. | Tüm testler, `tsc`, Vite derlemesi, `pip check` ve Chrome kontrolleri geçer; tüm plan/kullanım belgeleri tutarlı olur. |
| 8.1 · Modüler yapay zekâ mimarisi | ONNX Runtime öncelikli modüler mimari, 7 doğrulanmış ticari-uyumlu model kataloğu, `ModelAdapter` kayıt defteri, `006_ai_models_and_suggestions.sql` (`user_version=6`) ve sürümlü manifest şeması (`1.0`). | Katalog lisansları/SHA-256’ları doğrulanır, v5→v6 göçü mevcut verileri korur, adaptörler çekirdek kod değişmeden genişletilebilir. |
| 8.2 · Model Manager ve katalog | İki dilli Model Yöneticisi (`#/models`), açık onaylı ve iptal edilebilir SHA-256 indirme, etkinleştirme/devre dışı bırakma/varsayılan/silme ve çevrimdışı katalog görünümü. | Onaysız indirme reddedilir, bozuk SHA-256 ve iptal edilen indirmeler temizlenir, katalog internetsiz görüntülenir. |
| 8.3 · Özel ONNX model ekleme | Kullanıcının kendi `.onnx` (+ isteğe bağlı `tokenizer.json`/`config.json`) modelini ve JSON manifestini eklemesi, protobuf güvenlik denetimi ve kontrollü test çıkarımı. | `.pkl`/`.py`/`.exe`, harici disk tensör yolları, özel operatör alanları ve uyumsuz tensörler reddedilir. |
| 8.4 · Görüntü yapay zekâ etiketleme | RT-DETR/YOLO nesne tespiti, MobileSAM/SAM 2.1 nokta/kutu polygon segmentasyonu ve MobileNetV3 görüntü sınıflandırma (tekli ve toplu). | Manuel etiketlerin üzerine yazılmaz; onaylanan polygonlar YOLO/COCO Segmentation’a hatasız dışa aktarılır. |
| 8.5 · Metin yapay zekâ etiketleme | Zero-shot NLI metin sınıflandırma (Türkçe/İngilizce kullanıcı sınıfları), mBERT NER (Unicode kod noktası konum uyumu) ve çok dilli duygu analizi (tekli ve toplu). | Türkçe karakter ve emoji içeren metinlerde kod noktası aralıkları bire bir doğrudur. |
| 8.6 · Yapay zekâ öneri yönetimi | Tüm görevler için ortak öneri inceleme (onayla/reddet/düzenle/sınıf değiştir/toplu onayla-reddet/güven filtresi/yeniden oluştur), görsel ayrım ve revizyon koruması. | Onaylanmamış öneriler kalıcı etikete veya dışa aktarmaya girmez; eski revizyon `409 suggestion_stale` ile engellenir. |
| 8.7 · CPU/GPU, performans ve genişletilebilirlik | Zorunlu CPU + isteğe bağlı DirectML/CUDA seçimi ve güvenli CPU dönüşü, LRU bellek sınırı (`max_loaded_models`), arka plan iş iptali, OOM koruması ve geliştirici adaptör belgeleri. | Model boşaltma, LRU tahliye, iptal ve `507 ai_out_of_memory` davranışı testlerle doğrulanır. |
| 8.8 · Güvenlik, gerçek çıkarım, test ve dokümantasyon | 6 gerçek Hugging Face ONNX modeliyle çevrimdışı CPU çıkarımı, 89 backend + 43 frontend testi, Chrome TR/EN açık/koyu ekran görüntüleri ve tüm kullanım/geliştirici/lisans belgeleri. | Gerçek modeller SHA-256 doğrulayıp çevrimdışı çıkarım üretir; tüm regresyonlar, `tsc`, Vite build ve `pip check` geçer. |

Testlerde sentetik örnekler önceliklidir. Harici örnek gerektiğinde kaynak, lisans, atıf ve yeniden dağıtım izni çalışma kurallarına göre kaydedilir. [AGENTS.md](AGENTS.md)

## v1.0.0 yayın kabulü

Yerel yayın hazırlığı **CONDITIONAL READY** durumunda. Ayrı temiz Windows ortamında sistem ağı kapalı kabul ve proje sahibinin yayın kararı açık. GitHub Actions yapılandırıldı ve GitHub’da henüz çalıştırılmadı. [Yayın hazırlığı](docs/audits/RELEASE_PREPARATION.md)

## Gelecekte değerlendirilebilecek çalışmalar

- Farklı tarayıcılarda ve ekran okuyucularla erişilebilirlik doğrulamasının kapsamını genişletme.
- Ek GPU ve özel ONNX model uyumluluğu örnekleriyle test kapsamını genişletme.

Bu maddelerin takvimi veya geliştirme onayı bulunmuyor.
