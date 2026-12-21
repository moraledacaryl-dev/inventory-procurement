"use client";

import { useEffect, useState } from "react";

/** A shortcut may reveal an existing workflow, but never fills or submits it. */
export function useWorkflowDisclosure(anchor: string) {
  const [panel, setPanel] = useState<HTMLDetailsElement | null>(null);
  useEffect(() => {
    let frame = 0;
    function reveal() {
      cancelAnimationFrame(frame);
      if (!panel || window.location.hash !== "#" + anchor) return;
      frame = requestAnimationFrame(() => {
        panel.open = true;
        panel.querySelector("summary")?.focus({ preventScroll: true });
        panel.scrollIntoView({ block: "start", behavior: "instant" });
      });
    }
    reveal();
    window.addEventListener("hashchange", reveal);
    return () => { cancelAnimationFrame(frame); window.removeEventListener("hashchange", reveal); };
  }, [anchor, panel]);
  return setPanel;
}
