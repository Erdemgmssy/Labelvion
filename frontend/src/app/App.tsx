import { useCallback, useEffect, useRef, useState } from 'react';
import { isServiceReady } from '../api/health';
import { ProjectDetail, ProjectList } from '../features/Projects';
import { CustomModelDialog } from '../features/ai/CustomModelDialog';
import { ModelManager } from '../features/ai/ModelManager';
import { Editor } from '../features/editor/Editor';
import { TextEditor } from '../features/text/TextEditor';
import { parseProjectRoute } from '../features/editor/navigation';
import { aiMessages } from '../locales/ai';
import { localeStorageKey, messages, resolveLocale } from '../locales/messages';
import type { Locale } from '../locales/messages';
import { applyTheme, resolveTheme, themeStorageKey } from './theme';
import type { Theme } from './theme';

type ConnectionStatus = 'checking' | 'ready' | 'unavailable';

function initialLocale(): Locale {
  try {
    return resolveLocale(localStorage.getItem(localeStorageKey), navigator.language);
  } catch {
    return resolveLocale(null, navigator.language);
  }
}

function initialTheme(): Theme {
  const prefersDark = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-color-scheme: dark)').matches;
  try {
    return resolveTheme(localStorage.getItem(themeStorageKey), prefersDark);
  } catch {
    return resolveTheme(null, prefersDark);
  }
}

export function App() {
  const [locale, setLocale] = useState(initialLocale);
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<ConnectionStatus>('checking');
  const [route, setRoute] = useState(() => window.location.hash);
  const routeRef = useRef(route);
  const guard = useRef<(() => boolean) | null>(null);
  const navigationGuard = useCallback((check: (() => boolean) | null) => { guard.current = check; }, []);
  const text = messages[locale];
  const aiText = aiMessages[locale];
  const isModelsRoute = route === '#/models' || route.startsWith('#/models?');
  const { projectId, assetId, textId, context } = parseProjectRoute(route);

  useEffect(() => {
    const navigate = () => {
      const destination = window.location.hash;
      if (destination === routeRef.current) return;
      if (guard.current && !guard.current()) {
        window.history.replaceState(null, '', routeRef.current);
        return;
      }
      routeRef.current = destination;
      setRoute(destination);
    };
    window.addEventListener('hashchange', navigate);
    return () => window.removeEventListener('hashchange', navigate);
  }, []);

  useEffect(() => {
    applyTheme(theme);
    try {
      localStorage.setItem(themeStorageKey, theme);
    } catch {
      // The selected theme remains usable when storage is unavailable.
    }
  }, [theme]);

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
          <div className="topbar-nav">
            <a href="#/projects" className="brand"><img className="brand-mark" src="/labelvion-dark.svg" alt="" />Labelvion</a>
            <a href="#/models" className={isModelsRoute ? 'topbar-link active' : 'topbar-link'}>{aiText.navModels}</a>
          </div>
          <div className="topbar-tools">
            <p role="status" className={`service ${status}`} title={text[status]}><span className="service-indicator" aria-hidden="true" />
              <span className="service-copy">{text[status]}</span></p>
            {status === 'unavailable' && <button type="button" onClick={retry}>{text.retry}</button>}
            <button
              type="button"
              className="theme-toggle"
              aria-pressed={theme === 'dark'}
              aria-label={theme === 'dark' ? text.switchToLight : text.switchToDark}
              title={theme === 'dark' ? text.switchToLight : text.switchToDark}
              onClick={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')}
            >
              <span aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span>
              <span className="theme-label">{theme === 'dark' ? text.lightTheme : text.darkTheme}</span>
            </button>
            <label className="language"><span>{text.language}</span>
              <select value={locale} onChange={(event) => setLocale(event.target.value === 'tr' ? 'tr' : 'en')}>
                <option value="tr" lang="tr">Türkçe</option><option value="en" lang="en">English</option>
              </select>
            </label>
          </div>
        </div>
      </header>
      <main className={(assetId || textId) ? 'workspace editor-workspace' : 'workspace'}>
        {isModelsRoute ? (
          <ModelManager
            locale={locale}
            text={text}
            customDialog={({ onClose, onImported }) => (
              <CustomModelDialog locale={locale} text={text} onClose={onClose} onImported={onImported} />
            )}
          />
        )
          : projectId && assetId ? <Editor key={`${projectId}/${assetId}`} projectId={projectId} assetId={assetId}
          context={context} text={text} locale={locale} navigationGuard={navigationGuard} />
          : projectId && textId ? <TextEditor key={`${projectId}/${textId}`} projectId={projectId} textId={textId}
            context={context} text={text} locale={locale} navigationGuard={navigationGuard} />
            : projectId ? <ProjectDetail key={projectId} id={projectId} context={context} text={text} locale={locale} />
              : <ProjectList text={text} locale={locale} />}
      </main>
    </div>
  );
}
