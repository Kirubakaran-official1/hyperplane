# Moving Lens to the server — the first time (an evening after the market closes)

Where each step runs is in **bold**. Hyperplane keeps running the whole time; only Lens is set up.

## 0. Once, before the evening
### 0a. A 4 GB safety swap (Server)
**What it is:** one 4 GB file on the server's existing boot disk that Linux uses as spare memory when the 12 GB of RAM is full.
**Cost:** nothing. It is a file, not a new Oracle resource: no new disk, no bigger shape. It stays inside Always Free and uses 4 GB of the
96 GB boot volume (81 GB were free on 11 Dec 2026).
**Why:** with no swap, a full RAM makes Linux kill a program at once (it could be a live service). With swap, the server slows for a
moment instead. Live trading is still protected first (lens-live `oom_score_adj` −800; research is killed first).
**How (one line at a time):**
```
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swappiness.conf
sudo sysctl vm.swappiness=10
```
- `fstab` line = the swap comes back after every server restart.
- `swappiness=10` = Linux uses RAM first and the swap only when it must (keeps the server fast).

**Check:** `free -h` shows `Swap: 4.0Gi`; `swapon --show` lists `/swapfile`; `ls -lh /swapfile` = one 4 GB file.
**Undo (if ever wanted):** `sudo swapoff /swapfile && sudo rm /swapfile`, then remove the `/swapfile` line from `/etc/fstab`
(`sudo nano /etc/fstab`) and `sudo rm /etc/sysctl.d/99-swappiness.conf`.

### 0b. The clock (Server)
Lens decides each minute at :59 and orders depend on the time, so the clock must be exact.
`timedatectl` must say *System clock synchronized: yes* (Ubuntu keeps it in sync by itself). If it says *no*:
`sudo timedatectl set-ntp true`, wait a minute, check again. The time zone does not matter (Lens works in IST itself).

### 0c. The code (Laptop)
- git: `git add .` → `git commit -m "Lens Live + production move"` → `git push`.

### 0d. Disk space (Server) — measured on the laptop 11 Dec 2026
| what | size | on the server |
|---|---|---|
| market files (`data/market`) | 8.6 GB | copied (the pack, then unpacked: ~17 GB for a while) |
| backtest day files (`data/blocks`) | 31 GB | NOT copied — rebuilt on the server from the market files (indices first, then commodities, stocks) |
| database | 0.6 GB | copied |
| swap | 4 GB | done |
About 45 GB in all; 81 GB were free. Before the move, free Docker's old build cache: `docker builder prune -f` (11.7 GB reclaimable).
After the import has checked out: `rm -rf ~/lens-<date>` (the pack, ~9 GB).

## 1. Pack the laptop's Lens (Laptop, PowerShell, after 15:35)
`powershell -ExecutionPolicy Bypass -File "D:\Trading\oracle server\hyperplane\lens\deploy\export-all.ps1"`
→ `lens\exports\lens-<date>\` (the database + the market files, ~10 GB). Copy the printed `scp …` line and run it.

## 2. Bring the code (Server)
`cd ~/hyperplane && git pull --ff-only`

## 3. Lens's settings (Server — once)
1. `bash lens/deploy/setup.sh` — makes `lens/.env` (its own database password, the shared admin key).
2. Open `lens/.env` (`nano lens/.env`) and set — copying the values from the laptop's `lens/.env` by hand, never through chat:
   - `LENS_SECRET=` **the laptop's value** (the broker and data keys are sealed with it)
   - the people: `bash lens/deploy/user.sh add <your email> "<Full name>" admin` (asks your password, shows the authenticator key)
   - optional `LENS_TELEGRAM_TOKEN=` / `LENS_TELEGRAM_CHAT=` (Lens's alerts; the same bot as Hyperplane's is fine)
3. `cd lens && docker compose up -d lens-db && cd ..`

## 3b. Lens's web address — lens.quantfriday.in (once)
Lens is opened at **lens.quantfriday.in** (the owner's domain), served by Hyperplane's front door on the same server.
1. **Server** — check the name points to this server: `dig +short lens.quantfriday.in` must print the same IP as `curl -s ifconfig.me`.
   If not: at the domain's DNS provider, an **A record** `lens` → the server's public IP.
2. **Server** — `grep LENS_DOMAIN ~/hyperplane/.env` must print `LENS_DOMAIN=lens.quantfriday.in`. If nothing: add that line
   (`nano ~/hyperplane/.env`), then `cd ~/hyperplane && docker compose up -d api web` — BOTH: the front door (web) serves the
   address and the admin server (api) builds the Open Lens link from it; without api the button opens a broken link. Caddy gets the
   HTTPS certificate by itself.
3. Flattrade (if used): its Redirect URL = `https://lens.quantfriday.in/api/brokers/flattrade/callback`.

## 4. Load everything (Server)
`bash lens/deploy/import-all.sh ~/lens-<date>` → type `yes`. It restores the database, makes it safe (every deployment STOPPED, the laptop's
broker sessions dropped), unpacks the market files, starts Lens and queues the backtest day files (NIFTY / BANKNIFTY / SENSEX first — a few
hours for everything on the server's core; the indices come first).

## 5. Check (Browser + Server)
- Hyperplane ⚙ Admin → Lens admin → **Open Lens** → your quants and results are there.
- Lens admin → Data console: the scripts and dates as on the laptop; Backtest data: the build running.
- **Server**: `cd ~/hyperplane/lens && docker compose ps` — every service `Up`.

## 6. Data sign-ins (Browser)
- **Fyers**: Lens admin → Fyers → Connect, then paste the address from Fyers' page into "Finish connecting" — as on the laptop (15-day
  sign-in; with the PIN saved it signs in every morning by itself). Best: a second Fyers app for the laptop, so the two never sign each other out.
- **Dhan**: Lens admin → Dhan — the same token works here and on the laptop.
- Lens admin → Live feeds → **Prices from: Fyers** — the next morning both feeds show *connected*.

## 7. Shoonya (Browser, the next trading day)
1. Lens → Brokers → Shoonya → **Connect** (sign-in + funds, nothing ordered).
2. **Test order** — a real order that cannot fill, cancelled at once: proves the IP, the Algo ID and the order path.
3. Deploy your quant with **Shadow** ticked (every order worked out, nothing sent) — 2 days; compare with the backtest each evening.
4. One quant **Live, 1 lot**, you watching — then more.

## Later updates
- Hyperplane + Lens: `bash deploy/deploy.sh` (as before) — Lens's live service is NOT restarted in market hours.
- Lens alone: `bash lens/deploy/deploy.sh` · its live service too, after the close: `bash lens/deploy/deploy.sh --live`.

## If anything goes wrong
- Lens alone: `cd ~/hyperplane/lens && docker compose stop` — Hyperplane is untouched. Stop on a Live deployment squares off what it holds.
- The laptop's Lens keeps everything as it was.
