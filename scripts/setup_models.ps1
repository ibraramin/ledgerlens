#Requires -Version 5.1
<#
.SYNOPSIS
  Tier B (Windows) mirror of scripts/setup_models.sh — idempotent local model setup.

.DESCRIPTION
  UNVERIFIED ON A REAL WINDOWS HOST: this file was written on Linux by inspection of
  scripts/setup_models.sh only; it has never been executed on Windows. Treat all
  Windows-specific paths/URL names as unverified until run on a Windows machine.
  No PowerShell AST parse check was run either: pwsh was unavailable on the Linux
  authoring host; this script is text-mirrored from the .sh original and is labelled
  unverified.

  Mirrors scripts/setup_models.sh:
    - llama.cpp prebuilt CUDA binaries (llama-server.exe) pinned to LLAMA_TAG
      (Windows release assets: llama-<tag>-bin-win-cuda-<variant>-x64.zip and
      cudart-llama-<tag>-bin-win-cuda-<variant>-x64.zip)
    - Qwen3-4B-Instruct-2507 Q4_K_M GGUF (sha256-verified)
    - embeddinggemma-300m + bge-reranker-base ONNX models via fastembed (optional)

  DEV NOTE: setup_models.sh pins sha256 only for the default Linux tarballs
  (bin-ubuntu-cuda-13.5-x64.tar.gz). No sha256 pins exist for the Windows zips in
  the .sh, so none are invented here; the GGUF sha256 is pinned and verified.

  Usage: scripts/setup_models.ps1 [-LlmOnly | -All] [-SkipEmbeddings] [-Force]
  Env:   LL_MODELS_DIR (default $HOME\models\ledgerlens), LLAMA_TAG, LLAMA_CUDA_VARIANT
#>
[CmdletBinding()]
param(
    [switch]$LlmOnly,
    [switch]$SkipEmbeddings,
    [switch]$All,
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ROOT = Split-Path -Parent $PSScriptRoot
if ($env:LL_MODELS_DIR) { $MODELS_DIR = $env:LL_MODELS_DIR } else { $MODELS_DIR = Join-Path $HOME 'models\ledgerlens' }
if ($env:LLAMA_TAG) { $LLAMA_TAG = $env:LLAMA_TAG } else { $LLAMA_TAG = 'b13604' }
# CUDA runtime variant: 13.5 (driver 620+/CUDA UMD 13.5) or 12.8 (older drivers).
if ($env:LLAMA_CUDA_VARIANT) { $LLAMA_CUDA_VARIANT = $env:LLAMA_CUDA_VARIANT } else { $LLAMA_CUDA_VARIANT = '13.5' }
$GGUF_NAME = 'Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
$GGUF_URL = "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/$GGUF_NAME"
$GGUF_SHA256 = '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597'
$RELEASE_BASE = "https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_TAG"

$WITH_EMBEDDINGS = 1
if ($LlmOnly -or $SkipEmbeddings) { $WITH_EMBEDDINGS = 0 }
if ($All) { $WITH_EMBEDDINGS = 1 }

$LLAMA_DIR = Join-Path $MODELS_DIR 'llama.cpp'
$GGUF_DIR = Join-Path $MODELS_DIR 'gguf'
$DL_DIR = Join-Path $MODELS_DIR 'downloads'
$FASTEMBED_DIR = Join-Path $MODELS_DIR 'fastembed'
New-Item -ItemType Directory -Force -Path $LLAMA_DIR, $GGUF_DIR, $DL_DIR | Out-Null

Write-Host "==> models dir: $MODELS_DIR"

function Get-Sha256Hex {
    param([Parameter(Mandatory = $true)][string]$Path)
    return (Get-FileHash -Algorithm SHA256 -Path $Path).Hash.ToLowerInvariant()
}

function Get-RemoteFile {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$OutFile
    )
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source -fL --retry 3 --retry-delay 2 -C - -o $OutFile $Url
        if ($LASTEXITCODE -ne 0) {
            throw "download failed ($LASTEXITCODE): $Url"
        }
    }
    else {
        $oldProgress = $ProgressPreference
        $ProgressPreference = 'SilentlyContinue'
        try {
            Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
        }
        finally {
            $ProgressPreference = $oldProgress
        }
    }
}

# --- 1. llama.cpp prebuilt binaries -----------------------------------------
$SERVER_BIN = ''
$SERVER_PATH_FILE = Join-Path $LLAMA_DIR '.server_path'
if (Test-Path -LiteralPath $SERVER_PATH_FILE -PathType Leaf) {
    $SERVER_BIN = (Get-Content -LiteralPath $SERVER_PATH_FILE -Raw).Trim()
}
if ($Force) {
    $SERVER_BIN = ''
}
# Windows has no executable bit; "installed" == the recorded llama-server.exe exists.
if ($SERVER_BIN -and (Test-Path -LiteralPath $SERVER_BIN -PathType Leaf)) {
    Write-Host "==> llama.cpp: present ($SERVER_BIN)"
}
else {
    # Windows release asset names (mirror of bin-ubuntu-cuda-* tarballs in the .sh).
    $CUDART_NAME = "cudart-llama-${LLAMA_TAG}-bin-win-cuda-${LLAMA_CUDA_VARIANT}-x64.zip"
    $LLAMA_NAME = "llama-${LLAMA_TAG}-bin-win-cuda-${LLAMA_CUDA_VARIANT}-x64.zip"
    foreach ($name in @($CUDART_NAME, $LLAMA_NAME)) {
        $dest = Join-Path $DL_DIR $name
        $needDownload = $true
        if (-not $Force) {
            if ((Test-Path -LiteralPath $dest -PathType Leaf) -and ((Get-Item -LiteralPath $dest).Length -gt 0)) {
                $needDownload = $false
            }
        }
        if ($needDownload) {
            if ($Force -and (Test-Path -LiteralPath $dest)) {
                Remove-Item -LiteralPath $dest -Force
            }
            Write-Host "==> downloading $name"
            Get-RemoteFile -Url "$RELEASE_BASE/$name" -OutFile $dest
        }
    }
    # No sha256 pins for the Windows zips exist in setup_models.sh (its pins cover the
    # default Linux tarballs only); skip verification rather than invent pins.
    Write-Host "==> extracting llama.cpp binaries"
    Expand-Archive -LiteralPath (Join-Path $DL_DIR $CUDART_NAME) -DestinationPath $LLAMA_DIR -Force
    Expand-Archive -LiteralPath (Join-Path $DL_DIR $LLAMA_NAME) -DestinationPath $LLAMA_DIR -Force
    $found = Get-ChildItem -LiteralPath $LLAMA_DIR -Recurse -File -Filter 'llama-server.exe' |
        Select-Object -First 1
    if (-not $found) {
        throw "llama-server.exe not found after extracting $LLAMA_NAME"
    }
    $SERVER_BIN = $found.FullName
    [System.IO.File]::WriteAllText($SERVER_PATH_FILE, $SERVER_BIN)
    Write-Host "==> llama.cpp installed: $SERVER_BIN"
}

# --- 2. Qwen3-4B-Instruct-2507 Q4_K_M GGUF -----------------------------------
$GGUF_PATH = Join-Path $GGUF_DIR $GGUF_NAME
$SHA_OK_FILE = Join-Path $GGUF_DIR '.sha256.ok'
$ggufPresent = $false
if ((Test-Path -LiteralPath $GGUF_PATH -PathType Leaf) -and (Test-Path -LiteralPath $SHA_OK_FILE -PathType Leaf)) {
    $recorded = (Get-Content -LiteralPath $SHA_OK_FILE -Raw).Trim()
    if ($recorded -eq $GGUF_SHA256) { $ggufPresent = $true }
}
if ($Force) { $ggufPresent = $false }
if ($ggufPresent) {
    Write-Host "==> GGUF: present (checksum recorded)"
}
else {
    if ($Force -and (Test-Path -LiteralPath $GGUF_PATH)) {
        Remove-Item -LiteralPath $GGUF_PATH -Force
    }
    Write-Host "==> downloading $GGUF_NAME (2.5 GB)"
    Get-RemoteFile -Url $GGUF_URL -OutFile $GGUF_PATH
    Write-Host "==> verifying sha256"
    $actual = Get-Sha256Hex -Path $GGUF_PATH
    if ($actual -ne $GGUF_SHA256) {
        if (Test-Path -LiteralPath $GGUF_PATH) { Remove-Item -LiteralPath $GGUF_PATH -Force }
        if (Test-Path -LiteralPath $SHA_OK_FILE) { Remove-Item -LiteralPath $SHA_OK_FILE -Force }
        throw "sha256 mismatch for $GGUF_NAME`: expected $GGUF_SHA256 got $actual"
    }
    [System.IO.File]::WriteAllText($SHA_OK_FILE, $GGUF_SHA256)
    Write-Host "==> GGUF verified"
}

# --- 3. Embeddings + reranker (fastembed cache) ------------------------------
if ($WITH_EMBEDDINGS -eq 1) {
    Write-Host "==> fetching embedding + reranker models"
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uv) {
        throw "uv not found on PATH; install uv or rerun with -LlmOnly"
    }
    Push-Location (Join-Path $ROOT 'apps\api')
    try {
        & $uv.Source run python (Join-Path $ROOT 'scripts\download_models.py') `
            --cache-dir $FASTEMBED_DIR --components embed,rerank
        if ($LASTEXITCODE -ne 0) {
            throw "download_models.py failed ($LASTEXITCODE)"
        }
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host "==> skipping embeddings/reranker (-LlmOnly)"
}

$SERVER_BIN = (Get-Content -LiteralPath $SERVER_PATH_FILE -Raw).Trim()
$summary = [ordered]@{
    models_dir   = $MODELS_DIR
    llama_server = $SERVER_BIN
    gguf         = $GGUF_PATH
}
$summary | ConvertTo-Json -Depth 3
Write-Host "MODELS OK"
