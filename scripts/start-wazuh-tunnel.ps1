<#
.SYNOPSIS
Forward private Wazuh APIs through an interactive SSH session.
.DESCRIPTION
Run on the ERP backend machine. Password/key prompts stay in your terminal.
This opens loopback listeners only; it changes no firewall or Wazuh settings.
API TLS certificates and read-only credentials must still be configured.
.EXAMPLE
.\scripts\start-wazuh-tunnel.ps1 -SshTarget siem@siem.afa.go.ke
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*$')]
    [string]$SshTarget,
    [ValidateRange(1, 65535)]
    [int]$SshPort = 22,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9.-]*$')]
    [string]$ManagerHost = '127.0.0.1',
    [ValidateRange(1, 65535)]
    [int]$ManagerPort = 55000,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9.-]*$')]
    [string]$IndexerHost = '127.0.0.1',
    [ValidateRange(1, 65535)]
    [int]$IndexerPort = 9200,
    [ValidateRange(1024, 65535)]
    [int]$LocalManagerPort = 15500,
    [ValidateRange(1024, 65535)]
    [int]$LocalIndexerPort = 19200,
    [string]$IdentityFile
)

$ErrorActionPreference = 'Stop'
if ($LocalManagerPort -eq $LocalIndexerPort) {
    throw 'Choose different local ports for Manager and Indexer.'
}
$sshCommand = Get-Command ssh -CommandType Application -ErrorAction Stop
$sshArguments = @(
    '-N', '-T',
    '-p', [string]$SshPort,
    '-o', 'StrictHostKeyChecking=ask',
    '-o', 'ExitOnForwardFailure=yes',
    '-o', 'ServerAliveInterval=30',
    '-o', 'ServerAliveCountMax=3',
    '-o', 'ForwardAgent=no',
    '-o', 'GatewayPorts=no',
    '-L', "127.0.0.1:${LocalManagerPort}:${ManagerHost}:${ManagerPort}",
    '-L', "127.0.0.1:${LocalIndexerPort}:${IndexerHost}:${IndexerPort}"
)
if ($IdentityFile) {
    $keyItem = Get-Item -LiteralPath $IdentityFile
    if ($keyItem.PSIsContainer) { throw 'IdentityFile must point to a key file.' }
    $sshArguments += @('-i', $keyItem.FullName)
}
$sshArguments += $SshTarget
Write-Host "Connecting to $SshTarget on SSH port $SshPort."
Write-Host 'Verify any new host fingerprint with your administrator; authenticate in this terminal.'
Write-Host 'At the password prompt, type your SSH password and press Enter. No characters or stars will appear.'
Write-Host "Requested listeners after login: Manager 127.0.0.1:$LocalManagerPort; Indexer 127.0.0.1:$LocalIndexerPort."
Write-Host 'Keep this terminal open. Ctrl+C closes the tunnel.'
Write-Host 'A quiet session is expected after login. API reachability and HTTPS trust still need verification.'
& $sshCommand.Source @sshArguments
if ($LASTEXITCODE -ne 0) { throw "SSH exited with code $LASTEXITCODE. The tunnel is not running." }
Write-Host 'SSH has ended. The tunnel is closed; run this command again to reconnect.'
