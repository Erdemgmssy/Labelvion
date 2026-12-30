import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './app/App';
import { applyTheme, resolveTheme, themeStorageKey } from './app/theme';
import './styles.css';

try {
  const prefersDark = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: dark)').matches;
  applyTheme(resolveTheme(localStorage.getItem(themeStorageKey), prefersDark));
} catch {
  applyTheme('light');
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
