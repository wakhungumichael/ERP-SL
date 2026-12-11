import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { signingApi } from '@/components/signing/api';

type Channels = {email_enabled: boolean; sms_enabled: boolean; invite_by_email: boolean; invite_by_sms: boolean; otp_channel: string; sms_configuration: string | null};
type Config = {id: string; provider: string; adapter: string; active: boolean; environment: string};
export function SigningNotificationSettings() {
  const {token, user} = useAuth();
  const key = [token, user?.active_membership_id, user?.active_role, user?.branch_id];
  const query = useQuery({queryKey: ['signing-channels', ...key], queryFn: () => signingApi<Channels>(token, 'notification-settings/')});
  const configs = useQuery({queryKey: ['signing-messaging-configs', ...key], queryFn: () => signingApi<Config[]>(token, 'provider-configurations/')});
  const [draft, setDraft] = useState<Channels | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const value = draft ?? query.data;
  return <section className="max-w-2xl space-y-4 rounded-xl border p-5"><h2 className="text-lg font-semibold">Email and SMS channels</h2><p className="text-sm text-muted-foreground">Enable each channel independently. Verification codes use the selected channel. SMS requires an active provider configuration and a participant phone number in international format.</p>
    {query.isLoading && <p role="status">Loading notification settings…</p>}{query.isError && <p role="alert">{query.error.message}</p>}{error && <p role="alert" className="text-destructive">{error}</p>}{saved && <p role="status">Notification settings saved.</p>}
    {value && <><div className="grid gap-2 sm:grid-cols-2">{(['email_enabled', 'sms_enabled', 'invite_by_email', 'invite_by_sms'] as const).map(field => <label key={field} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={value[field]} onChange={e => {setSaved(false); setDraft({...value, [field]: e.target.checked});}}/>{({email_enabled: 'Enable email', sms_enabled: 'Enable SMS', invite_by_email: 'Send invitations by email', invite_by_sms: 'Send invitations by SMS'})[field]}</label>)}</div>
      <label className="block text-sm">Verification code channel<select className="mt-1 block w-full rounded border bg-background p-2" value={value.otp_channel} onChange={e => setDraft({...value, otp_channel: e.target.value})}><option value="email">Email</option><option value="sms">SMS</option></select></label>
      <label className="block text-sm">SMS provider configuration<select className="mt-1 block w-full rounded border bg-background p-2" value={value.sms_configuration ?? ''} onChange={e => setDraft({...value, sms_configuration: e.target.value || null})}><option value="">Choose a gateway</option>{configs.data?.filter(c => c.adapter === 'generic_http_sms').map(c => <option key={c.id} value={c.id}>{c.provider} · {c.environment} · {c.active ? 'Active' : 'Inactive'}</option>)}</select></label>
      <Button disabled={busy} onClick={async () => {setBusy(true); setError(''); setSaved(false); try {await signingApi(token, 'notification-settings/', {method: 'PUT', body: JSON.stringify(value)}); await query.refetch(); setDraft(null); setSaved(true);} catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not save delivery channels.');} finally {setBusy(false);}}}>Save delivery channels</Button>
    </>}
  </section>;
}

export function SmsGatewaySetup() {
  const {token, user} = useAuth();
  const key = [token, user?.active_membership_id, user?.active_role, user?.branch_id];
  const providers = useQuery({queryKey: ['signing-sms-providers', ...key], queryFn: () => signingApi<Array<{code: string; name: string; category: string}>>(token, 'providers/')});
  const configs = useQuery({queryKey: ['signing-sms-configurations', ...key], queryFn: () => signingApi<Config[]>(token, 'provider-configurations/')});
  const history = useQuery({queryKey: ['signing-message-history', ...key], queryFn: () => signingApi<Array<{id: string; purpose: string; status: string; attempts: number; response_code: number | null; error: string}>>(token, 'messages/')});
  const [provider, setProvider] = useState('');
  const [endpoint, setEndpoint] = useState('');
  const [sender, setSender] = useState('');
  const [environment, setEnvironment] = useState('sandbox');
  const [format, setFormat] = useState('json');
  const [auth, setAuth] = useState('bearer');
  const [recipientField, setRecipientField] = useState('to');
  const [messageField, setMessageField] = useState('message');
  const [senderField, setSenderField] = useState('from');
  const [responseField, setResponseField] = useState('');
  const [extra, setExtra] = useState('{}');
  const [idempotency, setIdempotency] = useState('');
  const [cost, setCost] = useState('0');
  const [credentials, setCredentials] = useState('');
  const [selected, setSelected] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  async function run(task: () => Promise<unknown>) {setBusy(true); setError(''); setMessage(''); try {await task();} catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not configure SMS.');} finally {setBusy(false);}}
  return <section className="space-y-4 rounded-xl border p-5"><h2 className="text-lg font-semibold">SMS gateway integration</h2><p className="max-w-3xl text-sm text-muted-foreground">Connect a provider that accepts JSON or form POST requests. Configure its API field names and authentication using its documentation. Add the provider in the directory above; a platform operator must approve its HTTPS host.</p>
    {error && <p role="alert" className="text-destructive">{error}</p>}{message && <p role="status">{message}</p>}
    <form className="space-y-3" onSubmit={e => {e.preventDefault(); void run(async () => {const result = await signingApi<{id: string}>(token, 'provider-configurations/', {method: 'POST', body: JSON.stringify({provider, adapter: 'generic_http_sms', api_base_url: endpoint, sender_id: sender, environment, message_format: format, auth_method: auth, recipient_field: recipientField, message_field: messageField, sender_field: senderField, response_id_field: responseField, static_payload: JSON.parse(extra), idempotency_header: idempotency, supports_idempotency: !!idempotency, transaction_cost: cost})}); setSelected(result.id); await configs.refetch(); setMessage('SMS configuration saved inactive. Save credentials, then activate it.');});}}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label className="text-sm">Provider<select required className="block w-full rounded border bg-background p-2" value={provider} onChange={e => setProvider(e.target.value)}><option value="">Choose a provider</option>{providers.data?.map(p => <option key={p.code} value={p.code}>{p.name}</option>)}</select></label>
        <label className="text-sm">HTTPS API endpoint<Input required type="url" value={endpoint} onChange={e => setEndpoint(e.target.value)}/></label>
        <label className="text-sm">Sender ID<Input value={sender} onChange={e => setSender(e.target.value)}/></label>
        <label className="text-sm">Environment<select className="block w-full rounded border bg-background p-2" value={environment} onChange={e => setEnvironment(e.target.value)}><option value="sandbox">Sandbox</option><option value="production">Production</option></select></label>
        <label className="text-sm">Request format<select className="block w-full rounded border bg-background p-2" value={format} onChange={e => setFormat(e.target.value)}><option value="json">JSON</option><option value="form">Form</option></select></label>
        <label className="text-sm">Authentication<select className="block w-full rounded border bg-background p-2" value={auth} onChange={e => setAuth(e.target.value)}><option value="bearer">Bearer token</option><option value="basic">HTTP Basic</option><option value="custom">Custom headers or fields</option></select></label>
        {([['Recipient field', recipientField, setRecipientField], ['Message field', messageField, setMessageField], ['Sender field', senderField, setSenderField], ['Response ID field (optional)', responseField, setResponseField], ['Idempotency header (if supported)', idempotency, setIdempotency], ['Cost per SMS (KES)', cost, setCost]] as const).map(([label, value, setValue]) => <label key={label} className="text-sm">{label}<Input value={value} onChange={e => setValue(e.target.value)}/></label>)}
      </div><label className="block text-sm">Additional non-secret API fields (JSON)<Input value={extra} onChange={e => setExtra(e.target.value)}/></label><Button disabled={busy || !provider || !endpoint}>Save SMS gateway</Button>
    </form>
    <div className="space-y-3 border-t pt-4"><h3 className="font-medium">Credentials and activation</h3><label className="block text-sm">SMS configuration<select className="mt-1 block w-full rounded border bg-background p-2" value={selected} onChange={e => setSelected(e.target.value)}><option value="">Choose a gateway</option>{configs.data?.filter(c => c.adapter === 'generic_http_sms').map(c => <option key={c.id} value={c.id}>{c.provider} · {c.environment} · {c.active ? 'Active' : 'Inactive'}</option>)}</select></label>
      <label className="block text-sm">Credentials as JSON (encrypted on save)<Input type="password" autoComplete="new-password" placeholder='{"token":"…"} or {"headers":{"apiKey":"…"},"payload":{"username":"…"}}' value={credentials} onChange={e => setCredentials(e.target.value)}/></label>
      <div className="flex flex-wrap gap-2"><Button disabled={busy || !selected || !credentials} variant="outline" onClick={() => void run(async () => {await signingApi(token, `provider-configurations/${selected}/`, {method: 'POST', body: JSON.stringify({credentials: JSON.parse(credentials)})}); setCredentials(''); setMessage('Gateway credentials encrypted and saved.');})}>Save credentials</Button><Button disabled={busy || !selected} variant="outline" onClick={() => void run(async () => {const config = configs.data?.find(c => c.id === selected); await signingApi(token, `provider-configurations/${selected}/`, {method: 'PATCH', body: JSON.stringify({active: !config?.active})}); await configs.refetch(); setMessage(config?.active ? 'SMS gateway deactivated.' : 'SMS gateway activated. Enable SMS in the Settings tab when ready.');})}>Toggle gateway activation</Button><Button disabled={busy || !selected} variant="outline" onClick={() => void run(async () => {await signingApi(token, `provider-configurations/${selected}/`, {method: 'POST', body: JSON.stringify({action: 'test'})}); setMessage('Gateway settings validated. Send a signing invitation to confirm provider acceptance.');})}>Validate settings</Button></div>
    </div><h3 className="font-medium">Recent SMS transactions</h3><Button variant="ghost" onClick={() => void history.refetch()}>Refresh delivery history</Button>{history.isError && <p role="alert">{history.error.message}</p>}
    <div className="overflow-x-auto rounded border"><table className="w-full text-left text-sm"><thead><tr>{['Purpose', 'Status', 'Attempts', 'HTTP', 'Details'].map(v => <th className="p-3" key={v}>{v}</th>)}</tr></thead><tbody>{history.data?.map(row => <tr className="border-t" key={row.id}><td className="p-3">{row.purpose}</td><td className="p-3">{row.status}</td><td className="p-3">{row.attempts}</td><td className="p-3">{row.response_code ?? '—'}</td><td className="p-3">{row.error}</td></tr>)}</tbody></table></div>
  </section>;
}
