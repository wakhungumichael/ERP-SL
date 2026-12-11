import { useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { FieldPlacement } from '@/components/signing/field-placement';
import { signingApi, signingBlob } from '@/components/signing/api';
import { SigningIdentityFields } from '@/components/signing/identity-fields';

type Invitation = {title: string; name: string; kind: string; method: string; requires_otp: boolean; expires_at: string; eligible: boolean; fields: Array<{id: string; field_type: string; required: boolean}>};
export function SigningInvitation() {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '');
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const [pdf, setPdf] = useState<Blob | null>(null);
  const [consent, setConsent] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [proof, setProof] = useState('');
  const [image, setImage] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    window.history.replaceState(null, '', window.location.pathname);
    let cancelled = false;
    void signingApi<Invitation>(null, 'public/invitation/', {method: 'POST', body: JSON.stringify({token})}).then(result => {if (!cancelled) setInvitation(result);}).catch(reason => {if (!cancelled) setError(reason.message);});
    return () => {cancelled = true;};
  }, [token]);
  async function act(action: string) {
    setBusy(true); setError('');
    try {
      const result = await signingApi<{message: string}>(null, 'public/action/', {method: 'POST', body: JSON.stringify({token, action, consent, reason, values, proof, image})});
      setMessage(result.message); setInvitation(null); setPdf(null);
    } catch (reason) {setError(reason instanceof Error ? reason.message : 'Your action could not be recorded.');} finally {setBusy(false);}
  }
  return <main className="mx-auto max-w-4xl space-y-5 p-5"><p className="text-sm font-medium text-muted-foreground">SL Digital Signature</p><h1 className="text-2xl font-semibold">{invitation?.title ?? 'Document signing'}</h1>
    {error && <p role="alert" className="text-destructive">{error}</p>}{message && <p role="status" className="rounded border p-4">{message}</p>}
    {invitation && <><p className="text-sm">Invited participant: {invitation.name} · {invitation.kind} · expires {new Date(invitation.expires_at).toLocaleString()}</p><p className="text-sm text-muted-foreground">This action records electronic acceptance. It does not create a certificate-based digital signature.</p>
      <Button disabled={busy} variant="outline" onClick={async () => {setBusy(true); try {setPdf(await signingBlob(null, 'public/invitation/', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({token, action: 'file'})}));} catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not load document.');} finally {setBusy(false);}}}>Review PDF</Button>
      {pdf && <FieldPlacement readOnly file={pdf} fields={[]} onChange={() => {}} signatories={[]}/>}
      <SigningIdentityFields method={invitation.kind === 'approver' ? 'approval' : invitation.method} requiresOtp={invitation.requires_otp} token={null} challengePath="public/challenge/" challengeData={{token}} onProof={setProof} onImage={setImage}/>
      {invitation.fields.filter(f => ['text', 'checkbox', 'designation'].includes(f.field_type)).map(field => <label key={field.id} className="block text-sm">{field.field_type === 'checkbox' ? <><input type="checkbox" checked={values[field.id] === 'true'} onChange={e => setValues({...values, [field.id]: String(e.target.checked)})}/> Confirm checkbox {field.required ? '(required)' : ''}</> : <>{field.field_type} field {field.required ? '(required)' : ''}<Input value={values[field.id] ?? ''} onChange={e => setValues({...values, [field.id]: e.target.value})}/></>}</label>)}
      <label className="flex items-start gap-2 text-sm"><input className="mt-1" type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)}/>I reviewed this PDF and authorize my {invitation.kind === 'approver' ? 'approval' : 'signing action'}.</label>
      <label className="block text-sm">Reason (required for decline)<Input value={reason} onChange={e => setReason(e.target.value)}/></label>
      {!invitation.eligible && <p role="status">An earlier participant must act before your turn.</p>}
      <div className="flex gap-2"><Button disabled={busy || !consent || !pdf || !invitation.eligible || (invitation.requires_otp && !proof) || (invitation.kind !== 'approver' && ['drawn_signature', 'uploaded_signature'].includes(invitation.method) && !image)} onClick={() => void act('sign')}>{invitation.kind === 'approver' ? 'Approve document' : 'Sign document'}</Button><Button variant="outline" disabled={busy || !reason.trim() || !invitation.eligible} onClick={() => void act('decline')}>Decline</Button></div>
    </>}
  </main>;
}

export function SigningVerification() {
  const [reference, setReference] = useState('');
  const [hash, setHash] = useState('');
  const [result, setResult] = useState<{recorded_result: string; status: string; assurance: string; evidence_valid: boolean; document_match: boolean | null; note: string} | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [hashing, setHashing] = useState(false);
  const hashGeneration = useRef(0);
  return <main className="mx-auto max-w-2xl space-y-5 p-5"><p className="text-sm font-medium text-muted-foreground">SL Digital Signature</p><h1 className="text-2xl font-semibold">Verify a signing record</h1><p className="text-sm text-muted-foreground">Enter the reference from the signing evidence. Select a PDF to compare its hash; the file remains on your device.</p>
    <form className="space-y-4" onSubmit={async e => {e.preventDefault(); setBusy(true); setError(''); setResult(null); try {setResult(await signingApi(null, 'public/verify/', {method: 'POST', body: JSON.stringify({reference, sha256: hash})}));} catch (reason) {setError(reason instanceof Error ? reason.message : 'Verification failed.');} finally {setBusy(false);}}}>
      <label className="block text-sm">Verification reference<Input required value={reference} onChange={e => setReference(e.target.value)}/></label>
      <label className="block text-sm">PDF to compare (optional)<Input type="file" accept="application/pdf,.pdf" onChange={async e => {setHash(''); setError(''); setResult(null); const generation = ++hashGeneration.current; const file = e.target.files?.[0]; setHashing(!!file); if (!file) return; try {if (file.size > 50 * 1024 * 1024) throw new Error('Choose a PDF no larger than 50 MB.'); const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer()); if (generation === hashGeneration.current) setHash(Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join(''));} catch (reason) {if (generation === hashGeneration.current) setError(reason instanceof Error ? reason.message : 'The selected file could not be hashed.');} finally {if (generation === hashGeneration.current) setHashing(false);}}}/></label>
      <Button disabled={busy || hashing || !reference}>{hashing ? 'Reading PDF…' : busy ? 'Checking…' : 'Check record'}</Button>
    </form>{error && <p role="alert" className="text-destructive">{error}</p>}{result && <div role="status" className="space-y-2 rounded-xl border p-5"><p>Recorded result: {result.recorded_result.replaceAll('_', ' ')}</p><p>Request status: {result.status}</p><p>Assurance: {result.assurance.replaceAll('_', ' ')}</p><p>Evidence integrity: {result.evidence_valid ? 'Verified' : 'Failed'}</p><p>Document comparison: {result.document_match === null ? 'No PDF selected' : result.document_match ? 'Matches recorded output' : 'Does not match recorded output'}</p><p className="text-sm text-muted-foreground">{result.note}</p></div>}
  </main>;
}
