# Labelvion Yapay Zekâ Destekli Otomatik Etiketleme Kılavuzu

Labelvion, isteğe bağlı, modüler ve tamamen yerel çalışan ONNX Runtime tabanlı bir yapay zekâ otomatik etiketleme altyapısı sunar.

- **İsteğe bağlıdır:** ONNX Runtime veya herhangi bir model kurulu olmasa bile Labelvion'ın tüm görüntü ve metin etiketleme özellikleri normal şekilde çalışır.
- **Yerel ve gizlidir:** Görüntüler, metinler, etiketler veya kullanım verileri hiçbir harici sunucuya gönderilmez; API anahtarı, abonelik veya bulut hesabı gerekmez.
- **Onaylı indirme:** Modeller uygulama kurulurken kendiliğinden indirilmez ve ana kurulum paketine gömülmez. Her indirmeden önce boyut, lisans ve kaynak gösterilir, açık kullanıcı onayı alınır ve tüm dosyalar SHA-256 ile doğrulanır.
- **İndirme sonrası çevrimdışı:** Modeller yerel model dizinine (`%LOCALAPPDATA%\Labelvion\models` veya `LABELVION_MODELS_DIR`) indirildikten sonra internet olmadan çalışır.

---

## 1. İsteğe Bağlı Yapay Zekâ Çalışma Ortamının Kurulumu (Windows)

Temel uygulama `backend/requirements/windows-x64.txt` ile çalışır. Yerel ONNX Runtime çıkarımını etkinleştirmek için (Windows x64, Python 3.13):

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r backend\requirements\ai-windows-x64.txt
```

### İsteğe Bağlı Windows GPU Hızlandırması

CPU desteği (`CPUExecutionProvider`) her zaman etkindir ve otomatik güvenli dönüş (fallback) olarak kullanılır. Windows'ta GPU hızlandırması için `onnxruntime` yerine aşağıdakilerden yalnızca **birini** kurabilirsiniz:

- **Windows DirectML (AMD / Intel / NVIDIA GPU):** `onnxruntime-directml==1.24.4` (MIT)
- **NVIDIA CUDA (CUDA + cuDNN kurulu sistemlerde):** `onnxruntime-gpu==1.32.0` (MIT)

**Yapay Zekâ Modelleri → Yerel donanım ve çalışma ortamı** bölümünden `Otomatik`, `Yalnızca CPU`, `DirectML` veya `CUDA` seçilebilir. Seçilen GPU sağlayıcısı sistemde yoksa uygulama hata vermeden CPU'ya döner ve bunu arayüzde bildirir.

---

## 2. Model Yöneticisi (`#/models`)

Üst çubuktaki **Yapay Zekâ Modelleri** bağlantısından çevrimdışı kataloğa ve kurulu modellere erişebilirsiniz.

Her model kartında şu bilgiler gösterilir:
- Model adı, sürümü, adaptör türü ve açıklaması
- Desteklenen görevler ve sabit sınıf / kullanıcı sınıflı (zero-shot) ayrımı
- Disk boyutu (MB), kod ve ağırlık lisansı, resmî model kaynağı
- Desteklenen diller, sınıflar ve donanım gereksinimleri (RAM / GPU / CPU)
- Kurulum, etkinlik, varsayılanlık ve bellek durumu

Kullanıcı işlemleri:
- **İndir:** Boyut ve lisansı onay penceresinde gösterir, ilerleme çubuğuyla indirir, **İndirmeyi iptal et** seçeneği sunar, hata veya iptalde yarım kalan `.part` dosyalarını temizler ve SHA-256 doğrulaması yapar.
- **Etkinleştir / Devre dışı bırak:** Ağırlıkları silmeden modelin editörlerde görünmesini açıp kapatır.
- **Varsayılan yap:** Her görev türü için varsayılan modeli belirler.
- **Güncelle / Sil:** Yeni katalog sürümünü indirir veya yerel ağırlıkları diskten kaldırır.
- **Ayrıntılar ve Manifest JSON dışa aktar:** Sürümlü JSON manifesti (`schema_version: "1.0"`) inceler ve dışa aktarır.
- **Modelleri boşalt:** Bellekteki ONNX oturumlarını anında serbest bırakır.

---

## 3. Hazır Model Kataloğu

Hazır katalogdaki tüm modellerin ticari kullanıma izin veren açık lisansları, sabitlenmiş Hugging Face commit kimlikleri ve SHA-256 özetleri doğrulanmıştır:

| Model Kimliği | Görev | Adaptör | Üst Kaynak | Lisans | Boyut | Sınıflar / Diller |
|---|---|---|---|---|---|---|
| `rtdetr-r18vd-int8` | Nesne tespiti | `rtdetr_det` | `PekingU/rtdetr_r18vd` | Apache-2.0 | 21.7 MB | 80 COCO sınıfı |
| `mobilesam-vit-t` | Polygon segmentasyonu | `sam_segment` | `ChaoningZhang/MobileSAM` | Apache-2.0 | 44.5 MB | Nokta / kutu işareti |
| `sam21-hiera-tiny-int8` | Polygon segmentasyonu | `sam_segment` | `facebook/sam2.1-hiera-tiny` | Apache-2.0 | 62.0 MB | Nokta / kutu işareti |
| `mobilenetv3-small-in1k` | Görüntü sınıflandırma | `image_classifier` | `timm/mobilenetv3_small_100.lamb_in1k` | Apache-2.0 | 10.3 MB | 1.000 ImageNet-1K sınıfı |
| `multilingual-minilm-xnli-int8` | Metin sınıflandırma / Duygu | `zero_shot_nli` | `MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli` | MIT | 124.5 MB | Kullanıcı sınıfları (zero-shot); 15 XNLI dili (`tr`, `en`, `ar`, `bg`, `de`, `el`, `es`, `fr`, `hi`, `ru`, `sw`, `th`, `ur`, `vi`, `zh`) |
| `mbert-ner-hrl-int8` | NER / Metin parçası | `token_ner` | `Davlan/bert-base-multilingual-cased-ner-hrl` | AFL-3.0 | 181.4 MB | `PER`, `ORG`, `LOC`, `DATE`; 10 HRL eğitim dili (`ar`, `de`, `en`, `es`, `fr`, `it`, `lv`, `nl`, `pt`, `zh`) + sıfır-örnekli aktarım |
| `multilingual-sentiment-int8` | Duygu analizi | `sequence_classifier` | `tabularisai/multilingual-sentiment-analysis` | Apache-2.0 | 138.8 MB | `Positive`, `Negative`, `Neutral`; model kartındaki 23 dil (`en` ve `tr` dâhil) |

**Lisans nedeniyle katalog dışı bırakılan adaylar:**
- `Babelscape/wikineural-multilingual-ner`: Ticari kullanıma kapalı (`CC-BY-NC-SA-4.0`) olduğu için eklenmemiştir.
- `cardiffnlp/twitter-xlm-roberta-base-sentiment` ve `savasy/bert-base-turkish-sentiment-cased`: Hugging Face kartlarında açık ağırlık lisansı belirtilmediği için hazır kataloğa alınmamıştır. Bunun yerine Apache-2.0 lisanslı `multilingual-sentiment-int8` ve Türkçe XNLI verisiyle eğitilmiş MIT lisanslı `multilingual-minilm-xnli-int8` sunulur.

---

## 4. Kendi ONNX Modelinizi Ekleme

**Yapay Zekâ Modelleri → + Özel ONNX model ekle** penceresinde:
1. İsteğe bağlı olarak sürümlü JSON manifest (`schema_version: "1.0"`) yükleyin ([AI_MANIFEST_SCHEMA.md](AI_MANIFEST_SCHEMA.md)).
2. Model kimliği, adı, sürümü, görev türü, uyumlu adaptör, sınıf isimleri, giriş boyutları, güven eşiği ve lisans bilgilerini girin.
3. Kendi kendine yeten `.onnx` dosyasını (metin modelleri için ayrıca `tokenizer.json` ve isteğe bağlı `config.json`) seçin.
4. **Doğrula ve içe aktar** düğmesine tıklayın. Labelvion, `.py`/`.pkl`/`.exe` dosyalarını, özel güvenilmeyen operatör alanlarını ve harici disk tensör başvurularını engeller; kontrollü test çıkarımı geçmeden modeli kaydetmez.

---

## 5. Öneri Yönetimi ve Veri Güvenliği

- **Tekli ve toplu çıkarım:** Görüntü Editörü, Metin Editörü, Galeri ve Metin Listesi ekranlarında desteklenir.
- **Görsel ayrım:** Bekleyen öneriler kesikli çizgi ve güven skoru rozetiyle manuel etiketlerden açıkça ayrılır.
- **İnsan onayı zorunluluğu:**
  - Onaylanmamış öneriler **asla** kalıcı etiket olmaz ve **asla** dışa aktarılan veri setlerine (YOLO, COCO, CSV, Labelvion JSON) girmez.
  - Bir öneriyi onaylamak mevcut manuel kutu, polygon veya metin aralıklarını silmez.
  - Öğe öneri üretildikten sonra değiştirilmişse eski revizyona ait önerilerin uygulanması `409 suggestion_stale` ile engellenir.

---

## 6. Donanım Gereksinimleri ve Sorun Giderme

- **Bellek sınırı:** Varsayılan olarak bellekte aynı anda en fazla `1` model tutulur; yeni model yüklendiğinde önceki otomatik boşaltılır.
- **`ONNX Runtime kurulu değil`:** `pip install --only-binary=:all: -r backend\requirements\ai-windows-x64.txt` komutuyla isteğe bağlı paketleri kurun.
- **`SHA-256 doğrulama hatası`:** Bozuk veya eksik inen dosya otomatik silinir; kararlı bağlantıda indirmeyi tekrarlayın.
- **`external_data_not_allowed`:** Özel ONNX modelinizi harici `.onnx_data` başvurusu olmadan tek dosya olarak dışa aktarın.
