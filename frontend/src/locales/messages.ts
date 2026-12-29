const english = {
  language: 'Language',
  statusHeading: 'Local service',
  checking: 'Checking the service…',
  ready: 'Service and database are ready.',
  unavailable: 'The local service is unavailable.',
  retry: 'Check again',
};

const turkish: Record<keyof typeof english, string> = {
  language: 'Dil',
  statusHeading: 'Yerel servis',
  checking: 'Servis kontrol ediliyor…',
  ready: 'Servis ve veritabanı hazır.',
  unavailable: 'Yerel servise ulaşılamıyor.',
  retry: 'Tekrar kontrol et',
};

export const messages = { tr: turkish, en: english };
export type Locale = keyof typeof messages;
export const localeStorageKey = 'openlabel.locale';

export function resolveLocale(stored: string | null, browserLanguage: string): Locale {
  if (stored === 'tr' || stored === 'en') {
    return stored;
  }
  return browserLanguage.toLowerCase().split('-')[0] === 'tr' ? 'tr' : 'en';
}
