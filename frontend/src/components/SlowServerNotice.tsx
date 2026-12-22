import { useEffect, useState } from "react";
import { useIsFetching, useIsMutating } from "@tanstack/react-query";

const SLOW_AFTER_MS = 5_000;

/** Explains a long wait: a free host sleeps when idle and takes a minute to wake. */
export function SlowServerNotice() {
  const busy = useIsFetching() + useIsMutating() > 0;
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!busy) return;
    const timer = window.setTimeout(() => setSlow(true), SLOW_AFTER_MS);
    return () => {
      window.clearTimeout(timer);
      setSlow(false);
    };
  }, [busy]);
  return (
    <div className="slow-server" role="status">
      {slow && (
        <p>
          Still loading. The server may be waking up, which can take a minute.
        </p>
      )}
    </div>
  );
}
