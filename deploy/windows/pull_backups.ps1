<#
Off-server copy of the server's encrypted backups (deploy/SERVER_SETUP.md step 10.2; pre-cloud checklist Phase 6).
The laptop (or another machine) PULLS, so the server holds no credentials for the copy.

  powershell -ExecutionPolicy Bypass -File deploy\windows\pull_backups.ps1 -Source deploy@<server>:/srv/outbox/backups
  options: -Dest <folder> (default %USERPROFILE%\ellementry_backups, owner 3 Dec 2026: the laptop keeps the copies)
           -Prune (also remove old copies here, same rule as the server: newest -Keep plus one per month for -Months)

- Copies only *.age files that are not here yet, then checks each one's sha256 against the server's.
- The files stay encrypted; the age private key is needed only to restore (age -d -i <key> -o x.dump x.dump.age).
- -Dest must be outside OneDrive and other synced folders: backups hold customer data.
- -Source may also be a local folder (for a test, or a USB copy of backups-out).
Exit code 0 = all good, 1 = a problem (also written to <Dest>\pull_backups.log).
#>
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [string]$Dest = (Join-Path $env:USERPROFILE "ellementry_backups"),
    [switch]$Prune,
    [int]$Keep = 3,
    [int]$Months = 12
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$destFull = [IO.Path]::GetFullPath($Dest)
foreach ($synced in @($env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial)) {
    if ($synced -and $destFull.StartsWith([IO.Path]::GetFullPath($synced), [StringComparison]::OrdinalIgnoreCase)) {
        [Console]::Error.WriteLine("Dest is inside OneDrive ($synced). Backups hold customer data: choose a folder outside it.")
        exit 2
    }
}
New-Item -ItemType Directory -Force $destFull | Out-Null
$log = Join-Path $destFull 'pull_backups.log'
$problems = 0
function Write-Note([string]$m) { $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $m; Write-Output $line; Add-Content -Path $log -Value $line -Encoding utf8 }

# remote "user@host:/path" (scp/ssh) or a local folder
$remote = $Source -match '^(?<target>[^:\\/]+@[^:]+|[A-Za-z0-9.-]{2,}):(?<path>/.*)$'
Write-Note "start: from $(if ($remote) { 'the server' } else { 'a local folder' })"

# the source's list: name and sha256
$list = @{}
if ($remote) {
    $target = $Matches.target; $rpath = $Matches.path.TrimEnd('/')
    $out = & ssh -o BatchMode=yes $target "cd '$rpath' && for f in *.age; do [ -f `"`$f`" ] || continue; sha256sum `"`$f`" || exit 1; done"
    if ($LASTEXITCODE -ne 0) { Write-Note "PROBLEM: could not list $rpath on the server (ssh exit $LASTEXITCODE)"; exit 1 }
    foreach ($l in $out) { if ($l -match '^(?<h>[0-9a-f]{64})\s+\*?(?<n>\S+\.age)$') { $list[$Matches.n] = $Matches.h } }
} else {
    foreach ($f in Get-ChildItem -Path $Source -Filter '*.age' -File) { $list[$f.Name] = (Get-FileHash $f.FullName -Algorithm SHA256).Hash.ToLower() }
}
Write-Note "$($list.Count) encrypted backup(s) at the source"

$copied = 0
foreach ($name in ($list.Keys | Sort-Object)) {
    if ($name -notmatch '^ellementry_(dw|analytics)_[\w.-]+\.dump\.age$') { Write-Note "skipped unexpected name: $name"; continue }
    $to = Join-Path $destFull $name
    if (Test-Path $to) { continue }
    $part = "$to.partial"
    try {
        if ($remote) {
            & scp -q -o BatchMode=yes "${target}:$rpath/$name" $part
            if ($LASTEXITCODE -ne 0) { throw "scp exit $LASTEXITCODE" }
        } else {
            Copy-Item -LiteralPath (Join-Path $Source $name) -Destination $part -Force
        }
        $h = (Get-FileHash $part -Algorithm SHA256).Hash.ToLower()
        if ($h -ne $list[$name]) { throw "sha256 differs from the source" }
        Move-Item -LiteralPath $part -Destination $to -Force
        $copied++
        Write-Note ("copied {0} ({1:N0} MB)" -f $name, ((Get-Item $to).Length / 1MB))
    } catch {
        Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        $problems++
        Write-Note "PROBLEM: $name not copied: $($_.Exception.Message)"
    }
}

if ($Prune) {
    $py = (Get-Command python -ErrorAction SilentlyContinue)
    if (-not $py) { $problems++; Write-Note "PROBLEM: -Prune needs python on PATH" }
    else {
        $r = & $py.Source (Join-Path $here '..\backup_retention.py') $destFull --keep $Keep --months $Months --apply
        $r | Where-Object { $_ -match '^(removed|PROBLEM|\d+ kept)' } | ForEach-Object { Write-Note $_ }
        if ($LASTEXITCODE -ne 0) { $problems++ }
    }
}
Write-Note "end: $copied copied, $problems problem(s)"
exit ([int]($problems -gt 0))
