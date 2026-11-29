$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.IO.Compression.FileSystem

switch ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()) {
    'X64' {
        $uvArch = 'x86_64'
        $senderArch = 'amd64'
        $uvHash = 'a38b8d1902b7cfbc76b423ba1bb456f623f42064cdc72628b6075b89afd1019a'
        $senderHash = '2faf80ae62b58485fcef534cd3f78cd8b82e71cb04d14c2a5c73dbb4eb6c575a'
    }
    'Arm64' {
        $uvArch = 'aarch64'
        $senderArch = 'arm64'
        $uvHash = '09f47edf90726084a70f9426f6e3ca4f46e9bf7cbf23b1716ec64d60b055fae3'
        $senderHash = '6cb625dbc7a9b0e5dc62e4844bd97f421dd88ec0bd135654c66abccd0aa01a5e'
    }
    default { throw 'This installer supports 64-bit Windows on x64 and ARM64.' }
}

$bridgeHome = if ($env:COMMS_BRIDGE_HOME) { $env:COMMS_BRIDGE_HOME } else { Join-Path $env:LOCALAPPDATA 'Comms Bridge' }
$bin = Join-Path $bridgeHome 'bin'
$notices = Join-Path $bridgeHome 'notices'
$stage = Join-Path ([IO.Path]::GetTempPath()) ('comms-bridge-install-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null

function Get-VerifiedArchive($Url, $Name, $Hash) {
    $archive = Join-Path $stage "$Name.zip"
    Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $archive -TimeoutSec 120
    $sha256 = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($archive)
    try {
        $actual = ([BitConverter]::ToString($sha256.ComputeHash($stream))).Replace('-', '')
    } finally {
        $stream.Dispose()
        $sha256.Dispose()
    }
    if ($actual -ne $Hash) {
        throw "Checksum verification failed for $Name."
    }
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, (Join-Path $stage $Name))
}

try {
    Get-VerifiedArchive "https://github.com/astral-sh/uv/releases/download/0.13.5/uv-$uvArch-pc-windows-msvc.zip" 'uv' $uvHash
    Get-VerifiedArchive "https://github.com/openai/tunnel-client/releases/download/v0.0.21/tunnel-client-v0.0.21-windows-$senderArch.zip" 'sender' $senderHash
    New-Item -ItemType Directory -Path $bin, $notices -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $stage 'uv/uv.exe') -Destination (Join-Path $bin 'uv.exe') -Force
    Copy-Item -LiteralPath (Join-Path $stage 'sender/tunnel-client.exe') -Destination (Join-Path $bin 'sender.exe') -Force
    foreach ($notice in 'LICENSE', 'NOTICE') {
        $source = Join-Path $stage "sender/$notice"
        if (Test-Path -LiteralPath $source -PathType Leaf) {
            Copy-Item -LiteralPath $source -Destination (Join-Path $notices "sender-$notice") -Force
        }
    }

    $uv = Join-Path $bin 'uv.exe'
    $projectDir = Split-Path -Parent $PSScriptRoot
    & $uv sync --locked --script (Join-Path $projectDir 'src/system.py')
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the locked project dependencies.' }
    & $uv --version
    if ($LASTEXITCODE -ne 0) { throw 'The installed uv executable did not start.' }
    & (Join-Path $bin 'sender.exe') --version
    if ($LASTEXITCODE -ne 0) { throw 'The installed Sender executable did not start.' }
    Write-Output "Installed Comms Bridge dependencies in $bin"
} finally {
    $resolvedStage = (Resolve-Path -LiteralPath $stage).Path
    $tempRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path.TrimEnd('\')
    if ((Split-Path -Parent $resolvedStage) -eq $tempRoot -and
        (Split-Path -Leaf $resolvedStage) -match '^comms-bridge-install-[0-9a-f]{32}$' -and
        -not ((Get-Item -LiteralPath $resolvedStage).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        [IO.Directory]::Delete($resolvedStage, $true)
    }
}
