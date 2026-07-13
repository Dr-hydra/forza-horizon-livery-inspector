[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Spec = Join-Path $RepoRoot "packaging\FH-Livery-Inspector.spec"

Push-Location $RepoRoot
try {
    python -m PyInstaller --noconfirm --clean --distpath dist --workpath build $Spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller exited with code $LASTEXITCODE"
    }
    Write-Host "Built: $(Join-Path $RepoRoot 'dist\FH-Livery-Inspector.exe')"
    Write-Host "Built: $(Join-Path $RepoRoot 'dist\FH-Livery-Inspector-CLI.exe')"
}
finally {
    Pop-Location
}
