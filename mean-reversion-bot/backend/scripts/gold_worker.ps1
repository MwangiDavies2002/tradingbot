# Gold Forward Worker — start / stop / check helpers
# Run from PowerShell:  .\scripts\gold_worker.ps1 start|stop|check|test-toast
param(
    [Parameter(Position = 0)]
    [ValidateSet("start", "stop", "check", "test-toast")]
    [string]$Action = "check"
)

$ErrorActionPreference = "Stop"
$backend = Split-Path -Parent $PSScriptRoot
$venvPy  = Join-Path (Split-Path -Parent $backend) ".venv-mt5\Scripts\python.exe"
$worker  = Join-Path $backend "scripts\run_gold_forward_worker.py"
$status  = Join-Path $backend "data\gold_forward_status.json"
$ledger  = Join-Path $backend "data\gold_forward.sqlite3"

function Get-WorkerPid {
    if (Test-Path $status) {
        $s = Get-Content $status -Raw | ConvertFrom-Json
        if ($s.pid) { return [int]$s.pid }
    }
    return $null
}

switch ($Action) {
    "start" {
        $pid0 = Get-WorkerPid
        if ($pid0 -and (Get-Process -Id $pid0 -ErrorAction SilentlyContinue)) {
            Write-Host "Worker already running (pid $pid0)."
        } else {
            Start-Process -FilePath $venvPy -ArgumentList "`"$worker`"" `
                -WorkingDirectory $backend -WindowStyle Minimized
            Start-Sleep -Seconds 5
            Write-Host "Started. Checking status in 10s..."
            Start-Sleep -Seconds 10
            & $PSCommandPath check
        }
    }
    "stop" {
        $pid0 = Get-WorkerPid
        if ($pid0 -and (Get-Process -Id $pid0 -ErrorAction SilentlyContinue)) {
            Stop-Process -Id $pid0 -Force
            Write-Host "Stopped worker (pid $pid0)."
        } else {
            Write-Host "Worker not running."
        }
    }
    "check" {
        if (-not (Test-Path $status)) { Write-Host "No status file yet — worker has not run."; exit 1 }
        $s = Get-Content $status -Raw | ConvertFrom-Json
        $alive = $s.pid -and (Get-Process -Id $s.pid -ErrorAction SilentlyContinue)
        Write-Host ("worker process : " + $(if ($alive) { "RUNNING (pid $($s.pid))" } else { "NOT RUNNING" }))
        Write-Host ("feed_ok        : " + $s.feed_ok)
        Write-Host ("mt5_connected  : " + $s.mt5_connected)
        Write-Host ("market_open    : " + $s.market_open_now)
        Write-Host ("last candle    : " + $s.last_candle_eat + " EAT")
        Write-Host ("signals/notifs : " + $s.counts.signals + " / " + $s.counts.notifications +
                    "  (open trades " + $s.counts.open_trades + ", closed " + $s.counts.closed_trades + ")")
        if ($s.last_error) { Write-Host ("last error     : " + $s.last_error) }
        if (-not $alive) { exit 1 }
    }
    "test-toast" {
        & powershell -NoProfile -ExecutionPolicy Bypass `
            -File (Join-Path $backend "scripts\notify_windows.ps1") `
            -Title "TEST — Gold Forward Worker" `
            -Message "If you can read this, notifications are working." `
            -LaunchUrl "http://localhost:3000/experiments"
        Write-Host "Toast command executed (exit $LASTEXITCODE)."
    }
}
