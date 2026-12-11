# Pack this computer's Lens market data for the server (owner 2026-11-22: "download locally first, then migrate it to production").
# Run in PowerShell:
#   powershell -ExecutionPolicy Bypass -File "D:\Trading\oracle server\hyperplane\lens\deploy\export-market.ps1"
# It makes lens\exports\market-<date>\ with
#   market.tar      the downloaded Fyers candle files (data\market) only - owner 2026-11-29: "only the Fyers data, no backtest data":
#                   the server builds its own backtest blocks from them (import-market.sh queues the build)
#   catalogue.sql   the list of what is stored (the download manifest, expiry lists, index levels, checks, download choices) —
#                   + the script list (which stocks / commodities have options switched on) and the splits & bonuses (round 59) —
#                   never Lens users, quants, results or the Fyers keys
#   *.sha256        checksums, so the server can tell the upload arrived whole
# The downloader and the engine pause while it packs (nothing may write meanwhile) and start again at the end.
# Then upload the folder (the command is printed) and run deploy/import-market.sh on the server.
$ErrorActionPreference = "Stop"
$lens = Split-Path -Parent $PSScriptRoot
$name = "market-" + (Get-Date -Format "yyyy-MM-dd")
$out = Join-Path $lens "exports\$name"
New-Item -ItemType Directory -Force $out | Out-Null
Set-Location $lens

function Write-Hash($file) {
    $h = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
    [IO.File]::WriteAllText("$file.sha256", "$h  $(Split-Path $file -Leaf)`n")
}

Write-Host "1/4 Pausing the downloader and the engine..."
docker compose stop lens-worker lens-engine | Out-Null
try {
    Write-Host "2/4 Packing the Fyers data files (no backtest blocks)..."
    docker run --rm -v "${lens}\data:/d:ro" -v "${out}:/o" alpine tar -cf /o/market.tar -C /d --exclude=*.building --exclude=*.old --exclude=*.v2* --exclude=_t --exclude=*.part --exclude=*.add market
    if ($LASTEXITCODE -ne 0) { throw "Packing the data files failed" }
    Write-Hash "$out\market.tar"

    Write-Host "3/4 Writing the list of what is stored..."
    docker compose exec -T lens-db pg_dump -U lens -d lens --data-only --no-owner -t fyers_manifest -t fyers_expiries -t fyers_spot_daily -t fyers_depth -t fyers_quality -t fyers_jobs -t lens_scripts -t lens_corp_actions -f /tmp/market-dump.sql
    if ($LASTEXITCODE -ne 0) { throw "Writing the list failed" }
    docker compose cp lens-db:/tmp/market-dump.sql "$out\dump.part" | Out-Null
    # (the server loads it as one transaction; the dump empties the search path, so the closing lines name the schema)
    $head = "TRUNCATE public.fyers_manifest, public.fyers_expiries, public.fyers_spot_daily, public.fyers_depth, public.fyers_quality, public.fyers_jobs, public.lens_scripts, public.lens_corp_actions RESTART IDENTITY;`n"
    $foot = "UPDATE public.fyers_jobs SET status = 'cancelled', message = 'copied from the local computer' WHERE status IN ('queued', 'running', 'waiting', 'paused');`n" +
            "SELECT pg_catalog.setval(pg_catalog.pg_get_serial_sequence('public.fyers_manifest', 'id'), coalesce(max(id), 0) + 1, false) FROM public.fyers_manifest;`n" +
            "SELECT pg_catalog.setval(pg_catalog.pg_get_serial_sequence('public.fyers_jobs', 'id'), coalesce(max(id), 0) + 1, false) FROM public.fyers_jobs;`n"
    $fs = [IO.File]::Create("$out\catalogue.sql")
    try {
        $b = [Text.Encoding]::UTF8.GetBytes($head); $fs.Write($b, 0, $b.Length)
        $in = [IO.File]::OpenRead("$out\dump.part"); try { $in.CopyTo($fs) } finally { $in.Close() }
        $b = [Text.Encoding]::UTF8.GetBytes($foot); $fs.Write($b, 0, $b.Length)
    } finally { $fs.Close() }
    Remove-Item "$out\dump.part"
    Write-Hash "$out\catalogue.sql"
} finally {
    Write-Host "4/4 Starting the downloader and the engine again..."
    docker compose start lens-worker lens-engine | Out-Null
}
$gb = (Get-ChildItem $out | Measure-Object Length -Sum).Sum / 1GB
Write-Host ""
Write-Host ("Ready: {0}  ({1:N2} GB)" -f $out, $gb)
Write-Host "Upload it (Command Prompt or PowerShell):"
Write-Host ("  pscp -r -i ""D:\Trading\Code\Oracle setup\keys2\putty_pvt_key.ppk"" ""{0}"" ubuntu@130.210.46.117:/home/ubuntu/" -f $out)
Write-Host "Then on the server (PuTTY):"
Write-Host ("  cd ~/hyperplane/lens && bash deploy/import-market.sh ~/{0}" -f $name)
