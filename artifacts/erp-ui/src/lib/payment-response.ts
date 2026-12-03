/** Keep API validation messages readable without exposing JSON or HTML responses. */
export async function readPaymentResponse(response: Response) {
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const readable = (value: unknown): string => {
      if (typeof value === 'string') return /^\s*(?:[<{]|\[)/.test(value) ? '' : value;
      if (Array.isArray(value)) return value.map(readable).filter(Boolean).join(' ');
      if (value && typeof value === 'object') return Object.values(value).map(readable).filter(Boolean).join(' ');
      return '';
    };
    throw new Error(readable(body?.error || body?.detail || body?.message || body)
      || 'Payment could not be recorded. Please refresh the transaction and try again.');
  }
  if (!body || typeof body !== 'object') throw new Error('The server returned an unreadable payment response. Refresh the transaction before trying again.');
  return body;
}
