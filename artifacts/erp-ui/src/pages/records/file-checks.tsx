import type { RecordDocument } from './shared';

type Check = { result: string; detail: string; tone: 'good' | 'warning' | 'blocked' | 'neutral' };
const virusResults: Record<string, Check> = {
  clean: { result: 'No threats found', detail: 'The virus scanner found no threats in this file when it was checked.', tone: 'good' },
  infected: { result: 'Threat detected — file blocked', detail: 'Contact your records administrator. This file cannot be opened or downloaded.', tone: 'blocked' },
  failed: { result: 'Check could not finish', detail: 'The scan did not finish. Ask an administrator to check the virus scanner, then an authorized editor can run file checks again. This does not mean a threat was found.', tone: 'warning' },
  not_configured: { result: 'Virus scan not available', detail: 'An administrator must enable the scanning service. This file has not passed a virus scan.', tone: 'warning' },
};
const signatureResults: Record<string, Check> = {
  verified: { result: 'Signature verified', detail: 'The digital signature passed verification against the organization’s trusted certificates.', tone: 'good' },
  unsigned: { result: 'No digital signature', detail: 'This PDF does not contain a digital signature to verify.', tone: 'neutral' },
  unverified: { result: 'Signature not verified', detail: 'A signature is present, but the organization has not configured the trust needed to verify it.', tone: 'warning' },
  invalid_or_untrusted: { result: 'Signature could not be trusted', detail: 'The signature did not pass verification. Ask your records administrator to review it.', tone: 'warning' },
  failed: { result: 'Signature check could not finish', detail: 'The check could not be completed. This does not confirm that the signature is invalid.', tone: 'warning' },
};
const pending: Check = { result: 'Not checked yet', detail: 'Results will appear after the file checks finish.', tone: 'neutral' };
const signatureFailureDetails: Record<string, string> = {
  pdf_structure: 'This PDF could not be read safely for signature verification. Ask the sender for a freshly exported and digitally signed PDF.',
  verifier_unavailable: 'The signature checking service is unavailable. Ask an administrator to repair it and run the checks again.',
};

/** Display the recorded checks separately; a checksum is never a virus-scan result. */
export function FileChecks({ version }: { version: RecordDocument['versions'][number] }) {
  const report = version.inspection || {};
  const virus = virusResults[String(report.malware)] || pending;
  const integrity: Check = report.integrity === 'verified'
    ? { result: 'Matches the saved original', detail: 'The saved file’s contents match its recorded file reference.', tone: 'good' }
    : report.integrity === 'failed'
      ? { result: 'File changed or damaged — file blocked', detail: 'The saved file no longer matches its recorded contents. Contact your records administrator.', tone: 'blocked' }
      : pending;
  const checks: Array<[string, Check]> = [['Virus scan', virus], ['File unchanged', integrity]];
  if (/\.pdf$/i.test(version.original_name)) {
    const signature = signatureResults[String(report.signature)] || pending;
    const failureDetail = report.signature === 'failed' ? signatureFailureDetails[String(report.signature_reason)] : undefined;
    checks.push(['Digital signature', failureDetail ? { ...signature, detail: failureDetail } : signature]);
  }
  const checkedAt = report.checked_at ? new Date(String(report.checked_at)) : null;
  return <section className="records-file-checks" aria-label="File checks">
    <h3>File checks</h3>
    <dl>{checks.map(([label, check]) => <div key={label}>
      <dt>{label}</dt><dd><strong data-check-tone={check.tone}>{check.result}</strong><p>{check.detail}</p></dd>
    </div>)}</dl>
    <p className="records-file-check-time">{checkedAt && !Number.isNaN(checkedAt.getTime())
      ? <>Last checked: <time dateTime={checkedAt.toISOString()}>{checkedAt.toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })}</time></>
      : 'Check time not recorded.'}</p>
  </section>;
}
