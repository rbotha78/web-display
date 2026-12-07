import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

type Draft = { dirty: boolean; busy: boolean };
type DraftContextValue = {
  register: (name: string, value: Draft | null) => void;
  navigate: (action: () => void) => void;
  revision: number;
};

const DraftContext = createContext<DraftContextValue | null>(null);

export function useSettingsDraft(name: string, dirty: boolean, busy = false) {
  const context = useContext(DraftContext);
  const register = context?.register;
  useEffect(() => {
    register?.(name, { dirty, busy });
    return () => register?.(name, null);
  }, [register, name, dirty, busy]);
}

export function useSettingsNavigation() {
  return useContext(DraftContext);
}

export function SettingsDrafts({ children }: { children: ReactNode }) {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState<(() => void) | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const register = useCallback((name: string, value: Draft | null) => {
    setDrafts((current) => {
      if (!value) {
        if (!(name in current)) return current;
        const next = { ...current };
        delete next[name];
        return next;
      }
      if (current[name]?.dirty === value.dirty && current[name]?.busy === value.busy) return current;
      return { ...current, [name]: value };
    });
  }, []);
  const navigate = useCallback((action: () => void) => {
    if (Object.values(drafts).some((item) => item.dirty || item.busy)) {
      returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setPending(() => action);
    }
    else action();
  }, [drafts]);
  useEffect(() => {
    if (pending) cancelRef.current?.focus();
    else returnFocus.current?.focus();
  }, [pending]);
  useEffect(() => {
    if (!Object.values(drafts).some((item) => item.dirty || item.busy)) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [drafts]);
  const dirty = Object.entries(drafts).filter(([, value]) => value.dirty).map(([name]) => name);
  const busy = Object.values(drafts).some((item) => item.busy);
  return <DraftContext.Provider value={{ register, navigate, revision }}>
    {children}
    {pending && <div className="settings-dialog-backdrop">
      <div role="dialog" aria-modal="true" aria-labelledby="unsaved-title" className="card settings-dialog"
        onKeyDown={(event) => {
          if (event.key === "Escape") { event.preventDefault(); setPending(null); }
          if (event.key !== "Tab") return;
          const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
          const first = buttons[0];
          const last = buttons[buttons.length - 1];
          if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
          else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
        }}>
        <h2 id="unsaved-title">Unsaved changes</h2>
        <p>{busy ? "Wait for the current operation to finish." :
          dirty.length ? `Unsaved: ${dirty.join(", ")}. Save each section individually, or discard the changes.` :
            "The operation has finished. Continue?"}</p>
        <div className="actions">
          <button ref={cancelRef} type="button" onClick={() => setPending(null)}>Stay and review</button>
          <button type="button" className="danger" disabled={busy} onClick={() => {
            setPending(null);
            setDrafts({});
            setRevision((value) => value + 1);
            pending();
          }}>{dirty.length ? "Discard changes" : "Continue"}</button>
        </div>
      </div>
    </div>}
  </DraftContext.Provider>;
}
