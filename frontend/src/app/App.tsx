import { useEffect, useState } from 'react';
import { isServiceReady } from '../api/health';
import { ProjectDetail, ProjectList } from '../features/Projects';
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
  const [route, setRoute] = useState(() => window.location.hash);
  const text = messages[locale];
  const projectId = /^#\/projects\/([a-f0-9]{32})$/.exec(route)?.[1];

  useEffect(() => {
    const navigate = () => setRoute(window.location.hash);
    window.addEventListener('hashchange', navigate);
    return () => window.removeEventListener('hashchange', navigate);
  }, []);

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
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-inner">
          <a href="#/projects" className="brand"><span className="brand-mark" aria-hidden="true">◫</span>OpenLabel</a>
          <div className="topbar-tools">
            <p role="status" className={`service ${status}`}><span aria-hidden="true" />{text[status]}</p>
            {status === 'unavailable' && <button type="button" onClick={retry}>{text.retry}</button>}
            <label className="language"><span>{text.language}</span>
              <select value={locale} onChange={(event) => setLocale(event.target.value === 'tr' ? 'tr' : 'en')}>
                <option value="tr" lang="tr">Türkçe</option><option value="en" lang="en">English</option>
              </select>
            </label>
          </div>
        </div>
      </header>
      <main className="workspace">
        {projectId ? <ProjectDetail key={projectId} id={projectId} text={text} /> : <ProjectList text={text} locale={locale} />}
      </main>
    </div>
  );
}
