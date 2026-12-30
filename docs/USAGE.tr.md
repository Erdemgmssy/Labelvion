# Labelvion Türkçe Kullanım ve Kurulum Kılavuzu

Labelvion, Windows’ta tamamen yerel ve çevrim dışı çalışan, ücretsiz ve MIT lisanslı bir veri seti etiketleme platformudur. Ücretli API, bulut hesabı, telemetri, Docker veya WSL gerektirmez.

## 1. Kolay Kurulum ve Çift Tıklayarak Başlatma (Windows x64)

Labelvion, Windows ile birlikte gelen **Windows PowerShell 5.1** ve **PowerShell 7+** sürümlerinin her ikisiyle uyumludur. Sistem genelindeki PowerShell yürütme ilkesini değiştirmez.

### Kurulum ve Sürüm Yükseltme

1. Dağıtım paketini bir klasöre aç (veya derlenmiş kaynak klasöründe çalıştır) ve **`Install-Labelvion.cmd`** dosyasına çift tıkla.
   - Uygulama `%LOCALAPPDATA%\Labelvion\app` klasörüne kurulur.
   - Proje içi Python 3.13.17 ve WAL-reset düzeltmeli SQLite 3.55.0 (`sqlite3.dll`) doğrulanarak hazırlanır.
   - Mevcut kullanıcı verileri (`%LOCALAPPDATA%\Labelvion\data`) **korunur**.
   - Var olan bir sürüm yükseltilirken mevcut veritabanı otomatik olarak `%LOCALAPPDATA%\Labelvion\backups\pre-upgrade-<tarih>` altına yedeklenir.
   - Başlat Menüsü kısayolu oluşturmak için PowerShell’de `.\scripts\install-windows.ps1 -CreateShortcut` çalıştırabilirsin.
2. Kurulum tamamlandıktan sonra internet bağlantısı gerekmez.

### Başlatma ve Durdurma

- **Başlatmak için:** **`Labelvion.cmd`** dosyasına çift tıkla. Yerel servis başlar ve tarayıcıda `http://127.0.0.1:8000` otomatik açılır. Uygulama zaten çalışıyorsa tarayıcı doğrudan mevcut oturuma yönlendirilir.
- **Durdurmak için:** **`Stop-Labelvion.cmd`** dosyasına çift tıkla. Backend kontrollü kapanma sinyaliyle güvenle durdurulur.

## 2. Temel İş Akışları

### Proje Oluşturma ve Veri Seti İçe Aktarma

- **Yeni proje:** **Projeler** ekranında **Yeni proje** düğmesine bas. Proje adını ve görev türünü seç:
  - **Nesne tespiti** (kutu + polygon segmentasyonu)
  - **Görüntü sınıflandırma**
  - **Metin sınıflandırma**
  - **Duygu analizi (şablon)** — varsayılan `Positive`, `Negative`, `Neutral` sınıflarıyla açılır (Türkçe arayüzde `Olumlu (Positive)`, `Olumsuz (Negative)`, `Nötr (Neutral)` olarak görünür ve **Sınıflar** sekmesinden özelleştirilebilir)
  - **Metin parçası etiketleme (NER)**
- **Veri seti içe aktar:** Mevcut **YOLO Detection** veya **COCO Detection** ZIP paketini seçip ön izle, sınıf/görüntü/küme sayılarını doğrula ve yeni proje olarak aç.
- **Sınıflar:** Proje içindeki **Sınıflar** sekmesinden sınıfları ekle, yeniden adlandır veya kullanılmayanları sil.

### Galeri ve Filtreleme

- **Görüntüler** sekmesinden JPG/JPEG/PNG dosyalarını sürükle-bırak ile veya dosya seçiciyle yükle (istek başına en çok 20 dosya, dosya başına 20 MiB).
- Galeriyi **Durum** (Bekliyor, Etiketlendi, Negatif), **Veri kümesi** (Atanmamış, Eğitim, Doğrulama, Test) ve **Sınıf** filtreleriyle daraltabilirsin. Seçili filtreler editörde önceki/sonraki görüntü gezinmesinde de korunur.

### Nesne Tespiti ve Polygon Segmentasyonu

- `B`: Dikdörtgen kutu çiz.
- `P`: Çokgen (polygon) çiz. Köşeleri tıklayarak yerleştir; kapatmak için ilk noktaya tıkla, çift tıkla veya `Enter` tuşuna bas. Son noktayı geri almak için `Backspace` kullan.
- `V`: Seçim modu. Kutuları taşı/boyutlandır; çokgenleri sürükleyerek taşı, köşe noktalarını sürükleyerek şekillendir, kenar orta noktalarını sürükleyerek yeni köşe ekle, bir köşeye çift tıklayarak sil (en az 3 köşe kalır).
- `Space` veya El aracı: Görüntüyü kaydır. Fare tekerleği, `+`/`-`, `F` (ekrana sığdır) ve `1:1` (gerçek boyut) ile yakınlaştır.
- `Ctrl+Z` / `Ctrl+Y`: Geri al / Yinele (55 adım). `Ctrl+S`: Hemen kaydet.
- Otomatik kayıt düzenlemeden ~700 ms sonra çalışır. Eski revizyonla yazma `409 Conflict` üretir ve iki sürümü yan yana karşılaştırmanı sağlar.

### Görüntü Sınıflandırma

- **Görüntü sınıflandırma** projelerinde editör doğrudan sınıf atama düzeniyle açılır.
- Sağ panelden sınıf seçebilir veya **`1`–`9`** klavye kısayollarıyla hızlıca sınıf atayabilirsin.
- **Negatif örnek** ile sınıf atanmayan görüntüleri işaretleyebilirsin.

### Metin İçe Aktarma, Sınıflandırma, Duygu Analizi ve Aralık Etiketleme (NER)

- **UTF-8 TXT ve CSV içe aktarma:** Metin projelerinde **Metinler** sekmesine çoklu `.txt` / `.csv` dosyalarını sürükle-bırak ile ekle. TXT dosyalarını tek belge veya satır başına bir metin olarak bölebilir, CSV sütununu otomatik algılayabilir ya da seçebilirsin. İçe aktarma öncesi ön izleme geçerli, yinelenen ve boş kayıt sayılarını ile dosya bazlı hataları gösterir. Tüm satır sonları (`\r\n`, `\r`) kanonik `\n` biçimine dönüştürülür.
- **Metin sınıflandırma ve Duygu analizi:** Metni aç, sağ panelden sınıf seç veya **`1`–`9`** tuşlarıyla hızlıca sınıflandır. Önceki/sonraki metin gezinmesi (`← / →`), `Ctrl+Z` / `Ctrl+Y` (55 adım), `Ctrl+S`, revizyon çakışması incelemesi ve IndexedDB taslak kurtarma desteklenir.
- **Metin parçası etiketleme (Span / NER):** Aktif sınıfı seç (`1`–`9`), metin içinden kelime veya ifadeyi sürükleyerek işaretle. Renkli aralığa tıklayarak sınıfını değiştirebilir, kod noktası başlangıç/bitiş sınırlarını düzenleyebilir veya silebilirsin (`Delete`).
- **Aralık konum sözleşmesi:** Tüm metin aralıkları 0 tabanlı **Unicode kod noktası `[start, end)`** yarı-açık aralığı olarak saklanır (`start` dahil, `end` hariç). Türkçe karakterler, emojiler, birleşik Unicode işaretleri ve çok satırlı metinlerde tarayıcı ile Python arasında bire bir konum uyumu korunur.

### İstatistikler, Küme Bölme ve Gelişmiş Kalite Kontrolü

- **İstatistikler:** Görev türüne göre etiketleme ilerlemesi, küme dağılımı ve sınıf dağılımı.
- **Veri Kümesi Bölme:** Tamamlanmış (`Etiketlendi` + `Negatif`) görüntüleri oran ve seed ile ön izle, onayla ve atomik olarak ata. Aynı veri, oran ve seed her zaman aynı bölmeyi üretir.
- **Kalite Kontrolü:**
  - Eksik medya, geçersiz geometri ve boş küme hataları (dışa aktarmayı engeller).
  - 64-bit algısal karma (pHash) ile **benzer görüntü çiftleri** ve **kümeler arası veri sızıntısı** uyarıları.
  - **Sınıf dengesizliği**, **kullanılmayan sınıf**, **eğitimde eksik sınıf**, **çok küçük kutu**, **farklı sınıfla yoğun çakışma**, **yakın tekrar kutu** ve **benzer görüntülerde tutarsız etiket** uyarıları.

### Dışa Aktarma

- **Nesne tespiti / segmentasyon projeleri:** YOLO Detection, COCO Detection, YOLO Segmentation, COCO Segmentation.
- **Görüntü sınıflandırma projeleri:** ImageFolder / YOLO Classify (`folder_cls`) ve Sınıflandırma CSV + Görüntüler (`csv_cls`).
- **Metin projeleri:** Formül enjeksiyonuna karşı korumalı **Metin CSV (`csv_text`)** (`=`, `+`, `-`, `@`, `\t`, `\r` ile başlayan hücreler `'` önekiyle güvenli yazılır) ve sürümlendirilmiş **Labelvion JSON v1.0 (`openlabel_json`)** (`schema_version: "1.0"`, `offset_unit: "unicode_code_point"`, `line_endings: "lf"`).
- **CSV ve Microsoft Excel notu:** Dışa aktarılan CSV dosyaları Python, pandas ve makine öğrenimi kütüphaneleriyle standart uyum için **UTF-8 ve virgül (`,`) ayırıcılı** (RFC 4180, BOM'suz) üretilir. Türkçe Windows’ta Excel’e çift tıklamak yerine **Veri → Metin/CSV’den** yolunu izleyip **Dosya Kaynağı: 65001: Unicode (UTF-8)** ve **Sınırlayıcı: Virgül** seçerek Türkçe karakterleri ve sütunları hatasız açabilirsin (Not Defteri ve LibreOffice Calc doğrudan UTF-8 açar).
- **İçe aktarma kapsamı:** Veri seti ZIP içe aktarma `v1.0.0` sürümünde **YOLO Detection** ve **COCO Detection** biçimlerini destekler. Segmentasyon, ImageFolder, CSV ve Labelvion JSON yalnızca dışa aktarma biçimidir.
- Dışa aktarma ön izlemesi dahil edilen/dışarıda kalan öğeleri ve kalite bulgularını gösterir; veri değişirse yeni ön izleme istenir.

### Tema ve Dil

- Üst çubuktan **Açık / Koyu tema** geçişi yapılabilir; tercih tarayıcıda kalıcı olarak saklanır.
- **Türkçe / English** dil seçimi tüm menüleri, uyarıları ve hata iletilerini günceller; kullanıcı tarafından tanımlanan proje ve sınıf adları korunur.

### İsteğe Bağlı Yerel Yapay Zekâ Otomatik Etiketleme

- Üst çubuktaki **Yapay Zekâ Modelleri** (`#/models`) ekranından çevrimdışı hazır kataloğu inceleyebilir, açık onay ve SHA-256 doğrulamasıyla yerel ONNX modelleri indirebilir veya kendi `.onnx` modelini ekleyebilirsin.
- Görüntü Editörü, Metin Editörü, Galeri ve Metin Listesi ekranlarında tekli veya toplu öneri üretebilirsin. Onaylanmamış yapay zekâ önerileri kesikli çizgiyle ayrılır ve sen onaylamadan kalıcı etiketlere ya da dışa aktarımlara girmez.
- Ayrıntılı kurulum, model kataloğu, özel ONNX ekleme, donanım gereksinimleri ve sorun giderme için [docs/AI_GUIDE.tr.md](AI_GUIDE.tr.md) belgesine bak.

## 3. Yedekleme ve Geri Yükleme

Kullanıcı verileri varsayılan olarak `%LOCALAPPDATA%\Labelvion\data` konumundadır (`LABELVION_DATA_DIR` ile değiştirilebilir). Yedek almadan önce `Stop-Labelvion.cmd` veya `.\scripts\stop.ps1` ile servisi durdur ve tüm veri klasörünü (`openlabel.sqlite3`, `-wal`/`-shm` dosyaları, `media/`, `thumbnails/`) birlikte kopyala. Ayrıntılı komutlar [MVP_RELEASE.md](audits/MVP_RELEASE.md) belgesindedir.
