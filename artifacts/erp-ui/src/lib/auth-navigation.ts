/** Public browser entry points. All other application routes require identity. */
export function isPublicRoute(path: string): boolean {
  return path === "/" || /^\/(?:login|landing|privacy|documents\/scan|signing\/(?:invite|verify|register|activate))(?:\/|$)/.test(path);
}

export function safeReturnPath(value: string | null | undefined): string | null {
  if (!value || !value.startsWith("/") || value.startsWith("//") || /[\\\u0000-\u0020]/.test(value)) return null;
  const path = value.split(/[?#]/)[0];
  return isPublicRoute(path) ? null : value;
}

export function signInPath(returnPath?: string): string {
  const code = localStorage.getItem("sl-erp-tenant-code")?.trim();
  const login = code ? `/login/${encodeURIComponent(code)}` : "/login";
  const next = safeReturnPath(returnPath);
  return next ? `${login}?next=${encodeURIComponent(next)}` : login;
}
