import { useEffect, useState, type ImgHTMLAttributes } from "react";
import { useAuth } from "@/context/use-auth";

/** Authenticate ERP media without putting credentials in URLs or image markup. */
export function AuthenticatedImage({ src, alt, ...props }: ImgHTMLAttributes<HTMLImageElement>) {
  const { token } = useAuth();
  const [loaded, setLoaded] = useState<{ src: string; token: string | null; url: string } | null>(null);
  let mediaPath: string | null = null;
  if (src) {
    try {
      const url = new URL(src, window.location.origin);
      const localHosts = new Set([window.location.hostname, "localhost", "127.0.0.1"]);
      if (localHosts.has(url.hostname) && url.pathname.startsWith("/media/")) mediaPath = url.pathname;
    } catch { /* Invalid URLs are handled by the image element. */ }
  }
  useEffect(() => {
    if (!mediaPath || !token || !src) return;
    const controller = new AbortController();
    let objectUrl: string | undefined;
    void fetch(mediaPath, { headers: { Authorization: `Token ${token}` }, signal: controller.signal, cache: "no-store" })
      .then(response => { if (!response.ok) throw new Error("Image unavailable"); return response.blob(); })
      .then(blob => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(blob);
        setLoaded({ src, token, url: objectUrl });
      }).catch(() => {});
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [mediaPath, src, token]);
  const image = mediaPath ? (loaded && loaded.src === src && loaded.token === token ? loaded.url : undefined) : src;
  return image ? <img {...props} src={image} alt={alt} /> : <span role="img" aria-label={alt || "Image unavailable"}>Image unavailable</span>;
}
