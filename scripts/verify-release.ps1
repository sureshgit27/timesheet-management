# Runs the verification in the existing backend virtual environment.
# No execution-policy change, npm installation, migration or provisioning.
[CmdletBinding()]
param(
    [switch]$Full,
    [switch]$Live,
    [string]$ExpectedVersion,
    [string]$Report
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
$Verifier = Join-Path $PSScriptRoot "verify_release.py"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Existing backend virtual environment not found. Verify backend\.venv before running."
}
if (-not (Test-Path -LiteralPath $Verifier -PathType Leaf)) {
    throw "Release verifier script is missing."
}
$Arguments = @($Verifier)
if ($Full) { $Arguments += "--full" }
if ($Live) { $Arguments += "--live" }
if ($ExpectedVersion) { $Arguments += @("--expected-version", $ExpectedVersion) }
if ($Report) { $Arguments += @("--report", $Report) }
& $Python @Arguments
if ($LASTEXITCODE -ne 0) {
    throw "Release verification failed (exit $LASTEXITCODE). Review the reported checks; do not tag the release yet."
}
