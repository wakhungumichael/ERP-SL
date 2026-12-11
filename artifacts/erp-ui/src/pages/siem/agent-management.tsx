import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { useWorkspaceTab } from '@/context/workspace-context';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useToast } from '@/hooks/use-toast';
import { formatApiError } from '@/lib/api-errors';

type Operation = { id: string; action: string; status: string; message: string; target: Record<string,string>;
  agent_id: string; key_available: boolean; key_expires_at: string | null; created_at: string };
type Status = { count: number; results: Operation[]; configured: boolean; enrollment_enabled?: boolean;
  capabilities: Record<string,boolean>; group_prefix?: string; agent_prefix?: string };
type Profile = { configured: boolean; enabled: boolean; route_current: boolean; username: string; enrollment_enabled: boolean;
  group_prefix: string; agent_prefix: string; connection_id: string };
const initial = {username:'', password:'', enabled:false, enrollment_enabled:false, group_prefix:'erp-', agent_prefix:'erp-', confirm_dedicated:false};
const select = 'h-9 rounded-md border bg-background px-2 text-sm';

export default function AgentManagement({source, mode}:{source:string;mode:'configuration'|'groups'|'endpoints'|'enrollment'}) {
  const {token,user,role}=useAuth(), active=useWorkspaceTab()?.active!==false, cache=useQueryClient(), {toast}=useToast();
  const can=(permission:string)=>role==='superadmin'||role==='tenant_admin'||(Array.isArray(user?.permissions)&&user.permissions.includes(`SL_SIEM.${permission}`));
  const scope=[token,user?.organization_id,user?.active_membership_id,user?.active_role_group_name,source];
  const scopeKey=JSON.stringify(scope), current=useRef(scopeKey); current.current=scopeKey;
  const [form,setForm]=useState(initial),[action,setAction]=useState('create_group'),[group,setGroup]=useState(''),[name,setName]=useState(''),[ip,setIp]=useState('any');
  const [endpoint,setEndpoint]=useState(''),[search,setSearch]=useState(''),[note,setNote]=useState(''),[confirm,setConfirm]=useState(false);
  const [requestId,setRequestId]=useState(()=>crypto.randomUUID()),[last,setLast]=useState<Operation|null>(null),[key,setKey]=useState(''),[page,setPage]=useState(1);
  const request=async <T,>(path:string,body?:unknown,method='POST',signal?:AbortSignal):Promise<T>=>{
    const response=await fetch(`/api/siem/${path}${path.includes('?')?'&':'?'}source=${source}`,{method:body?method:'GET',signal,
      headers:{Authorization:`Token ${token}`,'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});
    const payload=await response.json().catch(()=>null);
    if(!response.ok){if(payload?.id&&payload?.status)return payload as T;throw new Error(formatApiError(payload,'The security management request could not be completed.'));}
    return payload as T;
  };
  const operations=useQuery({queryKey:['siem','agent-management',...scope,page],enabled:Boolean(token&&active&&source==='wazuh'&&mode!=='configuration'&&can('view_endpoint')),
    queryFn:({signal})=>request<Status>(`management/operations/?page=${page}`,undefined,'GET',signal),refetchInterval:active?15_000:false});
  const profile=useQuery({queryKey:['siem','management-profile',...scope],enabled:Boolean(token&&active&&source==='wazuh'&&mode==='configuration'&&can('configure_wazuh_management')),
    queryFn:({signal})=>request<Profile>('management/profile/',undefined,'GET',signal)});
  const [debounced,setDebounced]=useState('');
  useEffect(()=>{const timer=setTimeout(()=>setDebounced(search),350);return()=>clearTimeout(timer);},[search]);
  const endpoints=useQuery({queryKey:['siem','assignment-endpoints',...scope,debounced],enabled:Boolean(token&&active&&source==='wazuh'&&action==='assign_group'&&mode!=='configuration'&&can('assign_wazuh_group')),
    queryFn:({signal})=>request<{results:{id:string;hostname:string;agent_id:string}[]}>(`endpoints/?page_size=100&search=${encodeURIComponent(debounced)}`,undefined,'GET',signal)});
  const groups=useQuery({queryKey:['siem','assignment-groups',...scope],enabled:Boolean(token&&active&&source==='wazuh'&&mode!=='configuration'&&can('assign_wazuh_group')),
    queryFn:({signal})=>request<{results:{id:string;name:string}[]}>('groups/?page_size=200',undefined,'GET',signal)});
  useEffect(()=>{
    const capabilities=operations.data?.capabilities;if(!capabilities)return;
    const available=['create_group','assign_group','enroll_agent'].filter(value=>capabilities[value]&&(mode!=='enrollment'||value==='enroll_agent'));
    setAction(previous=>available.includes(previous)?previous:available[0]??previous);
  },[operations.data?.capabilities,mode]);
  useEffect(()=>{setForm(initial);setGroup('');setEndpoint('');setName('');setIp('any');setSearch('');setNote('');setConfirm(false);setLast(null);setKey('');setCollecting(false);setPage(1);setRequestId(crypto.randomUUID());setAction(mode==='enrollment'?'enroll_agent':mode==='endpoints'?'assign_group':'create_group');},[scopeKey,mode]);
  useEffect(()=>{if(profile.data)setForm({...initial,...profile.data,password:'',confirm_dedicated:false});},[profile.data]);
  useEffect(()=>{if(!key)return;const timer=setTimeout(()=>setKey(''),60_000);return()=>clearTimeout(timer);},[key]);
  const save=useMutation({mutationFn:()=>request<Profile>('management/profile/',form,'PUT'),onMutate:()=>({scope:current.current}),
    onSuccess:async(_v,_a,context)=>{if(context?.scope!==current.current)return;setForm(previous=>({...previous,password:'',confirm_dedicated:false}));await cache.invalidateQueries({queryKey:['siem','management-profile']});await cache.invalidateQueries({queryKey:['siem','agent-management']});toast({title:'Management settings saved'});},
    onError:(error:Error)=>toast({title:'Settings need attention',description:error.message,variant:'destructive'})});
  const run=useMutation({mutationFn:()=>request<Operation>('management/operations/',{request_id:requestId,action,note,confirm,
      ...(action==='create_group'?{group}:action==='assign_group'?{group,endpoint_id:endpoint}:{name,ip})}),
    onMutate:()=>({scope:current.current}),onSuccess:async(data,_v,context)=>{if(context?.scope!==current.current)return;setLast(data);setConfirm(false);await cache.invalidateQueries({queryKey:['siem','agent-management']});await cache.invalidateQueries({queryKey:['siem','assignment-groups']});await cache.invalidateQueries({queryKey:['siem','groups']});},
    onError:(error:Error)=>toast({title:'Action not confirmed',description:error.message+' Keep this request identifier when checking its status.',variant:'destructive'})});
  const [collecting,setCollecting]=useState(false);
  const collect=async(id:string)=>{
    const requestedScope=current.current;setCollecting(true);
    try{
      // Keep the one-time secret out of the query/mutation cache and browser storage.
      const data=await request<{key:string;agent_id:string}>(`management/operations/${id}/key/`,{confirm_collect:true});
      if(requestedScope!==current.current)return;
      setKey(data.key);await cache.invalidateQueries({queryKey:['siem','agent-management']});
    }catch(error){if(requestedScope===current.current)toast({title:'Enrollment key unavailable',description:error instanceof Error?error.message:'Collection failed.',variant:'destructive'});}
    finally{if(requestedScope===current.current)setCollecting(false);}
  };
  const startNew=()=>{setLast(null);setRequestId(crypto.randomUUID());setConfirm(false);setNote('');setKey('');};
  if(source!=='wazuh')return null;
  if(mode==='configuration'){
    if(!can('configure_wazuh_management'))return null;
    return <section className="space-y-4 rounded-xl border bg-card p-5"><h2 className="text-lg font-semibold">Agent management account</h2><p className="text-sm text-muted-foreground">Use a separate restricted service account for group administration and optional agent registration. The existing collection account continues to read security data. Settings use the selected source API route and verified certificates.</p>
      {profile.error&&<p role="alert" className="text-sm text-destructive">{profile.error.message}</p>}{profile.data&&!profile.data.route_current&&profile.data.configured&&<p className="text-sm text-amber-700">The source route or certificate changed. Reconfirm this management account before using it.</p>}
      <div className="grid gap-3 sm:grid-cols-2"><label className="text-xs font-medium">Management username<Input autoComplete="off" value={form.username} onChange={e=>setForm({...form,username:e.target.value})}/></label><label className="text-xs font-medium">Management password<Input type="password" autoComplete="new-password" value={form.password} placeholder={profile.data?.configured?'Saved securely; leave blank to keep':'Enter service account password'} onChange={e=>setForm({...form,password:e.target.value})}/></label><label className="text-xs font-medium">Managed group prefix<Input value={form.group_prefix} onChange={e=>setForm({...form,group_prefix:e.target.value})}/></label><label className="text-xs font-medium">Registered agent prefix<Input value={form.agent_prefix} onChange={e=>setForm({...form,agent_prefix:e.target.value})}/></label></div>
      <p className="text-xs text-muted-foreground">Prefixes end with a hyphen, for example erp-afa-. Create and assignment actions are restricted to those group names. The service account also needs matching engine permissions. Creating a group or registering an agent does not require administrator or remote-command rights.</p>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={form.enabled} onChange={e=>setForm({...form,enabled:e.target.checked})}/>Enable group management</label><label className="flex gap-2 text-sm"><input type="checkbox" checked={form.enrollment_enabled} onChange={e=>setForm({...form,enrollment_enabled:e.target.checked})}/>Allow agent registration</label><label className="flex gap-2 text-sm"><input type="checkbox" checked={form.confirm_dedicated} onChange={e=>setForm({...form,confirm_dedicated:e.target.checked})}/>I confirm that this source is dedicated to this organization and this is its restricted management account.</label>
      <Button disabled={save.isPending||profile.isLoading||!form.username||(form.enabled&&!form.confirm_dedicated)} onClick={()=>save.mutate()}>Save management settings</Button><p className="text-xs text-muted-foreground">Saving settings sends no management actions. Assign create-group, group-assignment and agent-registration permissions separately in ERP roles.</p></section>;
  }
  const data=operations.data;
  if(!can('view_endpoint')||!['create_wazuh_group','assign_wazuh_group','enroll_wazuh_agent'].some(can))return null;
  if(operations.isLoading)return <section className="rounded-xl border bg-card p-5 text-sm">Loading agent management…</section>;
  const choices=[['create_group','Create endpoint group'],['assign_group','Add endpoint to group'],['enroll_agent','Register new agent']].filter(([value])=>data?.capabilities[value]&&(mode!=='enrollment'||value==='enroll_agent'));
  const selectedAllowed=Boolean(data?.capabilities[action])&&(action!=='enroll_agent'||data?.enrollment_enabled);
  const valid=action==='create_group'?Boolean(group):action==='assign_group'?Boolean(group&&endpoint):Boolean(name&&ip);
  const known=data?.results.find(row=>row.id===requestId)??last;
  return <section className="space-y-4 rounded-xl border bg-card p-5"><div><h2 className="text-lg font-semibold">{mode==='enrollment'?'Register an endpoint agent':'Endpoint and group administration'}</h2><p className="mt-2 text-sm text-muted-foreground">Changes apply to this organization's security engine. Adding a group preserves existing memberships and can apply that group's monitoring configuration. New registration still requires installation and key import on the endpoint.</p></div>
    {operations.error&&<p role="alert" className="text-sm text-destructive">{operations.error.message}</p>}{!data?.configured&&<p className="text-sm text-amber-700">Management is disabled. Configure a separate management account in Configurations → Data sources.</p>}
    <fieldset disabled={run.isPending||Boolean(known)} className="space-y-3"><label className="block text-xs font-medium">Action<select className={`${select} ml-3`} value={action} onChange={e=>{setAction(e.target.value);setGroup('');setConfirm(false);setRequestId(crypto.randomUUID());}}>{choices.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
      {action==='assign_group'&&<div className="grid gap-3 sm:grid-cols-2"><Input aria-label="Find endpoint to assign" placeholder="Search endpoint name or agent ID" value={search} onChange={e=>setSearch(e.target.value)}/><select aria-label="Endpoint to assign" className={select} value={endpoint} onChange={e=>setEndpoint(e.target.value)}><option value="">Select an endpoint</option>{endpoints.data?.results.map(row=><option key={row.id} value={row.id}>{row.hostname} · {row.agent_id}</option>)}</select></div>}
      {action==='create_group'&&<label className="block text-xs font-medium">Group name · Prefix {data?.group_prefix||'not configured'}<Input value={group} maxLength={128} onChange={e=>setGroup(e.target.value)} placeholder={`${data?.group_prefix||'erp-'}workstations`}/></label>}
      {action==='assign_group'&&<select aria-label="Managed endpoint group" className={select} value={group} onChange={e=>setGroup(e.target.value)}><option value="">Choose a managed group</option>{groups.data?.results.filter(row=>row.name.startsWith(data?.group_prefix||'\0')).map(row=><option key={row.id} value={row.name}>{row.name}</option>)}</select>}
      {action==='enroll_agent'&&<><div className="grid gap-3 sm:grid-cols-2"><label className="text-xs font-medium">Agent name · Prefix {data?.agent_prefix||'not configured'}<Input value={name} maxLength={128} onChange={e=>setName(e.target.value)} placeholder={`${data?.agent_prefix||'erp-'}endpoint-01`}/></label><label className="text-xs font-medium">Agent IP address or any<Input value={ip} onChange={e=>setIp(e.target.value)}/></label></div>{!data?.enrollment_enabled&&<p className="text-sm text-amber-700">Agent registration is disabled in management settings.</p>}</>}
      <label className="block text-xs font-medium">Reason for this action<textarea className="mt-1 min-h-20 w-full rounded border bg-background p-3 text-sm" maxLength={1000} value={note} onChange={e=>setNote(e.target.value)}/></label><label className="flex gap-2 text-sm"><input type="checkbox" checked={confirm} onChange={e=>setConfirm(e.target.checked)}/>I confirm this live action for the selected organization and target.</label>
      <Button disabled={!data?.configured||!selectedAllowed||!valid||!note.trim()||!confirm||run.isPending} onClick={()=>run.mutate()}>{run.isPending?'Submitting action…':'Apply confirmed action'}</Button></fieldset>
    <p className="break-all text-xs text-muted-foreground">Request identifier: {requestId}. A lost response does not mean the action failed. Reusing this identifier checks the existing request without resending it.</p>
    {known&&<div role="status" className="space-y-2 rounded-lg border bg-muted/30 p-4"><b className="text-sm">{known.status.replaceAll('_',' ')}</b><p className="text-sm">{known.message}</p>{known.agent_id&&<p className="text-sm">Registered agent ID: {known.agent_id}</p>}{known.status==='unknown'&&<p className="text-xs text-amber-700">Ask the security administrator to check the engine before starting another request for this target.</p>}<Button size="sm" variant="outline" onClick={startNew}>Start a separate request</Button></div>}
    {key&&<div className="space-y-2 rounded-lg border border-amber-300 p-4"><b className="text-sm">One-time agent enrollment key</b><p className="text-xs">Import this key using your endpoint administration procedure. It clears from this screen after 60 seconds and cannot be collected again from ERP.</p><textarea aria-label="One-time agent enrollment key" readOnly spellCheck={false} className="min-h-24 w-full break-all rounded border bg-background p-3 font-mono text-xs" value={key}/><Button size="sm" variant="outline" onClick={()=>setKey('')}>Clear key now</Button></div>}
    <div className="overflow-x-auto"><h3 className="mb-2 text-sm font-semibold">Your management requests</h3><table className="w-full text-left text-xs"><thead><tr className="border-b"><th className="p-2">Action / target</th><th className="p-2">Status</th><th className="p-2">Recorded</th><th className="p-2">Enrollment</th></tr></thead><tbody>{data?.results.map(row=><tr key={row.id} className="border-b"><td className="p-2">{row.action.replaceAll('_',' ')}<br/>{row.target.group||row.target.name}<p className="text-muted-foreground">{row.message}</p></td><td className="p-2">{row.status}</td><td className="p-2">{new Date(row.created_at).toLocaleString('en-KE',{timeZone:'Africa/Nairobi'})}</td><td className="p-2">{row.key_available&&<Button size="sm" variant="outline" disabled={collecting} onClick={()=>void collect(row.id)}>Collect key once</Button>}{row.agent_id&&<p>Agent {row.agent_id}</p>}</td></tr>)}</tbody></table></div><div className="flex justify-end gap-2"><Button size="sm" variant="outline" disabled={page===1} onClick={()=>setPage(page-1)}>Previous</Button><Button size="sm" variant="outline" disabled={page*25>=(data?.count??0)} onClick={()=>setPage(page+1)}>Next</Button></div>
  </section>;
}
