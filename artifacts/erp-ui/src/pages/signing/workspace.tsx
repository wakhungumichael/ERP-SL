import { useState } from 'react';
import { Link } from 'wouter';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import { FieldPlacement, type Placement } from '@/components/signing/field-placement';
import { signingApi, signingBlob, saveBlob, type SigningOverview, type SigningRecord } from '@/components/signing/api';
import SigningAdministration from './administration';
import { SigningIdentityFields } from '@/components/signing/identity-fields';
import { SigningReassignment } from './reassignment';

interface Participant { user_id?: number; name: string; email: string; phone: string; kind: string; order: number; role: string }
const emptyParticipant = (): Participant => ({name: '', email: '', phone: '', kind: 'signer', order: 1, role: ''});
const stateLabel = (value: string) => value.replaceAll('_', ' ');

export default function SigningWorkspace() {
  const {token, user} = useAuth();
  const client = useQueryClient();
  const scope = [token, user?.active_membership_id, user?.active_role, user?.branch_id];
  const overview = useQuery({queryKey: ['signing-overview', ...scope], queryFn: () => signingApi<SigningOverview>(token, 'overview/')});
  const [tab, setTab] = useState('requests');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | null>(() => new URLSearchParams(window.location.search).get('request'));
  const [create, setCreate] = useState(false);
  const requests = useQuery({queryKey: ['signing-requests', ...scope, status, page], queryFn: () => signingApi<{count: number; results: SigningRecord[]}>(token, `signing-requests/?page=${page}&status=${status}`)});
  function refresh() { void client.invalidateQueries({queryKey: ['signing-overview']}); void client.invalidateQueries({queryKey: ['signing-requests']}); }
  const permissions = overview.data?.permissions ?? [];
  return <div className="mx-auto max-w-7xl space-y-6 p-4 md:p-6">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-xs font-medium uppercase tracking-widest text-muted-foreground">Digital Signature</p><h1 className="mt-1 text-2xl font-semibold">Document signing</h1><p className="mt-1 text-sm text-muted-foreground">Prepare documents, collect signatures and retain the evidence.</p></div>
      <div className="flex gap-2"><Button variant="outline" asChild><Link href="/signing/verify">Verify document</Link></Button>{permissions.includes('create') && <Button disabled={!overview.data?.enabled} onClick={() => setCreate(true)}>New signing request</Button>}</div></div>
    {overview.isLoading && <p role="status">Loading signing workspace…</p>}
    {overview.isError && <p role="alert" className="text-destructive">{overview.error.message}</p>}
    {overview.data && !overview.data.enabled && <div className="rounded-lg border bg-muted/40 p-4 text-sm">Digital Signature is disabled. An organization administrator can enable it in the Settings tab. An active module entitlement or signing subscription is also required.</div>}
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">{[
      ['Awaiting my action', overview.data?.awaiting_me ?? 0],
      ['Awaiting signatures', overview.data?.counts.pending_signature ?? 0],
      ['Partially signed', overview.data?.counts.partially_signed ?? 0],
      ['Completed', overview.data?.counts.completed ?? 0],
      ['Closed or failed', ['declined', 'rejected', 'cancelled', 'expired', 'failed', 'voided'].reduce((sum, state) => sum + (overview.data?.counts[state] ?? 0), 0)],
    ].map(([label, count]) => <div key={label} className="rounded-xl border bg-card p-4"><p className="text-xs text-muted-foreground">{label}</p><p className="mt-2 text-2xl font-semibold tabular-nums">{count}</p></div>)}</div>
    <div className="flex flex-wrap gap-2 border-b pb-3">{['requests', ...(permissions.includes('manage_providers') ? ['providers'] : []), ...(permissions.includes('manage_workflows') ? ['workflows'] : []), ...(permissions.includes('manage_settings') ? ['settings', 'integrations'] : []), ...(permissions.includes('manage_subscriptions') ? ['usage'] : [])].map(value => <Button key={value} variant={tab === value ? 'default' : 'ghost'} onClick={() => setTab(value)}>{value[0].toUpperCase() + value.slice(1)}</Button>)}</div>
    {tab === 'requests' ? <div className="space-y-4">
      <div className="flex items-center gap-3"><label className="text-sm">Status <select className="ml-2 rounded border bg-background p-2" value={status} onChange={e => {setStatus(e.target.value); setPage(1);}}>{['', 'draft', 'pending_signature', 'partially_signed', 'completed', 'declined', 'expired', 'cancelled', 'failed', 'voided'].map(value => <option key={value} value={value}>{value ? stateLabel(value) : 'All requests'}</option>)}</select></label><Button variant="outline" onClick={refresh}>Refresh</Button></div>
      {requests.isLoading && <p role="status">Loading signing requests…</p>}{requests.isError && <p role="alert" className="text-destructive">{requests.error.message}</p>}
      <div className="overflow-x-auto rounded-lg border"><table className="w-full text-left text-sm"><thead className="bg-muted/40"><tr>{['Document', 'Status', 'Assurance', 'Signing mode', 'Expires', ''].map((name, i) => <th key={i} className="px-4 py-3 font-medium">{name}</th>)}</tr></thead><tbody>
        {requests.data?.results.map(item => <tr key={item.id} className="border-t"><td className="px-4 py-3 font-medium">{item.title}</td><td className="px-4 py-3 capitalize">{stateLabel(item.status)}</td><td className="px-4 py-3">{stateLabel(item.assurance)}</td><td className="px-4 py-3 capitalize">{item.mode}</td><td className="px-4 py-3">{new Date(item.expires_at).toLocaleDateString()}</td><td className="px-4 py-3"><Button variant="outline" size="sm" onClick={() => setSelected(item.id)}>Open</Button></td></tr>)}
        {requests.data?.results.length === 0 && <tr><td colSpan={6} className="p-10 text-center text-muted-foreground">No signing requests in this view.</td></tr>}
      </tbody></table></div>
      <div className="flex items-center gap-3 text-sm"><Button variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button><span>Page {page} · {requests.data?.count ?? 0} requests</span><Button variant="outline" disabled={page * 30 >= (requests.data?.count ?? 0)} onClick={() => setPage(page + 1)}>Next</Button></div>
    </div> : overview.data && <SigningAdministration key={`${tab}:${scope.join(':')}`} tab={tab} overview={overview.data} onSaved={refresh}/>}
    {create && overview.data && <CreateRequest overview={overview.data} onClose={() => setCreate(false)} onCreated={id => {setCreate(false); setSelected(id); refresh();}}/>}
    {selected && overview.data && <RequestDetails key={`${selected}:${scope.join(':')}`} id={selected} overview={overview.data} onClose={() => setSelected(null)} onChanged={refresh}/>}
  </div>;
}

export function CreateRequest({overview, onClose, onCreated, source}: {overview: SigningOverview; onClose(): void; onCreated(id: string): void; source?: {title: string; file: File; module: string; recordId: string; documentId?: string}}) {
  const {token, user} = useAuth();
  const [title, setTitle] = useState(source?.title ?? '');
  const [file, setFile] = useState<File | null>(source?.file ?? null);
  const [category, setCategory] = useState('');
  const [workflow, setWorkflow] = useState('');
  const [reason, setReason] = useState('');
  const [mode, setMode] = useState('sequential');
  const [method, setMethod] = useState('click_to_sign');
  const [profile, setProfile] = useState('');
  const [participants, setParticipants] = useState<Participant[]>([emptyParticipant()]);
  const [fields, setFields] = useState<Placement[]>([]);
  const [step, setStep] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [version, setVersion] = useState<string | null>(null);
  const [created, setCreated] = useState<string | null>(null);
  const [conversion, setConversion] = useState<string | null>(null);
  const [convertedPdf, setConvertedPdf] = useState<Blob | null>(null);
  const [idempotencyKey] = useState(() => crypto.randomUUID());
  const [expiry, setExpiry] = useState('');
  const people = useQuery({queryKey: ['signing-participants', token, user?.active_membership_id, user?.active_role, user?.branch_id], queryFn: () => signingApi<Array<{id: number; name: string; email: string}>>(token, 'participants/')});
  const profiles = useQuery({queryKey: ['signing-profiles', token, user?.active_membership_id, user?.branch_id], queryFn: () => signingApi<Array<{id: string; name: string; method: string; active: boolean}>>(token, 'profiles/')});
  const workflows = useQuery({queryKey: ['signing-workflows', token, user?.active_membership_id, user?.branch_id], queryFn: () => signingApi<Array<{id: string; name: string; mode: string; active: boolean; steps: Array<{role: string; kind: string; order: number; category_condition: string}>}>>(token, 'workflows/')});
  const conversionStatus = useQuery({queryKey: ['signing-conversion', token, conversion], enabled: !!conversion,
    queryFn: () => signingApi<{status: string; document_version_id: string | null; error: string}>(token, `conversions/${conversion}/`),
    refetchInterval: query => ['pending', 'processing'].includes(query.state.data?.status ?? 'pending') ? 3000 : false});
  async function convertDocx() {
    if (!file) return;
    setBusy(true); setError('');
    try {
      if (conversionStatus.data?.status === 'completed' && conversionStatus.data.document_version_id) {
        setVersion(conversionStatus.data.document_version_id);
        setConvertedPdf(await signingBlob(token, `documents/${conversionStatus.data.document_version_id}/file/`));
        setStep(2);
      } else {
        const data = new FormData(); data.set('title', title); data.set('file', file);
        const result = await signingApi<{conversion_id: string}>(token, 'documents/', {method: 'POST', body: data});
        setConversion(result.conversion_id);
      }
    } catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not convert the document.');} finally {setBusy(false);}
  }
  function update(index: number, values: Partial<Participant>) {setParticipants(participants.map((p, i) => i === index ? {...p, ...values} : p));}
  async function save(submit: boolean) {
    if (!file) return;
    setBusy(true); setError('');
    try {
      let versionId = version;
      if (!versionId) {
        const data = new FormData(); data.set('title', title); data.set('file', file); data.set('category', category);
        if (source) {data.set('source_module', source.module); data.set('source_record_id', source.recordId); data.set('source_record_type', 'pdf_snapshot'); data.set('source_document_id', source.documentId ?? '');}
        const document = await signingApi<{id: string}>(token, 'documents/', {method: 'POST', body: data});
        versionId = document.id; setVersion(versionId);
      }
      let requestId = created;
      if (!requestId) {
        const result = await signingApi<SigningRecord>(token, 'signing-requests/', {method: 'POST', headers: {'Idempotency-Key': idempotencyKey}, body: JSON.stringify({document_version_id: versionId, reason, mode, method,
          ...(profile ? {profile_id: profile} : {}), ...(expiry ? {expires_at: new Date(expiry).toISOString()} : {}),
          ...(workflow ? {workflow_id: workflow} : {}),
          signatories: participants, fields})});
        requestId = result.id; setCreated(requestId);
      }
      if (submit) await signingApi(token, `signing-requests/${requestId}/`, {method: 'POST', body: JSON.stringify({action: 'submit'})});
      onCreated(requestId);
    } catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not save the signing request.');}
    finally {setBusy(false);}
  }
  return <Dialog open onOpenChange={open => {if (!open && !busy) onClose();}}><DialogContent className="max-h-[94dvh] overflow-y-auto sm:max-w-4xl"><DialogHeader><DialogTitle>New signing request</DialogTitle><DialogDescription>Step {step} of 2 · {step === 1 ? 'Choose the PDF and participants.' : 'Place fields and review the PDF.'}</DialogDescription></DialogHeader>
    {step === 1 ? <div className="space-y-4">
      <div><Label htmlFor="sign-title">Document title</Label><Input id="sign-title" value={title} maxLength={255} onChange={e => setTitle(e.target.value)}/></div>
      <div><Label htmlFor="sign-category">Document category</Label><Input id="sign-category" value={category} maxLength={80} onChange={e => {setCategory(e.target.value); setWorkflow('');}}/></div>
      <div><Label htmlFor="sign-file">PDF or DOCX document</Label><Input id="sign-file" type="file" accept="application/pdf,.pdf,.docx" onChange={e => {setFile(e.target.files?.[0] ?? null); setFields([]); setConversion(null); setVersion(null); setConvertedPdf(null);}}/></div>
      {file?.name.toLowerCase().endsWith('.docx') && <div className="space-y-2 rounded border p-3 text-sm"><p>DOCX is converted to PDF by the configured background service before signing.</p>{conversionStatus.data && <p role="status">Conversion: {conversionStatus.data.status} {conversionStatus.data.error}</p>}<Button disabled={busy || !title || ['pending', 'processing'].includes(conversionStatus.data?.status ?? '')} variant="outline" onClick={() => void convertDocx()}>{conversionStatus.data?.status === 'completed' ? 'Review converted PDF' : 'Convert to PDF'}</Button></div>}
      <div className="grid gap-3 sm:grid-cols-2"><label className="space-y-1 text-sm">Signing order<select className="block w-full rounded border bg-background p-2" value={mode} onChange={e => setMode(e.target.value)}><option value="sequential">Sequential</option><option value="parallel">Parallel</option></select></label>
        <label className="space-y-1 text-sm">Signature method<select className="block w-full rounded border bg-background p-2" value={method} onChange={e => {setMethod(e.target.value); setProfile('');}}>{overview.methods.map(value => <option key={value} value={value}>{stateLabel(value)}</option>)}</select></label></div>
      {method === 'certificate_based' && <label className="block text-sm">Certificate profile<select className="mt-1 block w-full rounded border bg-background p-2" value={profile} onChange={e => setProfile(e.target.value)}><option value="">Select a profile</option>{profiles.data?.filter(p => p.active && p.method === method).map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>}
      <div><Label htmlFor="sign-reason">Reason for signing</Label><Input id="sign-reason" value={reason} maxLength={1000} onChange={e => setReason(e.target.value)}/></div>
      <div><Label htmlFor="sign-expiry">Expiry (optional)</Label><Input id="sign-expiry" type="datetime-local" value={expiry} onChange={e => setExpiry(e.target.value)}/></div>
      <label className="block text-sm">Workflow template<select className="mt-1 block w-full rounded border bg-background p-2" value={workflow} onChange={e => {const template = workflows.data?.find(w => w.id === e.target.value); setWorkflow(e.target.value); setFields([]); if (template) {setMode(template.mode); setParticipants(template.steps.filter(step => !step.category_condition || step.category_condition === category).map(step => ({...emptyParticipant(), role: step.role, kind: step.kind, order: step.order})));}}}><option value="">Custom signing sequence</option>{workflows.data?.filter(w => w.active).map(w => <option key={w.id} value={w.id}>{w.name}</option>)}</select></label>
      <div className="space-y-3"><h3 className="font-medium">Participants</h3>{people.isError && <p role="alert">{people.error.message}</p>}{participants.map((p, i) => <fieldset key={i} className="space-y-3 rounded-lg border p-3"><legend className="px-1 text-sm">Participant {i + 1}</legend>
        <label className="block text-sm">Directory<select aria-label={`Participant ${i + 1} directory`} className="mt-1 block w-full rounded border bg-background p-2" value={p.user_id ?? ''} onChange={e => {const person = people.data?.find(person => person.id === Number(e.target.value)); update(i, person ? {user_id: person.id, name: person.name, email: person.email} : {user_id: undefined, name: '', email: ''});}}>
          <option value="">{overview.allow_external ? 'External participant' : 'Choose an internal participant'}</option>{people.data?.map(person => <option value={person.id} key={person.id}>{person.name} · {person.email || 'Email required in user profile'}</option>)}</select></label>
        <div className="grid gap-2 sm:grid-cols-3"><label className="text-sm">Full name<Input value={p.name} disabled={!!p.user_id} onChange={e => update(i, {name: e.target.value})}/></label><label className="text-sm">Email<Input type="email" value={p.email} disabled={!!p.user_id} onChange={e => update(i, {email: e.target.value})}/></label><label className="text-sm">Mobile number<Input type="tel" placeholder="+254712345678" value={p.phone} onChange={e => update(i, {phone: e.target.value})}/></label></div>
        <div className="flex flex-wrap items-end gap-2"><label className="text-sm">Action<select disabled={!!workflow} className="ml-2 rounded border bg-background p-2" value={p.kind} onChange={e => update(i, {kind: e.target.value})}><option value="signer">Sign</option><option value="approver">Approve</option><option value="witness">Witness</option></select></label><label className="text-sm">Order<Input disabled={!!workflow} className="w-20" type="number" min={1} max={100} value={p.order} onChange={e => update(i, {order: Number(e.target.value)})}/></label><label className="text-sm">Role<Input disabled={!!workflow} value={p.role} onChange={e => update(i, {role: e.target.value})}/></label>{participants.length > 1 && !workflow && <Button variant="ghost" onClick={() => {setParticipants(participants.filter((_, n) => n !== i)); setFields([]);}}>Remove</Button>}</div>
      </fieldset>)}{!workflow && <Button variant="outline" onClick={() => setParticipants([...participants, {...emptyParticipant(), order: participants.length + 1}])}>Add participant</Button>}</div>
      <Button disabled={!file || (file.name.toLowerCase().endsWith('.docx') && !convertedPdf) || !title.trim() || participants.length === 0 || participants.some(p => !p.name.trim() || !p.email.trim() || (!p.user_id && !overview.allow_external)) || (method === 'certificate_based' && !profile)} onClick={() => setStep(2)}>Review and place fields</Button>
    </div> : <div className="space-y-4">
      {file && <FieldPlacement file={convertedPdf ?? file} fields={fields} onChange={setFields} signatories={participants.map(p => p.name)} allowedTypes={method === 'certificate_based' ? ['signature', 'witness'] : undefined}/>}
      <p className="rounded border bg-muted/30 p-3 text-sm">{method === 'click_to_sign' ? 'Signing records explicit electronic acceptance. A completion record is added to the output PDF.' : 'The configured certificate signs the PDF. The audit records who authorized its use.'} Approval actions are recorded separately.</p>
      <div className="flex flex-wrap gap-2"><Button variant="outline" disabled={busy || !!version} onClick={() => setStep(1)}>Back</Button><Button variant="outline" disabled={busy} onClick={() => void save(false)}>Save draft</Button>{overview.permissions.includes('submit') && <Button disabled={busy} onClick={() => void save(true)}>{busy ? 'Saving…' : 'Send for signing'}</Button>}</div>
    </div>}{error && <p role="alert" className="text-destructive">{error}</p>}
  </DialogContent></Dialog>;
}

function RequestDetails({id, overview, onClose, onChanged}: {id: string; overview: SigningOverview; onClose(): void; onChanged(): void}) {
  const {token} = useAuth();
  const detail = useQuery({queryKey: ['signing-request', token, id], queryFn: () => signingApi<SigningRecord>(token, `signing-requests/${id}/`)});
  const [consent, setConsent] = useState(false);
  const [reviewed, setReviewed] = useState(false);
  const [pdf, setPdf] = useState<Blob | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [proof, setProof] = useState('');
  const [image, setImage] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [verification, setVerification] = useState('');
  const item = detail.data;
  const signer = item?.signatories?.find(s => s.user_id === overview.user_id && s.status === 'pending' && s.eligible);
  async function operation(task: () => Promise<unknown>) {
    setBusy(true); setError('');
    try {await task(); await detail.refetch(); onChanged(); setConsent(false);} catch (reason) {setError(reason instanceof Error ? reason.message : 'The action failed.');} finally {setBusy(false);}
  }
  const action = (value: string) => operation(() => signingApi(token, `signing-requests/${id}/`, {method: 'POST', body: JSON.stringify({action: value, signatory_id: signer?.id, consent, reason, values, proof, image})}));
  return <Dialog open onOpenChange={open => {if (!open && !busy) onClose();}}><DialogContent className="max-h-[94dvh] overflow-y-auto sm:max-w-4xl"><DialogHeader><DialogTitle>{item?.title ?? 'Signing request'}</DialogTitle><DialogDescription>{item ? `${stateLabel(item.status)} · ${stateLabel(item.assurance)}` : 'Loading signing details…'}</DialogDescription></DialogHeader>
    {detail.isError && <p role="alert">{detail.error.message}</p>}
    {item && <div className="space-y-4"><p className="text-sm">{item.reason}</p><div className="flex flex-wrap gap-2">
      {overview.permissions.includes('download') && <Button variant="outline" disabled={busy} onClick={() => void operation(async () => {const blob = await signingBlob(token, `signing-requests/${id}/files/original/`); setPdf(blob); setReviewed(true);})}>Review original PDF</Button>}
      {['completed', 'voided'].includes(item.status) && <>
        {overview.permissions.includes('download') && <Button variant="outline" onClick={() => void operation(async () => saveBlob(await signingBlob(token, `signing-requests/${id}/files/signed/`), `${id}-signed.pdf`))}>Download signed PDF</Button>}
        {overview.permissions.includes('view_audit') && <Button variant="outline" onClick={() => void operation(async () => {const evidence = await signingApi(token, `signing-requests/${id}/evidence/`); saveBlob(new Blob([JSON.stringify(evidence, null, 2)], {type: 'application/json'}), `${id}-evidence.json`);})}>Download evidence</Button>}
        {overview.permissions.includes('verify') && <Button variant="outline" onClick={() => void operation(async () => {const result = await signingApi<{result: string; reference: string}>(token, `signing-requests/${id}/verify/`, {method: 'POST'}); setVerification(`${stateLabel(result.result)} · Reference ${result.reference}`);})}>Verify</Button>}
      </>}
    </div>{pdf && <FieldPlacement readOnly file={pdf} fields={[]} onChange={() => {}} signatories={[]}/>}
    <div className="overflow-x-auto rounded border"><table className="w-full text-left text-sm"><thead><tr>{['Participant', 'Action', 'Order', 'Status'].map(value => <th className="p-3" key={value}>{value}</th>)}</tr></thead><tbody>{item.signatories?.map(s => <tr key={s.id} className="border-t"><td className="p-3">{s.name}<span className="block text-xs text-muted-foreground">{s.email}</span></td><td className="p-3">{s.kind}</td><td className="p-3">{s.order}</td><td className="p-3">{s.status}</td></tr>)}</tbody></table></div>
    {verification && <p role="status" className="break-all rounded border p-3 text-sm">{verification}</p>}
    {item.allow_delegation && ['draft', 'pending_signature', 'partially_signed'].includes(item.status) && <SigningReassignment item={item} actorId={overview.user_id} canReassign={item.requested_by === overview.user_id && overview.permissions.includes('submit')} onChanged={() => {void detail.refetch(); onChanged();}}/>}
    {signer && !['draft', 'completed', 'declined', 'cancelled', 'expired', 'failed', 'voided'].includes(item.status) && <div className="space-y-3 rounded-lg border p-4">
      <SigningIdentityFields method={signer.kind === 'approver' ? 'approval' : item.method} requiresOtp={item.requires_otp} token={token} challengePath={`signing-requests/${id}/challenge/`} challengeData={{signatory_id: signer.id}} onProof={setProof} onImage={setImage}/>
      {item.fields?.filter(field => field.signatory_id === signer.id && ['text', 'checkbox', 'designation'].includes(field.field_type)).map(field => <label className="block text-sm" key={field.id}>{field.field_type === 'checkbox' ? <><input type="checkbox" checked={values[field.id] === 'true'} onChange={e => setValues({...values, [field.id]: String(e.target.checked)})}/> Confirm checkbox {field.required ? '(required)' : ''}</> : <>{field.field_type} field {field.required ? '(required)' : ''}<Input value={values[field.id] ?? ''} onChange={e => setValues({...values, [field.id]: e.target.value})}/></>}</label>)}
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={consent} onChange={e => setConsent(e.target.checked)}/>I reviewed this PDF and authorize my {signer.kind === 'approver' ? 'approval' : 'signing action'}.</label>
      <label className="block text-sm">Reason (required for decline)<Input value={reason} onChange={e => setReason(e.target.value)}/></label>
      <div className="flex gap-2"><Button disabled={busy || !consent || !reviewed || (item.requires_otp && !proof) || (signer.kind !== 'approver' && ['drawn_signature', 'uploaded_signature'].includes(item.method) && !image) || !overview.permissions.includes(signer.kind === 'approver' ? 'approve' : 'sign')} onClick={() => void action('sign')}>{signer.kind === 'approver' ? 'Approve document' : 'Sign document'}</Button><Button variant="outline" disabled={busy || !reason.trim()} onClick={() => void action('decline')}>Decline</Button></div>
    </div>}
    {item.requested_by === overview.user_id && <div className="space-y-3">
      {item.status === 'draft' && overview.permissions.includes('submit') && <Button disabled={busy} onClick={() => void action('submit')}>Send for signing</Button>}
      {['pending_signature', 'partially_signed'].includes(item.status) && overview.permissions.includes('submit') && <Button variant="outline" disabled={busy} onClick={() => void action('resend')}>Resend invitations</Button>}
      {overview.permissions.includes('cancel') && ['draft', 'pending_signature', 'partially_signed', 'completed'].includes(item.status) && <div className="flex gap-2"><Input aria-label="Reason for closing request" placeholder="Reason for closing request" value={reason} onChange={e => setReason(e.target.value)}/><Button variant="outline" disabled={busy || !reason.trim()} onClick={() => void action(item.status === 'completed' ? 'void' : 'cancel')}>{item.status === 'completed' ? 'Void' : 'Cancel request'}</Button></div>}
    </div>}
    </div>}{error && <p role="alert" className="text-destructive">{error}</p>}
  </DialogContent></Dialog>;
}
