# OpenLabel geliştirme yol haritası

İlk sürümün hedefi, Windows'ta çalışan bir geliştiricinin yerel JPG/PNG koleksiyonunu kutularla etiketleyip denetlenebilir bir YOLO veya COCO nesne tespiti veri setine dönüştürmesidir. Aşama 5’in yerel sonuçları ve canlı kullanıcı testi onaylandı. Açık Windows kabulü 6.6’ya taşındı. Aşama 6 için yalnızca 6.1 uygulama onayı aldı. [PROJECT_STATUS.md](PROJECT_STATUS.md)

## Açık kaynak araçların değerlendirmesi

Karşılaştırma, projelerin depoları ve belgeleri üzerinden yapıldı. Kurulum süresi veya etiketleme hızı ölçülmedi.

| Araç ve lisans | Güçlü yönü | OpenLabel için çıkarım |
| --- | --- | --- |
| CVAT Community · MIT | Kutular, polygon, görüntü ve video iş akışları, kalite incelemesi ve geniş format desteği. Belgelenen Windows kurulumu Docker tabanlı. | Tek kullanıcının ihtiyaç duyduğu kalite kontrollerini aynı yerel süreçte sun. Ayrı sunucular ve ekip iş akışları gerektirmeyen bir Windows kurulumu hedefle. [Depo lisansı](https://github.com/cvat-ai/cvat/blob/develop/LICENSE), [kurulum](https://docs.cvat.ai/docs/administration/community/basics/installation/), [formatlar](https://docs.cvat.ai/docs/dataset_management/formats/) |
| Label Studio Community · Apache-2.0 | Yerel kurulabilen çok modlu araç. Görüntü ve metin görevleri, duygu analizi şablonu ve göreve göre JSON, CSV, YOLO ve COCO çıktıları. | İlk sürümde hazır nesne tespiti ekranıyla doğrudan başla. Yeni görev türleri eklendiğinde her biri için hazır bir iş akışı sun. [Proje deposu](https://github.com/HumanSignal/label-studio), [kurulum](https://labelstud.io/guide/install.html), [dışa aktarma](https://labelstud.io/guide/export.html), [duygu analizi şablonu](https://labelstud.io/templates/sentiment_analysis.html) |
| Labelme · GPL-3.0 | Yerel Python/Qt editörü. Birden fazla şekil türü, JSON, COCO örnek akışı, Türkçe dahil çok dil ve yapay zekâ destekli araçlar. | Türkçe desteği yerel proje yönetimi, durum takibi ve dışa aktarma ön izlemesiyle birleştir. [Proje deposu](https://github.com/wkentaro/labelme) |
| LabelImg · MIT | Basit yerel kutu editörü. Pascal VOC, YOLO ve CreateML çıktıları. Depo 2024'te arşivlendi. | Kutu çizme ve görüntüler arasında geçişte sadeliği koru. Proje birikimini, sınıf eşlemesini ve tamamlanma durumunu yerel veritabanında yönet. [Arşivlenmiş proje deposu](https://github.com/HumanSignal/labelImg) |

### Farklılaşma hipotezleri

- **Windows'ta düşük kurulum yükü.** Docker, WSL, hesap veya bulut erişimi gerektirmeyen tek makine akışı. Temiz Windows ortamında bağımlılıklar hazırlandıktan sonra ilk projenin kaç komutla ve ne kadar sürede açıldığını ölç.
- **Türkçe ve İngilizce uçtan uca akış.** Menülerin yanı sıra içe alım sonuçları, kalite uyarıları ve dışa aktarma ön izlemesi de çevrilecek. Aynı kabul senaryosunu iki dilde çalıştır.
- **Dışa aktarmadan önce veri setini anlama.** Sınıf ve küme dağılımını, negatif örnekleri ve dışarıda kalacak görüntüleri göster. Aynı proje görünümünden iki kez üretilen çıktıların dosya içeriklerini ve sınıf eşlemesini karşılaştır.

## MVP kapsamı ve kabul ölçütleri

| Alan | Kapsam | Kabul ölçütü |
| --- | --- | --- |
| Proje | Proje oluşturma, listeleme ve sınıf yönetimi. | Proje ve sınıflar servis yeniden başlatıldığında bulunur. Kullanımdaki sınıfın silinmesi anlaşılır hata üretir. |
| İçe alım | Yerel JPG/PNG seçimi, çoklu yükleme, küçük önizlemeler ve dosya bazlı sonuç. | Bozuk dosya veya özdeş tekrar, geçerli dosyaların kaydını engellemez. Unicode ve boşluk içeren dosya adları çalışır. |
| Etiketleme | Kutu çizme, seçme, taşıma, boyutlandırma, silme, sınıf değiştirme, yakınlaştırma ve önceki/sonraki görüntü. Açık kaydetme, otomatik kaydetme, kayıt durumu, geri alma/yineleme (Undo/Redo) ve yerel taslak kurtarma. | Yakınlaştırma değiştiğinde kutular doğru piksellerde kalır. Başarılı kayıt yeniden açıldığında görünür. Sekme kapanınca kaydedilmemiş taslak kurtarılabilir. Eski revizyon `409 Conflict` üretir ve taslağı korur. Geri alma ve yineleme mevcut revizyon üzerinden yeni kayıt olarak gönderilir. |
| Kalite ve kümeler | Bekleyen, etiketli ve negatif durumları, sınıf dağılımı ve etiketleme ilerlemesi grafikleri, eksik medya denetimi, elle atama ve oranlara göre tekrarlanabilir eğitim/doğrulama/isteğe bağlı test bölmesi. | Kutusuz negatif örnek tamamlanabilir. Grafikler kayıtlı sonuçları yansıtır. Aynı aday görüntüler, oranlar ve seed aynı atamaları üretir. Her görüntü en çok bir kümeye girer. Bekleyen ve atanmamış görüntüler ön izlemede sayılır. Eksik medya için ilgili çıktı engellenir. |
| Dışa aktarma | YOLO Detection ve COCO Detection ZIP arşivi. | Aynı sentetik veri setinden üretilen iki formatta görüntüler, negatif örnekler ve kutular beklenen kümelere gider. Koordinatlar ve sınıf eşlemesi format kontrolünü geçer. |
| Windows ve çevrim dışı çalışma | Yerel adres, Türkçe/İngilizce arayüz, açık tema ve yerel saklama. | 6.6’da ayrı temiz Windows’ta kurulum sonrası sistem ağı kapalıyken proje oluşturma, içe alım, çizim, yeniden başlatma ve dışa aktarma tamamlanır. Dil değiştirildiğinde kullanıcı etiket adları korunur. |

Sonraki sürümlere polygon segmentasyonu, görüntü sınıflandırma, metin etiketleme, duygu analizi, yerel otomatik etiketleme, YOLO/COCO içe alımı, gelişmiş kalite kontrolleri, CSV ve OpenLabel JSON, koyu tema ve kolay Windows kurulum paketi ayrıldı. Çok kullanıcılı çalışma ve bulut senkronizasyonu mevcut yol haritasının kapsamı dışındadır.

## Uygulama sırası

| Aşama | Teslimat | Tamamlanma koşulu |
| --- | --- | --- |
| 0 · Plan ve onay | Ortam envanteri, araç karşılaştırması, MVP ve mimari. | Dört plan belgesi kontrol edilir ve proje sahibinin uygulama onayı alınır. |
| 1 · Windows altyapısı | Git ve MIT lisansı, bağımlılık kilitleri, Python sanal ortamı, FastAPI sağlık ucu, SQLite ilk göçü, Vite geliştirme proxy'si, Türkçe/İngilizce dil altyapısı ve PowerShell başlatma/durdurma komutları. | İzole Windows x64 ortamında OpenCV, NumPy ve SQLite uyumu doğrulanır. Frontend derlenir ve proxy üzerinden sağlık ucu yanıt verir. Göç boş veritabanında ve ikinci başlatmada başarılı olur. |
| 2 · Proje ve medya | Düzeltmeli SQLite çalışma zamanı, proje detay ve sınıf yönetimi, çoklu ve sürükle-bırak JPEG/PNG içe alımı, yönetilen görüntü, önizleme ve filtrelenebilir sayfalı galeri. | Bozuk, büyük, yön bilgili, saydam ve eşzamanlı tekrarlanan örneklerle içe alım sınanır. Kayıt hatası ve yeniden başlatma sonrasında medya ile SQLite kayıtları tutarlı kalır. Yazma isteklerinin güvenliği ve iki modda tarayıcı akışı doğrulanır. |
| 3 · Kutu etiketleyici | Geometri, sınıf seçici, klavye gezinmesi, durumlar, revizyon denetimli otomatik kayıt, kayıt göstergesi, Undo/Redo ve taslak kurtarma. | Geometri birim testleri, API kayıt testleri ve Windows tarayıcı akışı sınır kutularını, bağlantı veya kayıt hatasını, sekmenin kapanmasını ve eski revizyonla `409 Conflict` senaryosunu kapsar. |
| 4 · Kalite ve çıktı | Sınıf dağılımı ve ilerleme grafikleri, elle atama, oran ve seed ile eğitim/doğrulama/isteğe bağlı test bölmesi, iki ZIP dönüştürücü ve dışa aktarma ön izlemesi. | Sentetik veri üzerinde iki formatı karşılaştır. Aynı seed ile yeniden bölmeyi, küçük kümeleri ve küme çakışmalarını sına. Negatif, bekleyen ve eksik medya senaryolarını doğrula. Çıktıları uyumlu okuyucularla aç. |
| 5 · MVP yayın hazırlığı | Yerel Türkçe/İngilizce uçtan uca doğrulama, erişilebilirlik, kurulum ve kullanım belgesi, yedek ve geri yükleme, performans ile ad ve lisans incelemesi. | Windows’ta yeni çalışma alanı, uygulama süreçleri ağ kısıtlıyken iki dilli akış, yedekten dönme ve 500 sentetik görüntü ölçümü. Ad bulguları yayın öncesi değerlendirilir. [MVP_RELEASE.md](MVP_RELEASE.md) |
| 6.1 · Etiketli veri seti içe aktarımı | YOLO Detection ve COCO Detection ZIP seçimi, doğrulama, ön izleme ve yeni projeye aktarım. | Aşama 4 sentetik paketlerinden sınıflar, görüntüler, kutular, negatif örnekler ve kümeler doğru aktarılır. Hatalı ZIP ve etiketler kalıcı kayıt bırakmaz. |
| 6.2 · Veri kalitesi | Algısal karma ile benzer görüntü tespiti, sınıf dengesizliği ve tutarsız etiket uyarıları, gelişmiş kalite raporları. | Ölçümler benzer ve farklı görüntüleri, dengeli ve dengesiz sınıfları ve geçerli karşı örnekleri ayırt eder. |
| 6.3 · Görüntü araçları ve arayüz | Polygon, görüntü sınıflandırma, sınıf filtresi ve koyu tema. | Yeni araçlar ve filtreler sentetik örnekle iki dilde sınanır. Mevcut kutu projeleri açılır. |
| 6.4 · Belgeler ve katkı | İngilizce README, Türkçe dokümantasyon, `CONTRIBUTING.md` ve GitHub issue şablonları. | Kurulum, kullanım ve katkı adımları iki dilde tutarlı ve uygulanabilir olur. |
| 6.5 · Windows kurulum paketi | Kolay yerel kurulum ve yükseltme paketi. | Paket doğrulaması, mevcut projeyi koruyan yükseltme ve gerekli üçüncü taraf bildirimleri tamamlanır. |
| 6.6 · Açık Windows kabulü | Aşama 5’ten aktarılan ayrı temiz Windows işletim sistemi ve sistem ağı kapalı kabulü. | Ayrı Windows makinesi veya VM’de temiz kurulum ve yükseltme doğrulanır. Kurulum sonrası sistem ağı tamamen kapalıyken Türkçe/İngilizce MVP akışı, yeniden başlatma ve ZIP dışa aktarma geçer. |
| 7 · Metin ve veri paylaşımı | UTF-8 metin içe alımı, metin sınıflandırma ve parça etiketleme, duygu analizi şablonu, CSV ve sürümlenmiş OpenLabel JSON. | Türkçe karakterler, emoji ve farklı satır sonlarında metin aralıkları doğru kalır. CSV/JSON kayıtları biçim doğrulamasını geçer. |
| 8 · Yerel yapay zekâ | İsteğe bağlı yerel model ile etiket önerileri. Kullanıcı öneriyi görür, düzeltir veya onaylar. Model çalışma zamanı platform yeteneklerine göre seçilir. | Ağırlık lisansı belgelenir, model çevrim dışı çalışır, onaylanmamış öneriler kalıcı etikete dönüşmez. CPU süresi ve bellek kullanımı ölçülür. |

Test örnekleri proje için sentetik olarak üretilecek. Bu aşamada harici veri seti veya örnek varlık indirilmedi. İleride harici örnek kullanımı gerekirse kaynağı, lisansı, atıf koşulları ve yeniden dağıtım izni [AGENTS.md](AGENTS.md) uyarınca kaydedilecek.
