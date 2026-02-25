<#
.SYNOPSIS
    Run Pass@K inference samples across multiple temperatures for Multi-SWE-bench.

.DESCRIPTION
    Runs inference for BurntSushi__ripgrep-2626 at temperatures 0.0, 0.2, 0.5, 0.8
    with multiple samples per temperature to compute Pass@K metrics.

    Sample counts:
    - T=0.0: 2 runs (deterministic baseline)
    - T=0.2: 5 runs
    - T=0.5: 5 runs
    - T=0.8: 5 runs
    Total: 17 runs (~85 min, ~$1.10)
#>

$ErrorActionPreference = "Continue"

# Environment setup
$env:PYTHONPATH = "C:\Users\kaust\benchmarks"
$env:MULTI_SWE_BENCH_SKIP_BUILD = "1"

$PYTHON = "C:\Users\kaust\benchmarks\.venv\Scripts\python.exe"
$DATASET = "benchmarks/multiswebench/data/single_instance.jsonl"

# Temperature configs: [config_file, num_samples, temp_label]
$configs = @(
    @(".llm_config/kimi-k2.5-t0.0.json", 2, "t00"),
    @(".llm_config/kimi-k2.5.json",       5, "t02"),
    @(".llm_config/kimi-k2.5-t0.5.json", 5, "t05"),
    @(".llm_config/kimi-k2.5-t0.8.json", 5, "t08")
)

$totalRuns = 0
$configs | ForEach-Object { $totalRuns += $_[1] }
$completedRuns = 0
$failedRuns = 0
$startTime = Get-Date

Write-Host "=" * 60
Write-Host "  Pass@K Inference Runner"
Write-Host "  Total runs: $totalRuns"
Write-Host "  Started: $startTime"
Write-Host "=" * 60

$results = @()

foreach ($cfg in $configs) {
    $configFile = $cfg[0]
    $numSamples = $cfg[1]
    $tempLabel = $cfg[2]

    Write-Host "`n--- Temperature: $tempLabel (config: $configFile, samples: $numSamples) ---"

    for ($s = 1; $s -le $numSamples; $s++) {
        $note = "$tempLabel-s$s"
        $completedRuns++
        $elapsed = (Get-Date) - $startTime
        $avgPerRun = if ($completedRuns -gt 1) { $elapsed.TotalMinutes / ($completedRuns - 1) } else { 0 }
        $remaining = ($totalRuns - $completedRuns + 1) * $avgPerRun

        Write-Host "`n[$completedRuns/$totalRuns] Running $note (elapsed: $([math]::Round($elapsed.TotalMinutes,1))m, est remaining: $([math]::Round($remaining,1))m)"

        # Clean any existing output for this note
        $outputDir = "eval_outputs\benchmarks__multiswebench__data__single_instance.jsonl-test"
        # The exact subdir depends on model name in config, but we use --note to differentiate

        $runStart = Get-Date
        try {
            $scriptBlock = @"
import _win_compat
import sys
sys.argv = [
    'run_infer',
    '$($configFile.Replace('\','/'))',
    '--dataset', '$DATASET',
    '--split', 'test',
    '--lang', 'rust',
    '--workspace', 'docker',
    '--max-iterations', '30',
    '--max-attempts', '1',
    '--n-limit', '1',
    '--note', '$note',
    '--num-workers', '1'
]
from benchmarks.multiswebench.run_infer import main
main()
"@

            & $PYTHON -c $scriptBlock 2>&1 | Tee-Object -Variable runOutput
            $exitCode = $LASTEXITCODE
        }
        catch {
            $exitCode = 1
            Write-Host "ERROR: $_"
        }

        $runDuration = (Get-Date) - $runStart
        $runResult = @{
            Note = $note
            ExitCode = $exitCode
            DurationMin = [math]::Round($runDuration.TotalMinutes, 2)
        }

        if ($exitCode -eq 0) {
            Write-Host "  PASS: $note completed in $([math]::Round($runDuration.TotalMinutes,1))m"
        } else {
            $failedRuns++
            Write-Host "  FAIL: $note (exit code: $exitCode) in $([math]::Round($runDuration.TotalMinutes,1))m"
        }

        $results += $runResult

        # Brief pause between runs to let Docker settle
        Start-Sleep -Seconds 5
    }
}

# Summary
$totalElapsed = (Get-Date) - $startTime
Write-Host "`n" + ("=" * 60)
Write-Host "  Pass@K Inference Complete"
Write-Host "  Total time: $([math]::Round($totalElapsed.TotalMinutes,1)) minutes"
Write-Host "  Successful: $($totalRuns - $failedRuns) / $totalRuns"
Write-Host "  Failed: $failedRuns"
Write-Host ("=" * 60)

# Print result table
Write-Host "`nResults:"
Write-Host ("{0,-12} {1,-10} {2,-10}" -f "Note", "Status", "Duration")
Write-Host ("-" * 35)
foreach ($r in $results) {
    $status = if ($r.ExitCode -eq 0) { "PASS" } else { "FAIL" }
    Write-Host ("{0,-12} {1,-10} {2,-10}" -f $r.Note, $status, "$($r.DurationMin)m")
}

# Save results
$results | ConvertTo-Json | Out-File -FilePath "eval_outputs/pass_at_k_run_log.json" -Encoding utf8
Write-Host "`nRun log saved to eval_outputs/pass_at_k_run_log.json"
