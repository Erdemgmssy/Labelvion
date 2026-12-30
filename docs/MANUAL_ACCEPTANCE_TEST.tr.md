# OpenLabel Manuel Kabul Testi Kılavuzu (Temiz Windows 10 / 11)

Bu kısa kılavuz, OpenLabel’ı daha önce geliştirme ortamı kurulmamış temiz bir Windows 10 veya Windows 11 bilgisayarında 10–15 dakikada doğrulamak için hazırlanmıştır.

## Ön Koşullar

- Windows 10 veya Windows 11 (64-bit).
- Yayın arşivi: `OpenLabel-windows-x64.zip` (ve SHA-256 doğrulama kodu).
- Yalnızca ilk kurulumda (Python bağımlılıklarını indirmek için) internet bağlantısı; kurulum sonrası **tüm testler internet kapalıyken** yapılabilir.

## Adım 1 — Arşiv Doğrulama ve Temiz Kurulum

1. İsteğe bağlı SHA-256 kontrolü (PowerShell):
   ```powershell
   Get-FileHash .\OpenLabel-windows-x64.zip -Algorithm SHA256
   ```
2. ZIP dosyasını Türkçe karakter ve boşluk içeren bir klasöre açın (örnek: `Masaüstü\OpenLabel Testi`).
3. **`Install-OpenLabel.cmd`** dosyasına çift tıklayın.
   - Beklenen: Yönetici izni istemeden `%LOCALAPPDATA%\OpenLabel\app` altına kurulur, yerel Python 3.13 + SQLite 3.55 hazırlanır, kırmızı hata görünmez.
4. İsteğe bağlı yerel yapay zekâ çalışma zamanını da denemek isterseniz (internet açıkken):
   ```powershell
   & "$env:LOCALAPPDATA\OpenLabel\app\.venv\Scripts\python.exe" -m pip install --only-binary=:all: -r "$env:LOCALAPPDATA\OpenLabel\app\backend\requirements\ai-windows-x64.txt"
   ```

## Adım 2 — İnterneti Kapatın (Çevrimdışı Test)

- Wi-Fi / Ethernet bağlantısını kapatın (veya Uçak Modu’na geçin).

## Adım 3 — Çift Tıklayarak Başlatma ve Temel Akış

1. **`OpenLabel.cmd`** dosyasına çift tıklayın.
   - Beklenen: Varsayılan tarayıcıda `http://127.0.0.1:8000` açılır ve üst çubukta yeşil **Servis ve veritabanı hazır** göstergesi görünür.
2. Üst çubuktan **Açık / Koyu tema** ve **Türkçe / English** dil geçişlerini deneyin; sayfayı yenilediğinizde tercihlerin korunduğunu doğrulayın.
3. **Görüntü Projesi Testi:**
   - **Yeni proje → Nesne tespiti** oluşturun, 2 sınıf ekleyin, 3 JPG/PNG görüntü yükleyin.
   - Bir görüntüde kutu (`B`), bir görüntüde çokgen (`P`) çizin; `Ctrl+Z` / `Ctrl+Y` ve kaydetme göstergesini kontrol edin.
   - **Veri Kümesi Bölme** sekmesinden ön izleme + uygulama yapın; **Dışa Aktarma** sekmesinden YOLO veya COCO ZIP indirin ve ZIP’in açıldığını doğrulayın.
4. **Metin Projesi Testi:**
   - **Yeni proje → Duygu analizi (şablon)** veya **Metin parçası etiketleme (NER)** oluşturun.
   - Türkçe karakter (`çğıöşü`) ve emoji (`🚀`) içeren bir `.txt` dosyası yükleyin, etiketleyin ve **OpenLabel JSON** / **CSV** dışa aktarın.
5. **Yapay Zekâ Model Yöneticisi Testi:**
   - Üst çubuktan **Yapay Zekâ Modelleri** (`#/models`) sayfasını açın.
   - Beklenen: İnternet kapalıyken 7 hazır modelin kataloğu hatasız listelenir. İndirmeye bastığınızda önce onay penceresi açılır; onayladığınızda internet kapalı olduğu için anlaşılır bir bağlantı hatası gösterilir ve uygulama çökmez.
6. *(İsteğe bağlı — interneti açıp kapatarak)* Küçük bir model (`MobileNetV3 Small`, 10.3 MB) indirin, interneti tekrar kapatın ve bir görüntüde **Yapay zekâ ile öner → Onayla** akışını doğrulayın.

## Adım 4 — Kapatma ve Veri Kalıcılığı

1. **`Stop-OpenLabel.cmd`** dosyasına çift tıklayın.
2. **`OpenLabel.cmd`** ile uygulamayı yeniden başlatın.
3. Oluşturduğunuz projelerin, etiketlerin ve kurulu modellerin eksiksiz korunduğunu doğrulayın.

## Sorun Bildirimi

Beklenmeyen bir hata görürseniz Windows sürümünü (`winver`), PowerShell sürümünü (`$PSVersionTable.PSVersion`) ve ekrandaki hata kodunu not edip proje sahibine iletin.
