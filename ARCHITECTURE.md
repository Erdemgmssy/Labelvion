# OpenLabel teknik mimarisi

Bu belge onaylanan MVP tasarımını açıklar. İlk dört aşama SQLite şemasını, proje ve sınıf yönetimini, medya içe alımını, iki dilli galeriyi, kutu editörünü, otomatik küme bölmeyi, kalite kontrollerini ve dışa aktarmayı kapsar.

## Çalışma modeli

OpenLabel modüler bir monolit olarak çalışır. FastAPI API'yi ve üretim modunda derlenmiş React arayüzünü aynı `http://127.0.0.1` adresinden sunar. Geliştirme modunda Vite `/api` çağrılarını yerel FastAPI sürecine yönlendirir. Üretim derlemesini kullanmak için Node.js gerekmez. MVP tek kullanıcı, tek yerel sunucu süreci ve yerel disk hedefler.

Tarayıcı görüntüleri ve çizim araçlarını gösterir. Backend doğrulama, kalıcı kayıt, medya erişimi ve dışa aktarmadan sorumludur. SQLite proje verilerini, dosya sistemi görüntüleri saklar. Kullanıcı ayarları ve arayüz varlıkları yereldir. İlk geliştirici kurulumu için paket indirme gerekebilir. Sürümün çevrim dışı kullanım testi kurulum tamamlandıktan sonra yapılır.

## Planlanan klasörler

```text
OpenLabel/
├── README.md
├── ROADMAP.md
├── ARCHITECTURE.md
├── AGENTS.md
├── LICENSE
├── .gitignore
├── backend/
│   ├── pyproject.toml           # Python paket ve araç yapılandırması
│   ├── requirements/            # Windows için sabitlenmiş bağımlılıklar
│   ├── openlabel/
│   │   ├── api/                 # HTTP uçları ve Pydantic şemaları
│   │   ├── domain/              # Geometri ve iş kuralları
│   │   ├── services/            # İçe alım, kayıt, kalite ve dışa aktarım
│   │   ├── storage/             # SQLite ve yerel dosya erişimi
│   │   ├── imaging/             # OpenCV çözümleme ve önizlemeler
│   │   ├── exporters/           # YOLO ve COCO dönüştürücüleri
│   │   └── migrations/          # Sıralı SQL şema değişiklikleri
│   └── tests/
├── frontend/
│   ├── package.json
│   ├── package-lock.json
│   └── src/
│       ├── app/                 # Uygulama kabuğu ve gezinme
│       ├── features/            # Projeler, etiketleme, kalite, dışa aktarım
│       ├── api/                 # Tipli HTTP istemcisi
│       └── locales/             # Türkçe ve İngilizce sözlükler
└── scripts/                     # Windows geliştirme ve çalıştırma komutları
```

API uçları servisleri çağırır. Servisler saf iş kurallarını kullanır ve depolama işlemlerini koordine eder. Dışa aktarıcılar salt okunur veri seti görünümünü alır. Çalışma verisi varsayılan olarak `%LOCALAPPDATA%\OpenLabel\data` altında tutulur. Konum `OPENLABEL_DATA_DIR` ile değiştirilebilir. Burada `openlabel.sqlite3`, `media/`, `thumbnails/` ve geçici dosyalar için `tmp/` bulunur. Türetilmiş küçük önizlemeler yeniden üretilebilir.

## Veri modeli ve kayıt

| Varlık | Temel alanlar ve kurallar |
| --- | --- |
| `projects` | Kimlik, ad, `object_detection` görev türü ve oluşturulma zamanı. |
| `labels` | Proje, ad ve kalıcı sıra. Proje içinde etiket adı benzersizdir. Kullanımdaki etiketin silinmesi engellenir. |
| `assets` | Proje, özgün dosya adı, göreli medya yolu, kaynak içerik özeti, piksel boyutları, durum, küme ve `revision`. Özdeş dosya, proje içinde yeniden eklenmez. |
| `annotations` | Görüntü, sınıf ve kutunun `x`, `y`, `width`, `height` değerleri. Veritabanı ilişkileri sınıf ile görüntünün aynı projeye ait olmasını sağlar. |

- Görüntüler `pending`, `labeled` veya `negative` olur. `labeled` en az bir kutu, `negative` sıfır kutu gerektirir. `pending` durumunda taslak kutular kaydedilebilir. Küme `unassigned`, `train`, `val` veya isteğe bağlı `test` olarak saklanır. Aynı görüntü birden fazla kümeye girmez.
- Tek koordinat kaynağı, etiketleyiciye gösterilen yönü düzeltilmiş görüntünün sol üst köşesi ve doğal piksel boyutlarıdır. Kutular sonlu sayılarla saklanır, genişlik ve yükseklik sıfırdan büyük ve kutu görüntü sınırları içinde olmalıdır. Ekran yakınlaştırması ve kaydırma kaydedilen koordinatları değiştirmez.
- Görüntünün kutuları, durumu, kümesi ve revizyonu tek SQLite işlemi içinde kaydedilir. Güncelleme, istemcinin yüklediği revizyonu gerektirir. Eski revizyon `409 Conflict` döndürür ve arayüz kullanıcıya taslağı koruyarak sunucudaki değişikliği görme yolu sunar. Kaydetme geri bildirimi ancak sunucu işlemi tamamladığında başarı gösterir.
- Otomatik kayıt yaklaşık 700 ms beklemeden sonra aynı revizyonlu uca gider. İstemci görüntü oturumu başına tek aktif PUT tutar ve aradaki düzenlemeleri son onaylı revizyonla sıraya alır. Ağ hatası veya 10 saniyelik zaman aşımı sonrası kullanıcı yeniden kaydetmeyi seçebilir. Sunucu yazmış ancak yanıt kaybolmuşsa tekrar eski revizyonla çakışır. `409 revision_conflict` sonrası otomatik yazma durur ve iki sürüm açık seçimle ele alınır.
- IndexedDB taslağı proje, görüntü, düzenleme kimliği, temel revizyon, güncelleme zamanı ve kayıt sürümüyle saklar. Sekmeler ve editör oturumları ayrı kimlik kullanır. Onay yalnız eşleşen taslak sürümünü temizler. Başka bir sürüm seçilirse kullanıcı kararı saklama veya silme işlemini belirler. Undo/Redo, görüntü başına en fazla 55 tamamlanmış işlemden oluşan geçmişe dayanır. Onaylı bir değişikliği geri almak güncel revizyonla yeni kayıt üretir. IndexedDB adres ve profil kapsamındadır. Site verileri temizlenirse taslaklar silinebilir.
- Her SQLite bağlantısında yabancı anahtar denetimi ve yazma bekleme süresi ayarlanır. Yerel diskte WAL ile kısa işlemler kullanılır. Medya hazırlama ve ZIP üretimi sırasında yazma işlemi açık kalmaz. SQL parametreleri bağlanır ve göçler şema sürümüne göre sırayla uygulanır. Yedek ve geri yükleme testi, servis kapalıyken veri klasörünün birlikte kopyalanmasını kapsar. [SQLite WAL kılavuzu](https://www.sqlite.org/wal.html)
- Aşama 2’de `.venv` içindeki Python 3.13.17’nin SQLite 3.55.0 yüklediği doğrulandı. Proje içi kurulum arşiv özetini ve `sqlite_source_id()` değerini denetler. Başlangıç, WAL-reset düzeltmesi için desteklenen sürüm eşiklerini denetler. İlk şema ve `001_initial.sql` korundu. [SQLite WAL-reset açıklaması](https://www.sqlite.org/wal.html#walreset)
- Proje kimlikleri UUID4 tabanlıdır. Proje ve sınıf adları kırpılır, Unicode NFC’ye dönüştürülür ve en çok 120 karakter olabilir. Sınıf adı karşılaştırmasında Unicode `casefold()` kullanılır. Sınıf sıra hesabı ile ad benzersizliği denetimi aynı `BEGIN IMMEDIATE` işlemi içindedir. Mevcut sınıfın sırası yeniden adlandırmada korunur.

## API ve arayüz

| Uç | İşlev |
| --- | --- |
| `GET /api/v1/health` | SQLite şeması okunabiliyorsa `200` ve `status: ok`, `database: ok`. Hazırlık kaybında `503` ve `unavailable` değerleri. |
| `GET`, `POST /api/v1/projects` | Proje listeleme ve oluşturma. |
| `GET /api/v1/projects/{projectId}` | Proje detayı. |
| `GET`, `POST /api/v1/projects/{projectId}/labels` | Sınıf listeleme ve ekleme. |
| `PATCH`, `DELETE /api/v1/projects/{projectId}/labels/{labelId}` | Sınıf adı düzenleme ve kullanılmayan sınıfı silme. |
| `GET /api/v1/projects/{projectId}/assets` | Sayfalı görüntü listesi, durum ve küme filtreleri. |
| `POST /api/v1/projects/{projectId}/assets` | Çoklu dosya içe alımı ve dosya bazında sonuç. |
| `GET /api/v1/projects/{projectId}/assets/{assetId}` | Aynı SQLite okuma işlemi içinde mevcut görüntü alanları, kutular ve revizyon. |
| `GET /api/v1/projects/{projectId}/assets/{assetId}/media` | Yönetilen görüntü veya küçük önizleme. |
| `GET /api/v1/projects/{projectId}/assets/{assetId}/navigation` | Durum ve küme filtreleriyle, galeri sırasındaki konum ve en çok dokuz öğelik küçük önizleme penceresi. |
| `PUT /api/v1/projects/{projectId}/assets/{assetId}/annotation-set` | `annotations`, `status`, `split`, `base_revision` ile atomik tam küme kaydı. Başarılı yanıtta yeni revizyonlu görüntü detayı. |
| `POST /api/v1/projects/{projectId}/splits` | `action=preview` ile değişiklik planı, `action=apply` ve aynı ön izleme belirteci ile atomik atama. |
| `GET /api/v1/projects/{projectId}/statistics` | SQLite anlık görünümünden durum, sınıf, nesne, ilerleme ve küme sayıları. |
| `GET /api/v1/projects/{projectId}/quality` | Dosya ve etiket bulguları, önem düzeyi, ilgili görüntü ve dışa aktarmayı engelleme bilgisi. |
| `GET /api/v1/projects/{projectId}/exports/preview` | Aktarılacak görüntü, kutu ve sınıf sayıları, dışlanma nedenleri, bulgular ve ön izleme belirteci. |
| `POST /api/v1/projects/{projectId}/exports` | `format` ve `token` ile ön izlemeyi yeniden doğrular ve ZIP akışı üretir. |

FastAPI OpenAPI şemasını yayınlar. API hataları sabit İngilizce hata kodu ve ilgili alanları içerir. React bunları seçili dilde gösterir. Etiketleyici görüntü katmanı üzerinde SVG kutuları ve işaretçileri kullanır. `Pointer Events` ve ters koordinat dönüşümü çizimi doğal piksel düzlemine taşır. Sınıf seçimi, gezinme ve kaydetme klavyeden yapılabilir. CSS değişkenleri ileride koyu tema eklenmesini kolaylaştırır.

Etiket PUT gövdesi JSON ayrıştırılmadan önce 512 KiB ile, kutu dizisi en fazla 1.000 öğeyle sınırlandırılır. Bu iki sınır tam görüntü kümesinin bellekte doğrulanmasını ve tek kısa SQLite işleminde güncellenmesini sınırlar. Kutular sıkı tür, sonluluk, pozitif boyut ve doğal piksel sınırları kontrolünden geçer. Kimlikler 1–64 karakterdir. Yinelenen kutular ve ilgili projeye ait olmayan sınıflar reddedilir. SQLite işleminde önce revizyon karşılaştırılır, sonra kutu kümesi ve görüntü alanları güncellenir. Başarı yanıtı commit’ten sonra üretilir.

Editör görüntü dosyası yüklendiğinde doğal boyutların kayıtla eşleşmesini bekler. SVG ekran matrisinin tersi boş kenarları ve tarayıcı ölçeklemesini hesaba katar. Pan ve zoom sadece kamera dönüşümünü değiştirir. %100 görünüm, bir doğal görüntü pikselinin bir CSS pikseline karşılık gelmesidir. Galeri ve editör en yeni içe alımdan geriye aynı sırayı izler. Editörde filtreye artık uymayan görüntü geçici olarak konumunda kalır. Önceki ve sonraki komşular güncel filtreye göre seçilir. Tam çözünürlükte yalnız açık görüntü istenir.

Küme bölmesi, tamamlanmış adayları sürümlü seed ve kalıcı kimlikten hesaplanan sıralama anahtarıyla dağıtır. Varsayılan 80/20/0 ve seed 42’dir. Oranlar en çok iki ondalık basamakla %100 olmalı ve eğitim ile doğrulama pozitif olmalı. Kotalar en büyük kalan yöntemiyle ayrılır. Pozitif oran verilen her kümeye yeterli aday olduğunda en az bir kayıt verilir. Adaylar yetersizse istek reddedilir. Belirteç kimlik, durum, küme ve revizyonları bağlar. Onay sırasında değişiklik varsa `409` ile yeniden ön izleme istenir. Yalnız kümesi değişen görüntülerin revizyonları aynı işlemde artırılır. Bekleyen görüntülerin elle atamaları korunur. Etiket ve sınıf grafikleri API'nin kayıtlı sayılarından beslenir ve değerler metin olarak da okunabilir.

## Medya, gizlilik ve hata kurtarma

- Sunucu loopback üzerinde çalışır. `Host`, yazma isteklerinde aynı kaynağı belirten `Origin` ve `X-OpenLabel-Client: web` doğrulanır. Yerel veri klasörüne erişim işletim sistemi kullanıcısının izinlerine tabidir. Proje, sınıf ve medya sorguları proje kimliğiyle sınırlandırılır. API istek hatalarında `{code}` ve çoklu yüklemede dosya başına `{name, asset_id, error}` kullanılır.
- Kullanıcı dosya adı görüntüleme için saklanır. Disk yolları uygulamanın ürettiği kimliklerden oluşur. Uzantı, dosya imzası, biçime özel boyut başlığı ve çözümleme sonucu doğrulanır. İlk ayarlanabilir sınırlar dosya başına 20 MiB, görüntü başına 40 megapiksel, istek başına 20 dosya ve 100 MiB toplam gövdedir. Gövde sınırı multipart ayrıştırması öncesindeki okuma sırasında uygulanır. Çözümleme ve küçük önizleme üretimi sınırlı eşzamanlılıkla yürütülür. [OWASP dosya yükleme rehberi](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
- OpenCV, baytlardan görüntü çözümler. JPEG EXIF yönü bir kez uygulanır ve piksel sonucu EXIF olmadan yeniden kodlanır. PNG saydamlığı korunur. Etiketleyici ve dışa aktarıcı aynı yönetilen görüntüyü kullanır. Kaynak dosyalar kullanıcının seçtiği konumda kalır. Yön ve saydamlık testleri bu davranışı doğrular. [OpenCV görüntü kodlayıcı belgeleri](https://docs.opencv.org/4.x/d4/da8/group__imgcodecs.html)
- Dosya boyutu ve imza/biçim başlığı denetiminin ardından kaynak baytların SHA-256 özeti proje içinde özdeş dosya tespitinde kullanılır. Her görüntü aynı disk üzerindeki geçici alanda hazırlanır, yönetilen konumuna taşınır ve metadata işlemi tamamlanır. Başarısız kayıt veya eşzamanlı tekrar durumunda yalnız o denemenin oluşturduğu dosyalar temizlenir. Başlangıçta eksik, geçici veya kayıtsız medya logda sayılır ve belirsiz dosyalar saklanır. Kalite raporu eksik dosyaları ve tutarsız etiketleri gösterir. Aktarılacak görüntülerdeki hatalar ZIP’i engeller.
- Galeri sayfalanır ve önizlemeler ihtiyaç halinde, en-boy oranı korunarak gösterilir. ZIP, okuma işlemi kapandıktan sonra yerel diskte silinebilir geçici dosyada oluşturulur. Dosya akışı tamamlandığında, üretim hatasında veya yanıt kesildiğinde geçici dosya kapatılır.

## Dışa aktarma sözleşmesi

- Yalnız `labeled` ve `negative` durumundaki, `train`, `val` veya `test` kümesine atanmış görüntüler alınır. `pending` ve atanmamış görüntü sayıları dışa aktarma ön izlemesinde gösterilir. Eğitim ve doğrulama kümelerinde en az bir tamamlanmış görüntü ve eğitim kümesinde en az bir kutu gerekir. Test kümesi tamamlanmış görüntü içerdiğinde pakete eklenir. Arşiv etiket ve sınıf verilerinin tutarlı bir SQLite anlık görünümünden hazırlanır.
- YOLO Detection, `images/{train,val}`, `labels/{train,val}` ve `data.yaml` üretir. Test kümesi varsa `images/test`, `labels/test` ve YAML `test` alanı da oluşturulur. Her satır sıfır tabanlı sınıf indeksi ve normalize edilmiş merkez `x`, merkez `y`, genişlik ve yükseklik içerir. Negatif örnek için boş `.txt` kullanılır. Sınıf sırası tanım sırasından, arşiv dosya adları ise görüntü kimliğinden türetilir. [Ultralytics YOLO Detection biçimi](https://docs.ultralytics.com/datasets/detect/)
- COCO Detection, aynı görüntü kümelerini ve her küme için `images`, `annotations`, `categories` içeren JSON üretir. Kutu `[x, y, width, height]`, `area` kutu alanı, `iscrowd` ise `0` olur. Negatif örnek görüntü listesinde yer alır ve kutu kaydı oluşturmaz. COCO kimlikleri pozitif tam sayılardır. [COCO API](https://github.com/cocodataset/cocoapi), [CVAT COCO biçim rehberi](https://docs.cvat.ai/docs/dataset_management/formats/format-coco/)
- Format üretimi eğitim çerçevesi gerektirmez. `json` ve `zipfile` standart kütüphaneden kullanılır. YOLO YAML çıktısı için sabit alanlar ve JSON ile kaçışlanan sınıf adları kullanılır. Sonraki görev türleri için ayrı dışa aktarma kuralları eklenecek.
- COCO `annotations/instances_<split>.json` üretir ve `file_name` arşiv köküne göredir. Dışa aktarma belirteci okunan revizyonları, sınıf/kutu durumunu ve kalite bulgularını bağlar. Ön izlemeden sonra veri değişirse yeni plan gerekir. Geometrik ve yapısal kontroller görüntünün içerdiği nesneyi tanımaz; kutu çevreleme doğruluğu görsel incelemeye aittir.

## MVP sonrası genişletmeler (Aşama 6)

- **6.1 İçe aktarım:** YOLO ve COCO Detection ZIP içe aktarıcıları sınıfları, kutuları, negatif örnekleri ve küme bilgilerini aynı proje sözleşmesine dönüştürür.
- **6.2 Gelişmiş kalite kontrolü (`002_perceptual_hash.sql`):** 64-bit DCT algısal karma (`assets.phash`) ile benzer görüntü çiftleri, kümeler arası veri sızıntısı, sınıf dengesizliği, kullanılmayan/eğitimde eksik sınıflar ve tutarsız etiket uyarıları üretilir.
- **6.3 Polygon segmentasyonu (`003_polygon_annotations.sql`):** `annotation_polygons` tablosu (`ON DELETE CASCADE`) çokgen köşelerini saklar; kutu sınırlayıcısı `annotations` tablosunda korunur. YOLO Segmentation (`yolo_seg`) ve COCO Segmentation (`coco_seg`) ZIP dışa aktarımı desteklenir.
- **6.4 Görüntü sınıflandırma (`004_image_classification.sql`):** `projects.task_type` `image_classification` değerini destekler; `asset_classifications` görüntü düzeyi sınıf atamasını tutar. ImageFolder (`folder_cls`) ve CSV (`csv_cls`) ZIP dışa aktarımı desteklenir.
- **6.5 Arayüz geliştirmeleri:** Kalıcı açık/koyu tema (`openlabel.theme`) ve galeri/editör gezinmesinde `label_id` ile sınıf filtresi eklendi.
- **6.6 Windows paketleme:** PowerShell 5.1/7+ uyumlu kurulum, yükseltme (otomatik ön yedekleme ile), taşınabilir ZIP paketleme ve çift tıklayarak başlatma/durdurma komutları eklendi.

## Aşama 7 — Metin projeleri ve aralık sözleşmesi

- **Görev türleri ve şema (`005_text_projects.sql`, `user_version=5`):** `projects.task_type` değerleri `text_classification` ve `span_annotation` türlerini, `projects.template` ise `sentiment_analysis` şablonunu destekler. Metin kayıtları `text_items`, sınıf atamaları `text_classifications`, metin aralıkları `text_spans` tablolarında saklanır.
- **Satır sonu normalleştirme:** UTF-8 içe aktarımda isteğe bağlı BOM kaldırılır, NUL bayt ve geçersiz UTF-8 reddedilir, tüm satır sonları (`\r\n`, `\r`) tek kanonik `\n` (LF) biçimine dönüştürülür.
- **Metin aralığı (Span) başlangıç ve bitiş sözleşmesi:** Tüm aralıklar 0 tabanlı **Unicode kod noktası (code point)** cinsinden `[start, end)` yarı-açık aralığı olarak saklanır (`start` dahil, `end` hariç; `0 <= start < end <= len(content)`). Python `str` indekslemesi doğrudan Unicode kod noktası kullanır; tarayıcıdaki JavaScript UTF-16 kod birimi konumları (`Selection` / `Range`) `frontend/src/features/text/unicode.ts` yardımcılarıyla çift yönlü olarak kanonik Unicode kod noktalarına dönüştürülür. Böylece Türkçe karakterler, emojiler (`🌱`, `👨‍👩‍👧‍👦`), birleşik Unicode işaretleri (`e\u0301`) ve çok satırlı metinlerde Python, tarayıcı ve dışa aktarma arasında bire bir konum uyumu korunur.

## Teknolojiler ve bağımlılıklar

| Katman | Seçim | Gerekçe |
| --- | --- | --- |
| Backend | Python 3.13, FastAPI, Uvicorn, Pydantic | FastAPI HTTP ve OpenAPI katmanını kurar. Uvicorn yerel ASGI sunucusudur. Pydantic istek ve yanıt sözleşmelerini doğrular. |
| Dosya yükleme | `python-multipart` | FastAPI'nin çoklu dosya yüklemelerinde kullandığı form ayrıştırıcısıdır. [FastAPI dosya yükleme belgeleri](https://fastapi.tiangolo.com/tutorial/request-files/) |
| Depolama | `sqlite3`, `pathlib` | Python standart kütüphanesi, yerel ACID kayıtlar ve Windows yolları. İlk şema için ORM ve ayrı veritabanı servisi gerekmiyor. |
| Görüntü işleme | `opencv-python-headless`, `numpy` | OpenCV görüntüyü çözümler ve ölçekler. NumPy, OpenCV'ye bayt tamponu ve piksel dizisi sağlar. Headless paket, tarayıcı arayüzü kullanıldığı için masaüstü GUI bileşenlerine ihtiyaç duymaz. Windows x64 tekerlek paketi ve seçilecek NumPy sürümü temiz ortamda birlikte sınanacak. [PyPI paket bilgisi](https://pypi.org/project/opencv-python-headless/) |
| Arayüz | React, React DOM, TypeScript, Vite ve React eklentisi | Bileşen tabanlı arayüz, tipli API sınırı, yerel geliştirme sunucusu ve statik derleme. Çizim için SVG, HTTP için `fetch`, tema için CSS ve basit ekran durumu için React yeterli. |
| Test | `pytest`, `httpx`, Vitest | Backend birim ve FastAPI entegrasyon testleri, frontend geometri ve durum testleri. Windows tarayıcı akışı önce kabul senaryosuyla doğrulanır. |
| Sürümleme | Git, `pip` ve `npm` | Git kodu ve göçleri izler. Python için doğrudan ve dolaylı sürümler sabitlenir. Frontend `package-lock.json` ve `npm ci` ile tekrar kurulabilir. |

Windows x64 Python kilitleri `backend/requirements/`, frontend kilidi `frontend/package-lock.json` altındadır. `python-multipart` 0.0.37, Apache-2.0 lisanslı yükleme ayrıştırıcısı olarak sabitlendi. FastAPI'nin getirdiği `opentelemetry-api` bir dolaylı API paketidir. Uygulama telemetri sağlayıcısı veya dışa aktarıcı yapılandırmaz. İlk kapsam Docker, Redis, görev kuyruğu, UI bileşen kütüphanesi ve model çalıştırma paketi gerektirmiyor. Sonraki yerel yapay zekâ aşaması için çalışma zamanı ve model ağırlıkları ayrıca değerlendirilecek. [python-multipart paket bilgisi](https://pypi.org/project/python-multipart/)

Aşama 1 paket metadata'sında FastAPI, Pydantic, pytest, React, React DOM, Vite, Vitest, React eklentisi ve React tip paketleri MIT, Uvicorn ve HTTPX BSD-3-Clause, TypeScript ve OpenCV Apache 2.0 olarak bildiriliyor. NumPy paketi BSD-3-Clause, 0BSD, MIT ve CC0-1.0 bileşenleri bildiriyor. Dağıtım sırasında paketlerin kendi lisans ve bildirim dosyaları esas alınacak.

## Aşama 8 — Modüler Yapay Zekâ Otomatik Etiketleme Mimarisi

- **İsteğe bağlı ve yerel çalışma zamanı:** `onnxruntime` (MIT) ve `tokenizers` (Apache-2.0) `backend/requirements/ai-windows-x64.txt` altında isteğe bağlı kilitlenir; bu paketler kurulu olmadığında uygulama çekirdeği normal çalışmasını sürdürür.
- **Veritabanı şeması (`006_ai_models_and_suggestions.sql`, `user_version=6`):**
  - `ai_models`: Kurulu katalog ve özel ONNX model manifestleri, etkin/varsayılan durumu ve disk boyutu.
  - `ai_settings`: Tekil yerel donanım tercihi (`auto|cpu|directml|cuda`) ve bellekteki azami model sayısı (`1..4`, varsayılan `1`).
  - `ai_suggestions`: Tüm görüntü ve metin görevleri için birleşik öneri tablosu (`target_type`, `target_id`, `target_revision`, `model_id`, `model_version`, `suggested_label`, `mapped_label_id`, `confidence`, `payload_json`, `status`). Gerçek etiket tablolarından (`annotations`, `annotation_polygons`, `asset_classifications`, `text_classifications`, `text_spans`) tamamen ayrıdır; onaylanmamış öneriler istatistik, kalite ve dışa aktarmalara sızmaz.
- **Modüler arka uç (`backend/openlabel/ai/`):** `manifest.py` (`schema_version="1.0"`), `catalog.py` (7 doğrulanmış açık lisanslı, commit ve SHA-256 sabitli model), `runtime.py` (ExecutionProvider çözümleyici, güvenli CPU dönüşü, sınırlı LRU oturum önbelleği), `adapters/` (`ModelAdapter` arayüzü ve `AdapterRegistry`: `rtdetr_det`, `yolo_det`, `image_classifier`, `sam_segment`, `zero_shot_nli`, `sequence_classifier`, `token_ner`), `security.py` (ONNX protobuf denetimi; `.py`/`.pkl`/`.exe`, harici disk tensör yolları ve güvenilmeyen özel operatör alanları engellenir), `manager.py` (onaylı ve SHA-256 doğrulamalı yerel indirme, iptal ve temizlik, özel ONNX doğrulama), `engine.py`, `jobs.py` (arka plan iş havuzu ve iptal) ve `suggestions.py` (`409 suggestion_stale` revizyon korumalı onay/reddetme/düzenleme).
- **API uçları (`/api/v1/ai/*` ve `/api/v1/projects/{project_id}/ai/*`):** Tüm yazma uçları mevcut `Host`, `Origin` ve `X-OpenLabel-Client: web` korumasına tabidir. Ayrıntılar için [docs/AI_MANIFEST_SCHEMA.md](docs/AI_MANIFEST_SCHEMA.md) ve [docs/AI_ADAPTER_DEVELOPMENT.md](docs/AI_ADAPTER_DEVELOPMENT.md) belgelerine bakın.
