param([switch]$NoBrowser, [switch]$DownloadModel, [switch]$DownloadAce)
# Relay Music Studio launcher (Windows PowerShell 5.1+).
# Paths come from environment variables or config.json (see config.example.json).

$ErrorActionPreference = 'Stop'

$relayConfig = @{}
$configPath = if ($env:RELAY_CONFIG) { $env:RELAY_CONFIG } else { Join-Path $PSScriptRoot 'config.json' }
if (Test-Path -LiteralPath $configPath -PathType Leaf) {
    $json = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($p in $json.PSObject.Properties) { $relayConfig[$p.Name] = $p.Value }
}

function Get-RelaySetting([string]$envName, [string]$key, $default) {
    $value = [Environment]::GetEnvironmentVariable($envName)
    if ($value) { return $value }
    if ($relayConfig.ContainsKey($key) -and $relayConfig[$key]) { return $relayConfig[$key] }
    return $default
}

function Resolve-RelayPath([string]$path) {
    if (-not $path) { return $null }
    $path = [Environment]::ExpandEnvironmentVariables($path)
    if ([IO.Path]::IsPathRooted($path)) { return $path }
    return [IO.Path]::GetFullPath((Join-Path $PSScriptRoot $path))
}

$relayData = Resolve-RelayPath (Get-RelaySetting 'RELAY_DATA_DIR' 'data_dir' '.relay_music')
$relayPort = [int](Get-RelaySetting 'RELAY_STUDIO_PORT' 'port' 8780)
$relayUrl = "http://127.0.0.1:$relayPort"

function Get-RelayHealth {
    try {
        $status = Invoke-RestMethod -Uri "$relayUrl/api/health" -TimeoutSec 2
        return ($status.app -eq 'relay-music-studio')
    } catch {
        return $false
    }
}

function Find-RelayPython {
    $roots = @()
    $comfyPath = Resolve-RelayPath (Get-RelaySetting 'RELAY_COMFY_PATH' 'comfy_path' $null)
    if ($comfyPath) { $roots += Split-Path -Parent $comfyPath }
    $roots += Join-Path $PSScriptRoot 'ComfyUI_windows_portable'
    foreach ($folder in Get-ChildItem -LiteralPath (Split-Path -Parent $PSScriptRoot) -Directory) {
        $roots += Join-Path $folder.FullName 'ComfyUI_windows_portable'
    }
    foreach ($root in $roots) {
        $python = Join-Path $root 'python_embeded\python.exe'
        $comfy = Join-Path $root 'ComfyUI'
        if ((Test-Path -LiteralPath $python -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $comfy 'comfy_extras\nodes_yue2.py') -PathType Leaf)) {
            $env:RELAY_COMFY_PATH = $comfy
            return $python
        }
    }
    throw 'ComfyUI Windows Portable with YuE2 support was not found. Set comfy_path in config.json or RELAY_COMFY_PATH.'
}

try {
    if ($DownloadAce) {
        $python = Find-RelayPython
        & $python -B (Join-Path $PSScriptRoot 'download_ace15.py')
        exit $LASTEXITCODE
    }
    if ($DownloadModel) {
        $python = Find-RelayPython
        & $python -B (Join-Path $PSScriptRoot 'download_model.py')
        exit $LASTEXITCODE
    }
    if (-not (Get-RelayHealth)) {
        $python = Find-RelayPython
        if (-not $env:OPENAI_API_KEY) {
            $env:OPENAI_API_KEY = [Environment]::GetEnvironmentVariable('OPENAI_API_KEY', 'User')
        }
        [void][IO.Directory]::CreateDirectory($relayData)
        $appPath = Join-Path $PSScriptRoot 'app.py'
        $relayStart = @{
            FilePath = $python
            ArgumentList = @('-X', 'utf8', '-B', ('"{0}"' -f $appPath))
            WorkingDirectory = $PSScriptRoot
            WindowStyle = 'Hidden'
            PassThru = $true
            RedirectStandardOutput = (Join-Path $relayData 'studio.log')
            RedirectStandardError = (Join-Path $relayData 'studio-error.log')
        }
        $relayProcess = Start-Process @relayStart
        $ready = $false
        for ($attempt = 0; $attempt -lt 45; $attempt++) {
            if (Get-RelayHealth) { $ready = $true; break }
            if ($relayProcess.HasExited) { break }
            Start-Sleep -Milliseconds 250
        }
        if (-not $ready) { throw "Relay Music Studio could not start. See $relayData\studio-error.log." }
    }
    Write-Output $relayUrl
    if (-not $NoBrowser) { Start-Process $relayUrl }
} catch {
    if (-not $NoBrowser -and -not $DownloadModel -and -not $DownloadAce) {
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'Relay Music Studio')
    }
    Write-Error $_.Exception.Message
    exit 1
}
