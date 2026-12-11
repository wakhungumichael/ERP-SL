import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { useToast } from '@/hooks/use-toast';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { apiErrorFromResponse, formatApiError } from '@/lib/api-errors';

type Discount = { id: number; kind: string; customer_name: string; vehicle_type_name: string; charge: string };
type Preview = { count: number; rows: Omit<Discount, 'id' | 'kind'>[] };
const endpoint = '/api/commercial-weighbridge/discounts/legacy/';

export function LegacyDiscounts() {
  const { token } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [editing, setEditing] = useState<Discount | null>(null);
  const [removing, setRemoving] = useState<Discount | null>(null);
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState('');
  const fileInput = useRef<HTMLInputElement>(null);
  const queryKey = ['legacy-weighbridge-discounts', token];
  const { data = [], error, isLoading } = useQuery<Discount[]>({
    queryKey, enabled: !!token,
    queryFn: async () => {
      const response = await fetch(endpoint, { headers: { Authorization: `Token ${token}` } });
      if (!response.ok) throw await apiErrorFromResponse(response, 'Could not load legacy discounts.');
      return response.json();
    },
  });
  async function run(action: () => Promise<void>) {
    setBusy(true);
    try { await action(); }
    catch (error) { toast({ title: 'Discount update failed', description: formatApiError(error), variant: 'destructive' }); }
    finally { setBusy(false); }
  }
  async function importFile(apply: boolean) {
    if (!file) return;
    const body = new FormData(); body.append('file', file); body.append('apply', String(apply));
    const response = await fetch(endpoint, { method: 'POST', headers: { Authorization: `Token ${token}` }, body });
    if (!response.ok) throw await apiErrorFromResponse(response, 'Could not import discounts.');
    const result = await response.json();
    if (apply) {
      setPreview(null); setFile(null);
      if (fileInput.current) fileInput.current.value = '';
      await qc.invalidateQueries({ queryKey });
      toast({ title: `${result.count} discounts imported` });
    } else setPreview(result);
  }
  async function update(row: Discount, method: 'PATCH' | 'DELETE') {
    const response = await fetch(`${endpoint}${row.kind}/${row.id}/`, {
      method, headers: { Authorization: `Token ${token}`, 'Content-Type': 'application/json' },
      ...(method === 'PATCH' ? { body: JSON.stringify({ charge: row.charge }) } : {}),
    });
    if (!response.ok) throw await apiErrorFromResponse(response, 'Could not update discount.');
    setEditing(null); setRemoving(null);
    await qc.invalidateQueries({ queryKey });
    toast({ title: method === 'DELETE' ? 'Legacy discount removed' : 'Legacy discount updated' });
  }
  const filtered = data.filter(row => `${row.customer_name} ${row.vehicle_type_name} ${row.charge}`.toLowerCase().includes(search.toLowerCase()));
  return <section className="space-y-3 rounded-lg border bg-card p-4">
    <h3 className="font-semibold">Legacy customer discounts</h3>
    <p className="text-sm text-muted-foreground">These discounts also affect billing. Pricing rules take precedence, followed by a customer / vehicle type discount, then the customer default charge, then the vehicle type standard charge. A vehicle type discount applies even when the customer's general discount flag is off.</p>
    <div className="flex flex-wrap items-end gap-2">
      <div className="space-y-1 flex-1 min-w-[200px]"><Label htmlFor="discount-file">Import CSV or legacy JSON (up to 5 MB)</Label>
        <Input ref={fileInput} id="discount-file" type="file" accept=".csv,.json" disabled={busy} onChange={event => { setFile(event.target.files?.[0] || null); setPreview(null); }} /></div>
      <Button variant="outline" disabled={!file || busy} onClick={() => run(() => importFile(false))}>Preview import</Button>
    </div>
    <p className="text-xs text-muted-foreground">CSV columns: customer_phone, customer_name, vehicle_type, discounted_charge. Match by phone or a unique name; use vehicle type names from this organization. Blank vehicle_type sets the customer's default charge. Existing matching discounts are updated; other records remain in place. New pricing rules can override imported discounts.</p>
    <Input aria-label="Search legacy discounts" placeholder="Search customer, vehicle type or charge" value={search} onChange={event => setSearch(event.target.value)} />
    {error && <p role="alert" className="text-sm text-destructive">{formatApiError(error)}</p>}
    <div className="max-h-96 overflow-auto"><table className="w-full text-sm"><thead><tr className="border-b text-left"><th className="p-2">Customer</th><th className="p-2">Vehicle type</th><th className="p-2">Charge (KES)</th><th className="p-2">Actions</th></tr></thead>
      <tbody>{filtered.map(row => <tr key={`${row.kind}-${row.id}`} className="border-b"><td className="p-2">{row.customer_name}</td><td className="p-2">{row.vehicle_type_name}</td><td className="p-2 font-mono">{row.charge}</td><td className="p-2 whitespace-nowrap"><Button size="sm" variant="ghost" disabled={busy} onClick={() => setEditing({ ...row })}>Edit</Button><Button size="sm" variant="ghost" disabled={busy} onClick={() => setRemoving(row)}>Remove</Button></td></tr>)}</tbody>
    </table>{!isLoading && !error && !filtered.length && <p className="p-3 text-sm text-muted-foreground">No matching legacy discounts.</p>}{isLoading && <p className="p-3">Loading discounts…</p>}</div>
    <Dialog open={!!preview} onOpenChange={open => { if (!open && !busy) setPreview(null); }}><DialogContent className="max-w-xl"><DialogHeader><DialogTitle>Review {preview?.count} discounts</DialogTitle></DialogHeader>
      <p className="text-sm">Apply these charges to future pricing calculations. Existing transactions and invoices are not recalculated by this import.</p>
      <div className="max-h-80 overflow-auto text-sm">{preview?.rows.map((row, index) => <div key={index} className="border-b py-2">{row.customer_name} · {row.vehicle_type_name} · KES {row.charge}</div>)}</div>
      <DialogFooter><Button variant="outline" disabled={busy} onClick={() => setPreview(null)}>Cancel</Button><Button disabled={busy} onClick={() => run(() => importFile(true))}>Apply {preview?.count} discounts</Button></DialogFooter>
    </DialogContent></Dialog>
    <Dialog open={!!editing} onOpenChange={open => { if (!open && !busy) setEditing(null); }}><DialogContent><DialogHeader><DialogTitle>Edit legacy discount</DialogTitle></DialogHeader>
      <p>{editing?.customer_name} · {editing?.vehicle_type_name}</p><Label htmlFor="legacy-charge">Charge (KES)</Label><Input id="legacy-charge" type="number" min="0" step="0.01" value={editing?.charge || ''} onChange={event => setEditing(row => row && ({ ...row, charge: event.target.value }))} />
      <DialogFooter><Button disabled={busy || !editing || editing.charge === ''} onClick={() => editing && run(() => update(editing, 'PATCH'))}>Save charge</Button></DialogFooter>
    </DialogContent></Dialog>
    <Dialog open={!!removing} onOpenChange={open => { if (!open && !busy) setRemoving(null); }}><DialogContent><DialogHeader><DialogTitle>Remove legacy discount?</DialogTitle></DialogHeader>
      <p>{removing?.customer_name} · {removing?.vehicle_type_name}. Future pricing calculations will use the next applicable rate. Existing transactions and invoices are not recalculated here.</p>
      <DialogFooter><Button variant="outline" disabled={busy} onClick={() => setRemoving(null)}>Cancel</Button><Button variant="destructive" disabled={busy} onClick={() => removing && run(() => update(removing, 'DELETE'))}>Remove discount</Button></DialogFooter>
    </DialogContent></Dialog>
  </section>;
}
