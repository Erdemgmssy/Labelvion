import { useEffect, useState } from 'react';
import { isServiceReady } from '../api/health';
import { localeStorageKey, messages, resolveLocale } from '../locales/messages';
import type { Locale } from '../locales/messages';

type ConnectionStatus = 'checking' | 'ready' | 'unavailable';

function initialLocale(): Locale {
  try {
    return resolveLocale(localStorage.getItem(localeStorageKey), navigator.language);
  } catch {
    return resolveLocale(null, navigator.language);
  }
}

export function App() {
  const [locale, setLocale] = useState(initialLocale);
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<ConnectionStatus>('checking');
  const text = messages[locale];

  useEffect(() => {
    document.documentElement.lang = locale;
    try {
      localStorage.setItem(localeStorageKey, locale);
    } catch {
      // The selected language remains usable when storage is unavailable.
    }
  }, [locale]);

  useEffect(() => {
    const request = new AbortController();
    isServiceReady(AbortSignal.any([request.signal, AbortSignal.timeout(5000)]))
      .then((ready) => {
        if (!request.signal.aborted) setStatus(ready ? 'ready' : 'unavailable');
      })
      .catch(() => {
        if (!request.signal.aborted) setStatus('unavailable');
      });
    return () => request.abort();
  }, [attempt]);

  function retry() {
    setStatus('checking');
    setAttempt((current) => current + 1);
  }

  return (
    <main>
      <header>
        <h1>OpenLabel</h1>
        <label>
          {text.language}
          <select value={locale} onChange={(event) => setLocale(event.target.value === 'tr' ? 'tr' : 'en')}>
            <option value="tr" lang="tr">Türkçe</option>
            <option value="en" lang="en">English</option>
          </select>
        </label>
      </header>
      <section aria-labelledby="service-heading">
        <h2 id="service-heading">{text.statusHeading}</h2>
        <p role="status" className={status}>{text[status]}</p>
        <button type="button" onClick={retry} disabled={status === 'checking'}>{text.retry}</button>
      </section>
    </main>
  );
}
