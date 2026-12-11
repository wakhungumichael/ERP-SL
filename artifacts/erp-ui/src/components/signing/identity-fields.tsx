import { useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { signingApi } from './api';

export function SigningIdentityFields({method, requiresOtp, token, challengePath, challengeData, onProof, onImage}: {
  method: string; requiresOtp: boolean; token: string | null; challengePath: string;
  challengeData: Record<string, unknown>; onProof(value: string): void; onImage(value: string): void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const [error, setError] = useState('');
  const [code, setCode] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [hasInk, setHasInk] = useState(false);
  async function challenge(action: string) {
    setBusy(true); setError('');
    try {
      const result = await signingApi<{proof?: string; message?: string}>(token, challengePath,
        {method: 'POST', body: JSON.stringify({...challengeData, action, code})});
      if (result.proof) {onProof(result.proof); setMessage('Code verified. Complete your signing action within ten minutes.');}
      else {onProof(''); setMessage(result.message ?? 'Verification code requested.');}
    } catch (reason) {setError(reason instanceof Error ? reason.message : 'Email verification failed.');} finally {setBusy(false);}
  }
  return <div className="space-y-3">
    {method === 'drawn_signature' && <div className="space-y-2"><p className="text-sm">Draw your signature</p><canvas ref={canvas} width={640} height={180} aria-label="Draw your signature" className="w-full touch-none rounded border bg-white"
      onPointerDown={e => {const element = canvas.current; if (!element) return; const bounds = element.getBoundingClientRect(); const ctx = element.getContext('2d'); if (!ctx) return; drawing.current = true; element.setPointerCapture(e.pointerId); ctx.beginPath(); ctx.moveTo((e.clientX - bounds.left) * 640 / bounds.width, (e.clientY - bounds.top) * 180 / bounds.height);}}
      onPointerMove={e => {const element = canvas.current; if (!element || !drawing.current) return; const bounds = element.getBoundingClientRect(); const ctx = element.getContext('2d'); if (!ctx) return; ctx.strokeStyle = '#111827'; ctx.lineWidth = 2; ctx.lineCap = 'round'; ctx.lineTo((e.clientX - bounds.left) * 640 / bounds.width, (e.clientY - bounds.top) * 180 / bounds.height); ctx.stroke(); setHasInk(true);}}
      onPointerUp={() => {drawing.current = false; if (hasInk && canvas.current) onImage(canvas.current.toDataURL('image/png'));}}
      onPointerCancel={() => {drawing.current = false;}}/>
      <Button type="button" variant="outline" onClick={() => {canvas.current?.getContext('2d')?.clearRect(0, 0, 640, 180); setHasInk(false); onImage('');}}>Clear signature</Button>
    </div>}
    {method === 'uploaded_signature' && <label className="block text-sm">Signature image (PNG, maximum 1 MB)<Input type="file" accept="image/png" onChange={e => {onImage(''); setError(''); const file = e.target.files?.[0]; if (!file) return; if (file.type !== 'image/png' || file.size > 1048576) {setError('Choose a PNG image up to 1 MB.'); return;} const reader = new FileReader(); reader.onload = () => onImage(String(reader.result)); reader.readAsDataURL(file);}}/></label>}
    {requiresOtp && <div className="space-y-2 rounded border p-3"><p className="text-sm">Confirm your identity using the organization’s email or SMS channel.</p><Button type="button" variant="outline" disabled={busy} onClick={() => void challenge('send')}>Send verification code</Button><div className="flex gap-2"><Input aria-label="Verification code" inputMode="numeric" maxLength={6} placeholder="6-digit code" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))}/><Button type="button" variant="outline" disabled={busy || code.length !== 6} onClick={() => void challenge('verify')}>Verify code</Button></div></div>}
    {message && <p role="status" className="text-sm">{message}</p>}{error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </div>;
}
