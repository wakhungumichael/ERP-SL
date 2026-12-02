type Scope = {
  id?: number;
  organization_id?: number | null;
  active_role_group_name?: string | null;
} | null;
const eventName = "records-history-changed";
export { eventName as recentHistoryEvent };
export function recentHistoryKey(user: Scope) {
  return `records-recent:${user?.id}:${user?.organization_id}:${user?.active_role_group_name}`;
}
export function recentDocumentIds(key: string): number[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(value)
      ? value.filter((id) => Number.isSafeInteger(id) && id > 0).slice(0, 20)
      : [];
  } catch {
    return [];
  }
}
export function rememberDocument(key: string, id: number) {
  try {
    localStorage.setItem(
      key,
      JSON.stringify(
        [id, ...recentDocumentIds(key).filter((old) => old !== id)].slice(
          0,
          20,
        ),
      ),
    );
    window.dispatchEvent(new Event(eventName));
  } catch {
    /* History is optional when browser storage is disabled. */
  }
}
