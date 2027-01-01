# Keeps drive C of the owner's laptop free of Docker's leftovers (2026-12-30: 81 GB of old files had piled up).
#   powershell -ExecutionPolicy Bypass -File deploy\clean-laptop.ps1 [-DryRun]
# Runs every day as the Windows task "Hyperplane clean-up". The server has its own clean-up in deploy.sh.
# Removes ONLY: crash records of Docker programs older than a day, swap files Docker left behind (never the one in use),
# replaced (untagged) Docker images, and old build files above 5 GB.
# Never touches: quants, results, market data, databases, Docker volumes, named images, settings, running programs.
param([switch]$DryRun)
$ErrorActionPreference = 'Continue'
$temp = Join-Path $env:LOCALAPPDATA 'Temp'
$log = Join-Path $env:LOCALAPPDATA 'hyperplane-cleanup.log'
$freed = [int64]0; $n = 0
function Test-InUse([string]$path) {
    try { $s = [IO.File]::Open($path, 'Open', 'ReadWrite', 'None'); $s.Close(); return $false } catch { return $true }
}
$old = (Get-Date).AddDays(-1)
$files = @()
$crash = Join-Path $temp 'wsl-crashes'
if (Test-Path -LiteralPath $crash) {
    $files += @(Get-ChildItem -LiteralPath $crash -File -Filter 'wsl-crash-*.dmp' | Where-Object { $_.LastWriteTime -lt $old })
}
$files += @(Get-ChildItem -LiteralPath $temp -Directory -Force |
    Where-Object { $_.Name -match '^[0-9A-F]{8}-([0-9A-F]{4}-){3}[0-9A-F]{12}$' } |
    ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -File -Force -Filter 'swap.vhdx' -ErrorAction SilentlyContinue } |
    Where-Object { $_.LastWriteTime -lt $old })
foreach ($f in $files) {
    if (Test-InUse $f.FullName) { continue }
    $size = $f.Length
    if ($DryRun) { Write-Output ("would delete {0:N2} GB {1}" -f ($size / 1GB), $f.FullName); continue }
    try { Remove-Item -LiteralPath $f.FullName -Force -Confirm:$false -ErrorAction Stop; $freed += $size; $n++ } catch { }
}
$docker = 'Docker is not running: skipped'
& docker info --format '{{.ServerVersion}}' > $null 2> $null
if ($LASTEXITCODE -eq 0) {
    if ($DryRun) { $docker = 'Docker: would trim old images and build files' }
    else {
        & docker image prune -f > $null 2> $null
        & docker builder prune -a -f --reserved-space 5gb > $null 2> $null
        $docker = 'Docker: old images and build files trimmed'
    }
}
$free = [math]::Round((Get-PSDrive C).Free / 1GB)
$line = "{0}  {1} files, {2:N1} GB removed. {3}. C: {4} GB free{5}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm'), $n, ($freed / 1GB), $docker, $free, $(if ($DryRun) { ' (dry run)' })
Write-Output $line
if (-not $DryRun) {
    $keep = @(if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 99 }) + $line
    $keep | Set-Content -LiteralPath $log -Encoding utf8
}
