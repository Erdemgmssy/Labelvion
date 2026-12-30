# Labelvion

**Your data. Your labels. Your control.**

[English README](README.md)

Labelvion, görüntü ve metin veri setleri hazırlamak için ücretsiz, MIT lisanslı bir Windows uygulamasıdır. Etiketler ve veri dosyaları bilgisayarında saklanır.

## Ekran görüntüleri

![Sentetik bir görüntü ve kutu etiketiyle Labelvion görüntü editörü](docs/screenshots/image-editor.png)

![Koyu temada Labelvion Model Yöneticisi](docs/screenshots/model-manager.png)

## Özellikler

- Nesne tespiti kutuları, segmentasyon çokgenleri, görüntü ve metin sınıflandırma ve Unicode kod noktası konumlarıyla metin parçası etiketleme.
- JPG/PNG, YOLO/COCO Detection ZIP ve UTF-8 TXT/CSV içe aktarma. YOLO/COCO, ImageFolder, CSV ve sürümlü Labelvion JSON dışa aktarma. Mevcut `openlabel.text.v1` biçimi uyumludur.
- Etiketleme ilerlemesi, benzer örnekler, kümeler arası sızıntı ve sınıf dengesi. Seed ile tekrarlanabilir eğitim, doğrulama ve isteğe bağlı test kümeleri.
- Türkçe ve İngilizce, açık ve koyu tema, revizyon kontrollü otomatik kayıt, yerel taslaklar, geri alma ve yineleme. İsteğe bağlı yerel yapay zekâ önerileri kullanıcı onayıyla etikete dönüşür.

## Sistem gereksinimleri ve kurulum

Windows 10/11 x64, güncel bir tarayıcı ve Windows PowerShell 5.1 veya PowerShell 7 gerekir. Kurulum betiği proje içine Python 3.13.17, doğrulanmış SQLite 3.55.0 ve sabitlenmiş bağımlılıkları kurar. Kaynaktan derleme için Node.js 24.x gerekir. Temiz ve ağsız ayrı Windows kabulü bekliyor.

Windows paketini açıp `Install-Labelvion.cmd` çalıştır. Kurulum dizinindeki `Labelvion.cmd` arayüzü `http://127.0.0.1:8000` adresinde açar. Kapatmak için `Stop-Labelvion.cmd` kullan.

Kaynaktan kurmak için PowerShell’de:

```powershell
.\scripts\setup-python.ps1
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\scripts\start.ps1 -Production
```

Bir proje aç, sınıfları ekle ve dosyaları içe aktar. Veri setini etiketle, istatistikleri ve kalite uyarılarını incele. Küme bölmesini ve dışa aktarmayı ön izle. [Ayrıntılı kullanım kılavuzu](docs/USAGE.tr.md)

Yeni kurulumun varsayılanı `%LOCALAPPDATA%\Labelvion` dizinidir. Mevcut OpenLabel kurulumu yerinde yükseltilebilir. Yeni Labelvion veritabanı yoksa mevcut OpenLabel veri dizini kullanılır. Eski başlatıcılar, veritabanı adı ve tarayıcı taslak anahtarları uyumludur. Özel dizinler `LABELVION_DATA_DIR` ve `LABELVION_MODELS_DIR` ile seçilebilir. Eski `OPENLABEL_*` dizin ayarları da geçerlidir. Yükseltmeden önce uygulamayı durdurup tüm veri dizinini ve varsa özel model dizinini yedekle.

## Modeller ve çevrimdışı çalışma

Model Yöneticisi, tespit için RT-DETR, segmentasyon için MobileSAM ve SAM 2.1, görüntü sınıflandırma için MobileNetV3, metin için çok dilli MiniLM XNLI, BERT NER ve duygu analizi modellerini sunar. Uyumlu ve bağımsız ONNX dosyaları yerelden eklenebilir. CPU ile çıkarım yapılabilir. DirectML ve CUDA için uyumlu çalışma zamanı ve donanım gerekir. [Yapay zekâ kılavuzu](docs/AI_GUIDE.tr.md) · [Model ve bağımlılık lisansları](THIRD_PARTY_NOTICES.md)

İlk kurulum bağlantı gerektirebilir. Kurulumdan sonra etiketleme, kalite denetimi ve dışa aktarım çevrimdışı çalışır. Önceden kurulmuş modellerin çıkarımı da yereldir. İsteğe bağlı model indirmesi açık onay ve SHA-256 doğrulaması gerektirir.

## Bilinen sınırlamalar

- Uygulama tek kullanıcıya yöneliktir ve yalnızca yerel adrese bağlanır.
- Etiketli ZIP içe aktarma YOLO/COCO Detection biçimleriyle sınırlıdır. Segmentasyon dışa aktarılabilir.
- Yapay zekâ doğruluğu ve bellek kullanımı modele bağlıdır.
- Ayrı temiz Windows 10/11 ortamında sistem ağı kapalı kabul testi açıktır. [Kabul kılavuzu](docs/MANUAL_ACCEPTANCE_TEST.tr.md)

[Katkı](CONTRIBUTING.md) · [Güvenlik](SECURITY.md) · [Yol haritası](ROADMAP.md) · [MIT lisansı](LICENSE)
