# Hyperplane LENS

QuantFriday's back-testing lab. It lives in the `lens/` folder of the Hyperplane repo, but it is a **separate application**: its own
Docker containers, database and sign-in.
- **If Lens stops, Hyperplane is not affected.**
- **Admin:** Hyperplane's dashboard → **⚙ Admin → 🔭 Lens admin**. There you approve or block people, see every sign-in, and later the
  Fyers Data Lab.
- **Address:** Hyperplane's front door (Caddy) passes `lens.quantfriday.in` to Lens over the shared Docker network `qf-edge`.

## First time on the server (once)
1. DNS (Hostinger): add an **A record** `lens` → `130.210.46.117`.
2. Deploy Hyperplane as usual. This brings the `lens/` folder:
   ```
   cd ~/hyperplane && bash deploy/deploy.sh
   ```
3. Add the address, then set Lens up:
   ```
   echo "LENS_DOMAIN=lens.quantfriday.in" >> .env
   bash lens/deploy/setup.sh
   ```
   The setup script:
   - makes `lens/.env` with Lens's own random secrets;
   - adds one shared admin key to Hyperplane's `.env`;
   - makes the `qf-edge` network;
   - starts Lens and restarts Hyperplane's admin server.

After that, `bash deploy/deploy.sh` updates Hyperplane and then Lens. A Lens problem only prints a warning.

## On this computer
Run `bash lens/deploy/setup.sh`, then open http://127.0.0.1:8081.

## Never commit
`lens/.env`, `lens/data/` and `lens/backups/` are git-ignored. Back up `lens/.env` somewhere safe.

## Test everything on this computer first (the same setup as the server)
This computer runs the same code and the same containers as the server. Every Lens change is tried here first, then deployed.
1. **Fyers here:** make a second **non-trading app** in the Fyers API dashboard for this computer. Fyers allows any number of them;
   one app shared by the server and this computer may sign one of them out. Keep its Redirect URL as Fyers' own page.
   Then go to http://127.0.0.1 → ⚙ Admin → 🔭 Lens admin → 📊 Fyers Data Lab → Connection → Connect, and paste the address.
2. **The server's downloads here** (the backtest engine needs only these files, not the database). In Command Prompt:
   ```
   pscp -r -i "D:\Trading\Code\Oracle setup\keys2\putty_pvt_key.ppk" ubuntu@130.210.46.117:/home/ubuntu/hyperplane/lens/data/market "D:\Trading\oracle server\hyperplane\lens\data\"
   ```
   Then ⚙ Admin → 🔭 Lens admin → 🧪 Backtest → **Build data blocks**.
3. Backtests and results are then the same as on the server.

## Download here first, then move the data to the server (owner 2026-11-22)
1. **Download on this computer:** ⚙ Admin → 🔭 Lens admin → 📊 Fyers Data Lab → Bulk download. The defaults are the plan:
   - the index from July 2017;
   - futures from Oct 2018 (SENSEX Aug 2023);
   - options from 1 Oct 2019, ±20 strikes;
   - NIFTY weekly + monthly, BANKNIFTY monthly, SENSEX weekly.

   Check it in **Market data**.
2. **Pack it** (PowerShell):
   ```
   powershell -ExecutionPolicy Bypass -File "D:\Trading\oracle server\hyperplane\lens\deploy\export-market.ps1"
   ```
   It prints the next two commands.
3. **Upload** the folder it made, `lens\exports\market-<date>`, with `pscp -r …` (as printed).
4. **On the server** (PuTTY), deploy the same code first (`cd ~/hyperplane && bash deploy/deploy.sh`), then run:
   ```
   cd ~/hyperplane/lens && bash deploy/import-market.sh ~/market-<date>
   ```
   - It checks the upload, then loads the list of what is stored.
   - If that list cannot load, nothing changes.
   - It then replaces `data/market` and `data/blocks` with the copy.
   - Lens users, quants, results and the Fyers keys are never touched.
5. **Keep the server up to date:** Market data → **Bring the data up to a date**. Only the missing days are fetched. The nightly update
   (18:45) does the same for each day.
