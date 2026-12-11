/** Presentation only. Preserve connector identifiers and original source evidence. */
export const securityLabel = (value: unknown) => String(value ?? '').replace(/\bwazuh\b/gi, 'Security engine');
