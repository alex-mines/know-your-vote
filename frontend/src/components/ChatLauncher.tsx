"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ChatPanel } from "./ChatPanel";
import styles from "./ChatLauncher.module.css";

// A button that pops up Chris's ChatPanel (used unchanged) over the Detail View. The panel is mounted on the
// first open and afterwards only hidden, never unmounted, so closing it keeps the conversation and any answer
// that is still streaming. Non-modal: the page behind it stays readable.
export function ChatLauncher({ contestId, contestTitle }: { contestId: string; contestTitle: string }) {
  const [open, setOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  const panelId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  function show() {
    setMounted(true);
    setOpen(true);
  }

  function hide() {
    setOpen(false);
    button.current?.focus();
  }

  useEffect(() => {
    if (open) panel.current?.focus();
  }, [open]);

  return (
    <>
      {mounted && (
        <div
          id={panelId}
          ref={panel}
          role="dialog"
          aria-modal="false"
          aria-label={`Chat about ${contestTitle}`}
          tabIndex={-1}
          hidden={!open}
          className={styles.panel}
          onKeyDown={(event) => {
            if (event.key === "Escape") hide();
          }}
        >
          <button type="button" className={styles.close} onClick={hide}>
            Close
          </button>
          <div className={styles.body}>
            <ChatPanel contestId={contestId} contestTitle={contestTitle} />
          </div>
        </div>
      )}
      <button
        ref={button}
        type="button"
        className={`primary ${styles.launcher}`}
        aria-expanded={open}
        aria-controls={mounted ? panelId : undefined}
        onClick={() => (open ? hide() : show())}
      >
        {open ? "Close chat" : "Ask about this contest"}
      </button>
    </>
  );
}
