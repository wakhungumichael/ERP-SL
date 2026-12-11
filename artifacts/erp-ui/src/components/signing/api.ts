import { apiErrorFromResponse } from '@/lib/api-errors';

export const signingBase = '/api/signing/v1/';
export async function signingApi<T>(token: string | null, path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(signingBase + path, {...init, headers: {
    ...(token ? {Authorization: `Token ${token}`} : {}),
    ...(init.body && !(init.body instanceof FormData) ? {'Content-Type': 'application/json'} : {}), ...init.headers,
  }});
  if (!response.ok) throw await apiErrorFromResponse(response, 'The signing operation could not be completed.');
  if (response.status === 204) return undefined as T;
  return response.json();
}
export async function signingBlob(token: string | null, path: string, init: RequestInit = {}): Promise<Blob> {
  const response = await fetch(signingBase + path, {...init, headers: {...(token ? {Authorization: `Token ${token}`} : {}), ...init.headers}});
  if (!response.ok) throw await apiErrorFromResponse(response, 'The document could not be loaded.');
  return response.blob();
}
export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = filename; anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export interface SigningOverview {
  counts: Record<string, number>; awaiting_me: number; enabled: boolean;
  methods: string[]; allow_external: boolean; user_id: number; permissions: string[]; platform_admin: boolean;
}
export interface SigningRecord {
  id: string; title: string; status: string; method: string; assurance: string; mode: string;
  requested_by: number; expires_at: string; reason: string;
  requires_otp: boolean; allow_delegation: boolean;
  signatories?: Array<{id: string; name: string; email: string; user_id: number | null; kind: string; order: number; status: string; eligible: boolean}>;
  fields?: Array<{id: string; signatory_id: string; field_type: string; required: boolean}>;
  verifications?: Array<{reference: string; result: string}>;
}
