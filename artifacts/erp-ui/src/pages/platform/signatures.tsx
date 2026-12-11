import { useEffect, useState } from 'react';
import { Link, useSearch } from 'wouter';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { ERPWorkspacePage } from '@/components/erp/workspace/workspace-page';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { SignatureRequestDialog, downloadSignatureFile, signatureApi, useSigningCapabilities } from '@/components/documents/digital-signatures';

interface SignatureRequest {
  id: string; title: string; reason: string; status: string; requested_by_name: string; assigned_to_name: string;
  created_at: string; signed_at: string | null; can_sign: boolean; can_cancel: boolean; source_module: string;
  source_id: string; source_version: number | null; signed_record_version: number | null; response_note: string;
  verification: { certificate_subject?: string; identity?: string; signature?: string };
}
const statuses: Record<string,string> = {pending:'Awaiting signature',signed:'Signed and verified',declined:'Declined',cancelled:'Cancelled'};
const date = (value: string) => new Date(value).toLocaleString('en-GB', { dateStyle:'medium', timeStyle:'short' });
export default function DigitalSignatures() {
  const { token, user } = useAuth();
  const search = useSearch();
  const [selected, setSelected] = useState<string | null>(new URLSearchParams(search).get('request'));
  useEffect(()=>setSelected(new URLSearchParams(search).get('request')),[search]);
  const [page, setPage] = useState(1);
  const [create, setCreate] = useState(false);
  const [note, setNote] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const capabilities = useSigningCapabilities();
  const access = !!(capabilities.data?.can_request || capabilities.data?.can_sign);
  const scope = [token,user?.active_membership_id,user?.active_role];
  const query = useQuery({queryKey:['digital-signature-requests',...scope,page], enabled:access,
    queryFn:()=>signatureApi<{count:number;results:SignatureRequest[]}>(token,`requests/?page=${page}`)});
  const detail = useQuery({queryKey:['digital-signature-request',...scope,selected],enabled:access&&!!selected,
    queryFn:()=>signatureApi<SignatureRequest>(token,`requests/${selected}/`)});
  useEffect(()=>{setError('');setNote('');setConfirmed(false);setFile(null);},[selected]);
  async function action(action: string) {
    setBusy(true);setError('');
    try {
      const data=new FormData();data.set('action',action);data.set('reason',note);data.set('confirmed',String(confirmed));if(file)data.set('file',file);
      await signatureApi(token,`requests/${selected}/`,{method:'POST',body:data});
      setConfirmed(false);setFile(null);void query.refetch();await detail.refetch();
    }catch(e){setError(e instanceof Error?e.message:'Could not complete this action.');}finally{setBusy(false);}
  }
  async function download(kind:'original'|'signed') {setError('');try{await downloadSignatureFile(token,selected!,kind);}catch(e){setError(e instanceof Error?e.message:'Could not download the PDF.');}}
  const item=detail.data;
  return <ERPWorkspacePage title="Digital signatures" description="Review PDFs assigned to you and follow the requests you created.">
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">{capabilities.data?.can_request&&<Button onClick={()=>setCreate(true)}>Request signature</Button>}{capabilities.data?.can_manage&&<Button variant="outline" asChild><Link href="/platform/organization-settings?section=digital-signatures">Signing settings</Link></Button>}<Button variant="outline" disabled={query.isFetching} onClick={()=>{void capabilities.refetch();if(access)void query.refetch();}}>Refresh</Button></div>
      {capabilities.isLoading?<p role="status">Checking access...</p>:capabilities.isError?<p role="alert">{capabilities.error.message}</p>:!access?<p>Your selected role cannot access signature requests.</p>:<>
        {!capabilities.data?.ready&&<p role="status" className="rounded border p-3 text-sm">{capabilities.data?.message}</p>}
        {query.isLoading?<p role="status">Loading requests...</p>:query.isError?<p role="alert">{query.error.message}</p>:query.data?.results.length?<ul className="divide-y rounded-lg border">{query.data.results.map(request=><li key={request.id} className="flex flex-wrap items-center justify-between gap-3 p-3"><div className="min-w-0"><strong className="block break-words">{request.title}</strong><p className="text-sm text-muted-foreground">{statuses[request.status]||request.status} · {request.assigned_to_name} · {date(request.created_at)}</p></div><Button variant="outline" onClick={()=>setSelected(request.id)}>Review request</Button></li>)}</ul>:<p>No signature requests yet.</p>}
        {!!query.data?.count&&<div className="flex items-center justify-end gap-2 text-sm"><span>Page {page} of {Math.ceil(query.data.count/25)}</span><Button variant="outline" disabled={page<=1} onClick={()=>setPage(p=>p-1)}>Previous</Button><Button variant="outline" disabled={page*25>=query.data.count} onClick={()=>setPage(p=>p+1)}>Next</Button></div>}
      </>}
    </div>
    <SignatureRequestDialog open={create} onOpenChange={setCreate} onRequested={()=>query.refetch()}/>
    <Dialog open={!!selected} onOpenChange={value=>{if(!value&&!busy)setSelected(null);}}><DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl"><DialogHeader><DialogTitle>Signature request</DialogTitle></DialogHeader>
      {detail.isLoading?<p role="status">Loading request...</p>:detail.isError?<p role="alert">{detail.error.message}</p>:item&&<div className="space-y-4">
        <h2 className="break-words font-semibold">{item.title}</h2><p>{statuses[item.status]}</p>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm"><dt>Requested by</dt><dd>{item.requested_by_name}</dd><dt>Assigned signer</dt><dd>{item.assigned_to_name}</dd><dt>Reason</dt><dd className="break-words">{item.reason}</dd>{item.source_version&&<><dt>Original version</dt><dd>{item.source_version}</dd></>}{item.signed_at&&<><dt>Signed on</dt><dd>{date(item.signed_at)}</dd><dt>Certificate identity</dt><dd className="break-words">{item.verification.certificate_subject}</dd><dt>Signing capacity</dt><dd>{item.verification.identity==='individual'?'Personal certificate':'For the organization'}</dd></>}{item.response_note&&<><dt>Response</dt><dd>{item.response_note}</dd></>}</dl>
        <div className="flex flex-wrap gap-2"><Button variant="outline" onClick={()=>download('original')}>Download original PDF</Button>{item.status==='signed'&&<Button onClick={()=>download('signed')}>Download signed PDF</Button>}{item.source_module==='records'&&<Button variant="outline" asChild><Link href={`/records/${item.source_id}`} onClick={()=>setSelected(null)}>Open source document{item.signed_record_version?` · Version ${item.signed_record_version}`:''}</Link></Button>}</div>
        {item.can_sign&&<div className="space-y-3 rounded border p-3"><p className="text-sm">Review the original PDF before signing. {capabilities.data?.provider==='pkcs12'&&capabilities.data.identity!=='individual'?'You will authorize use of the organization’s certificate. Your user account is recorded as the person authorizing it.':'Your personal signing certificate must be registered with the organization.'}</p>
          {capabilities.data?.provider==='external'&&<div className="space-y-1"><Label htmlFor="signed-return">Return signed PDF</Label><Input id="signed-return" type="file" accept="application/pdf,.pdf" onChange={e=>setFile(e.target.files?.[0]||null)}/><p className="text-xs text-muted-foreground">Add a certificate-based signature to the downloaded original. Keep its content unchanged.</p></div>}
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} className="mt-1"/>I reviewed this PDF and authorize this digital signature.</label>
          <div className="space-y-1"><Label htmlFor="signing-response">Response or reason for declining</Label><Textarea id="signing-response" value={note} onChange={e=>setNote(e.target.value)} maxLength={1000}/></div>
          <div className="flex flex-wrap gap-2"><Button disabled={busy||!confirmed||!capabilities.data?.ready||(capabilities.data?.provider==='external'&&!file)} onClick={()=>action('sign')}>{busy?'Processing...':capabilities.data?.provider==='external'?'Verify and save signed PDF':'Sign PDF'}</Button><Button variant="outline" disabled={busy||!note.trim()} onClick={()=>action('decline')}>Decline request</Button></div>
        </div>}
        {item.can_cancel&&<Button variant="outline" disabled={busy} onClick={()=>action('cancel')}>Cancel request</Button>}
        {error&&<p role="alert" className="text-sm text-destructive">{error}</p>}
      </div>}
    </DialogContent></Dialog>
  </ERPWorkspacePage>;
}
