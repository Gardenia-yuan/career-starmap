param(
    [int[]]$Years = @(2022, 2023, 2024, 2025, 2026),
    [int]$LimitPerYear = 0,
    [string]$Scope = "cross_year_2022_2026",
    [int]$MaxLlmRecords = 1000,
    [ValidateRange(1, 3)][int]$MinLlmPriority = 2,
    [int]$MaxDictionaryCandidates = 500,
    [double]$BudgetYuan = 20.0,
    [switch]$ExecuteDeepSeek
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Project Python was not found: $Python"
}

$Processed = Join-Path $Root "data\processed\$Scope"
$Output = Join-Path $Root "outputs\$Scope"
$Normalized = Join-Path $Processed "normalized_jds_2020_2026.jsonl"
$LowConfidence = Join-Path $Processed "low_confidence_records.jsonl"
$LlmOutput = Join-Path $Output "llm_extraction"
$DictionaryOutput = Join-Path $Output "dictionary_update"

$prepareArgs = @(
    (Join-Path $Root "src\preprocessing\prepare_cross_year_data.py"),
    "--output-dir", $Processed,
    "--years"
) + ($Years | ForEach-Object { $_.ToString() })
if ($LimitPerYear -gt 0) {
    $prepareArgs += @("--limit-per-year", $LimitPerYear.ToString())
}
& $Python @prepareArgs
if ($LASTEXITCODE -ne 0) { throw "Cross-year normalization failed" }

$llmArgs = @(
    (Join-Path $Root "tools\dictionary_maintenance\deepseek_low_confidence_workflow.py"),
    "--input", $LowConfidence,
    "--all-records", $Normalized,
    "--output-dir", $LlmOutput,
    "--max-records", $MaxLlmRecords.ToString(),
    "--min-priority", $MinLlmPriority.ToString(),
    "--budget-yuan", $BudgetYuan.ToString()
)
if ($ExecuteDeepSeek) { $llmArgs += "--execute" }
& $Python @llmArgs
if ($LASTEXITCODE -ne 0) { throw "Low-confidence workflow failed" }

$dictionaryArgs = @(
    (Join-Path $Root "tools\dictionary_maintenance\dictionary_update_workflow.py"),
    "--input", $Normalized,
    "--llm-overlays", (Join-Path $LlmOutput "validated_overlays.jsonl"),
    "--output-dir", $DictionaryOutput,
    "--max-candidates", $MaxDictionaryCandidates.ToString(),
    "--budget-yuan", $BudgetYuan.ToString()
)
if ($ExecuteDeepSeek) { $dictionaryArgs += "--execute" }
& $Python @dictionaryArgs
if ($LASTEXITCODE -ne 0) { throw "Dictionary workflow failed" }

Write-Output "Completed. DeepSeek is called only when -ExecuteDeepSeek is provided."
Write-Output "Normalized records: $Normalized"
Write-Output "Dictionary review: $(Join-Path $DictionaryOutput 'dictionary_human_review.csv')"
