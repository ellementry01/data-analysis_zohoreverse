<#
The laptop's copy of every file the server downloads (owner, 3 Dec 2026: the laptop keeps everything, the server 90 days;
deploy/SERVER_SETUP.md step 10.5).

  powershell -ExecutionPolicy Bypass -File deploy\windows\pull_exports.ps1 -Source deploy@<server>:/srv/outbox/exports
  options: -Dest <folder> (default %USERPROFILE%\ellementry_archive, the same archive the laptop's own daily job fills)

- Reads the server's ARCHIVE_INDEX.tsv and copies each file the laptop does not have yet (by sha256), to the same place
  in the archive: <source>\<type>\<YYYY>\<YYYY-MM>\<YYYY-MM-DD>__<file>, with its .meta.json.
- Checks each copy's sha256, adds it to the laptop's ARCHIVE_INDEX.tsv, and only then tells the server it has it
  (a line in the server's RECEIVED.tsv). The server removes nothing the laptop has not confirmed.
- Never deletes anything here. Refuses a folder inside OneDrive (customer data).
- -Source may also be a local folder (a test, or a USB copy of the outbox); then RECEIVED.tsv is written there.
Exit code 0 = all good, 1 = a problem (also in <Dest>\pull_exports.log).
#>
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [string]$Dest = (Join-Path $env:USERPROFILE "ellementry_archive")
)
$ErrorActionPreference = 'Stop'
$destFull = [IO.Path]::GetFullPath($Dest)
foreach ($synced in @($env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial)) {
    if ($synced -and $destFull.StartsWith([IO.Path]::GetFullPath($synced), [StringComparison]::OrdinalIgnoreCase)) {
        [Console]::Error.WriteLine("Dest is inside OneDrive ($synced). The archive holds customer data: choose a folder outside it.")
        exit 2
    }
}
New-Item -ItemType Directory -Force $destFull | Out-Null
$log = Join-Path $destFull 'pull_exports.log'
$problems = 0
function Write-Note([string]$m) { $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $m; Write-Output $line; Add-Content -Path $log -Value $line -Encoding utf8 }
function Read-Index([string[]]$lines) {
    if (-not $lines -or $lines.Count -lt 1) { return @() }
    $keys = $lines[0].TrimEnd("`r").Split("`t")
    foreach ($l in $lines | Select-Object -Skip 1) {
        if (-not $l.Trim()) { continue }
        $v = $l.TrimEnd("`r").Split("`t"); $o = [ordered]@{}
        for ($i = 0; $i -lt $keys.Count; $i++) { $o[$keys[$i]] = if ($i -lt $v.Count) { $v[$i] } else { "" } }
        [pscustomobject]$o
    }
}

$remote = $Source -match '^(?<target>[^:\\/]+@[^:]+|[A-Za-z0-9.-]{2,}):(?<path>/.*)$'
if ($remote) { $target = $Matches.target; $rpath = $Matches.path.TrimEnd('/') }
function Get-SourceText([string]$name) {
    if ($remote) {
        $t = & ssh -o BatchMode=yes $target "cat '$rpath/$name' 2>/dev/null || true"
        if ($LASTEXITCODE -ne 0) { throw "ssh exit $LASTEXITCODE" }
        return @($t)
    }
    $f = Join-Path $Source $name
    if (Test-Path -LiteralPath $f) { return @(Get-Content -LiteralPath $f -Encoding UTF8) } else { return @() }
}
function Copy-FromSource([string]$rel, [string]$to) {
    if ($remote) {
        & scp -q -o BatchMode=yes "${target}:$rpath/$rel" $to
        if ($LASTEXITCODE -ne 0) { throw "scp exit $LASTEXITCODE" }
    } else { Copy-Item -LiteralPath (Join-Path $Source $rel) -Destination $to -Force }
}

Write-Note "start: from $(if ($remote) { 'the server' } else { 'a local folder' })"
try { $serverRows = @(Read-Index (Get-SourceText 'ARCHIVE_INDEX.tsv')); $confirmed = @{}
      foreach ($l in (Get-SourceText 'RECEIVED.tsv')) { if ($l -match '^([0-9a-f]{64})') { $confirmed[$Matches[1]] = $true } } }
catch { Write-Note "PROBLEM: could not read the outbox: $($_.Exception.Message)"; exit 1 }
Write-Note "$($serverRows.Count) file(s) in the server's index"

$localIndex = Join-Path $destFull 'ARCHIVE_INDEX.tsv'
$have = @{}
if (Test-Path $localIndex) { foreach ($r in (Read-Index (Get-Content -LiteralPath $localIndex -Encoding UTF8))) { $have[$r.sha256] = $true } }
$header = "archived`tsha256`tbytes`tdownloaded`tsource`ttype`torigin"
$copied = 0
foreach ($r in $serverRows) {
    if ($have.ContainsKey($r.sha256)) { continue }
    if ($r.archived -notmatch '^[a-z0-9_.-]+/[a-z0-9_.-]+/\d{4}/\d{4}-\d{2}/[^/\\]+$' -or $r.archived -match '\.\.') {
        $problems++; Write-Note "PROBLEM: unexpected path in the server's index, skipped: $($r.archived)"; continue
    }
    $to = Join-Path $destFull ($r.archived -replace '/', '\')
    if (Test-Path -LiteralPath $to) {                            # same name, other bytes: keep both
        $to = Join-Path (Split-Path $to) ("{0}__{1}{2}" -f [IO.Path]::GetFileNameWithoutExtension($to), $r.sha256.Substring(0, 8), [IO.Path]::GetExtension($to))
    }
    New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null
    $part = "$to.partial"
    try {
        Copy-FromSource $r.archived $part
        $h = (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash.ToLower()
        if ($h -ne $r.sha256) { throw "sha256 differs from the server's index" }
        Move-Item -LiteralPath $part -Destination $to -Force
        try { Copy-FromSource "$($r.archived).meta.json" "$to.meta.json" } catch { }   # not every download has one
        $rel = $to.Substring($destFull.Length).TrimStart('\') -replace '\\', '/'
        if (-not (Test-Path $localIndex)) { Set-Content -LiteralPath $localIndex -Value $header -Encoding ascii }
        $row = @($rel, $r.sha256, $r.bytes, $r.downloaded, $r.source, $r.type, "server:$($r.origin)") -join "`t"
        [IO.File]::AppendAllText($localIndex, $row + "`n", (New-Object Text.UTF8Encoding $false))
        $have[$r.sha256] = $true; $copied++
        Write-Note ("copied {0} ({1:N1} MB)" -f $rel, ((Get-Item -LiteralPath $to).Length / 1MB))
    } catch {
        Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        $problems++; Write-Note "PROBLEM: $($r.archived) not copied: $($_.Exception.Message)"
    }
}

# tell the server what the laptop now has (only files whose copy here passed the sha256 check)
$news = @($serverRows | Where-Object { $have.ContainsKey($_.sha256) -and -not $confirmed.ContainsKey($_.sha256) } |
          ForEach-Object { "{0}`t{1:yyyy-MM-dd}`t{2}" -f $_.sha256, (Get-Date), $_.archived })
if ($news.Count -gt 0) {
    try {
        if ($remote) {
            ($news -join "`n") + "`n" | & ssh -o BatchMode=yes $target "cat >> '$rpath/RECEIVED.tsv'"
            if ($LASTEXITCODE -ne 0) { throw "ssh exit $LASTEXITCODE" }
        } else {
            [IO.File]::AppendAllText((Join-Path $Source 'RECEIVED.tsv'), ($news -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))
        }
        Write-Note "told the server about $($news.Count) file(s)"
    } catch { $problems++; Write-Note "PROBLEM: could not tell the server what arrived: $($_.Exception.Message)" }
}
Write-Note "end: $copied copied, $problems problem(s)"
exit ([int]($problems -gt 0))
