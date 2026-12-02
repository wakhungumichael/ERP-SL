param(
    [Parameter(Mandatory=$true)][ValidateSet('list-devices','capabilities','scan')][string]$Action,
    [string]$ConfigPath,
    [string]$StagingDirectory
)
$ErrorActionPreference = 'Stop'
# Invoked locally by records_scan_agent.py. No listener or ERP token is used.
$manager = New-Object -ComObject WIA.DeviceManager
$devices = @($manager.DeviceInfos | Where-Object { $_.Type -eq 1 })
if ($Action -eq 'list-devices') {
    @($devices | ForEach-Object {
        $info = $_
        $name = @($info.Properties | Where-Object { $_.Name -eq 'Name' } | ForEach-Object { $_.Value }) -join ''
        [pscustomobject]@{ id=$info.DeviceID; name=$name }
    }) | ConvertTo-Json -Depth 4
    exit 0
}
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
$selected = @($devices | Where-Object { $_.DeviceID -eq $config.device })
if ($selected.Count -ne 1) { throw 'Configured scanner is not available through a WIA driver.' }
$device = $selected[0].Connect()
if ($device.Items.Count -lt 1) { throw 'Scanner has no transferable items.' }
$item = $device.Items.Item(1)
function Get-PropertyList($properties) {
    @($properties | ForEach-Object {
        [pscustomobject]@{ id=$_.PropertyID; name=$_.Name; value=$_.Value; readOnly=$_.IsReadOnly }
    })
}
if ($Action -eq 'capabilities') {
    [pscustomobject]@{ device=(Get-PropertyList $device.Properties); item=(Get-PropertyList $item.Properties) } | ConvertTo-Json -Depth 6
    exit 0
}
function Set-DriverProperties($properties, $values) {
    if ($null -eq $values) { return }
    foreach ($entry in $values.PSObject.Properties) {
        $matches = @($properties | Where-Object { $_.PropertyID -eq [int]$entry.Name })
        if ($matches.Count -ne 1 -or $matches[0].IsReadOnly) { throw 'Unsupported or read-only WIA property.' }
        $matches[0].Value = [int]$entry.Value
    }
}
# Property IDs/values are device-specific, obtained from capabilities and the
# manufacturer's documentation. Unsupported settings abort rather than fall back.
Set-DriverProperties $device.Properties $config.wia_device_properties
$item = $device.Items.Item(1)
Set-DriverProperties $item.Properties $config.wia_item_properties
$dialog = New-Object -ComObject WIA.CommonDialog
if ($config.wia_show_settings -ne $false) { $dialog.ShowItemProperties($item, $true) }
$pages = [int]$config.pages
if ($pages -lt 1 -or $pages -gt 50) { throw 'Invalid page count.' }
for ($page = 1; $page -le $pages; $page++) {
    $image = $dialog.ShowTransfer($item, '{B96B3CB1-0728-11D3-9D7B-0000F81EF32E}', $true)
    if ($null -eq $image) { throw 'Scan cancelled.' }
    # A driver may return its preferred format; ImageFile/ Pillow detects bytes.
    $image.SaveFile((Join-Path $StagingDirectory ('page-{0:D4}.tiff' -f $page)))
}
