<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/labelvion-logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/brand/labelvion-logo-light.svg">
  <img src="docs/brand/labelvion-logo-light.svg" width="320" alt="Labelvion — Your data. Your labels. Your control.">
</picture>

# Labelvion

[![MIT lisansı](docs/badges/mit.svg)](LICENSE) [![Windows 10/11 x64](docs/badges/windows.svg)](#sistem-gereksinimleri)

**Your data. Your labels. Your control.**

[English README](README.md)

Labelvion, görüntü ve metin veri setleri hazırlamak için ücretsiz, MIT lisanslı bir Windows uygulamasıdır. Etiketler ve veri dosyaları bilgisayarında saklanır.

## Ekran görüntüleri

![Açık temada resmi baykuş logosuyla Labelvion ana ekranı ve proje listesi](docs/screenshots/01-projects-home.png)

![Sentetik bir görüntü ve kutu etiketiyle Labelvion görüntü editörü](docs/screenshots/image-editor.png)

![Türkçe koyu temada sentetik yaprak örneğiyle Labelvion editörü](docs/screenshots/03-polygon-segmentation.png)

![Koyu temada Labelvion Model Yöneticisi](docs/screenshots/model-manager.png)

## Özellikler

### Görüntü etiketleme

Nesne tespiti kutuları ve segmentasyon çokgenleri çiz veya görüntünün tamamına bir sınıf ata. Düzenlerken yakınlaştırma, klavye kısayolları, geri alma ve yinelemeyi kullan.

### Metin etiketleme

Sınıflandırma, duygu analizi veya metin parçası etiketleme için UTF-8 TXT/CSV içe aktar. Metin parçalarının sınırları Unicode kod noktalarıyla tutulur ve dışa aktarılır.

### Yerel yapay zekâ

İsteğe bağlı ONNX modelleriyle bilgisayarında etiket önerileri üret. Önerileri incele, düzenle veya reddet. Onayladığın öneriler etikete dönüşür ve dışa aktarılabilir.

### Veri seti yönetimi

JPG/PNG ve YOLO/COCO Detection ZIP içe aktar. İlerlemeyi, benzer örnekleri, kümeler arası sızıntıyı ve sınıf dengesini incele. Tekrarlanabilir eğitim, doğrulama ve isteğe bağlı test kümelerini ön izle. YOLO/COCO, ImageFolder, CSV veya sürümlü Labelvion JSON (`openlabel.text.v1`) olarak dışa aktar. Türkçe ve İngilizce arayüzde, açık ve koyu temalarla revizyon kontrollü otomatik kayıt ve yerel taslaklar kullanılabilir.

## Sistem gereksinimleri

Windows 10/11 x64, güncel bir tarayıcı ve Windows PowerShell 5.1 veya PowerShell 7 gerekir. Kurulum betiği proje içine Python 3.13.17, doğrulanmış SQLite 3.55.0 ve sabitlenmiş bağımlılıkları kurar. Kaynaktan derleme için Node.js 24.x gerekir. Temiz ve ağsız ayrı Windows kabulü bekliyor.

## Kurulum

### Windows paketinden

1. Elinde `Labelvion-windows-x64.zip` varsa dosyaları bir klasöre çıkar.
2. `Install-Labelvion.cmd` dosyasını çalıştır ve betiğin gösterdiği kurulum dizinini not et. Kurucu Başlat menüsü ve masaüstü kısayolu oluşturur.
3. Masaüstü/Başlat menüsü kısayolundan veya `Labelvion.cmd` dosyasından başlat (çıkartılan klasördeki `Labelvion.cmd` de kurulu uygulamayı otomatik yönlendirir). Uygulama `http://127.0.0.1:8000` adresinde açılır. Uygulamayı durdurmak için `Stop-Labelvion.cmd` kullan.
4. *(İsteğe bağlı — yerel yapay zekâ çıkarımı için)* `Install-AI-Runtime.cmd` dosyasına çift tıklayıp onaylayarak ONNX Runtime CPU paketini kurabilirsin. Temel görüntü ve metin etiketleme bu adım olmadan da çalışır.

### Kaynaktan

Node.js 24.x kurduktan sonra proje kökünde PowerShell ile şu komutları çalıştır.

```powershell
.\scripts\setup-python.ps1
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\scripts\start.ps1 -Production
```

## Hızlı başlangıç

1. Proje oluştur ve görüntü veya metin etiketleme görevini seç.
2. Sınıfları ekle ve göreve uygun görüntüleri, tespit ZIP’ini veya metin dosyalarını içe aktar.
3. Örnekleri editörde etiketle. Yapay zekâ önerileri kullanıyorsan saklamak istediklerini inceleyip onayla.
4. İstatistik, kalite kontrolü veya küme bölme ekranında veri setini incele. İndirmeden önce dışa aktarımı ön izle.

[Ayrıntılı kullanım kılavuzu](docs/USAGE.tr.md)

### OpenLabel’dan yükseltme

Yeni kurulumun varsayılanı `%LOCALAPPDATA%\Labelvion` dizinidir. Mevcut OpenLabel kurulumu yerinde yükseltilebilir. Yeni Labelvion veritabanı yoksa mevcut OpenLabel veri dizini kullanılır. Eski başlatıcılar, veritabanı adı ve tarayıcı taslak anahtarları uyumludur. Özel dizinler `LABELVION_DATA_DIR` ve `LABELVION_MODELS_DIR` ile seçilebilir. Eski `OPENLABEL_*` dizin ayarları da geçerlidir. Yükseltmeden önce uygulamayı durdurup tüm veri dizinini ve varsa özel model dizinini yedekle.

## Hazır modeller

| Model | Görev | Model ağırlığı lisansı |
| --- | --- | --- |
| RT-DETR R18VD (INT8) | Nesne tespiti | Apache-2.0 |
| MobileSAM ViT-Tiny | Nokta veya kutu ile yönlendirilen görüntü segmentasyonu | Apache-2.0 |
| SAM 2.1 Hiera Tiny (INT8) | Nokta veya kutu ile yönlendirilen görüntü segmentasyonu | Apache-2.0 |
| MobileNetV3 Small (ImageNet-1K) | Görüntü sınıflandırma | Apache-2.0 |
| Multilingual MiniLMv2 XNLI (INT8) | Örnek gerektirmeyen metin sınıflandırma (zero-shot) | MIT |
| Multilingual BERT NER (INT8) | Adlandırılmış varlıklar için metin parçası önerisi | AFL-3.0 |
| Multilingual DistilBERT Sentiment (INT8) | Duygu sınıflandırma | Apache-2.0 |

Model Yöneticisi’nde modeli seçip indirmeyi onayla. Uyumlu, bağımsız ONNX dosyalarını elindeki dosyalardan da ekleyebilirsin. CPU ile çıkarım yapılabilir. DirectML ve CUDA için uyumlu çalışma zamanı ve donanım gerekir. [Yapay zekâ kılavuzu](docs/AI_GUIDE.tr.md) · [Model kaynakları ve lisansları](THIRD_PARTY_NOTICES.md)

## Çevrimdışı çalışma

İlk kurulum bağlantı gerektirebilir. Kurulumdan sonra etiketleme, kalite denetimi ve dışa aktarım çevrimdışı çalışır. Önceden kurulmuş modellerin çıkarımı da yereldir. İsteğe bağlı model indirmesi açık onay ve SHA-256 doğrulaması gerektirir.

## Bilinen sınırlamalar (`v1.0.0-beta.1`)

- Uygulama tek kullanıcıya yöneliktir ve yalnızca yerel adrese bağlanır.
- Etiketli ZIP içe aktarma YOLO Detection ve COCO Detection biçimleriyle sınırlıdır. Segmentasyon, ImageFolder, CSV ve JSON yalnızca dışa aktarma biçimidir.
- Temiz Windows kurulumlarında ONNX Runtime için **Microsoft Visual C++ Redistributable 2015–2022 (x64)** gerekir. `Install-AI-Runtime.cmd` bunu otomatik kontrol eder ve eksikse resmi Microsoft imzalı kurucuyu onayınızla indirip doğrular.
- **Açık Windows Sandbox bulgusu:** Bir temiz Windows Sandbox denemesinde katalog modelleri indirilemedi. Ana makinede 7 modelin tamamı `us.aws.cdn.hf.co` adresine HTTP 200 ile yönlenmektedir; TLS veya SHA-256 devre dışı bırakılmadan ayrıntılı TLS/ağ günlüklemesi ve `model_download_tls_error` mesajı eklendi.
- Yapay zekâ doğruluğu ve bellek kullanımı modele bağlıdır.
- Ayrı temiz Windows 10/11 ortamında sistem ağı kapalı kabul testi açıktır. [Kabul kılavuzu](docs/MANUAL_ACCEPTANCE_TEST.tr.md)

[Katkı](CONTRIBUTING.md) · [Güvenlik](SECURITY.md) · [Yol haritası](ROADMAP.md) · [MIT lisansı](LICENSE)
