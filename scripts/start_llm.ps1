#Requires -Version 5.1
<#
.SYNOPSIS
  Tier B (Windows) mirror of scripts/start_llm.sh — start/stop the local llama.cpp server.

.DESCRIPTION
  UNVERIFIED ON A REAL WINDOWS HOST: written on Linux by inspection of
  scripts/start_llm.sh only; never executed on Windows. Treat Windows process/PATH
  behaviour as unverified until run on a real Windows machine.
  No PowerShell AST parse check was run either: pwsh was unavailable on the Linux
  authoring host; this script is text-mirrored from the .sh original and is labelled
  unverified.

  Start/stop the local llama.cpp server (host-native, CUDA when available) for Tier-B
  extraction. Idempotent: if the health endpoint already answers, nothing is started.

  Usage: scripts/start_llm.ps1 [-Stop] [-Status]
  Env:   LL_MODELS_DIR, LL_GGUF_PATH, LL_LLM_HOST, LL_LLM_PORT, LL_LLM_NGL, LL_LLM_CTX,
         LL_LLM_PID_FILE, LL_LLM_OUT_LOG (fallback: LL_LLM_LOG), LL_LLM_ERR_LOG
#>
[CmdletBinding()]
param(
    [switch]$Stop,
    [switch]$Status
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($env:LL_MODELS_DIR) { $MODELS_DIR = $env:LL_MODELS_DIR } else { $MODELS_DIR = Join-Path $HOME 'models\ledgerlens' }
$LLAMA_DIR = Join-Path $MODELS_DIR 'llama.cpp'
if ($env:LL_GGUF_PATH) { $GGUF = $env:LL_GGUF_PATH } else { $GGUF = Join-Path $MODELS_DIR 'gguf\Qwen3-4B-Instruct-2507-Q4_K_M.gguf' }
if ($env:LL_LLM_HOST) { $HOST_ADDR = $env:LL_LLM_HOST } else { $HOST_ADDR = '127.0.0.1' }
if ($env:LL_LLM_PORT) { $PORT = $env:LL_LLM_PORT } else { $PORT = '8081' }
$HEALTH_URL = "http://${HOST_ADDR}:${PORT}/health"
$TEMP_DIR = $env:TEMP
if (-not $TEMP_DIR) { $TEMP_DIR = [System.IO.Path]::GetTempPath() }
if ($env:LL_LLM_PID_FILE) { $PID_FILE = $env:LL_LLM_PID_FILE } else { $PID_FILE = Join-Path $TEMP_DIR 'ledgerlens-llm.pid' }
if ($env:LL_LLM_OUT_LOG) { $OUT_LOG = $env:LL_LLM_OUT_LOG }
elseif ($env:LL_LLM_LOG) { $OUT_LOG = $env:LL_LLM_LOG }
else { $OUT_LOG = Join-Path $TEMP_DIR 'ledgerlens-llm.out.log' }
if ($env:LL_LLM_ERR_LOG) { $ERR_LOG = $env:LL_LLM_ERR_LOG } else { $ERR_LOG = Join-Path $TEMP_DIR 'ledgerlens-llm.err.log' }
foreach ($f in @($PID_FILE, $OUT_LOG, $ERR_LOG)) {
    $dir = Split-Path -Parent $f
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
}

function Test-LlamaHealth {
    # Mirror of: curl -fsS --max-time 2 "$HEALTH_URL" | grep -q ok
    try {
        $resp = Invoke-WebRequest -Uri $HEALTH_URL -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($resp.StatusCode -eq 200 -and $resp.Content -match 'ok') { return $true }
        return $false
    }
    catch {
        return $false
    }
}

function Get-PidFileValue {
    if (Test-Path -LiteralPath $PID_FILE -PathType Leaf) {
        $raw = Get-Content -LiteralPath $PID_FILE -Raw -ErrorAction SilentlyContinue
        if ($raw) {
            $raw = $raw.Trim()
            $parsed = 0
            if ([int]::TryParse($raw, [ref]$parsed)) { return $parsed }
        }
    }
    return 0
}

function Test-ProcessAlive {
    param([int]$ProcessId)
    if ($ProcessId -le 0) { return $false }
    return [bool](Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)
}

if ($Stop) {
    if (Test-Path -LiteralPath $PID_FILE -PathType Leaf) {
        $existingPid = Get-PidFileValue
        if ($existingPid -gt 0 -and (Test-ProcessAlive -ProcessId $existingPid)) {
            Stop-Process -Id $existingPid -ErrorAction SilentlyContinue
            for ($i = 0; $i -lt 30; $i++) {
                if (-not (Test-ProcessAlive -ProcessId $existingPid)) { break }
                Start-Sleep -Milliseconds 200
            }
        }
        Remove-Item -LiteralPath $PID_FILE -Force -ErrorAction SilentlyContinue
    }
    Write-Host "llama-server stopped"
    exit 0
}

if ($Status) {
    $alive = $false
    $existingPid = Get-PidFileValue
    if ($existingPid -gt 0 -and (Test-ProcessAlive -ProcessId $existingPid)) { $alive = $true }
    $healthy = Test-LlamaHealth
    if ($healthy) {
        Write-Host "llama-server healthy on ${HOST_ADDR}:${PORT} (pid $existingPid, log $OUT_LOG)"
        exit 0
    }
    if ($alive) {
        Write-Host "llama-server process running (pid $existingPid) but health check failed at $HEALTH_URL"
        exit 1
    }
    Write-Host "llama-server not running"
    exit 1
}

if (Test-LlamaHealth) {
    Write-Host "llama-server already running on ${HOST_ADDR}:${PORT}"
    exit 0
}

$SERVER_PATH_FILE = Join-Path $LLAMA_DIR '.server_path'
$SERVER_BIN = ''
if (Test-Path -LiteralPath $SERVER_PATH_FILE -PathType Leaf) {
    $rawServerBin = Get-Content -LiteralPath $SERVER_PATH_FILE -Raw -ErrorAction SilentlyContinue
    if ($rawServerBin) { $SERVER_BIN = $rawServerBin.Trim() }
}
if (-not $SERVER_BIN -or -not (Test-Path -LiteralPath $SERVER_BIN -PathType Leaf)) {
    Write-Error "ERROR: llama-server not installed under $LLAMA_DIR (run scripts/setup_models.ps1)"
    exit 1
}
if (-not (Test-Path -LiteralPath $GGUF -PathType Leaf)) {
    Write-Error "ERROR: model file missing: $GGUF (run scripts/setup_models.ps1)"
    exit 1
}

# CUDA runtime DLLs ship in a sibling directory; prepend it to PATH for the child.
$CUDART_DIR = ''
$cudartDirs = Get-ChildItem -LiteralPath $LLAMA_DIR -Directory -Filter 'cudart-*' -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($cudartDirs) {
    $CUDART_DIR = $cudartDirs.FullName
    $env:PATH = "$CUDART_DIR;$env:PATH"
    # Some zips nest the DLLs in a bin\ subdirectory; include it too.
    $cudartBin = Join-Path $CUDART_DIR 'bin'
    if (Test-Path -LiteralPath $cudartBin -PathType Container) {
        $env:PATH = "$cudartBin;$env:PATH"
    }
}

if ($env:LL_LLM_NGL) { $NGL = $env:LL_LLM_NGL } else { $NGL = '99' }
if ($env:LL_LLM_CTX) { $CTX = $env:LL_LLM_CTX } else { $CTX = '4096' }

$argLine = "-m `"$GGUF`" --host $HOST_ADDR --port $PORT -ngl $NGL -c $CTX -fa on --jinja -np 1 --no-webui"

$proc = Start-Process -FilePath $SERVER_BIN -ArgumentList $argLine `
    -RedirectStandardOutput $OUT_LOG -RedirectStandardError $ERR_LOG `
    -WindowStyle Hidden -PassThru
$LLM_PID = $proc.Id
[System.IO.File]::WriteAllText($PID_FILE, "$LLM_PID")

for ($i = 0; $i -lt 120; $i++) {
    if (Test-LlamaHealth) {
        Write-Host "llama-server ready on ${HOST_ADDR}:${PORT} (pid $LLM_PID, log $OUT_LOG)"
        exit 0
    }
    if ($proc.HasExited) {
        Write-Error "ERROR: llama-server exited during startup; last log lines:"
        foreach ($logPath in @($OUT_LOG, $ERR_LOG)) {
            if (Test-Path -LiteralPath $logPath -PathType Leaf) {
                Write-Host "--- $logPath ---"
                Get-Content -LiteralPath $logPath -Tail 20 | ForEach-Object { [Console]::Error.WriteLine($_) }
            }
        }
        exit 1
    }
    Start-Sleep -Seconds 1
}

Write-Error "ERROR: timed out waiting for llama-server health at $HEALTH_URL"
exit 1
