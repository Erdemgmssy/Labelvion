# OpenLabel

OpenLabel, makine öğrenmesi geliştiricilerinin veri setlerini kendi bilgisayarlarında oluşturması, etiketlemesi, kontrol etmesi ve dışa aktarması için planlanan ücretsiz, açık kaynaklı bir platformdur. İlk hedef, Windows'ta tek kullanıcının yerel görüntülerden bir nesne tespiti veri seti hazırlamasıdır.

Windows altyapısı, proje ve sınıf yönetimi, JPEG/PNG içe aktarma, kutu etiketleme, istatistikler, küme bölme, kalite kontrolü ve YOLO/COCO dışa aktarma hazır. Türkçe ve İngilizce arayüzde eğitim, doğrulama ve isteğe bağlı test kümelerini elle veya oran ve seed ile oluşturabilirsin. OpenLabel [MIT lisanslıdır](LICENSE).

## İlk sürümde kullanıcı akışı

1. Bir nesne tespiti projesi oluştur ve sınıfları tanımla.
2. Bilgisayarından JPG veya PNG görüntüleri seç ve içe alım sonuçlarını incele.
3. Görüntü üzerinde dikdörtgen kutular çiz, sınıflandır ve gerekirse düzenlemeyi geri al veya yinele. Otomatik kayıt durumunu izle ve yarım kalan taslağı kurtar. Nesne içermeyen görüntüleri negatif örnek olarak işaretle.
4. Etiketleme ilerlemesi ve sınıf dağılımı grafiklerini incele. Eğitim, doğrulama ve isteğe bağlı test kümelerini elle ata veya oran ve seed ile oluştur.
5. Veri setini YOLO Detection veya COCO Detection ZIP paketi olarak indir.

İlk sürüm Türkçe ve İngilizce arayüz, açık tema ve kurulumdan sonra internet bağlantısı olmadan çalışma hedefler. Etiketli YOLO/COCO içe alımı, algısal özetle benzer görüntü bulma (perceptual hashing), sınıf dengesizliği ve tutarsız etiket uyarıları, gelişmiş kalite raporları ve kolay Windows kurulum paketi sonraki aşamalardadır. Yol haritası ayrıca polygon, görüntü sınıflandırma, metin etiketleme, duygu analizi, yerel yapay zekâ, CSV, OpenLabel JSON ve koyu temayı kapsar. İngilizce README, Türkçe dokümantasyon ve katkı dosyaları MVP sonrasına planlandı. Yayından önce OpenLabel adının açık kaynak ekosistemindeki kullanımı araştırılacak.

## Yerel ortam kontrolü

29 Aralık 2026 tarihinde proje klasöründe yapılan kontroller.

| Bileşen | Ölçülen durum | Proje kararı |
| --- | --- | --- |
| İşletim sistemi | Windows 11 Pro x64, derleme 26300 | İlk platform hedefi Windows x64. |
| PowerShell | 7.7.1, geçerli yürütme ilkesi `RemoteSigned` | Belgelenen komutlar PowerShell uyumlu olacak. Gerekirse `npm.cmd` ve sanal ortamın Python yürütülebilir dosyası doğrudan çağrılabilecek. |
| Git | 2.56.0.windows.1 | Yerel depo `main` dalıyla oluşturuldu. |
| Python ve pip | Varsayılan `python` 3.10.11. `py -3.13` Anaconda üzerinden 3.13.9 açıyor. | Proje `.venv` içinde taşınabilir Python 3.13.17 x64 ve pip 26.2.2 ile doğrulandı. |
| SQLite | Proje `.venv` içinde SQLite 3.55.0. | Python standart `sqlite3` modülü, doğrulanmış yerel Windows x64 DLL’ini yükler. |
| Node.js ve npm | Global Node.js 20.19.6, npm 10.8.2 | Bu proje `.tools` altındaki taşınabilir Node.js 24.24.0 ve npm 11.21.3 ile doğrulandı. |
| C: boş alan | Yaklaşık 131 GiB | Uygulama verisi ve dışa aktarma arşivleri yerel diskte tutulacak. |

Node.js 20, Vite 8'in belirtilen asgari sürüm koşulunu karşılasa da destek ömrünü tamamlamış durumda. Python 3.13 desteklenen bir dal. Sürüm seçimi için [Node.js sürüm takvimi](https://nodejs.org/en/about/previous-releases), [Vite 8 gereksinimleri](https://vite.dev/blog/announcing-vite8.html) ve [Python sürüm takvimi](https://devguide.python.org/versions/).

## OpenLabel'i çalıştırma

PowerShell 7 ile proje kökünde çalıştır. Mevcut çalışma alanında `.venv`, proje içi Node.js ve npm bağımlılıkları hazır.

```powershell
.\scripts\start.ps1
# http://127.0.0.1:5173
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health -NoProxy
.\scripts\stop.ps1
```

Derlenmiş frontend'i FastAPI üzerinden sunmak için `.\scripts\start.ps1 -Production` komutunu kullan ve `http://127.0.0.1:8000` adresini aç. Bu mod için `frontend/dist` gerekir. Geliştirme modunda kullanılacak başka bir Node.js 24 yürütülebilir dosyası `-NodeExecutable` ile verilebilir. Yerel başlatma kayıtları `.run` altında, uygulama verisi varsayılan olarak `%LOCALAPPDATA%\OpenLabel\data` altında tutulur. Test için `OPENLABEL_DATA_DIR` ortam değişkeniyle ayrı bir dizin seçilebilir. Durdurma sırasında backend’e önce kontrollü kapanma sinyali gönderilir.

### Kutuları etiketleme ve taslaklar

Galeride **Görüntüyü etiketle** ile editörü aç. Sınıf seçip `B` ile kutu çiz, `V` ile kutuları seç ve düzenle. `F` görüntüyü ekrana sığdırır. Space tuşu basılıyken veya el aracıyla görüntüyü kaydırabilirsin. Kısayolların tam listesi editördeki `?` düğmesinde. **Tamamla**, en az bir kutusu olan görüntüyü etiketlendi olarak işaretler. **Negatif örnek** kutuları kaldırmadan önce onay ister.

Otomatik kayıt düzenlemeden sonra yaklaşık 700 ms bekler. `Ctrl+S` ile hemen kaydetmeyi deneyebilirsin. **Kaydedildi** bildirimi sunucu onayından sonra görünür. Çakışmada kayıt durur ve iki sürümü inceleyebilirsin. Kaydedilmemiş taslaklar aynı tarayıcı profili ve adresin IndexedDB alanında tutulur. Geliştirme ve üretim portlarının taslakları ayrıdır. Tarayıcı site verilerini temizlemek yerel taslakları silebilir.

### Veri setini bölme ve ZIP indirme

**Veri Kümesi Bölme** sekmesi %80 eğitim, %20 doğrulama ve %0 test ile açılır. Oranları ve seed’i seçip **Bölmeyi ön izle** ile hangi atamaların değişeceğini kontrol et. Onay verildiğinde yalnız listelenen atamalar değişir. **İstatistikler** kayıtlı sayıları, **Kalite Kontrolü** ise dosya ve etiket yapısındaki bulguları gösterir. Kutunun nesneyi gerçekten çevreleyip çevrelemediğini görsel olarak incele.

**Dışa Aktarma** sekmesinde YOLO Detection veya COCO Detection seç. Bekleyen veya atanmamış görüntüler ve dışlanma nedenleri ön izlemede görünür. Eğitim ve doğrulama kümelerinde tamamlanmış birer görüntü, eğitim kümesinde en az bir geçerli nesne kutusu gerekir. Engelleyici bulgular çözüldüğünde ZIP’i indirebilirsin. YOLO paketi `data.yaml` içerir. COCO paketi, eğitim, doğrulama ve varsa test için `annotations/instances_<küme>.json` dosyalarını içerir.

### Yeni bir çalışma alanı kurma

Windows x64 için `setup-python.ps1`, proje içine Python 3.13.17 ve WAL-reset düzeltmeli SQLite 3.55.0 kurar. Python ve SQLite arşivlerinin özetlerini ve `.venv` içinden yüklenen kütüphanenin kaynak kimliğini doğrular. Eski bir `.venv` varsa onu ayrı bir adla sakladıktan sonra kurulum komutunu çalıştır. Mevcut bir Node.js 24 kullan veya [resmî taşınabilir ZIP](https://nodejs.org/dist/v24.24.0/) dosyasını SHA256 özetiyle karşılaştırıp `.tools\node-v24.24.0-win-x64` altına aç. Komutlar taşınabilir Node sürümünü varsa yalnızca geçerli PowerShell sürecinin `PATH` değerine ekler.

```powershell
.\scripts\setup-python.ps1

$localNode = Join-Path $PWD '.tools\node-v24.24.0-win-x64'
if (Test-Path (Join-Path $localNode 'node.exe')) {
    $env:Path = "$localNode;$env:Path"
}
node --version
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build

Push-Location backend
try { ..\.venv\Scripts\python.exe -m pytest } finally { Pop-Location }
```

Otomatik testler kendi geçici veritabanlarını ve sentetik PNG örneğini kullanır. Yedekleme ve geri yükleme adımları ile Windows doğrulamalarının kapsamı [MVP_RELEASE.md](MVP_RELEASE.md) dosyasındadır.

## Belgeler

- [ROADMAP.md](ROADMAP.md) — Açık kaynak araç karşılaştırması, MVP kabul ölçütleri ve geliştirme aşamaları.
- [PROJECT_STATUS.md](PROJECT_STATUS.md) — Uygulanan özellikler, testler, açık noktalar ve sonraki aşama.
- [MVP_RELEASE.md](MVP_RELEASE.md) — MVP kabul sonuçları, yerel yedekleme, performans ve yayın öncesi inceleme.
- [ARCHITECTURE.md](ARCHITECTURE.md) — Klasör planı, veri modeli, API, bağımlılıklar ve veri saklama kararları.
- [AGENTS.md](AGENTS.md) — Depoda çalışan geliştiriciler ve kodlama ajanları için çalışma kuralları.
