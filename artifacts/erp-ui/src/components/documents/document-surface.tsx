import { useEffect, useRef, useState, type ReactNode } from "react";
import { useAuth } from "@/context/use-auth";
import { Button } from "@/components/ui/button";

/** A visible deterrent, not an operating-system screenshot restriction. */
export function DocumentSurface({ children, className = "", contentClassName = "", toolbarActions }: { children: ReactNode; className?: string; contentClassName?: string; toolbarActions?: ReactNode }) {
  const { user } = useAuth();
  const root = useRef<HTMLDivElement>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [error, setError] = useState("");
  const [time, setTime] = useState(() => new Date());
  useEffect(() => {
    const changed = () => setFullscreen(document.fullscreenElement === root.current);
    document.addEventListener("fullscreenchange", changed);
    const timer = window.setInterval(() => setTime(new Date()), 60000);
    return () => { document.removeEventListener("fullscreenchange", changed); window.clearInterval(timer); };
  }, []);
  const identity = String(user?.username || user?.email || user?.id || "Authenticated viewer");
  return <div ref={root} className={`records-document-surface ${className}`} data-document-surface>
    <div className="flex items-center justify-end gap-2 border-b bg-background p-1">
      {toolbarActions}
      {error && <span role="alert" className="text-sm">{error}</span>}
      <Button type="button" size="sm" variant="ghost" onClick={async () => {
        setError("");
        try {
          if (document.fullscreenElement === root.current) await document.exitFullscreen();
          else await root.current?.requestFullscreen();
        } catch { setError("Fullscreen is unavailable in this browser."); }
      }}>{fullscreen ? "Exit fullscreen" : "Fullscreen"}</Button>
    </div>
    <div className={`records-document-surface-content ${contentClassName}`}>
      {children}
      <div className="records-document-watermark" aria-hidden="true" data-document-watermark>
        {Array.from({ length: 6 }, (_, index) => <span key={index}>{identity} · {time.toLocaleString("en-GB")}</span>)}
      </div>
    </div>
  </div>;
}
