<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/labelvion-logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/brand/labelvion-logo-light.svg">
  <img src="docs/brand/labelvion-logo-light.svg" width="320" alt="Labelvion — Your data. Your labels. Your control.">
</picture>

# Labelvion

[![MIT lisansı](docs/badges/mit.svg)](LICENSE) [![Windows 10/11 x64](docs/badges/windows.svg)](#sistem-gereksinimleri) [![Windows CI](https://github.com/Erdemgmssy/Labelvion/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Erdemgmssy/Labelvion/actions/workflows/ci.yml) [![Beta v1.0.0-beta.1](https://img.shields.io/badge/release-v1.0.0--beta.1-8b5cf6)](https://github.com/Erdemgmssy/Labelvion/releases/tag/v1.0.0-beta.1)

**Your data. Your labels. Your control.**

[English README](README.md)

Labelvion, görüntü ve metin etiketlemek, veri setlerini incelemek ve makine öğrenimi için dışa aktarmak üzere geliştirilmiş açık kaynaklı bir Windows uygulamasıdır. Projeler, medya dosyaları ve etiketler bilgisayarında saklanır.

![Görüntü ve metin projelerinin yer aldığı Labelvion proje ekranı](docs/screenshots/01-projects-home.png)

[v1.0.0-beta.1 sürüm notları](docs/RELEASE_NOTES_v1.0.0-beta.1.md) · [Windows kurulumu](#windows-kurulumu) · [Hızlı başlangıç](#hızlı-başlangıç)

## Özellikler

### Görüntü etiketleme

Nesne tespiti kutuları ve segmentasyon çokgenleri çiz veya görüntünün tamamına bir sınıf ata. Düzenlerken yakınlaştırma, klavye kısayolları, geri alma ve yinelemeyi kullan.

| [Nesne tespiti](docs/screenshots/02-object-detection.png) | [Çokgen segmentasyonu](docs/screenshots/03-polygon-segmentation.png) | [Görüntü sınıflandırma](docs/screenshots/04-image-classification.png) |
| --- | --- | --- |
| ![Sokak görüntüsünde nesne kutuları](docs/screenshots/02-object-detection.png) | ![Çokgenle etiketlenen araç](docs/screenshots/03-polygon-segmentation.png) | ![Sınıf atanan kedi görüntüsü](docs/screenshots/04-image-classification.png) |

### Metin etiketleme

Sınıflandırma, duygu analizi veya metin parçası etiketleme için UTF-8 TXT/CSV içe aktar. Metin parçalarının sınırları Unicode kod noktalarıyla tutulur ve dışa aktarılır.

| [Metin sınıflandırma](docs/screenshots/05-text-classification.png) | [Adlandırılmış varlık tanıma](docs/screenshots/06-text-ner.png) |
| --- | --- |
| ![Konu sınıfı atanan haber metni](docs/screenshots/05-text-classification.png) | ![Renklerle ayrılmış varlık etiketleri](docs/screenshots/06-text-ner.png) |

### Yerel yapay zekâ

İsteğe bağlı ONNX modelleriyle bilgisayarında etiket önerileri üret. Önerileri incele, düzenle veya reddet. Onayladığın öneriler etikete dönüşür ve dışa aktarılabilir.

<a href="docs/screenshots/09-model-manager.png"><img src="docs/screenshots/09-model-manager.png" width="560" alt="Labelvion Model Yöneticisi’nde yerel model kataloğu"></a>

### Veri seti yönetimi

JPG/PNG ve YOLO/COCO Detection ZIP içe aktar. İlerlemeyi, benzer örnekleri, kümeler arası sızıntıyı ve sınıf dengesini incele. Tekrarlanabilir eğitim, doğrulama ve isteğe bağlı test kümelerini ön izle. YOLO/COCO, ImageFolder, CSV veya sürümlü Labelvion JSON (`openlabel.text.v1`) olarak dışa aktar. Türkçe ve İngilizce arayüzde, açık ve koyu temalarla revizyon kontrollü otomatik kayıt ve yerel taslaklar kullanılabilir.

| [Veri seti istatistikleri](docs/screenshots/07-dataset-statistics.png) | [Dışa aktarım ön izlemesi](docs/screenshots/08-export.png) |
| --- | --- |
| ![Etiketleme ilerlemesi ve sınıf dağılımı](docs/screenshots/07-dataset-statistics.png) | ![Metin dışa aktarım ön izlemesi ve hariç tutulan örnekler](docs/screenshots/08-export.png) |

## Sistem gereksinimleri

Windows 10/11 x64, güncel bir tarayıcı ve Windows PowerShell 5.1 veya PowerShell 7 gerekir. Kurulum betiği uygulama klasörüne Python 3.13.17, doğrulanmış SQLite 3.55.0 ve sürümleri sabitlenmiş bağımlılıkları kurar. Kaynaktan derleme için Node.js 24.x gerekir.

## Windows kurulumu

### Windows paketinden

[Windows x64 beta paketini ve SHA-256 sağlama toplamını indir](https://github.com/Erdemgmssy/Labelvion/releases/tag/v1.0.0-beta.1).

1. `Labelvion-windows-x64.zip` dosyasını bir klasöre çıkar ve `Install-Labelvion.cmd` dosyasını çalıştır.
2. Labelvion’u masaüstünden, Başlat menüsünden veya `Labelvion.cmd` dosyasıyla aç. Uygulama `http://127.0.0.1:8000` adresinde çalışır. Durdurmak için `Stop-Labelvion.cmd` dosyasını çalıştır.
3. İsteğe bağlı yapay zekâ önerileri için `Install-AI-Runtime.cmd` dosyasını çalıştır ve ONNX Runtime kurulumunu onayla.

### Kaynaktan

Node.js 24.x kurduktan sonra proje kökünde PowerShell ile şu komutları çalıştır.

```powershell
.\scripts\setup-python.ps1 -RuntimeOnly
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\scripts\start.ps1 -Production -OpenBrowser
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
- Etiketli veri seti ZIP’i içe aktarma YOLO Detection ve COCO Detection biçimleriyle sınırlıdır. Segmentasyon ve ImageFolder dışa aktarım biçimleridir. Metin içe aktarımı UTF-8 TXT ve CSV dosyalarını destekler.
- Temiz Windows kurulumlarında ONNX Runtime için **Microsoft Visual C++ Redistributable 2015–2022 (x64)** gerekir. `Install-AI-Runtime.cmd` bunu otomatik kontrol eder ve eksikse resmi Microsoft imzalı kurucuyu onayınızla indirip doğrular.
- Temiz bir Windows Sandbox denemesinde katalog modelleri indirilemedi. Neden henüz doğrulanmadı. TLS ve sağlama toplamı doğrulamaları etkin.
- Yapay zekâ doğruluğu ve bellek kullanımı modele bağlıdır.
- Ayrı temiz Windows 10/11 ortamında sistem ağı kapalı kabul testi açıktır. [Kabul kılavuzu](docs/MANUAL_ACCEPTANCE_TEST.tr.md)

[Katkı](CONTRIBUTING.md) · [Güvenlik](SECURITY.md) · [Yol haritası](ROADMAP.md) · [MIT lisansı](LICENSE)
