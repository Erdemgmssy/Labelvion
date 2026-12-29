import { errorMessage } from '../locales/messages';
import type { Messages } from '../locales/messages';

export function RequestError({ code, text, retry }: { code: string; text: Messages; retry: () => void }) {
  return <div className="request-error" role="alert"><span>{errorMessage(text, code)}</span><button type="button" onClick={retry}>{text.retryRequest}</button></div>;
}
