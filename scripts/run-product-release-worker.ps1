# Run from a private SaaS build host. The backend loads its protected .env.
$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $workspace
$python = Join-Path $workspace '.venv\Scripts\python.exe'
$logDirectory = Join-Path $workspace 'output\product-build-logs'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$env:PYTHONUNBUFFERED = '1'
$env:PYTHONIOENCODING = 'utf-8'
$workspaceHash = [System.BitConverter]::ToString([System.Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($workspace.ToLowerInvariant()))).Replace('-', '').Substring(0, 16)
$workerMutex = New-Object System.Threading.Mutex($false, "Local\SL-ERP-Product-Worker-$workspaceHash")
$ownsWorker = $false
try {
    try { $ownsWorker = $workerMutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $ownsWorker = $true }
    if (-not $ownsWorker) { exit 0 }
    while ($true) {
        try {
            $workerProcess = Start-Process -FilePath $python -ArgumentList @('-u', 'backend/manage.py', 'product_release_worker') -WorkingDirectory $workspace -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDirectory 'worker.stdout.log') -RedirectStandardError (Join-Path $logDirectory 'worker.stderr.log') -Wait -PassThru
            Add-Content -LiteralPath (Join-Path $logDirectory 'worker-supervisor.log') -Value ("{0:u} Worker exited ({1}); restarting in 10 seconds." -f [DateTime]::UtcNow, $workerProcess.ExitCode)
        }
        catch {
            Add-Content -LiteralPath (Join-Path $logDirectory 'worker-supervisor.log') -Value ("{0:u} Worker launch failed; retrying in 10 seconds." -f [DateTime]::UtcNow)
        }
        Start-Sleep -Seconds 10
    }
}
finally {
    if ($ownsWorker) { $workerMutex.ReleaseMutex() }
    $workerMutex.Dispose()
}
