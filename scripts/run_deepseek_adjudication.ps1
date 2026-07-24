param(
    [string]$Python = ".\.venv\Scripts\python.exe",
    [ValidateSet("sample_2022_2026", "full_2026")]
    [string]$Scope = "sample_2022_2026"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

& $Python "scripts\run_deepseek_adjudication.py" --scope $Scope
if ($LASTEXITCODE -ne 0) {
    throw "DeepSeek adjudication workflow failed."
}
