import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { signingApi, type SigningRecord } from '@/components/signing/api';

export function SigningReassignment({item, actorId, canReassign, onChanged}: {item: SigningRecord; actorId: number; canReassign: boolean; onChanged(): void}) {
  const {token, user} = useAuth();
  const [step, setStep] = useState('');
  const [target, setTarget] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const people = useQuery({queryKey: ['signing-reassignment-people', token, user?.active_membership_id, user?.branch_id], queryFn: () => signingApi<Array<{id: number; name: string; email: string}>>(token, 'participants/')});
  const pending = item.signatories?.filter(s => s.status === 'pending' && (canReassign || s.user_id === actorId)) ?? [];
  if (!pending.length) return null;
  return <fieldset className="space-y-3 rounded-lg border p-4"><legend className="px-1 text-sm font-medium">{canReassign ? 'Reassign a pending step' : 'Delegate your pending step'}</legend>
    <label className="block text-sm">Participant step<select className="block w-full rounded border bg-background p-2" value={step} onChange={e => setStep(e.target.value)}><option value="">Choose a pending step</option>{pending.map(s => <option key={s.id} value={s.id}>{s.name} · {s.kind} · order {s.order}</option>)}</select></label>
    <label className="block text-sm">Assign to<select className="block w-full rounded border bg-background p-2" value={target} onChange={e => setTarget(e.target.value)}><option value="">Choose an internal participant</option>{people.data?.map(person => <option value={person.id} key={person.id}>{person.name} · {person.email}</option>)}</select></label>
    <label className="block text-sm">Reason<Input required value={reason} onChange={e => setReason(e.target.value)}/></label>
    <Button disabled={busy || !step || !target || !reason.trim()} variant="outline" onClick={async () => {setBusy(true); setError(''); try {await signingApi(token, `signing-requests/${item.id}/`, {method: 'POST', body: JSON.stringify({action: canReassign ? 'reassign' : 'delegate', signatory_id: step, target_user_id: Number(target), reason})}); onChanged(); setReason('');} catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not reassign the step.');} finally {setBusy(false);}}}>{canReassign ? 'Reassign step' : 'Delegate step'}</Button>
    {people.isError && <p role="alert">{people.error.message}</p>}{error && <p role="alert" className="text-destructive">{error}</p>}
  </fieldset>;
}
