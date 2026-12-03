import { IS_STANDALONE, PRODUCT } from './product-config';

/** Presentation only: internal module identifiers and saved permissions stay intact. */
export function moduleLabel(value: string): string {
  const known: Record<string, string> = {
    erp: 'Enterprise system', edrms: 'Document and records management',
    'platform-core': 'System administration', records: 'Documents and records',
    weighbridge: 'Weighbridge', Platform_Core: 'System administration',
    SL_Records: 'Documents and records',
  };
  return known[value] || value.replace(/^SL[_-]/i, '').replace(/[_-]/g, ' ').replace(/\b\w/g, letter => letter.toUpperCase());
}

export function workspaceDisplayName(configured?: string, organization?: string): string {
  const vendorDefault = /\b(?:siakora\s+labs?|sl[\s_-]*(?:erp|edms|edrms)|sl)\b/i;
  if (!IS_STANDALONE) return configured || organization || 'Business Workspace';
  return [configured, organization].find(value => value?.trim() && !vendorDefault.test(value))
    || (PRODUCT.profile === 'edrms' ? 'Document and records management' : 'Organization workspace');
}

export function recordTypeLabel(value?: string | null): string {
  if (!value) return '';
  const [app, ...parts] = value.split('.');
  if (!parts.length) return moduleLabel(app);
  const model = parts.join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/_/g, ' ');
  return `${moduleLabel(app)} / ${model.replace(/\b\w/g, letter => letter.toUpperCase())}`;
}
