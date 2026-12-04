# Signs the given files with the code-signing certificate from the repository secrets
# WINDOWS_CERT_PFX (the .pfx file, base64) and WINDOWS_CERT_PASSWORD. Used by build-windows.yml only when
# those secrets exist; without them the build is unsigned (Windows SmartScreen then warns on first run).
param([Parameter(Mandatory = $true)][string[]]$Files)
$ErrorActionPreference = "Stop"
if (-not $env:WINDOWS_CERT_PFX) { Write-Host "No certificate: skipping signing"; exit 0 }
$pfx = Join-Path $env:RUNNER_TEMP "clipforge-sign.pfx"
[IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($env:WINDOWS_CERT_PFX))
try {
    $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
        Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $signtool) { throw "signtool.exe not found (Windows SDK missing)" }
    foreach ($f in $Files) {
        foreach ($item in Get-ChildItem $f) {
            Write-Host "Signing $($item.FullName)"
            $ok = $false
            foreach ($ts in "http://timestamp.digicert.com", "http://timestamp.sectigo.com", "http://time.certum.pl") {
                & $signtool.FullName sign /fd SHA256 /td SHA256 /tr $ts /f $pfx /p $env:WINDOWS_CERT_PASSWORD `
                    /d "ClipForge" $item.FullName
                if ($LASTEXITCODE -eq 0) { $ok = $true; break }
                Write-Host "Timestamp server $ts failed, trying the next one"
            }
            if (-not $ok) { throw "Signing $($item.Name) failed" }
            & $signtool.FullName verify /pa $item.FullName
            if ($LASTEXITCODE -ne 0) { throw "The signature on $($item.Name) does not verify" }
        }
    }
} finally {
    Remove-Item $pfx -Force -ErrorAction SilentlyContinue
}
