import { useEffect, useState } from 'react';
import { Link } from 'wouter';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { signingApi } from '@/components/signing/api';

export function SigningRegistration() {
  const [values, setValues] = useState({organization_name: '', organization_code: '', name: '', email: '', password: ''});
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  return <main className="mx-auto max-w-lg space-y-5 p-6"><h1 className="text-2xl font-semibold">Create a signing organization</h1><p className="text-sm text-muted-foreground">Start an independent Digital Signature account. Your trial begins when you activate the organization by email.</p>
    <form className="space-y-4" onSubmit={async e => {e.preventDefault(); setBusy(true); setError(''); try {const result = await signingApi<{message: string}>(null, 'public/register/', {method: 'POST', body: JSON.stringify(values)}); setMessage(result.message); setValues({...values, password: ''});} catch (reason) {setError(reason instanceof Error ? reason.message : 'Registration failed.');} finally {setBusy(false);}}}>
      {(['organization_name', 'organization_code', 'name', 'email', 'password'] as const).map(field => <label className="block text-sm" key={field}>{({organization_name: 'Organization name', organization_code: 'Organization code (letters, numbers and hyphens)', name: 'Your name', email: 'Email', password: 'Password'})[field]}<Input required type={field === 'email' ? 'email' : field === 'password' ? 'password' : 'text'} autoComplete={field === 'password' ? 'new-password' : field === 'email' ? 'email' : 'off'} minLength={field === 'password' ? 10 : 1} value={values[field]} onChange={e => setValues({...values, [field]: e.target.value})}/></label>)}
      <Button disabled={busy || !!message}>{busy ? 'Creating account…' : 'Create organization'}</Button>
    </form>{error && <p role="alert" className="text-destructive">{error}</p>}{message && <p role="status" className="rounded border p-4">{message}</p>}<Link className="text-sm underline" href="/login">Sign in</Link>
  </main>;
}

export function SigningActivation() {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {window.history.replaceState(null, '', window.location.pathname);}, []);
  return <main className="mx-auto max-w-lg space-y-5 p-6"><h1 className="text-2xl font-semibold">Activate your organization</h1><p className="text-sm">Confirm activation to start the signing trial.</p><Button disabled={busy || !!message || !token} onClick={async () => {setBusy(true); setError(''); try {const result = await signingApi<{message: string; organization_code: string}>(null, 'public/activate/', {method: 'POST', body: JSON.stringify({token})}); setMessage(result.message); setCode(result.organization_code);} catch (reason) {setError(reason instanceof Error ? reason.message : 'Activation failed.');} finally {setBusy(false);}}}>Activate organization</Button>{message && <p role="status">{message}</p>}{error && <p role="alert" className="text-destructive">{error}</p>}{code && <Link className="underline" href={`/login/${encodeURIComponent(code)}`}>Sign in to your organization</Link>}</main>;
}
