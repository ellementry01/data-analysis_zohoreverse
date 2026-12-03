# Server runbook: day-to-day care

Written 3 Dec 2026. For whoever looks after the Linux server once it is set up.
- The one-time setup is `deploy/SERVER_SETUP.md`. This file only covers running it day to day.
- **Nothing is on the server yet.** Every command below is copied from `SERVER_SETUP.md` (cited as "step N") or from a
  unit or script file in the repo (cited by its path). Nothing here has been run on a server.
- A command marked \* is a standard systemd, Docker, journalctl or ssh command that SERVER_SETUP does not
  write out. Where a task needs a project-specific procedure SERVER_SETUP does not have, this file says **"not defined
  yet (SERVER_SETUP has no step for it)"**.
  Do not make one up on the server; add the step to SERVER_SETUP first.
- Lines marked **TO TEST** in SERVER_SETUP stay untested here too.
- `<angle brackets>` are placeholders, as in SERVER_SETUP. Never put a password, key, token or customer data in this
  file, in git or in chat.

**Shared server (owner, 3 Dec 2026):** the server also runs other projects. We change only what is ours; the
server-wide steps (SSH hardening, firewall, automatic updates, fail2ban) are DEFERRED (SERVER_SETUP 1.1, 1.3, 1.4).

The laptop's own runbooks stay in `analytics/docs/RUNBOOKS.md` (Claude down, spend cap, someone leaves, and so on).
The laptop's operations are in `analytics/docs/context/07-operations.md`.

---

## 1. What runs where

| Part | How it runs | When | Folders and files | Port |
|---|---|---|---|---|
| Vault | systemd `vault` (step 5.1) | always; **sealed after every reboot** | `/opt/vault/data`, `/etc/vault.d/vault.hcl`, audit log `/var/log/vault/audit.log` (5.2) | 127.0.0.1:8200 (cluster 8201) |
| Vault Agent | systemd `vault-agent` (step 5.4) | always; renders once Vault is unsealed | `/etc/vault-agent/`; writes `/run/ellementry/sync.env` and `/run/ellementry/app.env` (memory only) | none |
| Warehouse `ellementry_dw` | PostgreSQL 18, systemd `postgresql@18-main` (step 2) | always | `/etc/postgresql/18/main/`, data in `/var/lib/postgresql/18/main` | localhost:**5434** (the other project's PostgreSQL 16 is on 5432: never use it) |
| App and its database | Docker Compose project `ellementry` in `/opt/ellementry/repo/analytics` (step 6); both services have `restart: unless-stopped` (`analytics/docker-compose.yml`) | always | containers `ellementry-app-1`, `ellementry-db-1`; volumes `ellementry_pgdata`, `ellementry_uploads`; settings `analytics/.env` (a link to `/run/ellementry/app.env`) | app 127.0.0.1:8000, app database 127.0.0.1:5433 |
| HTTPS proxy | Caddy (step 7.1) or nginx (step 7.2) | always | `/etc/caddy/Caddyfile` | 80, 443 (public) |
| Daily job | `ellementry-daily.timer` starts `ellementry-daily.service` as user `ellementry-sync` (step 9; `expand-data-sync/deploy/linux/`) | 07:07 India time; runs late if the server was off (`Persistent=true`) | code `/opt/ellementry/repo/expand-data-sync`; data `/srv/ellementry/exports`; logs `/srv/ellementry/logs/sync`; outbox `/srv/outbox/exports`; portal profiles under `/var/lib/ellementry-sync` | none |
| Nightly backup | `ellementry-backup.timer` starts `ellementry-backup.service`, as root (step 10.1; `deploy/linux/`) | 01:30 | dumps `/srv/ellementry/backups`; encrypted copies `/srv/outbox/backups`; log `/srv/ellementry/logs/backup.log`; settings `/etc/ellementry/backup.conf` | none |
| Disk and Vault check | `ellementry-disk-check.timer` starts `ellementry-disk-check.service` (step 10.4; `deploy/linux/`) | hourly | writes to `/srv/ellementry/logs/problems.log` and syslog | none |
| SSH | the server's own `ssh`, shared with the other projects; we log in as `deploy` with our key (1.2). Hardening, firewall and fail2ban are **DEFERRED** (1.3, 1.4; owner, 3 Dec 2026) | always | nothing of ours in `/etc/ssh`; no ufw or fail2ban set up by us | 22 (public) |
| Off-server copies | the laptop pulls over SSH: `deploy/windows/pull_backups.ps1`, `deploy/windows/pull_exports.ps1` (steps 10.2, 10.5) | daily on the laptop, by hand or a scheduled task | laptop: `%USERPROFILE%\ellementry_backups`; `%USERPROFILE%\ellementry_archive` | 22 |

Users (step 1.2):
- `deploy`: our project's SSH login, with our key (the server is shared; other logins are not ours). It pulls the code
  and runs `docker compose`.
- `ellementry-sync`: no login. It runs the daily job and `dw.py`, and owns `/srv/ellementry`.

---

## 2. Start, stop, restart, status

Run the `docker compose` lines as `deploy`, from `/opt/ellementry/repo/analytics`.

| Part | Start | Stop | Restart | Status |
|---|---|---|---|---|
| Vault | `sudo systemctl enable --now vault` (5.1), then unseal (section 3) | `sudo systemctl stop vault`* (it comes back **sealed**: the daily job, backup and app stop until the unseal) | `sudo systemctl restart vault`*, then unseal (section 3) | `VAULT_ADDR=http://127.0.0.1:8200 vault status` (exit 0 unsealed, 2 sealed, 1 no answer; `deploy/linux/ellementry-disk-check`) |
| Vault Agent | `sudo systemctl daemon-reload && sudo systemctl enable --now vault-agent` (5.4) | `sudo systemctl stop vault-agent`* | `sudo systemctl restart vault-agent`* | `sudo ls -l /run/ellementry/` (5.4): both files present, modes 0640 and 0600; `systemctl status vault-agent`* |
| PostgreSQL (warehouse) | `sudo systemctl start postgresql@18-main`* | `sudo systemctl stop postgresql@18-main`* (stop the daily timer first) | `sudo systemctl restart postgresql@18-main` (2.3) | `pg_lsclusters` (2.1): expect `18 main 5434 online` |
| App database only | `docker compose up -d db && docker compose ps db` (6.3) | `docker compose stop db`* (stops the app's data too) | `docker compose restart db`* | `docker compose ps db` (6.3): wait for "healthy" |
| App | `docker compose up -d` (6.4) | `docker compose stop app`* | `docker compose up -d --force-recreate app` (6.4, 7.3, 8): required after any change to `.env` | `docker compose ps` (6.4): app "healthy"; `curl -sI https://<domain>/api/health \| head -1` (7.1): expect `HTTP/2 200` |
| Docker itself | `sudo systemctl start docker`* | **shared:** do not stop or restart it without the other projects (it stops their containers too) | **shared**, as Stop (1.5) | `systemctl status docker`* |
| Caddy | `sudo systemctl start caddy`* | `sudo systemctl stop caddy`* (the site goes offline) | after a Caddyfile change: `sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy` (7.1) | `curl -sI https://<domain>/api/health \| head -1` (7.1) |
| nginx (if used instead) | `sudo systemctl start nginx`* | `sudo systemctl stop nginx`* | `sudo nginx -t && sudo systemctl reload nginx` (7.2) | `systemctl status nginx`* |
| Daily job timer | `sudo systemctl enable --now ellementry-daily.timer` (9; the timer file's header) | `sudo systemctl disable --now ellementry-daily.timer`* (step 11.2 item 4 "stop the timer"; a run already going is not stopped) | `sudo systemctl restart ellementry-daily.timer`* | `systemctl list-timers ellementry-daily.timer` (the timer file's header; step 9) |
| Daily job, one run now | `sudo systemctl start ellementry-daily.service` (9; the service file's header) | `sudo systemctl stop ellementry-daily.service`* (stops a run in progress) | not applicable | section 5 |
| Backup and disk-check timers | `sudo systemctl enable --now ellementry-backup.timer ellementry-disk-check.timer` (10.1) | `sudo systemctl disable --now ellementry-backup.timer`* (and the same for the disk check) | not applicable | `systemctl list-timers 'ellementry-*'`* |
| Backup, one run now | `sudo systemctl start ellementry-backup.service; sudo tail -20 /srv/ellementry/logs/backup.log` (10.1) | not applicable | not applicable | `sudo ls -l /srv/ellementry/backups /srv/outbox/backups` (10.1) |
| SSH | always on; **shared** | do not stop it (it is the only way in, for every project) | not ours: no `/etc/ssh` change while 1.3 is deferred | `sudo sshd -T \| grep -Ei 'passwordauth\|permitroot'` (1.3) |
| fail2ban, firewall | **DEFERRED** (1.3, 1.4; owner, 3 Dec 2026): not set up by us until the other projects agree | – | – | our ports closed inside the project: `sudo ss -tulpn` (1.4) shows none of ours on `0.0.0.0` or `[::]` |

\* A standard command, not written in SERVER_SETUP. Every other command is from the step named.

**Never** run `docker compose down -v`: it deletes the app's database and uploads (07-operations, "Docker").

---

## 3. After a reboot

Vault starts **sealed** after every reboot (step 5). Until it is unsealed, the Agent writes no env files: the daily job
fails, the app does not start, and the nightly backup cannot read `/etc/ellementry/sync.env`
(`deploy/linux/ellementry-backup` reads it for `dw.py backup`).

The hourly check writes `VAULT PROBLEM: Vault is sealed` to `problems.log` and syslog, and mails it when `ALERT_EMAIL`
is set and a mail relay works (`deploy/linux/ellementry-disk-check`).

Who: the **owner**. The owner keeps the 5 unseal key shares offline; 3 are needed (step 5.1). A share is typed only at
the hidden prompt, never into chat, a file, git or a ticket.

1. Unseal (step 5.1):
   ```bash
   export VAULT_ADDR=http://127.0.0.1:8200
   vault operator unseal      # three times, three different shares (each typed at the hidden prompt)
   ```
2. Check that the Agent rendered both files (step 5.4; "the Agent renders within a minute"):
   ```bash
   sudo ls -l /run/ellementry/          # both files present, modes 0640 and 0600, owners as in the table above
   ```
   Expect `sync.env` (`root:ellementry-sync`, 0640) and `app.env` (`deploy`, 0600).
3. The app (step 5.4): "then `docker compose up -d` (if not automatic)". From `/opt/ellementry/repo/analytics`:
   ```bash
   docker compose up -d
   docker compose ps                      # app "healthy"
   ```
   - Whether the app comes back by itself after a reboot is **TO TEST** (step 5.4). The compose file has
     `restart: unless-stopped`, but `analytics/.env` points into `/run`, which is empty until the unseal.
   - Starting compose only after `/run/ellementry/app.env` exists (a compose unit with
     `ExecStartPre=/usr/bin/test -s /run/ellementry/app.env`) is suggested in 5.4 but **not defined yet** (SERVER_SETUP
     has no unit file for it).
4. The next daily run:
   ```bash
   systemctl list-timers ellementry-daily.timer      # next and last run (step 9)
   ```
   If the server was off at 07:07, the timer runs the job as soon as it is back (`Persistent=true`). If that start
   happened before the unseal, it failed: start one run by hand (section 5).
5. The nightly backup also runs late after a reboot (`Persistent=true` in `ellementry-backup.timer`). If it ran before
   the unseal, check `backup.log` (section 4) and start one by hand (section 2).

---

## 4. Logs, a healthy day, problems and alerts

### Where the logs are

| What | Where | Read it with |
|---|---|---|
| Daily job, one line per run | `/srv/ellementry/logs/sync/last_run.txt` | `sudo -u ellementry-sync cat /srv/ellementry/logs/sync/last_run.txt` (9) |
| Daily job, every step | `/srv/ellementry/logs/sync/run_<date>.log` | `sudo -u ellementry-sync less /srv/ellementry/logs/sync/run_$(date +%F).log` (9) |
| Portals and Amazon (also copied into the run log) | `/srv/ellementry/logs/sync/portals_<date>.log`, `amazon_<date>.log`, each with a `.err` file (`sync/daily.py`) | as above |
| Daily job, as systemd saw it (start, end, exit code) | the journal | `journalctl -u ellementry-daily.service --since today` (9) |
| Failure screenshots (may show customer data) | `/srv/ellementry/logs/artifacts` (step 4) | do not copy them off the server |
| Nightly backup | `/srv/ellementry/logs/backup.log` | `sudo tail -20 /srv/ellementry/logs/backup.log` (10.1) |
| Problems (backup, disk, Vault) | `/srv/ellementry/logs/problems.log`, and syslog with the tags `ellementry-backup`, `ellementry-disk`, `ellementry-vault` | `sudo tail -50 /srv/ellementry/logs/problems.log`*; `journalctl -t ellementry-backup -t ellementry-disk -t ellementry-vault --since today`* |
| App | Docker's log, rotated at 20 MB x 5 (1.5) | `docker compose logs -f app` (6.4); `docker compose logs --tail 50 app` (8) |
| Vault audit | `/var/log/vault/audit.log` (values hashed; 5.2) | `sudo tail -5 /var/log/vault/audit.log`* (one JSON line per request) |
| Off-server copies | on the laptop: `pull_backups.log` in the backup folder, `pull_exports.log` in the archive (10.2, 10.5) | open the file |

The exact daily log names are the ones `sync/daily.py` writes: `run_<date>.log`, `portals_<date>.log`,
`amazon_<date>.log` and `last_run.txt`, in `LOGS_DIR` or `expand-data-sync/logs` (a link to `/srv/ellementry/logs/sync`,
step 4).

### A healthy day

| Time (India) | What | Healthy looks like |
|---|---|---|
| 01:30 | nightly backup | `backup.log` ends with `backup: end, 0 problem(s)`; a new `ellementry_dw_<date>_<time>.dump` and `ellementry_analytics_<date>_<time>.dump` in `/srv/ellementry/backups`, and their `.age` copies in `/srv/outbox/backups` |
| hourly | disk and Vault check | no new line in `problems.log` |
| 07:07 | daily job (it may first wait up to 45 minutes for the sites to answer) | `last_run.txt` shows the date, the time and `OK` |
| after the job | reconcile in the run log ("check the totals") | "N of N agree". **Known:** until the 39 October retail lines are settled (D-130 in `warehouse/docs/ISSUE_LOG.md`, on hold), the server's reconcile shows 3 DIFF lines |
| after the job | alerts refreshed (`dw.py agents run all`), then the app's hourly sync picks them up (07-operations) | no "agent's run failed" bell in the app |
| after 08:00 | the laptop pulls the day's downloads (`pull_exports.ps1`) and backups (`pull_backups.ps1`) | both logs on the laptop end without a problem; exit code 0 |

### The problems log and alerts
- `deploy/linux/ellementry-backup` writes one `BACKUP PROBLEM: ...` line per failure to `problems.log` and syslog. It
  still does its other steps.
- `deploy/linux/ellementry-disk-check` writes `DISK PROBLEM: ...` (a filesystem over `LIMIT`, at most once a day per
  filesystem) and `VAULT PROBLEM: ...` (sealed, or no answer, at most once a day).
- **Mail:** only when `ALERT_EMAIL` is set in `/etc/ellementry/backup.conf` **and** a mail relay works. Both are an
  owner decision (10.4). Setting up a mail relay is **not defined yet** (SERVER_SETUP has no step for it). Until then,
  alerts reach nobody unless someone reads `problems.log`.
- **The daily job does not write to `problems.log`** and sends no mail. A failed run shows only in `last_run.txt`,
  the run log and its exit code in the journal. An alert for it is **not defined yet** (SERVER_SETUP has no step for it).
- Let's Encrypt expiry notices go to `<admin-email>` (7.1, Caddy).
- In the app: a failed alert run shows as a bell message (`analytics/docs/RUNBOOKS.md`, runbook 8).

---

## 5. The daily job

**When.** 07:07 India time, every day (`ellementry-daily.timer`). It waits up to 45 minutes for the sites to answer, then
goes ahead anyway (`sync/daily.py`). It may run up to 7 hours before systemd stops it (`TimeoutStartSec=7h`).

**What it does, in order** (`sync/daily.py`):
1. waits for the sites;
2. starts the Blinkit / Instamart portals and the Amazon reports alongside;
3. downloads from Expand (main), then the franchise Expand;
4. waits for the portals and Amazon (90 minutes each at most);
5. files the reports, converts and files the portal and Amazon files;
6. if anything was filed: backs up the warehouse (`ellementry_dw_auto_*`), loads, rebuilds the marts, checks the totals
   (`reconcile.py --files-window` on Linux) and refreshes the alerts, each only while the status is OK;
7. copies every download into `/srv/outbox/exports` for the laptop, then the 90-day clean-up (section 8);
8. writes `last_run.txt` and exits 1 if anything went wrong.

A missing secret skips only its own step. The reports that did arrive are still loaded.

**Run it by hand** (step 9; the service file's header):
```bash
sudo systemctl start ellementry-daily.service && journalctl -u ellementry-daily.service -f
```
Files are named by their content, so a repeat never loads anything twice (`expand-data-sync/README.md`).

**Smaller checks by hand** (step 9, "First manual runs"):
```bash
# Expand sign-in only; expect: login ok; 296 Dynamic Reports visible
sudo -u ellementry-sync -H sh -c 'cd /opt/ellementry/repo/expand-data-sync && set -a && . /etc/ellementry/sync.env && set +a && .venv/bin/python -m sync.run login-test'
# one report into a scratch folder
sudo -u ellementry-sync -H sh -c 'cd /opt/ellementry/repo/expand-data-sync && set -a && . /etc/ellementry/sync.env && set +a && .venv/bin/python -m sync.run daily --only retail_sales --out-dir /srv/ellementry/logs/try'
```
- `sync/daily.py` also has `python -m sync.daily --dry-run`: it prints every path and command and runs nothing. A
  server command line for it is **not defined yet** (SERVER_SETUP has no step for it).
- The service file's header says the first server run must check that Chromium starts under the unit's settings
  (`python -m sync.run login-test` and `python -m sync.portals check`). **TO TEST.**

**Read its status:**
```bash
sudo -u ellementry-sync cat /srv/ellementry/logs/sync/last_run.txt     # one line: how the last run went (9)
journalctl -u ellementry-daily.service --since today                   # what systemd saw, the exit code (9)
systemctl list-timers ellementry-daily.timer                           # next and last run (9)
```
`last_run.txt` holds `<date> <time>  OK`, or `PROBLEM: ...` listing every problem of the run. "(the reports that did
arrive were loaded)" at the end means the load itself worked.

**When it fails.** Read the `PROBLEM:` text, then the run log. The texts below are the ones `sync/daily.py` writes.

| `last_run.txt` says | What to do |
|---|---|
| `a portal needs signing in again (python -m sync.portals login ...)` | section 6 |
| `Amazon refused the keys (renew them and update AMAZON_CLIENT_SECRET)` | the owner makes a new client secret in Seller Central (LWA credentials, `expand-data-sync/README.md`), then `vault kv patch ellementry/sync AMAZON_CLIENT_SECRET=-` (5.3). The secret expires at least every 180 days (5.5) |
| `no saved Expand sign-in (set EXPAND_URL, EXPAND_USER, EXPAND_PASS)` | a name is missing from Vault or from `sync.env.ctmpl` (5.3, 5.4, 5.5). If Vault is sealed, the whole file is missing: section 3 |
| `franchise sign-in` | only some of `EXPAND_FRANCHISE_URL`, `EXPAND_FRANCHISE_USER`, `EXPAND_FRANCHISE_PASS` are set (`sync.env.example`) |
| `Amazon keys incomplete (set ...)` | the named Amazon names are missing (5.5) |
| `ADMIN_DATABASE_URL must not hold a password (the warehouse was not loaded)` | fix the template: no password in the URL; `.pgpass` (interim) or peer authentication (2.3, 2.4, 5.5) |
| `EXPORT_ARCHIVE_DIR is not set (the downloads were not archived)` | set `EXPORT_ARCHIVE_DIR=/srv/outbox/exports` in the template (10.5) |
| `EXPORT_KEEP_DAYS is not a number of days` | set `EXPORT_KEEP_DAYS=90` (10.5) |
| `portal downloads timed out` / `Amazon reports timed out` | a portal or Amazon ran over 90 minutes; read `portals_<date>.log` / `amazon_<date>.log` |
| `download from Expand` (or any other step name) | that step failed; read the run log at that step. Expand messages (`WATCHDOG`, `Expand is busy`, "Dynamic Report N is now called ...", "Expand ran the report for ... instead of ...") are explained in `expand-data-sync/README.md`, "When something fails" |
| `back up the warehouse`, `load the files`, `rebuild the marts`, `check the totals`, `refresh the alerts` | read the run log at that step. Later warehouse steps did not run. Fix, then run the job again by hand |

**Two machines at once.** During the side-by-side days (step 11.1) do not run the laptop and the server with the same
Expand user at the same time, and run the portals on one machine only, or stagger them (owner decision).

---

## 6. Signing the portals back in

| Portal | How it signs in | Who | On the server |
|---|---|---|---|
| Blinkit PartnersBiz | a one-time code by email; the daily run signs in again by itself with the code from the mailbox (`sync/mailcode.py`) | automatic; the owner when it stops | needs the `MAILCODE_*` names and `BLINKIT_LOGIN_EMAIL` in Vault (5.5) |
| Instamart (Supply and Brand portals) | the same, with `INSTAMART_LOGIN_EMAIL` | automatic; the owner when it stops | the same |
| Expand, main (server5) | user name and password, typed by the program; no emailed code | automatic | `EXPAND_URL`, `EXPAND_USER`, `EXPAND_PASS` in Vault |
| Expand, franchise (server10) | the same, its own sign-in | automatic | `EXPAND_FRANCHISE_URL`, `EXPAND_FRANCHISE_USER`, `EXPAND_FRANCHISE_PASS` (`sync.env.example`) |
| Amazon | no sign-in page: Selling Partner API keys | owner renews the client secret | section 5 |

**How the emailed code works** (`expand-data-sync/README.md`, 2 Dec 2026; `sync/portals.py`):
- When a portal has signed the saved profile out, the run opens a clean sign-in page, types the portal's sign-in
  address, asks for one code, reads it from the mailbox and signs in.
- It never types a password. A captcha or "too many attempts" stops it for that portal (exit code 3).
  `last_run.txt` then says `a portal needs signing in again`. The next run after a good sign-in catches up.
- Only messages that arrived after the code was asked for, and that name the portal, count. Once a run log has shown
  the real sender domains, set the `MAILCODE_SENDERS_*`, `MAILCODE_DKIM_*` and `MAILCODE_WORDS_*` names (5.5; checklist
  Phase 4, S6). Each code taken writes one log line with the sender domain only.
- The saved sessions are `*.signin.json` files in the portal profiles under `/var/lib/ellementry-sync`
  (`LOCALAPPDATA/expand-sync/profiles`). Keep them private (0600 / 0700).

**When the automatic sign-in stops** (captcha, new-device check, lock), someone must look at a real browser once.
- Commands the code offers (`sync/portals.py`): `python -m sync.portals check` (is each portal still signed in?),
  `python -m sync.portals signin blinkit|instamart [--show]` (sign in now with the mailbox code),
  `python -m sync.portals login blinkit|instamart` (a visible browser: the person signs in themselves).
- The server has no screen. SERVER_SETUP step 9 ("First portal sign-in from the server's IP") gives a virtual screen
  over an SSH tunnel, **TO TEST**:
  ```bash
  sudo apt install -y xvfb x11vnc
  sudo -u ellementry-sync -H sh -c 'Xvfb :99 -screen 0 1400x900x24 >/dev/null 2>&1 & sleep 1; x11vnc -display :99 -localhost -once -nopw -quiet >/dev/null 2>&1 &
    cd /opt/ellementry/repo/expand-data-sync && set -a && . /etc/ellementry/sync.env && set +a && DISPLAY=:99 .venv/bin/python -m sync.portals login blinkit'
  # on the laptop: ssh -L 5900:localhost:5900 deploy@<server-ip>   then a VNC viewer on localhost:5900; the owner signs in
  # repeat with "instamart"
  ```
  Afterwards stop the virtual screen: `sudo pkill -u ellementry-sync Xvfb` (9).
- Commands for `check` or `signin` on the server (as `ellementry-sync`, with `sync.env`) are **not defined yet**
  (SERVER_SETUP has no step for them).
- **Expand from the server:** step 9 says "the same with the command the sync README gives for a visible sign-in", but
  the README gives no visible sign-in command for Expand. **Not defined yet.**

**Open owner decision.** Who signs the portals in from the server when they ask for a new-device check is **not
decided** (checklist, "Decisions needed from the owner", item 5). The procedure above is SERVER_SETUP's proposal and is
untested.

**Changed passwords and keys.** The owner types the new value into Vault, one name at a time, from the keyboard (5.3):
```bash
export VAULT_ADDR=http://127.0.0.1:8200
vault kv patch ellementry/sync EXPAND_PASS=-        # type, Enter, Ctrl-D
```
The Agent re-renders `sync.env` by itself. The DPAPI `.xml` files of the laptop cannot be used on the server (5.3).

---

## 7. Backups

### What is made, when, where (step 10.1)

| What | When | Where | Kept |
|---|---|---|---|
| Warehouse dump `ellementry_dw_<date>_<time>.dump` (`dw.py backup`, verified) | 01:30 nightly | `/srv/ellementry/backups` (0600) | newest 3 plus the newest of each of the last 12 months (`KEEP`, `MONTHS`) |
| App database dump `ellementry_analytics_<date>_<time>.dump` (from `ellementry-db-1`, checked with `pg_restore --list`) | 01:30 nightly | `/srv/ellementry/backups` (0600) | the same rule |
| Warehouse dump before each load `ellementry_dw_auto_<date>_<time>.dump` | each daily run that filed something | `/srv/ellementry/backups` | newest 5; the others go after 14 days, only after a good backup (`sync/daily.py`) |
| Encrypted copies `<dump>.age` (age, to `/etc/ellementry/backup-recipients.txt`) | 01:30 nightly | `/srv/outbox/backups` (group `ellementry-out`) | 7 days (`OUTBOX_DAYS`), whether or not the laptop pulled them |
| Vault snapshot `vault_<date>.snap.age` | by the owner, after every change of a secret and at least monthly | `/srv/outbox/backups` | the same 7 days |
| Logs | | `/srv/ellementry/logs` | 30 days (`LOG_DAYS`); `problems.log` stays |

- Removal happens only with `RETENTION=apply` in `/etc/ellementry/backup.conf`. Until then the script only logs what it
  would remove. The owner chose the rule on 3 Dec 2026 (checklist, decision 2).
- Nothing is removed from a family whose newest dump is older than 3 days (10.1).
- The age private key never stays on the server (10.1). The unseal shares never go into any backup.

Vault snapshot (step 10.1, as the owner, signed in to Vault):
```bash
vault operator raft snapshot save /tmp/vault.snap && age -R /etc/ellementry/backup-recipients.txt \
  -o /srv/outbox/backups/vault_$(date +%F).snap.age /tmp/vault.snap && shred -u /tmp/vault.snap
```

### How the laptop pulls them (steps 10.2 and 10.5)
On the laptop, in PowerShell, from the project folder:
```powershell
powershell -ExecutionPolicy Bypass -File deploy\windows\pull_backups.ps1 -Source deploy@<server-ip>:/srv/outbox/backups -Prune
powershell -ExecutionPolicy Bypass -File deploy\windows\pull_exports.ps1 -Source deploy@<server-ip>:/srv/outbox/exports
```
- Both copy only new files, check each sha256, and refuse a folder inside OneDrive. Exit 0 = good, 1 = a problem.
- `pull_exports.ps1` also confirms each file in the server's `RECEIVED.tsv`. Only confirmed files are ever removed on
  the server.
- **The laptop must pull at least once every 7 days.** Older `.age` copies leave the outbox whether pulled or not
  (10.2). The dumps themselves stay on the server under the retention rule.
- Where the off-server copy finally lives is still an owner decision (checklist, decision 2; proposed: the laptop, a
  folder outside OneDrive).

### Restore
Decrypting an off-site copy happens on the owner's machine only (10.3, `pull_backups.ps1` header):
`age -d -i <key-file> -o x.dump x.dump.age`. Copy the dump back to the server over SSH as in step 4 (into
`exports_incoming/_dumps/`, then `sudo mv /home/deploy/exports_incoming/_dumps/*.dump /srv/ellementry/backups/`).

**Warehouse** into an empty database (step 2.5):
```bash
sudo -u postgres createdb -p 5434 -O dw_owner ellementry_dw
sudo install -m 0600 -o postgres -g postgres /srv/ellementry/backups/ellementry_dw_<date>.dump /var/lib/postgresql/restore.dump
sudo -u postgres sh -c 'pg_restore -l /var/lib/postgresql/restore.dump | grep -v "DEFAULT ACL" > /var/lib/postgresql/restore.list'
sudo -u postgres pg_restore -p 5434 --no-owner --role=dw_owner --exit-on-error -L /var/lib/postgresql/restore.list \
  -d ellementry_dw /var/lib/postgresql/restore.dump
sudo rm /var/lib/postgresql/restore.dump /var/lib/postgresql/restore.list
sudo -u postgres psql -p 5434 -d ellementry_dw -v ON_ERROR_STOP=1 --single-transaction -f - \
  < /opt/ellementry/repo/warehouse/sql/995_roles.sql
```
- Then the checks and the reconcile in step 2.5.
- Replacing a live `ellementry_dw` that still exists (stopping the timer, dropping or renaming the database first) is
  **not defined yet** (SERVER_SETUP has no step for it).

**App database** into the compose volume (step 6.3), from `/opt/ellementry/repo/analytics`:
```bash
docker compose up -d db && docker compose ps db                  # wait for "healthy"
docker compose exec -T db dropdb -U ellementry ellementry_analytics
docker compose exec -T db createdb -U ellementry ellementry_analytics
sudo -u ellementry-sync cat /srv/ellementry/backups/ellementry_analytics_<date>.dump \
  | docker compose exec -T db pg_restore -U ellementry -d ellementry_analytics --no-owner --no-acl --exit-on-error
```
- Then check connector 1's host (6.3) and start the app (6.4).
- On a running server, stop the app first: `docker compose stop app`* (section 2). Step 6.3 assumes a new server where
  only `db` runs.

**Vault snapshot:** restoring a snapshot is **not defined yet** (SERVER_SETUP has no step for it). A snapshot is useless
without 3 unseal shares (10.1).

**Restore test** (step 10.3): monthly, and at least once before the switch. It restores into scratch databases
(`ellementry_dw_restoretest`, `restoretest`), compares totals with live, and drops them. Follow 10.3 as written.
- Done on the laptop on 3 Dec 2026, 11:11–11:30 (checklist, Phase 6): all 122 warehouse tables equal to live row for
  row, reconcile 31 of 31 on the restored copy; all 81 app tables equal. That test found the `DEFAULT ACL` problem that
  the `grep -v "DEFAULT ACL"` line above works around.
- Write each server restore test's result in the checklist.

---

## 8. Disk space and the 90-day clean-up

**Disk check** (10.4): hourly, on `/`, `/srv/ellementry`, `/var/lib/postgresql` and `/var/lib/docker`, against
`LIMIT` (80%) in `backup.conf`. To test it once, set `LIMIT=1`, then set it back.

**Space plan** (10.4, measured on the laptop 3 Dec 2026): about 10 GB used now on a 100 GB disk; about 35 GB after a
year with the 90-day rule. The warehouse grows about 1.5 GB a month. The figures come from 8 days of data: check them
after the first month on the server.

**What frees space:**
- **Downloads, 90 days** (steps 4 and 10.5; `deploy/export_archive.py prune`): the daily job removes the outbox copies
  the laptop has confirmed, and confirmed downloads older than `EXPORT_KEEP_DAYS=90` with their filed copies (their
  `MANIFEST.tsv` rows move to `MANIFEST_PRUNED.tsv`). The newest file of each source always stays. **A file the laptop
  has not confirmed is never removed.**
  - It is a dry run until `EXPORT_PRUNE=apply` in the template. Set that after the first few runs' logs look right
    (step 4). The run log shows the step as "remove old downloads the laptop has".
  - So if the laptop stops pulling, the server's downloads stop shrinking.
- **Dumps, outbox `.age` files and logs:** the backup script's retention, with `RETENTION=apply` (section 7).
- **Docker images and build cache:** `docker builder prune` after builds (10.4 table).
- Not needed on the server: the trial copy `ellementry_dw_trial` and test databases (10.4).

When `problems.log` says `DISK PROBLEM`, the mail (if set up) lists the top folders. A command to list them by hand is
**not defined yet** (SERVER_SETUP has no step for it).

---

## 9. Updating the code

**SERVER_SETUP has no update step.** `git pull` on the server, the order of the steps, and when to stop the daily timer
are **not defined yet** (SERVER_SETUP has no step for it).

The pieces SERVER_SETUP does define, to reuse once an update step is written:
- the app: `docker compose build --pull` (6.2), then `docker compose up -d` (6.4); migrations run on start (alembic,
  one process migrates). Check `docker compose logs -f app` for "refuses to start" and `docker compose ps` for
  "healthy" (6.4).
- Python packages: `.../.venv/bin/pip install -r .../requirements.txt` for each venv (step 3).
- The daily job's units: copy them to `/etc/systemd/system/`, `sudo systemd-analyze verify ...`,
  `sudo systemctl daemon-reload` (9).
- The backup scripts and units: the `sudo install ...` lines and `sudo systemctl daemon-reload` (10.1).
- After a warehouse migration applied as `postgres`: run `995_roles.sql` again (2.5, "Re-grant notes").
- After a release, the widget check (6.6): `python3 scripts/configure_warehouse_workspace.py --base http://127.0.0.1:8000 --workspace 34`
  and `python3 scripts/widget_check.py`, with `ELLEMENTRY_API_TOKEN` from `~/.config/ellementry/api_token`.
- Rolling back a bad app release is in `analytics/docs/RUNBOOKS.md`, runbook 6.

---

## 10. When something is wrong

| Symptom | Check | Fix |
|---|---|---|
| App down, daily job failed, backup failed, all after a reboot | `VAULT_ADDR=http://127.0.0.1:8200 vault status` (exit 2 = sealed); `problems.log` has `VAULT PROBLEM` | owner unseals (section 3) |
| `/run/ellementry/` empty although Vault is unsealed | `sudo ls -l /run/ellementry/` (5.4) | `sudo systemctl restart vault-agent`* and `journalctl -u vault-agent --since -10min`*. Its unit has `Restart=on-failure`, `RestartSec=30` (5.4) |
| `https://<domain>` does not answer | `curl -sI https://<domain>/api/health \| head -1` (7.1); `docker compose ps` (6.4) | `docker compose up -d` (6.4); read `docker compose logs -f app` |
| App log says it "refuses to start" | `docker compose logs -f app` (6.4) | a sign-in setting is missing (`AUTH_MODE=google` needs the `GOOGLE_*` values; 5.6, 8). Fix in Vault / the template, then `docker compose up -d --force-recreate app` |
| A changed setting has no effect | | `docker compose up -d --force-recreate app` (6.4); plain `up -d` may not reload `.env` (07-operations) |
| Audit log shows 172.30.0.1, not the client | `docker compose logs app \| tail` (7.3) | step 7.3 |
| `last_run.txt` says `PROBLEM: ...` | the run log | section 5 table |
| A portal needs signing in again | `last_run.txt`; `portals_<date>.log` | section 6 |
| `BACKUP PROBLEM: dw.py backup failed` | `backup.log`; is `/etc/ellementry/sync.env` there (Vault)? | unseal if sealed; then start one backup by hand (section 2) |
| `BACKUP PROBLEM: app database dump failed` | `backup.log`; `docker compose ps db` | start the database (`docker compose up -d db`, 6.3); then one backup by hand |
| `BACKUP PROBLEM: no age recipient ...` | `/etc/ellementry/backup-recipients.txt` | put the owner's `age1...` public line there (10.1) |
| `BACKUP PROBLEM: backup retention reported a problem` | `backup.log` | read the message; the rule is `deploy/backup_retention.py` |
| `DISK PROBLEM: <path> is N% full` | `problems.log` | section 8 |
| Reconcile shows 3 DIFF lines | run log, "check the totals" | known until the 39 October retail lines are settled (D-130, on hold) |
| Laptop's `pull_exports.ps1` or `pull_backups.ps1` exits 1 | `pull_exports.log` / `pull_backups.log` on the laptop | read the message; then pull again. Pull at least every 7 days |
| Cannot log in over SSH | `ssh -v -i $HOME\.ssh\ellementry_server deploy@<server-ip>` from the laptop*; `/home/deploy/.ssh/authorized_keys` (1.2) | user `deploy` with our key. The SSH settings are shared and not ours (1.3 deferred): ask whoever runs the server before changing anything |
