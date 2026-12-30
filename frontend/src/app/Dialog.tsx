import { useId, useLayoutEffect, useRef } from 'react';
import type { ReactNode } from 'react';

export function Dialog({ title, close, closeText, children, wide = false }: {
  title: string; close: () => void; closeText: string; children: ReactNode; wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  return (
    <dialog ref={ref} aria-labelledby={heading} className={wide ? 'dialog dialog-wide' : 'dialog'}
      onCancel={(event) => { event.preventDefault(); close(); }}>
      <div className="dialog-heading">
        <h2 id={heading}>{title}</h2>
        <button className="icon-button" type="button" aria-label={closeText} onClick={close}>×</button>
      </div>
      {children}
    </dialog>
  );
}
