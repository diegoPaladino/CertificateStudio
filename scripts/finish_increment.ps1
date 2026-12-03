param(
    [Parameter(Mandatory=$true)][string]$EvidencePath,
    [string]$ProjectRoot,
    [string]$FeedbackDirectory,
    [switch]$SkipOpen
)
$ErrorActionPreference = 'Stop'
if (-not $ProjectRoot) { $ProjectRoot = Split-Path -Parent $PSScriptRoot }
$root = (Resolve-Path -LiteralPath $ProjectRoot).Path
$evidenceFile = Get-Item -LiteralPath $EvidencePath
if ($evidenceFile.LastWriteTimeUtc -lt [DateTime]::UtcNow.AddMinutes(-10)) {
    throw 'Evidence is stale. Generate new evidence for this increment.'
}
$evidence = Get-Content -LiteralPath $evidenceFile.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($required in @('project','increment','started_utc','changes','tests','errors','warnings','blockers')) {
    if ($null -eq $evidence.PSObject.Properties[$required]) { throw "Missing evidence field: $required" }
}
$started = [DateTimeOffset]::Parse($evidence.started_utc).UtcDateTime
$now = [DateTimeOffset]::UtcNow
if ($started -gt $now.UtcDateTime) { throw 'Invalid future increment start time.' }
$zone = [TimeZoneInfo]::FindSystemTimeZoneById('E. South America Standard Time')
$local = [TimeZoneInfo]::ConvertTime($now,$zone)
$run = [Guid]::NewGuid().ToString()
$report = Join-Path $root 'DEV_FEEDBACK.md'
if ($FeedbackDirectory) {
    $destination = (Resolve-Path -LiteralPath $FeedbackDirectory).Path
    if (-not $destination.StartsWith($root + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) {
        throw 'Feedback directory must be inside the project.'
    }
    $report = Join-Path $destination 'DEV_FEEDBACK.md'
}
$artifacts = @()
foreach ($entry in $evidence.artifacts) {
    $item = Get-Item -LiteralPath $entry.path
    if ($item.PSIsContainer -or $item.LastWriteTimeUtc -lt $started) { throw 'Stale or invalid feedback artifact.' }
    if (-not $item.FullName.StartsWith($root + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) {
        throw 'Feedback artifacts must be inside the project.'
    }
    $artifacts += $item.FullName
}
$lines = @('# Development feedback', '', "Project: $($evidence.project)",
    "Increment: $($evidence.increment)", "Generated: $($local.ToString('yyyy-MM-dd HH:mm:ss zzz')) (America/Sao_Paulo)",
    "Run ID: $run", "Evidence: $($evidenceFile.FullName)")
foreach ($section in @('changes','tests','errors','warnings','blockers')) {
    $lines += @('', "## $section", '')
    $values = @($evidence.$section)
    if ($values.Count -eq 0) { $lines += '- None.' }
    else { foreach ($value in $values) { $lines += "- $value" } }
}
if ($evidence.metrics) {
    $lines += @('', '## Synthetic performance evidence', '', '```json',
        ($evidence.metrics | ConvertTo-Json -Depth 8), '```')
}
$lines += @('', '## Current indispensable artifacts', '')
foreach ($path in $artifacts) { $lines += "- $path" }
$lines += @('', '## AFDP delivery', '', "Report: $report", 'Opening: not requested yet.')
[IO.File]::WriteAllText($report,($lines -join [Environment]::NewLine),[Text.UTF8Encoding]::new($false))
$file = Get-Item -LiteralPath $report
if ($file.LastWriteTimeUtc -lt $now.UtcDateTime.AddSeconds(-1) -or
    -not ([IO.File]::ReadAllText($report).Contains($run))) { throw 'Fresh report verification failed.' }
$deliveryErrors = @()
if (-not $SkipOpen) {
    if ($FeedbackDirectory) {
        try { Invoke-Item -LiteralPath $destination -ErrorAction Stop }
        catch { $deliveryErrors += "Feedback directory opening failed: $($_.Exception.Message)" }
    }
    else {
    try { Invoke-Item -LiteralPath $report -ErrorAction Stop }
    catch { $deliveryErrors += "Report opening failed: $($_.Exception.Message)" }
    try { & explorer.exe "/select,`"$report`"" }
    catch { $deliveryErrors += "Explorer selection failed: $($_.Exception.Message)" }
    foreach ($path in $artifacts) {
        try { Invoke-Item -LiteralPath $path -ErrorAction Stop }
        catch { $deliveryErrors += "Artifact opening failed: $($_.Exception.Message)" }
    }
    }
    $status = if ($deliveryErrors.Count) { $deliveryErrors -join '; ' } else { 'Opening requests sent to the associated applications and Explorer; visual confirmation is not available.' }
    Add-Content -LiteralPath $report -Encoding UTF8 -Value "`nDelivery: $status"
}
else { Add-Content -LiteralPath $report -Encoding UTF8 -Value "`nDelivery: SkipOpen (GUI opening remains pending)." }
$file = Get-Item -LiteralPath $report
[pscustomobject]@{report=$file.FullName; modified_utc=$file.LastWriteTimeUtc.ToString('o');
    sha256=(Get-FileHash -LiteralPath $report -Algorithm SHA256).Hash;
    run_id=$run; opening_requested=(-not $SkipOpen); opening_errors=$deliveryErrors; artifacts=$artifacts} | ConvertTo-Json -Depth 4
