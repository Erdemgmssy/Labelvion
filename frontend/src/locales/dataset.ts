import type { Locale } from './messages';

const en = {
  statistics: 'Statistics', split: 'Dataset Split', quality: 'Quality Control', export: 'Export',
  totalImages: 'Total images', labeled: 'Labeled', pending: 'Pending', negative: 'Negative examples',
  totalBoxes: 'Bounding boxes', classes: 'Classes', completion: 'Annotation completion',
  classDistribution: 'Class distribution', className: 'Class', objectCount: 'Objects', imageCount: 'Images',
  progress: 'Annotation progress', splitDistribution: 'Dataset distribution', noClasses: 'Add a class to see its distribution here.',
  trainRatio: 'Training (%)', valRatio: 'Validation (%)', testRatio: 'Test (%)', seed: 'Random seed',
  settingsHint: 'Only labeled images and negative examples are assigned. The same data, ratios and seed yield the same split.',
  calculate: 'Preview split', plan: 'Split preview', eligible: 'Eligible images', excludedPending: 'Pending images left unchanged',
  reassign: 'Existing assignments that change', changes: 'Assignment changes', before: 'Current split', after: 'Proposed split',
  image: 'Image', noChanges: 'These assignments are already in place.', apply: 'Apply split', confirm: 'Apply these assignments?',
  confirmBody: 'Existing assignments shown in the preview will change. Open editors will detect the new revisions.',
  applied: 'Split assignments saved.', running: 'Working…', pageOf: (current: number, total: number) => `${current} of ${total}`,
  errors: 'Errors', warnings: 'Warnings', information: 'Information', blockers: 'Blocks export',
  qualityHint: 'Checks image files, annotation structure and split readiness. Image content and how closely a box fits an object require visual review.',
  noFindings: 'No findings for this severity.', allFindings: 'All findings', severity: 'Severity', exportReady: 'Ready to export',
  exportBlocked: 'Resolve the issues marked as blocking before exporting.', exportFormat: 'Export format',
  included: 'Images to export', excluded: 'Excluded images', reason: 'Reason', noExcluded: 'All images are included.',
  download: 'Download ZIP', downloaded: 'Download started.', findings: 'Quality findings', openImage: 'Review image',
  exportHint: 'The ZIP contains the managed images and labels for finished images assigned to a split.',
  issue: {
    pending_image: 'Annotation is pending', unassigned_image: 'No split assigned', missing_media: 'Managed image missing or unavailable',
    invalid_image_size: 'Invalid image dimensions', labeled_without_boxes: 'Labeled image has no boxes', negative_with_boxes: 'Negative image contains boxes',
    invalid_label_reference: 'Invalid class reference', invalid_coordinates: 'Non-numeric or non-finite coordinates', nonpositive_box: 'Zero or negative box size',
    box_outside_image: 'Bounding box outside the image', duplicate_boxes: 'Identical boxes for the same class', orphan_boxes: 'Boxes without an image',
    empty_train: 'Training needs at least one finished image', empty_val: 'Validation needs at least one finished image',
    train_without_objects: 'Training needs a valid labeled object', test_split_optional: 'Test split is optional and empty',
  },
};

const tr: typeof en = {
  statistics: 'İstatistikler', split: 'Veri Kümesi Bölme', quality: 'Kalite Kontrolü', export: 'Dışa Aktarma',
  totalImages: 'Toplam görüntü', labeled: 'Etiketlendi', pending: 'Bekliyor', negative: 'Negatif örnek',
  totalBoxes: 'Sınırlayıcı kutu', classes: 'Sınıf', completion: 'Etiketleme tamamlanma oranı',
  classDistribution: 'Sınıf dağılımı', className: 'Sınıf', objectCount: 'Nesne', imageCount: 'Görüntü',
  progress: 'Etiketleme ilerlemesi', splitDistribution: 'Küme dağılımı', noClasses: 'Dağılımı görmek için projeye sınıf ekle.',
  trainRatio: 'Eğitim (%)', valRatio: 'Doğrulama (%)', testRatio: 'Test (%)', seed: 'Rastgelelik tohumu (seed)',
  settingsHint: 'Yalnızca etiketlenmiş görüntüler ve negatif örnekler atanır. Aynı veri, oranlar ve tohum aynı bölmeyi üretir.',
  calculate: 'Bölmeyi ön izle', plan: 'Bölme ön izlemesi', eligible: 'Uygun görüntü', excludedPending: 'Ataması değişmeyecek bekleyen görüntü',
  reassign: 'Değişecek mevcut atama', changes: 'Atama değişiklikleri', before: 'Mevcut küme', after: 'Önerilen küme',
  image: 'Görüntü', noChanges: 'Atamalar zaten bu dağılımla eşleşiyor.', apply: 'Bölmeyi uygula', confirm: 'Atamalar uygulansın mı?',
  confirmBody: 'Ön izlemede listelenen mevcut atamalar değişecek. Açık editörler yeni revizyonları algılayacak.',
  applied: 'Küme atamaları kaydedildi.', running: 'İşleniyor…', pageOf: (current, total) => `${current} / ${total}`,
  errors: 'Hatalar', warnings: 'Uyarılar', information: 'Bilgilendirme', blockers: 'Dışa aktarmayı engeller',
  qualityHint: 'Görüntü dosyaları, etiket yapısı ve küme yeterliliği kontrol edilir. Görüntünün içeriğini ve kutunun nesneyi çevreleyip çevrelemediğini görsel olarak incele.',
  noFindings: 'Bu önem düzeyinde bulgu yok.', allFindings: 'Tüm bulgular', severity: 'Önem düzeyi', exportReady: 'Dışa aktarmaya hazır',
  exportBlocked: 'Dışa aktarmadan önce engelleyici bulguları gider.', exportFormat: 'Dışa aktarma biçimi',
  included: 'Aktarılacak görüntü', excluded: 'Dışarıda bırakılan görüntüler', reason: 'Neden', noExcluded: 'Tüm görüntüler dahil ediliyor.',
  download: 'ZIP indir', downloaded: 'İndirme başlatıldı.', findings: 'Kalite bulguları', openImage: 'Görüntüyü incele',
  exportHint: 'ZIP, tamamlanmış ve bir kümeye atanmış örneklerin yönetilen görüntülerini ve etiketlerini içerir.',
  issue: {
    pending_image: 'Etiketleme bekliyor', unassigned_image: 'Kümeye atanmamış', missing_media: 'Yönetilen görüntü eksik veya kullanılamıyor',
    invalid_image_size: 'Geçersiz görüntü boyutları', labeled_without_boxes: 'Etiketlendi durumunda kutu yok', negative_with_boxes: 'Negatif görüntüde kutu var',
    invalid_label_reference: 'Geçersiz sınıf referansı', invalid_coordinates: 'Sayısal veya sonlu olmayan koordinatlar', nonpositive_box: 'Sıfır veya negatif kutu boyutu',
    box_outside_image: 'Görüntü sınırı dışındaki kutu', duplicate_boxes: 'Aynı sınıfa ait özdeş kutular', orphan_boxes: 'Görüntüsü bulunmayan kutular',
    empty_train: 'Eğitim için en az bir tamamlanmış görüntü gerekli', empty_val: 'Doğrulama için en az bir tamamlanmış görüntü gerekli',
    train_without_objects: 'Eğitim için geçerli bir etiketli nesne gerekli', test_split_optional: 'Test kümesi isteğe bağlı ve boş',
  },
};

export const datasetMessages: Record<Locale, typeof en> = { en, tr };
export type DatasetMessages = typeof en;
