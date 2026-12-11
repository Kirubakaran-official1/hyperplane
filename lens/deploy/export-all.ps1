# The first move of Lens to the server (2026-12-11): EVERYTHING of this computer's Lens — the database (people, quants, results,
# optimizations, broker accounts (sealed — they open only with the same LENS_SECRET), deployments, the data catalogue) and the Fyers market
# files. Run in PowerShell, after the market closes:
#   powershell -ExecutionPolicy Bypass -File "D:\Trading\oracle server\hyperplane\lens\deploy\export-all.ps1"
# It makes lens\exports\lens-<date>\ with lens.dump, market.tar and their .sha256 — then upload the folder (the command is printed) and run
# bash lens/deploy/import-all.sh on the server. The worker, the engine and the live service pause while it packs, then start again.
$ErrorActionPreference = "Stop"
$lens = Split-Path -Parent $PSScriptRoot
$name = "lens-" + (Get-Date -Format "yyyy-MM-dd")
$out = Join-Path $lens "exports\$name"
New-Item -ItemType Directory -Force $out | Out-Null
Set-Location $lens
function Write-Hash($file) {
    $h = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
    [IO.File]::WriteAllText("$file.sha256", "$h  $(Split-Path $file -Leaf)`n")
}
Write-Host "1/4 Pausing the worker, the engine and the live service..."
docker compose stop lens-worker lens-engine lens-live | Out-Null
try {
    Write-Host "2/4 The database (everything)..."
    docker compose exec -T lens-db pg_dump -U lens -d lens -Fc --no-owner -f /tmp/lens.dump
    if ($LASTEXITCODE -ne 0) { throw "The database dump failed" }
    docker compose cp lens-db:/tmp/lens.dump "$out\lens.dump" | Out-Null
    Write-Hash "$out\lens.dump"
    Write-Host "3/4 The Fyers market files (the server builds its own backtest day files from them)..."
    docker run --rm -v "${lens}\data:/d:ro" -v "${out}:/o" alpine tar -cf /o/market.tar -C /d --exclude=*.building --exclude=*.old --exclude=*.v2* --exclude=_t --exclude=*.part --exclude=*.add market
    if ($LASTEXITCODE -ne 0) { throw "Packing the market files failed" }
    Write-Hash "$out\market.tar"
} finally {
    Write-Host "4/4 Starting them again..."
    docker compose start lens-worker lens-engine lens-live | Out-Null
}
$size = "{0:N1} GB" -f (((Get-Item "$out\market.tar").Length + (Get-Item "$out\lens.dump").Length) / 1GB)
Write-Host ""
Write-Host "Done: $out ($size). Upload it to the server (PowerShell, your key file and the server's address):"
Write-Host "  scp -i <your-key-file> -r `"$out`" ubuntu@<server-ip>:~/"
Write-Host "Then on the server:  cd ~/hyperplane && bash lens/deploy/import-all.sh ~/$name"
