import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { signingApi } from '@/components/signing/api';

type Step = {role: string; kind: string; order: number; category_condition: string};
export function SigningWorkflowSettings() {
  const {token, user} = useAuth();
  const query = useQuery({queryKey: ['signing-workflows-admin', token, user?.active_membership_id, user?.branch_id], queryFn: () => signingApi<Array<{id: string; name: string; mode: string; active: boolean; steps: Step[]}>>(token, 'workflows/')});
  const [name, setName] = useState('');
  const [mode, setMode] = useState('sequential');
  const [steps, setSteps] = useState<Step[]>([{role: 'Signatory', kind: 'signer', order: 1, category_condition: ''}]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  function update(index: number, values: Partial<Step>) {setSteps(steps.map((s, i) => i === index ? {...s, ...values} : s));}
  return <div className="space-y-5"><div><h2 className="text-lg font-semibold">Signing workflow templates</h2><p className="mt-1 text-sm text-muted-foreground">Define signing roles and order. A category condition includes a step only when the document category matches.</p></div>
    {query.isError && <p role="alert">{query.error.message}</p>}{error && <p role="alert" className="text-destructive">{error}</p>}
    {query.data?.map(workflow => <div className="space-y-2 rounded-lg border p-4" key={workflow.id}><div className="flex items-center justify-between gap-2"><h3 className="font-semibold">{workflow.name} · {workflow.mode}</h3><Button variant="outline" size="sm" disabled={busy} onClick={async () => {setBusy(true); setError(''); try {await signingApi(token, `workflows/${workflow.id}/`, {method: 'PATCH', body: JSON.stringify({active: !workflow.active})}); await query.refetch();} catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not update template.');} finally {setBusy(false);}}}>{workflow.active ? 'Deactivate' : 'Activate'}</Button></div>{workflow.steps.map((step, i) => <p key={i} className="text-sm">{step.order}. {step.role} · {step.kind}{step.category_condition ? ` · category: ${step.category_condition}` : ''}</p>)}</div>)}
    <form className="space-y-4 rounded-xl border p-5" onSubmit={async e => {e.preventDefault(); setBusy(true); setError(''); try {await signingApi(token, 'workflows/', {method: 'POST', body: JSON.stringify({name, mode, steps})}); await query.refetch(); setName('');} catch (reason) {setError(reason instanceof Error ? reason.message : 'Could not save template.');} finally {setBusy(false);}}}>
      <h3 className="font-medium">New template</h3><label className="block text-sm">Template name<Input required value={name} maxLength={120} onChange={e => setName(e.target.value)}/></label><label className="block text-sm">Signing mode<select className="mt-1 rounded border bg-background p-2" value={mode} onChange={e => setMode(e.target.value)}><option value="sequential">Sequential</option><option value="parallel">Parallel</option></select></label>
      {steps.map((step, i) => <fieldset className="grid gap-2 rounded border p-3 sm:grid-cols-4" key={i}><legend className="px-1 text-sm">Step {i + 1}</legend><label className="text-sm">Role<Input required maxLength={80} value={step.role} onChange={e => update(i, {role: e.target.value})}/></label><label className="text-sm">Action<select className="block w-full rounded border bg-background p-2" value={step.kind} onChange={e => update(i, {kind: e.target.value})}>{['signer', 'approver', 'witness'].map(kind => <option key={kind}>{kind}</option>)}</select></label><label className="text-sm">Order<Input type="number" required min={1} max={100} value={step.order} onChange={e => update(i, {order: Number(e.target.value)})}/></label><label className="text-sm">Category condition<Input maxLength={80} value={step.category_condition} onChange={e => update(i, {category_condition: e.target.value})}/></label>{steps.length > 1 && <Button type="button" variant="ghost" onClick={() => setSteps(steps.filter((_, index) => index !== i))}>Remove step</Button>}</fieldset>)}
      <div className="flex gap-2"><Button type="button" variant="outline" onClick={() => setSteps([...steps, {role: '', kind: 'signer', order: steps.length + 1, category_condition: ''}])}>Add step</Button><Button disabled={busy || !name}>Save template</Button></div>
    </form>
  </div>;
}
