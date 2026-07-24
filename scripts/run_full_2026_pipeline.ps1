param(
    [switch]$WithLlm,
    [switch]$SkipPrepare
)

$arguments = @(".\scripts\run_full_2026_pipeline.py")
if ($WithLlm) {
    $arguments += "--with-llm"
}
if ($SkipPrepare) {
    $arguments += "--skip-prepare"
}

& ".\.venv\Scripts\python.exe" @arguments
exit $LASTEXITCODE
