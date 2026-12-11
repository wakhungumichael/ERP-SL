import { useEffect, useId, useState } from 'react';
import { Link } from 'wouter';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { hasPermission } from '@/lib/permissions';
import { apiErrorFromResponse } from '@/lib/api-errors';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { useWorkspace, useWorkspaceTab } from '@/context/workspace-context';

const base = '/api/platform/digital-signatures/';
export async function signatureApi<T>(token: string | null, path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(base + path, { ...init, headers: {
    ...(init.body && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
    Authorization: `Token ${token}`, ...init.headers,
  } });
  if (!response.ok) throw await apiErrorFromResponse(response, 'The signature request could not be completed.');
  return response.json();
}

export interface SigningCapabilities {
  enabled: boolean; ready: boolean; message: string; provider: 'external' | 'pkcs12';
  identity: string; instructions: string; can_request: boolean; can_sign: boolean; can_manage: boolean;
  signers: Array<{id: number; name: string}>;
}
export function useSigningCapabilities(enabled = true) {
  const { token, user } = useAuth();
  return useQuery({ queryKey: ['digital-signature-capabilities', token, user?.active_membership_id, user?.active_role],
    queryFn: () => signatureApi<SigningCapabilities>(token, 'capabilities/'), enabled: !!token && enabled });
}

export async function downloadSignatureFile(token: string | null, id: string, kind: 'original' | 'signed') {
  const response = await fetch(`${base}requests/${id}/files/${kind}/`, { headers: { Authorization: `Token ${token}` } });
  if (!response.ok) throw await apiErrorFromResponse(response, 'The PDF could not be downloaded.');
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = `${kind}-${id}.pdf`; anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function SignatureRequestDialog({ open, onOpenChange, title = '', recordId, version, sourceUrl, onRequested }: {
  open: boolean; onOpenChange: (open: boolean) => void; title?: string; recordId?: number; version?: number;
  sourceUrl?: string; onRequested?: () => unknown;
}) {
  const { token } = useAuth();
  const capabilities = useSigningCapabilities(open);
  const [signer, setSigner] = useState('');
  const [reason, setReason] = useState('');
  const [documentTitle, setDocumentTitle] = useState(title);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState('');
  useEffect(() => { if (open) { setSigner(''); setReason(''); setFile(null); setDocumentTitle(title); setCreated(''); setError(''); } }, [open, title]);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const form = new FormData();
      form.set('title', documentTitle); form.set('reason', reason); form.set('signer', signer);
      if (recordId) { form.set('record_id', String(recordId)); form.set('expected_version', String(version)); }
      else if (sourceUrl) {
        const url = new URL(sourceUrl, window.location.origin);
        if (url.origin !== window.location.origin || !url.pathname.startsWith('/api/')) throw new Error('Choose a PDF from this ERP.');
        const response = await fetch(url, { headers: { Authorization: `Token ${token}` } });
        if (!response.ok) throw await apiErrorFromResponse(response, 'The original PDF could not be loaded.');
        form.set('file', await response.blob(), 'original.pdf');
      } else if (file) form.set('file', file);
      const result = await signatureApi<{id: string}>(token, 'requests/', {method:'POST', body:form});
      setCreated(result.id); void onRequested?.();
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not request a signature.'); }
    finally { setBusy(false); }
  }
  const config = capabilities.data;
  return <Dialog open={open} onOpenChange={value => { if (!busy) onOpenChange(value); }}><DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
    <DialogHeader><DialogTitle>Request digital signature</DialogTitle><DialogDescription>The assigned signer reviews this exact PDF. Signing does not approve the document.</DialogDescription></DialogHeader>
    {capabilities.isLoading ? <p role="status">Checking signing setup...</p> : capabilities.isError ? <div role="alert"><p>{capabilities.error.message}</p><Button variant="outline" onClick={() => capabilities.refetch()}>Retry</Button></div>
      : created ? <div role="status" className="space-y-3"><p>The PDF is awaiting the assigned signer's review.</p><Button asChild><Link href={`/platform/signatures?request=${created}`} onClick={() => onOpenChange(false)}>View signature request</Link></Button></div>
      : !config?.ready || !config.can_request ? <div className="space-y-3"><p>{config?.can_request ? config.message : 'Your selected role cannot request signatures.'}</p>{config?.can_manage && <Button asChild variant="outline"><Link href="/platform/organization-settings?section=digital-signatures" onClick={() => onOpenChange(false)}>Configure digital signatures</Link></Button>}</div>
      : <form onSubmit={submit} className="space-y-4">
        {config.instructions && <p className="text-sm text-muted-foreground">{config.instructions}</p>}
        <div className="space-y-1"><Label htmlFor="signature-title">Document title</Label><Input id="signature-title" value={documentTitle} readOnly={!!recordId} onChange={e => setDocumentTitle(e.target.value)} required maxLength={255}/></div>
        {!recordId && !sourceUrl && <div className="space-y-1"><Label htmlFor="signature-pdf">Original PDF</Label><Input id="signature-pdf" type="file" accept="application/pdf,.pdf" required onChange={e => setFile(e.target.files?.[0] || null)}/></div>}
        <div className="space-y-1"><Label>Assigned signer</Label><Select value={signer} onValueChange={setSigner}><SelectTrigger aria-label="Assigned signer"><SelectValue placeholder="Choose a signer"/></SelectTrigger><SelectContent>{config.signers.map(person => <SelectItem key={person.id} value={String(person.id)}>{person.name}</SelectItem>)}</SelectContent></Select>{!config.signers.length && <p className="text-sm text-muted-foreground">An administrator must register an authorized signer and their certificate.</p>}</div>
        <div className="space-y-1"><Label htmlFor="signature-reason">Reason for signing</Label><Textarea id="signature-reason" value={reason} onChange={e => setReason(e.target.value)} required maxLength={1000}/></div>
        {recordId && <p className="text-xs text-muted-foreground">Version {version} is pinned to this request. A verified signed PDF becomes a new version and follows the document's approval process.</p>}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <Button type="submit" disabled={busy || !signer}>{busy ? 'Requesting...' : 'Request signature'}</Button>
      </form>}
  </DialogContent></Dialog>;
}

export function RequestSignatureButton({ title, sourceUrl }: {title: string; sourceUrl: string}) {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  if (!hasPermission(user, 'Platform_Core.request_digital_signature')) return null;
  return <><Button variant="outline" onClick={() => setOpen(true)}>Request signature</Button><SignatureRequestDialog open={open} onOpenChange={setOpen} title={title} sourceUrl={sourceUrl}/></>;
}

interface SigningSettings { enabled: boolean; provider: 'external' | 'pkcs12'; profile_key: string; instructions: string; ready: boolean; message: string; profiles: Array<{key:string;label:string;identity:string}> }
export function DigitalSignatureSettings() {
  const { token, user } = useAuth();
  const workspace = useWorkspace();
  const tab = useWorkspaceTab();
  const dirtyId = useId();
  const queryClient = useQueryClient();
  const query = useQuery({queryKey:['digital-signature-settings',token,user?.active_membership_id], queryFn:()=>signatureApi<SigningSettings>(token,'settings/')});
  const [draft, setDraft] = useState<SigningSettings | null>(null);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => () => { if (tab) workspace?.markDirty(tab.id, dirtyId, false); }, [workspace?.markDirty, tab?.id, dirtyId]);
  useEffect(() => { if (tab) workspace?.markDirty(tab.id, dirtyId, draft !== null); }, [workspace?.markDirty, tab?.id, dirtyId, draft]);
  const value = draft || query.data;
  if (query.isLoading) return <p role="status">Loading digital signature settings...</p>;
  if (query.isError) return <div role="alert"><p>{query.error.message}</p><Button variant="outline" onClick={()=>query.refetch()}>Retry</Button></div>;
  if (!value) return null;
  const update = (changes: Partial<SigningSettings>) => {setDraft({...value,...changes});setSaved(false);};
  return <section className="max-w-3xl space-y-5 rounded-lg border p-4" aria-label="Digital signature settings">
    <div><h2 className="font-semibold">Digital signatures</h2><p className="mt-1 text-sm text-muted-foreground">Shared by ERP documents, EDRMS and installed products. Signing certificates identify the signer or the organization; approval remains a separate decision.</p></div>
    <p role="status" className="rounded border p-3 text-sm"><strong>{query.data?.ready ? 'Ready to use' : 'Setup required'}</strong> · {query.data?.message}</p>
    <div className="flex items-center justify-between gap-3"><Label htmlFor="signing-enabled">Enable digital signatures</Label><Switch id="signing-enabled" checked={value.enabled} onCheckedChange={enabled=>update({enabled})}/></div>
    <div className="space-y-1"><Label>Signing method</Label><Select value={value.provider} onValueChange={provider=>update({provider:provider as SigningSettings['provider']})}><SelectTrigger aria-label="Signing method"><SelectValue/></SelectTrigger><SelectContent><SelectItem value="external">Return a PDF signed with a personal certificate</SelectItem><SelectItem value="pkcs12">Sign using a managed certificate</SelectItem></SelectContent></Select></div>
    <div className="space-y-1"><Label>Certificate profile</Label><Select value={value.profile_key || 'none'} onValueChange={profile_key=>update({profile_key:profile_key==='none'?'':profile_key})}><SelectTrigger aria-label="Certificate profile"><SelectValue/></SelectTrigger><SelectContent><SelectItem value="none">Not configured yet</SelectItem>{value.profiles.map(profile=><SelectItem key={profile.key} value={profile.key}>{profile.label} ({profile.identity === 'individual' ? 'Personal certificate' : 'Organization certificate'})</SelectItem>)}</SelectContent></Select>{!value.profiles.length && <p className="text-xs text-muted-foreground">Your administrator must provision a certificate profile before signing can be used. Private keys and passwords are never entered here or included in product packages.</p>}</div>
    <div className="space-y-1"><Label htmlFor="signing-instructions">Instructions for signers</Label><Textarea id="signing-instructions" value={value.instructions} onChange={e=>update({instructions:e.target.value})} maxLength={1000}/></div>
    <p className="text-sm text-muted-foreground">Grant “Can request digital signatures” and “Can apply digital signatures” through Roles and permissions. Signers also need access to the source document.</p>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}{saved && <p role="status" className="text-sm">Signing settings saved.</p>}
    <div className="flex flex-wrap gap-2"><Button disabled={busy} onClick={async()=>{setBusy(true);setError('');try{const result=await signatureApi<SigningSettings>(token,'settings/',{method:'PUT',body:JSON.stringify({enabled:value.enabled,provider:value.provider,profile_key:value.profile_key,instructions:value.instructions})});queryClient.setQueryData(['digital-signature-settings',token],result);void queryClient.invalidateQueries({queryKey:['digital-signature-capabilities']});setDraft(null);await query.refetch();setSaved(true);}catch(e){setError(e instanceof Error?e.message:'Could not save settings.');}finally{setBusy(false);}}}>{busy?'Saving...':'Save settings'}</Button><Button variant="outline" onClick={()=>query.refetch()}>Check setup</Button><Button variant="outline" asChild><Link href="/platform/signatures">Signature requests</Link></Button></div>
  </section>;
}
