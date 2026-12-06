# Render the guide HTML sources in docs/guides/src to PDF with headless Microsoft Edge.
#   powershell -ExecutionPolicy Bypass -File docs\guides\build.ps1
$ErrorActionPreference = "Continue"
$here = $PSScriptRoot
$edge = @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { Write-Error "Microsoft Edge not found"; exit 1 }

$docs = @{
    "interview-guide.html" = "hw-doc-agent Complete Project & Interview Guide.pdf"
    "runbook.html"         = "hw-doc-agent Hands-on Run Book.pdf"
}
foreach ($src in $docs.Keys) {
    $in = (Resolve-Path (Join-Path $here "src\$src")).Path
    $out = Join-Path $here $docs[$src]
    $url = "file:///" + ($in -replace "\\", "/")
    & $edge --headless=new --disable-gpu --no-pdf-header-footer "--print-to-pdf=$out" $url 2>&1 | Out-Null
    Start-Sleep -Milliseconds 500
    if (Test-Path $out) { Write-Host "wrote $out" } else { Write-Error "failed: $src" }
}
