param(
    [string]$JavaHome = 'C:\Program Files\Java\jdk-21.0.12',
    [string]$RuntimePath = (Join-Path $env:TEMP 'ev-infra-runtime-20261206')
)

$projectPath = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectPath '.venv\Scripts\python.exe'
$activatePath = Join-Path $projectPath '.venv\Scripts\Activate.ps1'
$javaPath = Join-Path $JavaHome 'bin\java.exe'

if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Project .venv is missing. Create it before activating this environment.'
}
if (-not (Test-Path -LiteralPath $javaPath -PathType Leaf)) {
    throw 'Java was not found. Pass -JavaHome with a supported JDK directory.'
}

# Spark's Windows batch launcher requires an ASCII path without spaces here.
# A junction references the existing venv; it does not copy or move files.
$RuntimePath = [System.IO.Path]::GetFullPath($RuntimePath)
if ($RuntimePath -match '[^\x21-\x7E]') {
    throw 'Pass -RuntimePath with an absolute ASCII path without spaces.'
}
$venvPath = Join-Path $projectPath '.venv'
$runtimeItem = Get-Item -LiteralPath $RuntimePath -Force -ErrorAction SilentlyContinue
if ($null -eq $runtimeItem) {
    New-Item -ItemType Junction -Path $RuntimePath -Target $venvPath -ErrorAction Stop | Out-Null
} elseif ($runtimeItem.LinkType -ne 'Junction' -or @($runtimeItem.Target).Count -ne 1 -or
          [System.IO.Path]::GetFullPath([string]@($runtimeItem.Target)[0]) -ne $venvPath) {
    throw 'Runtime path already exists and points elsewhere. Choose another -RuntimePath.'
}

. $activatePath
$env:JAVA_HOME = $JavaHome
$env:Path = (Join-Path $JavaHome 'bin') + ';' + $env:Path
$env:SPARK_HOME = Join-Path $RuntimePath 'Lib\site-packages\pyspark'
$env:PYSPARK_PYTHON = Join-Path $RuntimePath 'Scripts\python.exe'
$env:PYSPARK_DRIVER_PYTHON = $env:PYSPARK_PYTHON
$env:SPARK_LOCAL_IP = '127.0.0.1'

Write-Output 'Project environment is ready for this PowerShell session.'
