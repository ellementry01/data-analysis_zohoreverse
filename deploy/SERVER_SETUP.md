# Linux server setup runbook

Written 3 Dec 2026 from `analytics/docs/PRE_CLOUD_CHECKLIST.md` (phases 4 and 5) and the code as it is today.
Nothing here has been run yet. Lines marked **TO TEST** are untested assumptions.

**What runs where (owner, 2 Dec 2026):**
- The **app** and **its own database** run in Docker (`analytics/Dockerfile`, `analytics/docker-compose.yml`).
- The **warehouse** `ellementry_dw` runs on PostgreSQL 18, installed on the server itself.
- The **daily download** (Expand, Blinkit / Instamart, Amazon) runs on the server itself with Playwright, as a systemd
  timer.

**Assumptions:**
- **Ubuntu 24.04 LTS** (the checklist's target: 4 cores, 20 GB RAM, 100 GB disk). Other distributions: see "Other
  distributions" at the end.
- The provider and the location are not decided. Every step works on any Ubuntu VM with a public IP and SSH access.
- **Location matters for Expand.** From foreign data centres Expand shows a different sign-in page (see
  `expand-data-sync/README.md`). `sync/expand.py` handles both pages, but a server in India is the safer choice. Owner
  decision.

**Placeholders.** Everything in `<angle brackets>` is the owner's to decide or fill in:
- `<domain>`: the app's address, e.g. analytics.company.tld;
- `<server-ip>`. **SSH on this server listens on port 2232, not 22** (step 0, 3 Dec 2026): every `ssh`, `scp` and
  pull-script line here means port 2232. On the laptop, `~/.ssh/config` sets it (`Host <server-ip>` / `Port 2232` /
  `IdentityFile ~/.ssh/ellementry_server` / `IdentitiesOnly yes`), so the commands need no `-p`;
- `<company-domain>`: the Google Workspace domain;
- `<admin-email>`;
- `<offsite-target>`: where backups are copied;
- `<age-recipient>`: the public key backups are encrypted to;

Never put a real password, key or token in this file, in git or in chat.

**Layout on the server:**

| Path | Owner, mode | What |
|---|---|---|
| `/opt/ellementry/repo` | `deploy`, 0755 | Clone of the main repo. `expand-data-sync/` is cloned inside it, as on the laptop. |
| `/srv/ellementry/{exports,backups,logs}` | `ellementry-sync`, 0700 | Customer data, dumps, logs. The repo's `exports` and `backups` are symlinks to these. |
| `/etc/ellementry/sync.env` | link to `/run/ellementry/sync.env` (`root:ellementry-sync`, 0640) | The daily job's settings and secrets, rendered by Vault Agent (step 5). |
| `/opt/ellementry/repo/analytics/.env` | link to `/run/ellementry/app.env` (`deploy`, 0600) | The app's settings and secrets for Docker Compose, rendered by Vault Agent. |
| `/opt/vault/data`, `/etc/vault-agent` | `vault` 0700 / `root` 0700 | Vault's encrypted store; the Agent's sign-in and templates. |
| Docker volumes `ellementry_pgdata`, `ellementry_uploads` | Docker | The app's database and uploads. |

**Shared server (owner decision, 3 Dec 2026).** The server also runs other projects, so setup does only what affects
this project:
- our own SSH key (made on the laptop) for our own user; password login stays on for everyone else;
- our own user accounts and folders;
- our database and app closed to the internet, set inside our project only (localhost binds), no server firewall change.

**DEFERRED** until the other projects on the server agree. Do NOT do these at setup: turning off password login and root
login (1.3), the server firewall (1.4, and the ufw rule in 6.1 option B), automatic security updates (1.1), fail2ban
(1.4).

---

## 0. Look at the server first (read only, before anything is installed)

Change nothing in this step: no install, no restart, no config edit. Write the answers into the checklist (decision 6);
some later steps depend on them (marked **SHARED: decide after step 0**).
```bash
# the machine
cat /etc/os-release; uptime; nproc; free -h; df -h
timedatectl                                   # its time zone: the other projects depend on it too
# what runs
systemctl list-units --type=service --state=running --no-pager
command -v docker && sudo docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}'
cat /etc/docker/daemon.json 2>/dev/null
command -v pg_lsclusters && pg_lsclusters      # an existing PostgreSQL? which version and port
systemctl is-active nginx apache2 caddy 2>/dev/null   # a web server already on 80/443?
# which ports are in use (and on which address: 0.0.0.0 means open to the internet if nothing filters it)
sudo ss -tulpn
# who logs in and how
getent passwd | awk -F: '$3 >= 1000 || $1 == "root" {print $1, $7}'
sudo sshd -T | grep -Ei '^(port|permitrootlogin|passwordauthentication|pubkeyauthentication|allowusers|allowgroups) '
ls /etc/ssh/sshd_config.d/
last -n 30
sudo journalctl -u ssh --since -7d --no-pager | grep -oE 'Accepted (password|publickey) for [^ ]+' | sort | uniq -c
# what is already set server-wide (read only)
sudo ufw status verbose 2>/dev/null; systemctl is-active fail2ban unattended-upgrades 2>/dev/null
cat /etc/apt/apt.conf.d/20auto-upgrades 2>/dev/null
```
Settle before step 1, with the owner, from what step 0 shows:
- **Time zone.** Our 07:07 run and PostgreSQL's default time zone need IST. If the server is not on IST, changing it
  affects the other projects: keep it and set the time zone per unit instead (TO DECIDE).
- **Docker** already installed: use it as it is; do not replace `/etc/docker/daemon.json` or restart Docker (1.5).
- **PostgreSQL** already installed: a separate cluster or database for us, on a port nobody uses (step 2; TO DECIDE).
- **A web server already on 80/443:** add our site to it instead of installing Caddy (step 7; TO DECIDE).
- **Ports** 8000, 5433, 5432, 8200 already taken: pick others for our project. (This server: 5432 is the other
  project's PostgreSQL 16; our warehouse is on **5434**.)

---

## 1. Base system

### 1.1 Packages, time zone, security upgrades
```bash
# SHARED: decide after step 0. A full upgrade updates the other projects' packages too; install only what we need:
sudo apt update
sudo apt install -y git curl ca-certificates gnupg rsync age python3.12 python3.12-venv acl
# The 07:07 run and PostgreSQL's default time zone depend on this. SHARED: only if step 0 shows IST already, or the
# owner and the other projects agree; otherwise see step 0. Set before installing PostgreSQL (initdb copies it).
# sudo timedatectl set-timezone Asia/Kolkata
timedatectl                       # expect: Time zone: Asia/Kolkata (IST, +0530); NTP service: active
```
**DEFERRED (owner, 3 Dec 2026): automatic security updates.** Server-wide; only once the other projects agree:
```bash
# sudo apt install -y unattended-upgrades && sudo dpkg-reconfigure -plow unattended-upgrades   # answer Yes
# cat /etc/apt/apt.conf.d/20auto-upgrades                  # expect both lines "1"
```

### 1.2 Users
- `deploy`: our project's login, with our SSH key. It pulls the code and runs `docker compose`. (Other people's logins
  on the shared server are not touched.)
- `ellementry-sync`: a system user with no login. It runs the daily job and `dw.py`, and owns the data folders.
- The app runs in Docker as the image's own non-root `ellementry` user. It needs no host user.

```bash
# deploy: no password login. sudo still asks for a password: set one, kept by the owner.
sudo adduser --disabled-password --gecos "" deploy
sudo usermod -aG sudo deploy
sudo passwd deploy                # for sudo only. Password login over SSH stays on server-wide (1.3 deferred), so
                                  # this password must be long and random; see the note under 1.3
sudo install -d -m 0700 -o deploy -g deploy /home/deploy/.ssh
echo '<deploy-ssh-public-key>' | sudo tee /home/deploy/.ssh/authorized_keys >/dev/null   # public key only
sudo chown deploy:deploy /home/deploy/.ssh/authorized_keys && sudo chmod 0600 /home/deploy/.ssh/authorized_keys

# ellementry-sync: no shell, private home (Playwright cache, .pgpass, portal profiles)
sudo adduser --system --group --home /var/lib/ellementry-sync --shell /usr/sbin/nologin ellementry-sync
sudo chmod 0700 /var/lib/ellementry-sync
```
Create our key on the laptop (owner, 3 Dec 2026): `ssh-keygen -t ed25519 -f $HOME\.ssh\ellementry_server`. Only the
`.pub` line goes to the server. Then, from the laptop: `ssh -i $HOME\.ssh\ellementry_server deploy@<server-ip>` must
log in with the key. The laptop's pull scripts (10.2, 10.5) call plain `ssh`/`scp`, so they need the key named in
`$HOME\.ssh\config` (`Host <server-ip>` / `User deploy` / `IdentityFile ~/.ssh/ellementry_server` /
`IdentitiesOnly yes`).

### 1.3 SSH hardening: DEFERRED (owner, 3 Dec 2026)
**Do NOT do this at setup.** The server is shared: password login and root login stay as they are until the other
projects agree. Until then our own login uses the key, and nothing in `/etc/ssh` is changed.

Owner, 3 Dec 2026: **left as it is for now, changed later.** While password login is on server-wide, `deploy` (in the sudo group) can also
be logged into with its password. Limiting only `deploy` to key login would need a `Match User deploy` block
(`PasswordAuthentication no`) in `/etc/ssh/sshd_config.d/` and an ssh reload: it touches the shared sshd, so it waits with
the deferred SSH steps. Meanwhile `deploy`'s sudo password must be long and random (1.2).

The full hardening, for when it is agreed. Keep the current session open until a new login with the key works.
```bash
sudo tee /etc/ssh/sshd_config.d/10-ellementry.conf >/dev/null <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AllowUsers deploy
X11Forwarding no
MaxAuthTries 3
EOF
sudo sshd -t && sudo systemctl restart ssh
# from the laptop, in a NEW window:  ssh deploy@<server-ip>   -> must log in with the key
```
Some providers ship their own drop-in that sets `PasswordAuthentication yes`, for example
`/etc/ssh/sshd_config.d/50-cloud-init.conf`. The first value read wins and files are read in name order, so `10-` comes
first. Check it with `sudo sshd -T | grep -Ei 'passwordauth|permitroot'`.

### 1.4 Firewall and fail2ban: DEFERRED (owner, 3 Dec 2026)
**Do NOT do this at setup.** Server-wide; only once the other projects agree. Until then our ports are closed inside
our project only: every compose port is bound to `127.0.0.1` (6.1), PostgreSQL and Vault listen on localhost (2.2,
5.1). Check after setup with `sudo ss -tulpn`: none of our ports may show `0.0.0.0` or `[::]`.

For when it is agreed (the other projects' ports must be added first):
```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp      # Let's Encrypt HTTP check and the redirect to https
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status verbose

sudo tee /etc/fail2ban/jail.d/sshd.local >/dev/null <<'EOF'
[sshd]
enabled = true
backend = systemd
maxretry = 5
bantime = 1h
EOF
sudo systemctl enable --now fail2ban && sudo fail2ban-client status sshd
```
- Docker writes its own iptables rules for published ports, and ufw does not see them. That is why every compose port
  is bound to `127.0.0.1` only (`APP_PORT` 8000, `DB_PORT` 5433). Never publish a port on `0.0.0.0`.
- If the provider has its own network firewall, allow only 22, 80 and 443 there too.

### 1.5 Docker Engine (Docker's apt repository)
**SHARED: decide after step 0.** If Docker is already installed, skip the install, do not replace
`/etc/docker/daemon.json` and do not restart Docker (it restarts the other projects' containers); set log rotation on
our own services in `docker-compose.override.yml` instead (`logging:` per service, 6.1). Only `usermod` below applies.

**Done on this server (owner's yes, 3 Dec 2026):** Docker was not installed (step 0); the block below ran as root,
with `daemon.json` (no other containers existed). Docker 29.10.1, Compose 5.8.1. Still to do: `usermod -aG docker
deploy` once `deploy` exists (1.2). From now on Docker is shared too: never restart it once another project has
containers.
```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt update && sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
# container logs: rotate, so they cannot fill the disk
sudo tee /etc/docker/daemon.json >/dev/null <<'EOF'
{ "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "5" } }
EOF
sudo systemctl restart docker
sudo usermod -aG docker deploy    # the docker group is root-equivalent: deploy only, never ellementry-sync
```
Log out and back in, so that `deploy` gets the group.

### 1.6 The code
```bash
sudo install -d -m 0755 -o deploy -g deploy /opt/ellementry
cd /opt/ellementry
git clone git@github.com:ellementry01/data-analysis_zohoreverse.git repo   # deploy key or https token: owner decision
cd repo
git clone <expand-data-sync-remote> expand-data-sync                     # its own private repo, ignored by the main one
```
- `exports/`, `backups/`, `archive/`, `.ua/`, `.venv`, `node_modules` and every `.env` are not in git. They never go
  to the server this way.
- Step 4 decides what data is copied.

---

## 2. PostgreSQL 18 (the warehouse)

### 2.1 Install from the PGDG apt repository
**SHARED: decide after step 0.** If another project already runs PostgreSQL (`pg_lsclusters` in step 0), do not change
its cluster, its settings or its restarts: use a cluster of our own on a free port.

**Done on this server (owner's yes, 3 Dec 2026):** the other project runs PostgreSQL 16 `16/main` on 127.0.0.1:5432;
the PGDG repository was already there. Installed `postgresql-18` and `postgresql-client-18` (3 new packages, nothing
upgraded; the package created no cluster), then
`pg_createcluster 18 main --port 5434 --encoding UTF8 --locale en_US.UTF-8 --start` (as the laptop: 18.7, UTF-8,
English United States). Result: `18 main 5434 online`, localhost only, time zone Asia/Kolkata, starts on boot. Their
16 was not restarted; their nightly `pg_dump` still runs version 16 for their cluster.

**Our warehouse is on port 5434.** Every host `psql`, `createdb`, `dropdb` and `pg_restore` in this file has `-p 5434`:
without it they reach the other project's PostgreSQL 16 on 5432. The install block below is kept for reference only.
```bash
sudo apt install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
sudo apt install -y postgresql-18 postgresql-client-18
pg_lsclusters                     # expect: 18 main 5434 online (and their 16 main 5432)
sudo -u postgres psql -p 5434 -c "SHOW timezone"      # expect Asia/Kolkata (step 1.1 ran first)
```

### 2.2 Settings: localhost only
```bash
sudo tee /etc/postgresql/18/main/conf.d/ellementry.conf >/dev/null <<'EOF'
listen_addresses = 'localhost'      # the app container reaches it through the Unix socket (step 6.3, option A)
password_encryption = 'scram-sha-256'
timezone = 'Asia/Kolkata'
log_timezone = 'Asia/Kolkata'
# memory: 20 GB RAM shared with the app's containers; owner/tuning decision, these are a starting point
shared_buffers = '<4GB>'
effective_cache_size = '<10GB>'
maintenance_work_mem = '<1GB>'
work_mem = '<32MB>'
EOF
```

### 2.3 Client authentication: peer for `dw_owner` from `ellementry-sync`, scram for `ellementry_metrics`
The order of lines matters: the first line that matches is used.
```bash
sudo cp /etc/postgresql/18/main/pg_hba.conf /etc/postgresql/18/main/pg_hba.conf.orig
sudo tee /etc/postgresql/18/main/pg_hba.conf >/dev/null <<'EOF'
# TYPE  DATABASE                          USER                ADDRESS         METHOD
local   all                               postgres                            peer
# the daily job and dw.py: Linux user ellementry-sync logs in as dw_owner, no password (pg_ident map "ellementry")
local   ellementry_dw,ellementry_dw_trial dw_owner                            peer map=ellementry
# INTERIM, until dw.py can use the Unix socket (see the note below): dw_owner over TCP with a password from .pgpass
host    ellementry_dw,ellementry_dw_trial dw_owner            127.0.0.1/32    scram-sha-256
# the app (read-only, mart only): through the socket mounted into the container (option A), or local psql checks
local   ellementry_dw                     ellementry_metrics                  scram-sha-256
host    ellementry_dw                     ellementry_metrics  127.0.0.1/32    scram-sha-256
# option B only (host.docker.internal, step 6.3): the compose network
# host  ellementry_dw                     ellementry_metrics  172.30.0.0/24   scram-sha-256
EOF
sudo tee -a /etc/postgresql/18/main/pg_ident.conf >/dev/null <<'EOF'
# MAPNAME     SYSTEM-USERNAME   PG-USERNAME
ellementry    ellementry-sync   dw_owner
EOF
sudo systemctl restart postgresql@18-main
sudo -u postgres psql -p 5434 -c "SELECT line_number, type, database, user_name, auth_method, error FROM pg_hba_file_rules"
```

**Note: dw.py and peer authentication.**
- **Committed `warehouse/dw.py`:** `pg_env` always sets `PGHOST` to the URL's host, or to `localhost`. It always
  connects over TCP, so the `peer` line is never used.
- **Uncommitted change (3 Dec, another helper):** a URL without a host (`postgresql://dw_owner@/ellementry_dw`)
  leaves `PGHOST` unset, meaning the Unix socket.
  - **TO TEST:** `psql` and `pg_dump` from Ubuntu look for the socket in `/run/postgresql`. But the libpq bundled with
    the `psycopg[binary]` wheel, which the loader uses, looks in `/tmp` by default.
  - So the loader may fail to connect unless `PGHOST=/run/postgresql` reaches it. The change currently removes
    `PGHOST` from the environment.
- Until a run as `dw_owner` over the socket works end to end (`dw.py psql`, `dw.py backup`, `load_manifest.py`,
  `dw.py transform run`), keep the interim `host ... scram-sha-256` line with a `.pgpass` for `ellementry-sync`
  (step 2.4), and `ADMIN_DATABASE_URL=postgresql://dw_owner@localhost:5434/ellementry_dw`.
- After that, delete the line and the `.pgpass` file.

### 2.4 Roles (no passwords in this file)
`sql/995_roles.sql` creates missing roles too, but the restore (2.5) needs them first, because the dump's grants name
them.
```bash
sudo -u postgres psql -p 5434 -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE dw_owner LOGIN;             -- owns ellementry_dw and every warehouse object
CREATE ROLE ellementry_metrics LOGIN;   -- the app's read-only login (mart only)
CREATE ROLE ellementry_app NOLOGIN;     -- the old portal's app schema
SQL
# Set the passwords interactively (typed twice, hidden). New passwords on the server, not the laptop's.
sudo -u postgres psql -p 5434 -c '\password ellementry_metrics'   # also goes into Vault ellementry/app (step 5.6)
sudo -u postgres psql -p 5434 -c '\password dw_owner'             # only for the interim TCP line in 2.3
# .pgpass for ellementry-sync (interim). The owner types the line in the editor: localhost:5434:*:dw_owner:<password>
sudo -u ellementry-sync sh -c 'umask 077; touch /var/lib/ellementry-sync/.pgpass'
sudo -u ellementry-sync -s -- sh -c 'nano /var/lib/ellementry-sync/.pgpass'   # 0600, owner ellementry-sync
```

### 2.5 Restore the warehouse from the latest dump, then the roles file
Copy the dump with the exports (step 4). Use the newest `backups/ellementry_dw_*.dump` taken after 3 Dec 00:03, which
is already schema 2.31: `ellementry_dw_2026-12-03_0003_pre995.dump` is the dump taken *before* 995.

At switch-over (step 11) take a fresh one on the laptop with `python dw.py backup`.
```bash
sudo -u postgres createdb -p 5434 -O dw_owner ellementry_dw
# /srv/ellementry/backups is 0700 ellementry-sync: copy the dump into postgres's private home for the restore.
# The dump's two DEFAULT ACL entries (one FOR ROLE postgres) stop a --role=dw_owner restore with "permission denied to
# change default privileges", so they are left out; 995_roles.sql below sets the right ones (restore test, 3 Dec 2026).
sudo install -m 0600 -o postgres -g postgres /srv/ellementry/backups/ellementry_dw_<date>.dump /var/lib/postgresql/restore.dump
sudo -u postgres sh -c 'pg_restore -l /var/lib/postgresql/restore.dump | grep -v "DEFAULT ACL" > /var/lib/postgresql/restore.list'
sudo -u postgres pg_restore -p 5434 --no-owner --role=dw_owner --exit-on-error -L /var/lib/postgresql/restore.list \
  -d ellementry_dw /var/lib/postgresql/restore.dump
sudo rm /var/lib/postgresql/restore.dump /var/lib/postgresql/restore.list
# grants, REVOKEs from PUBLIC, default privileges and ownership in code (S7); must run as a superuser
sudo -u postgres psql -p 5434 -d ellementry_dw -v ON_ERROR_STOP=1 --single-transaction -f - \
  < /opt/ellementry/repo/warehouse/sql/995_roles.sql
```
The trial copy, if wanted on the server: `sudo -u postgres createdb -p 5434 -O dw_owner ellementry_dw_trial`, then the same
`pg_restore` into it.

**Re-grant notes.**
- `995_roles.sql` is safe to run again. Run it after every restore, and after any migration applied as `postgres`.
- 09 'NEW LAPTOP' describes the manual `GRANT USAGE/SELECT ... mart` after a restore. 995 now covers it, including the
  default privileges for new mart views.

**Checks** (expected values from the 3 Dec live run):
```bash
sudo -u postgres psql -p 5434 -d ellementry_dw -At <<'SQL'
-- every warehouse relation owned by dw_owner: expect 0
SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname IN ('meta','ref','raw','stg','core','mart','insight','app') AND c.relkind IN ('r','p','v','m')
   AND c.relowner <> 'dw_owner'::regrole;
-- ellementry_metrics reads every mart relation (expect equal numbers, 44/44 on 3 Dec) and no raw (expect f)
SELECT count(*) FILTER (WHERE has_table_privilege('ellementry_metrics', c.oid, 'SELECT')) || '/' || count(*)
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'mart' AND c.relkind IN ('r','v','m');
SELECT has_schema_privilege('ellementry_metrics', 'raw', 'USAGE');
SELECT version, migration_file FROM meta.schema_version ORDER BY migration_file DESC LIMIT 3;   -- 2.31 995_roles.sql
SQL
# the app's login works over the socket (password prompt):
psql "host=/run/postgresql port=5434 dbname=ellementry_dw user=ellementry_metrics" -c "SELECT count(*) FROM mart.v_net_sales_daily"
```
**Reconcile:** run it after step 3 (venv) and step 4 (exports). Expect "N of N agree" (31 of 31 on 3 Dec):
```bash
cd /opt/ellementry/repo/warehouse
sudo -u ellementry-sync -H sh -c 'set -a; . /etc/ellementry/sync.env; set +a; .venv/bin/python reconcile.py ../exports'
```

---

## 3. Python 3.12 environments
Ubuntu 24.04's `python3.12` matches the laptop's 3.12.10 minor version (code review A13). The requirements files are
the pinned list.
- All three requirements files pin the laptop's exact versions (3 Dec 2026), `python-dotenv` included; `pip-audit`
  found no known vulnerabilities in them (3 Dec 2026).
```bash
cd /opt/ellementry/repo
# warehouse (dw.py, loader, transform, reconcile, agents)
python3.12 -m venv warehouse/.venv
warehouse/.venv/bin/pip install -r warehouse/requirements.txt
# daily download
python3.12 -m venv expand-data-sync/.venv
expand-data-sync/.venv/bin/pip install -r expand-data-sync/requirements.txt
# Playwright's Chromium in one shared folder that ellementry-sync can read (set the same PLAYWRIGHT_BROWSERS_PATH in
# sync.env). --with-deps installs the system libraries, so it runs as root.
sudo install -d -m 0755 /opt/ellementry/ms-playwright
sudo PLAYWRIGHT_BROWSERS_PATH=/opt/ellementry/ms-playwright \
     expand-data-sync/.venv/bin/playwright install --with-deps chromium
# Optional: the backend venv. The app itself runs in Docker. Most analytics/scripts/*.py use only the standard library
# (system python3); only check_reorder_engine.py and load_test.py import the app.
python3.12 -m venv analytics/backend/.venv && analytics/backend/.venv/bin/pip install -r analytics/backend/requirements.txt
```
- Leave `EXPAND_BROWSER_CHANNEL` unset on the server: the bundled Chromium is used. `chrome` meant the laptop's
  installed Chrome.
- The venvs belong to `deploy` and are world-readable. `ellementry-sync` only runs them.
- Run the job with `PYTHONDONTWRITEBYTECODE=1`, so it never needs to write into the code folders.

---

## 4. Data folders
```bash
sudo install -d -m 0700 -o ellementry-sync -g ellementry-sync /srv/ellementry
sudo install -d -m 0700 -o ellementry-sync -g ellementry-sync /srv/ellementry/exports /srv/ellementry/backups \
     /srv/ellementry/logs /srv/ellementry/logs/sync /srv/ellementry/logs/artifacts
# the outboxes the laptop pulls from (steps 10.2 and 10.5), outside the private /srv/ellementry: readable by the group
# ellementry-out, which deploy joins. RECEIVED.tsv is where the laptop confirms each file it has (deploy appends to it).
sudo groupadd --system ellementry-out && sudo usermod -aG ellementry-out deploy
sudo install -d -m 0750 -o root -g ellementry-out /srv/outbox
sudo install -d -m 2750 -o root -g ellementry-out /srv/outbox/backups
sudo install -d -m 2750 -o ellementry-sync -g ellementry-out /srv/outbox/exports
sudo install -m 0660 -o ellementry-sync -g ellementry-out /dev/null /srv/outbox/exports/RECEIVED.tsv
# the code expects ../exports and ../backups next to warehouse/ (dw.py backup writes to ../backups)
cd /opt/ellementry/repo
ln -s /srv/ellementry/exports exports
ln -s /srv/ellementry/backups backups
# expand-data-sync writes logs/ and artifacts/ (failure screenshots may show customer data) inside its folder
rm -rf expand-data-sync/logs expand-data-sync/artifacts
ln -s /srv/ellementry/logs/sync expand-data-sync/logs
ln -s /srv/ellementry/logs/artifacts expand-data-sync/artifacts
```
If `sync/daily.py` or `sync.env.example` (another helper is writing them) name these folders as settings, use the
settings instead of the links.

**Copying `exports/` from the laptop.** It holds customer data.
- **Owner, 3 Dec 2026: the loaded warehouse only.** No export files go to the server: its `exports/` starts empty and
  fills with its own downloads. The laptop keeps every file (`%USERPROFILE%/ellementry_archive` and its `exports/`).
  The commands below are kept in case that changes.
- Copy over SSH only, never through a share or a third party.
- Windows has no rsync. Use WSL on the laptop, or `scp -r`.
```bash
# on the laptop (WSL), into a private staging folder of deploy:
rsync -a --chmod=D700,F600 -e ssh \
  "/mnt/c/Users/<laptop-user>/OneDrive/Desktop/Rajat/ellementry analytics/exports/" deploy@<server-ip>:exports_incoming/
rsync -a --chmod=F600 -e ssh \
  "/mnt/c/Users/<laptop-user>/OneDrive/Desktop/Rajat/ellementry analytics/backups/ellementry_dw_<date>.dump" \
  "/mnt/c/Users/<laptop-user>/OneDrive/Desktop/Rajat/ellementry analytics/backups/ellementry_analytics_<date>.dump" \
  deploy@<server-ip>:exports_incoming/_dumps/
# on the server: move into place, give to ellementry-sync, remove the staging copy
sudo mv /home/deploy/exports_incoming/_dumps/*.dump /srv/ellementry/backups/
sudo rsync -a --remove-source-files /home/deploy/exports_incoming/ /srv/ellementry/exports/
sudo rm -rf /home/deploy/exports_incoming
sudo chown -R ellementry-sync:ellementry-sync /srv/ellementry
sudo find /srv/ellementry -type d -exec chmod 0700 {} + && sudo find /srv/ellementry -type f -exec chmod 0600 {} +
# every manifest file arrived intact (MANIFEST.tsv columns: source, file, as_of, sha256, ...): expect only "OK" lines
sudo -u ellementry-sync sh -c 'cd /srv/ellementry/exports && awk -F"\t" "NR>1 {print \$4\"  \"\$2}" MANIFEST.tsv | sha256sum -c --quiet' \
  && echo "all manifest files OK"
```
**TO TEST:** the `file` column should be relative to `exports/`. Check one line with `head -2 MANIFEST.tsv`.

**Retention (owner, 3 Dec 2026): 90 days on the server, every file on the laptop.** About 65 MB of downloads a day.
- The daily job removes downloads older than `EXPORT_KEEP_DAYS=90`, and their filed copies (their `MANIFEST.tsv`
  rows move to `MANIFEST_PRUNED.tsv`), **only once the laptop has confirmed its copy** (step 10.5).
- The newest file of each source always stays.
- It is a dry run until `EXPORT_PRUNE=apply` in `sync.env`: set that after the first few runs' logs look right.
- Logs: 30 days (the nightly backup script, step 10.1).

---

## 5. Secrets (Vault; owner decision, 3 Dec 2026: "Vault from the start")

**How it fits together.** Every secret lives in Vault, on this server. Vault Agent (a small service) signs in to Vault
and writes two env files into memory (`/run`, gone at power-off):

| Rendered file (tmpfs) | Owner, mode | Read by | The old path, now a link to it |
|---|---|---|---|
| `/run/ellementry/sync.env` | `root:ellementry-sync`, 0640 | the daily job (`EnvironmentFile=`) | `/etc/ellementry/sync.env` |
| `/run/ellementry/app.env` | `deploy`, 0600 | Docker Compose | `/opt/ellementry/repo/analytics/.env` |

So every command in this guide that reads `/etc/ellementry/sync.env` or `analytics/.env` works unchanged, and the code
needs no change (it reads environment variables only). Settings that are not secret (paths, switches) are written
straight into the Agent's templates; only the secrets come from Vault.

**Before you start, know the trade-off.** Vault starts **sealed** after every reboot: until the owner unseals it, the
Agent cannot render the files, the daily job and the nightly backup (it reads `/etc/ellementry/sync.env`) fail and
the app does not start. With one server and no cloud key
service, unsealing by hand is the safe choice: 3 of 5 key shares, kept by the owner offline. The disk-check alert
(10.4) also mails when Vault is sealed. Auto-unseal through a cloud key service can be added later. TO TEST: the whole
of step 5 on the server.

### 5.1 Install and start Vault (localhost only)
```bash
# HashiCorp's apt repository (signed). Package: vault (server, CLI and Agent in one binary).
wget -qO- https://apt.releases.hashicorp.com/gpg | sudo gpg --dearmor -o /usr/share/keyrings/hashicorp.gpg
echo "deb [signed-by=/usr/share/keyrings/hashicorp.gpg] https://apt.releases.hashicorp.com $(lsb_release -cs) main" \
  | sudo tee /etc/apt/sources.list.d/hashicorp.list
sudo apt update && sudo apt install -y vault
```
`/etc/vault.d/vault.hcl` (replace the packaged example):
```hcl
ui            = false
disable_mlock = true                 # required with integrated storage
api_addr      = "http://127.0.0.1:8200"
cluster_addr  = "http://127.0.0.1:8201"
storage "raft" {
  path    = "/opt/vault/data"
  node_id = "ellementry-1"
}
listener "tcp" {
  address     = "127.0.0.1:8200"     # never on a public address; ufw stays closed for 8200
  tls_disable = true                 # loopback only; nothing leaves the machine
}
```
```bash
sudo systemctl enable --now vault
export VAULT_ADDR=http://127.0.0.1:8200
vault operator init -key-shares=5 -key-threshold=3
#   prints 5 unseal key shares and the initial root token: the OWNER copies them into the password manager / paper,
#   never into chat, a file on the server, git or the laptop's project folder
vault operator unseal      # three times, three different shares (each typed at the hidden prompt)
vault login                # the initial root token, at the prompt; used only for this setup
```

### 5.2 Audit log, secrets engine, policies
```bash
sudo install -d -m 0700 -o vault -g vault /var/log/vault
vault audit enable file file_path=/var/log/vault/audit.log     # every read and write is logged (values are hashed)
vault secrets enable -path=ellementry kv-v2

vault policy write ellementry-sync - <<'EOF'
path "ellementry/data/sync" { capabilities = ["read"] }
EOF
vault policy write ellementry-app - <<'EOF'
path "ellementry/data/app" { capabilities = ["read"] }
EOF
vault policy write ellementry-admin - <<'EOF'
path "ellementry/data/*"     { capabilities = ["create", "read", "update", "patch"] }
path "ellementry/metadata/*" { capabilities = ["read", "list"] }
EOF
```
- The owner's everyday sign-in is a token with the `ellementry-admin` policy only (`vault token create -policy=ellementry-admin -period=720h`),
  or userpass with a strong password. Then **revoke the root token**: `vault token revoke -self`. A new root token can
  be made later from the unseal shares (`vault operator generate-root`) if ever needed.
- `logrotate`: add `/var/log/vault/audit.log` (weekly, 12 kept, `copytruncate`).

### 5.3 Put the secrets in (the owner types each value)
Each value is read from the keyboard (`=-` reads stdin, so nothing lands in the shell history or in chat). Run as the
owner, signed in with the admin token:
```bash
export VAULT_ADDR=http://127.0.0.1:8200
vault kv put ellementry/sync EXPAND_PASS=-        # type, Enter, Ctrl-D
vault kv patch ellementry/sync AMAZON_CLIENT_SECRET=-
# ... one "patch" per secret name in 5.5 (the first one is "put", every later one "patch")
vault kv get -format=json ellementry/sync | jq -r '.data.data | keys[]'   # check: names only, never values
```
The Windows `.xml` stores (`creds.xml`, `amazon.xml`, `mailcode.xml`, `franchise.xml`) are DPAPI-encrypted for the
laptop's Windows user. They cannot be copied over: the owner re-enters each value here.

### 5.4 Vault Agent: render the two env files
```bash
vault auth enable approle
vault write auth/approle/role/ellementry-agent token_policies="ellementry-sync,ellementry-app" \
      token_ttl=1h token_max_ttl=24h secret_id_ttl=0 secret_id_num_uses=0
sudo install -d -m 0700 /etc/vault-agent
vault read -field=role_id auth/approle/role/ellementry-agent/role-id | sudo tee /etc/vault-agent/role_id >/dev/null
vault write -f -field=secret_id auth/approle/role/ellementry-agent/secret-id | sudo tee /etc/vault-agent/secret_id >/dev/null
sudo chmod 0600 /etc/vault-agent/role_id /etc/vault-agent/secret_id
```
`/etc/vault-agent/agent.hcl`:
```hcl
vault { address = "http://127.0.0.1:8200" }
auto_auth {
  method "approle" {
    config = {
      role_id_file_path                   = "/etc/vault-agent/role_id"
      secret_id_file_path                 = "/etc/vault-agent/secret_id"
      remove_secret_id_file_after_reading = false
    }
  }
}
template {
  source      = "/etc/vault-agent/sync.env.ctmpl"
  destination = "/run/ellementry/sync.env"
  perms       = "0640"
  command     = "chgrp ellementry-sync /run/ellementry/sync.env"
}
template {
  source      = "/etc/vault-agent/app.env.ctmpl"
  destination = "/run/ellementry/app.env"
  perms       = "0600"
  command     = "chown deploy /run/ellementry/app.env"
}
```
Templates (0600 root; edit with `sudoedit`, the Agent re-renders on change):
- `sync.env.ctmpl` starts from `expand-data-sync/deploy/linux/sync.env.example`: the settings that are not secret
  stay as plain lines, and each secret becomes a lookup, for example
  ```
  EXPORT_KEEP_DAYS=90
  {{ with secret "ellementry/data/sync" }}EXPAND_PASS={{ .Data.data.EXPAND_PASS }}
  AMAZON_CLIENT_SECRET={{ .Data.data.AMAZON_CLIENT_SECRET }}{{ end }}
  ```
- `app.env.ctmpl` in the same way from `analytics/.env.docker.example` and the names in 5.6, with the secrets read
  from `ellementry/data/app`.

`/etc/systemd/system/vault-agent.service`:
```ini
[Unit]
Description=Vault Agent (renders the Ellementry env files)
After=vault.service network-online.target
Wants=vault.service
[Service]
ExecStartPre=/usr/bin/install -d -m 0750 -o root -g ellementry-sync /run/ellementry
ExecStart=/usr/bin/vault agent -config=/etc/vault-agent/agent.hcl
Restart=on-failure
RestartSec=30
[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl daemon-reload && sudo systemctl enable --now vault-agent
sudo install -d -m 0750 -o root -g ellementry-sync /etc/ellementry
sudo ln -sf /run/ellementry/sync.env /etc/ellementry/sync.env
sudo -u deploy ln -sf /run/ellementry/app.env /opt/ellementry/repo/analytics/.env
sudo ls -l /run/ellementry/          # both files present, modes 0640 and 0600, owners as in the table above
```
- The daily job (step 9) adds `After=vault-agent.service` and `Wants=vault-agent.service`; its
  `EnvironmentFile=/etc/ellementry/sync.env` stays.
- The app: start compose only after `/run/ellementry/app.env` exists (`ExecStartPre=/usr/bin/test -s
  /run/ellementry/app.env` in a compose unit, or by hand after an unseal). Compose reads `.env` through the link for
  both `${...}` substitution and `env_file`. TO TEST.
- After a reboot: the owner unseals (5.1), the Agent renders within a minute, then `docker compose up -d` (if not
  automatic) and the next 07:07 run works.

### 5.5 Names the daily job reads (secrets go to `ellementry/sync`)
Names the code reads today, for checking against the template. These are names only.

**Expand:**
- `EXPAND_URL`, `EXPAND_USER`, `EXPAND_PASS`;
- the franchise Expand (server10): `EXPAND_FRANCHISE_URL`, `EXPAND_FRANCHISE_USER`, `EXPAND_FRANCHISE_PASS` (secret: put
  `EXPAND_FRANCHISE_PASS` in Vault too); `sync.daily` passes them to its own run as the three names above.

**Amazon SP-API:**
- `AMAZON_CLIENT_ID`, `AMAZON_CLIENT_SECRET`, `AMAZON_REFRESH_TOKEN`;
- the secret expires at least every 180 days: set a reminder.

**Emailed code (Gmail):**
- `MAILCODE_CLIENT_ID`, `MAILCODE_CLIENT_SECRET`, `MAILCODE_REFRESH_TOKEN`, `MAILCODE_USER`;
- or `MAILCODE_PASS` for IMAP;
- `BLINKIT_LOGIN_EMAIL`, `INSTAMART_LOGIN_EMAIL`;
- S6 filters: `MAILCODE_SENDERS_BLINKIT`, `MAILCODE_SENDERS_INSTAMART`, `MAILCODE_DKIM_BLINKIT`, `MAILCODE_DKIM_INSTAMART`,
  `MAILCODE_WORDS_BLINKIT`, `MAILCODE_WORDS_INSTAMART`. Set them once the 3 Dec log has shown the sender domains.

**Warehouse:**
- `ADMIN_DATABASE_URL`:
  - interim: `postgresql://dw_owner@localhost:5434/ellementry_dw`, with no password in it: `.pgpass` supplies it
    (step 2.4);
  - target, peer authentication: `postgresql://dw_owner@/ellementry_dw` (see the note in 2.3);
- optional `PG_BIN` (`dw.py` finds `psql` on `PATH`).

**Paths and runtime:**
- `LOCALAPPDATA`: the portal profiles go to `$LOCALAPPDATA/expand-sync/profiles`. Point it at
  `/var/lib/ellementry-sync`.
- `PLAYWRIGHT_BROWSERS_PATH=/opt/ellementry/ms-playwright`;
- `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1`;
- leave `EXPAND_BROWSER_CHANNEL` unset.

Secret here (into `ellementry/sync`): `EXPAND_PASS` (both Expand runs), `AMAZON_CLIENT_SECRET`,
`AMAZON_REFRESH_TOKEN`, `MAILCODE_CLIENT_SECRET`, `MAILCODE_REFRESH_TOKEN` (or `MAILCODE_PASS`). Everything else above
is a plain setting in `sync.env.ctmpl`.

### 5.6 Names the app reads (secrets go to `ellementry/app`)
`POSTGRES_PASSWORD` is made on the server and put straight into Vault (before the first `docker compose up`: initdb
uses it once):
```bash
openssl rand -base64 33 | vault kv put ellementry/app POSTGRES_PASSWORD=-
```
Secret here (into `ellementry/app`): `POSTGRES_PASSWORD`, `ANTHROPIC_API_KEY` (or `LLM_API_KEY`),
`READONLY_DATABASE_URL` (it holds a password), `ELLEMENTRY_SECRET_KEY`, `ELLEMENTRY_CONN_ELLEMENTRY_PASSWORD`,
`GOOGLE_CLIENT_SECRET`. Everything else below is a plain setting in `app.env.ctmpl`.

`.env.docker.example` does not list the security-fix settings yet. The full set of names comes from
`backend/.env.example`, `docs/context/07-operations.md` and the S2/S4/S8/S9 fixes. These are names only, with the
values to aim for.

**Compose:**
- `POSTGRES_PASSWORD`;
- optional `APP_PORT` (8000), `DB_PORT` (5433), `WEB_CONCURRENCY` (4).
- Do **not** set `DATABASE_URL`: compose builds it.

**AI:**
- `ANTHROPIC_API_KEY`;
- optional `ANTHROPIC_SIMPLE_MODEL` / `ANTHROPIC_COMPLEX_MODEL`: Haiku / Sonnet 5.5 only;
- `AI_DAILY_LIMIT_USER_INR`, `AI_MONTHLY_LIMIT_INR`, `USD_INR_RATE`;
- the assistant switches as on the laptop: `ASSISTANT_DASHBOARD_CHAT`, `ASSISTANT_AGENT_LOOP`, `ASSISTANT_MEMORY`,
  `ASSISTANT_DATA_ISSUES`, `ASSISTANT_GLOBAL`, `ASSISTANT_SCHEDULED`;
- `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` only without an Anthropic key.

**App database:**
- `READONLY_DATABASE_URL`, written by `scripts/setup_readonly_role.py` (step 6.4);
- `ELLEMENTRY_SECRET_KEY`: copy the laptop's value if any connector has a saved, encrypted password. Otherwise make a
  new Fernet key.

**Warehouse connector (S2):**
- `ELLEMENTRY_CONN_ELLEMENTRY_PASSWORD`: the new `ellementry_metrics` password from 2.4;
- `ELLEMENTRY_CONN_ELLEMENTRY_HOST`:
  - option A: `/run/postgresql`;
  - option B: `host.docker.internal`;
  - it must equal connector 1's stored host exactly (step 6.3);
- `ELLEMENTRY_CONN_ELLEMENTRY_USER=ellementry_metrics`;
- `ELLEMENTRY_CONN_ELLEMENTRY_PORT=5434` (required on this server: our warehouse is not on 5432), `ELLEMENTRY_CONN_ELLEMENTRY_DATABASE=ellementry_dw`;
- `CONNECTOR_ALLOWED_HOSTS`:
  - option A: `localhost` (a socket directory counts as `localhost`);
  - option B: `host.docker.internal`;
- `CONNECTOR_REQUIRE_AUTH`: leave unset, so the default `scram-sha-256` applies.

**Sign-in (S4/S8):**
- `AUTH_MODE=google`;
- `PUBLIC_BASE_URL=https://<domain>`;
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`;
- `GOOGLE_ALLOWED_DOMAIN=<company-domain>`;
- `BOOTSTRAP_ADMINS=<admin-email>`;
- optional `SESSION_HOURS` (12), `SESSION_IDLE_HOURS` (4);
- rate limits: `LOGIN_RATE_PER_MINUTE`, `SQL_RATE_PER_MINUTE`, `EXPORT_RATE_PER_MINUTE`.
- Do **not** set `DEV_ALLOWED_CLIENTS`.

**Web server (S9):**
- `FORWARDED_ALLOW_IPS=172.30.0.1`: the compose network's gateway, as the container sees the proxy (step 7);
- `CORS_ORIGINS`: leave empty;
- `MAX_UPLOAD_MB` (200), `MAX_CONCURRENT_UPLOADS` (2), `UPLOAD_MAX_AGE_HOURS` (24);
- `APP_TIMEZONE=Asia/Kolkata`;
- optional guard rails: `QUERY_TIMEOUT_MS`, `AI_QUERY_TIMEOUT_MS`, `QUERY_ROW_LIMIT`, `EXPORT_ROW_LIMIT`.

Not in this file: `ELLEMENTRY_API_TOKEN`. It is for scripts on the host (step 8). Keep it in `deploy`'s own
`~/.config/ellementry/api_token` (0600) and export it only when running a script.

Compose passes everything in `.env` (rendered by Vault Agent, step 5.4) to the app (`env_file`), and the names above reach the container that way. The
`environment:` block only adds defaults, plus `DATABASE_URL`, `TZ` and `WEB_CONCURRENCY`.

---

## 6. The app in Docker

### 6.1 Server-only compose settings (`docker-compose.override.yml`, read automatically)
They do three things: pin the network (a known gateway for `FORWARDED_ALLOW_IPS` and pg_hba), name its bridge (for ufw),
and give the app the warehouse.
```bash
cd /opt/ellementry/repo/analytics
cat > docker-compose.override.yml <<'EOF'
# Server only (deploy/SERVER_SETUP.md step 6). Not in git.
services:
  app:
    volumes:
      # Option A (recommended): the host's PostgreSQL socket, read-only. PostgreSQL stays on localhost.
      - /run/postgresql:/run/postgresql:ro
    # Option B instead: reach the host by name (Docker Engine on Linux has no host.docker.internal by itself)
    # extra_hosts:
    #   - "host.docker.internal:host-gateway"
networks:
  default:
    driver_opts:
      com.docker.network.bridge.name: br-ellementry
    ipam:
      config:
        - subnet: 172.30.0.0/24
          gateway: 172.30.0.1
EOF
echo docker-compose.override.yml >> /opt/ellementry/repo/.git/info/exclude
docker compose config --quiet && echo "compose config OK"
```
- **Check the subnet is free.** If `172.30.0.0/24` clashes with the provider's network, pick another private /24 and
  change it everywhere it appears in this file.
- **Option A, TO TEST:**
  - the container user (`ellementry`, a system uid) must be able to connect to `/run/postgresql/.s.PGSQL.5434`. The
    folder is `postgres:postgres 2775` and the socket `0777`, so it should;
  - if PostgreSQL restarts, the new socket appears in the mounted folder.
- **Option B,** if A fails:
  - `listen_addresses = 'localhost,172.17.0.1'` (docker0; check with `ip -4 addr show docker0`);
  - the commented pg_hba line in 2.3;
  - `sudo ufw allow in on br-ellementry to 172.17.0.1 port 5434 proto tcp`: only once the firewall exists (1.4,
    DEFERRED); while ufw is off, nothing to add. 172.17.0.1 is not a public address, so 5434 stays closed outside;
    check with `sudo ss -tlnp | grep 5434`;
  - a drop-in so PostgreSQL starts after Docker (docker0 must exist):
    `sudo systemctl edit postgresql@18-main` → `[Unit]` `After=docker.service`.

### 6.2 Build
```bash
cd /opt/ellementry/repo/analytics
docker compose build --pull          # node:22 builds the UI, python:3.12-slim the backend
docker image ls ellementry-analytics
```

### 6.3 Restore the app database (`ellementry_analytics_*.dump`) into the compose volume
- Since 17 Nov the app's database lives in PostgreSQL 18 on the laptop. Its dumps have archive format 1.16, which only
  pg_restore 17 or later reads. The compose `db` service is therefore `postgres:18-alpine` (changed 3 Dec).
- Take a fresh dump on the laptop with the app stopped. A running app re-syncs datasets, and pg_dump can fail with
  "cache lookup failed".
```powershell
# laptop (PowerShell), app stopped:
& "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" -h localhost -U dw_owner -Fc -f "backups\ellementry_analytics_<date>.dump" ellementry_analytics
```
```bash
# server: start only the database (a fresh volume: initdb with POSTGRES_PASSWORD), then restore into a clean database
cd /opt/ellementry/repo/analytics
docker compose up -d db && docker compose ps db                  # wait for "healthy"
docker compose exec -T db dropdb -U ellementry ellementry_analytics
docker compose exec -T db createdb -U ellementry ellementry_analytics
sudo -u ellementry-sync cat /srv/ellementry/backups/ellementry_analytics_<date>.dump \
  | docker compose exec -T db pg_restore -U ellementry -d ellementry_analytics --no-owner --no-acl --exit-on-error
# --no-acl: the laptop's grants (dw_owner, ellementry_reader) do not exist here; 6.4 re-creates the reader's
```
**Point the warehouse connector (id 1) at the server's warehouse.** The laptop changed its host to `localhost`, which
inside a container is the container itself. Connectors have no edit route, so change it with SQL.
- `config` holds no password, only `password_env`.
- Check what is there first:
```bash
docker compose exec -T db psql -U ellementry -d ellementry_analytics -c \
  "SELECT id, name, kind, config->>'host' AS host, config->>'port' AS port, config->>'database' AS db, config->>'user' AS usr, config->>'password_env' AS password_env, (config->>'password_encrypted') IS NOT NULL AS has_encrypted FROM ellementry_meta.connectors ORDER BY id"
# option A
docker compose exec -T db psql -U ellementry -d ellementry_analytics -c \
  "UPDATE ellementry_meta.connectors SET config = (config::jsonb || '{\"host\": \"/run/postgresql\"}')::json WHERE id = 1"
# option B: '{"host": "host.docker.internal"}' instead
```
**TO TEST:**
- SQLAlchemy and psycopg accept a socket directory as `host`;
- the S2 check maps a host starting with `/` to `localhost`, so `CONNECTOR_ALLOWED_HOSTS=localhost` is needed.

### 6.4 Start, migrations, read-only login
```bash
docker compose up -d                   # alembic upgrade head runs on start (advisory lock, one process migrates)
docker compose logs -f app             # expect no "refuses to start" (check_startup): AUTH_MODE=google needs the GOOGLE_* values
docker compose ps                      # app "healthy": the HEALTHCHECK calls /api/health (SELECT 1 on the app database)
# the read-only login for user and AI queries (Phase 8): new password, written into Vault (step 5.6)
export VAULT_ADDR=http://127.0.0.1:8200      # signed in with the admin token
python3 scripts/setup_readonly_role.py --vault
sleep 300 && docker compose up -d --force-recreate app     # after the Agent has re-rendered analytics/.env
# the warehouse connector answers (as an admin, after step 8; or check the log for "Connector ... failed")
```

### 6.5 Backend tests inside the image
- The image has no tests and no pytest (`.dockerignore` leaves `backend/tests` out, and only `requirements.txt` is
  installed). Run them in a throwaway container of the **same image**, on a separate test database.
- **Never** use `docker compose run app` for this. It sets `DATABASE_URL` to the real app database, and the tests'
  `conftest.py` only falls back to `TEST_DATABASE_URL` when `DATABASE_URL` is unset.
```bash
cd /opt/ellementry/repo/analytics
docker compose exec -T db createdb -U ellementry ellementry_analytics_test
POSTGRES_PASSWORD="$(grep -E '^POSTGRES_PASSWORD=' .env | cut -d= -f2-)" \
docker run --rm --network ellementry_default --user root --entrypoint sh \
  -e POSTGRES_PASSWORD -e AUTH_MODE=dev -e TODAY_OVERRIDE=2026-10-17 -e HOME=/tmp \
  -v "$PWD/backend/tests:/app/backend/tests:ro" \
  -v "$PWD/backend/evals:/app/backend/evals:ro" \
  -v "$PWD/Dockerfile:/app/Dockerfile:ro" -v "$PWD/docker-compose.yml:/app/docker-compose.yml:ro" \
  -v "$PWD/scripts:/analytics/scripts:ro" -v "$PWD/../warehouse/docs:/warehouse/docs:ro" \
  ellementry-analytics:latest -c '
    pip install -q pytest==9.2.0 PyYAML==6.0.3 &&
    export TEST_DATABASE_URL="postgresql+psycopg://ellementry:${POSTGRES_PASSWORD}@db:5432/ellementry_analytics_test" &&
    python -m pytest -q -p no:cacheprovider tests'
docker compose exec -T db dropdb -U ellementry ellementry_analytics_test
```
- Expect the laptop's result: 863 passed and 1 skipped on 3 Dec.
- **TO TEST:** the mounts reproduce the paths that some tests read:
  - `test_security_s2_s4_s8_s9` reads `Dockerfile` and `docker-compose.yml`;
  - `test_data_issues` reads `warehouse/docs/ISSUE_LOG.md` and `analytics/scripts`.
- `-e AUTH_MODE=dev` undoes the image's `AUTH_MODE=google` default for the tests.

### 6.6 Widget check
- The widget check script is `analytics/scripts/widget_check.py` (in the repo since 3 Dec 2026).
- What it checks: every widget of workspace 34; an error or 0 rows counts as a problem.
- Expect 0 problems, and the same headline values as on the laptop (warehouse stock value at cost).
```bash
cd /opt/ellementry/repo/analytics
export ELLEMENTRY_API_TOKEN="$(cat ~/.config/ellementry/api_token)"     # after step 8; google mode needs it
python3 scripts/configure_warehouse_workspace.py --base http://127.0.0.1:8000 --workspace 34   # re-sync datasets
python3 scripts/widget_check.py
unset ELLEMENTRY_API_TOKEN
```
Then open every dashboard in the browser through `https://<domain>`.

---

## 7. HTTPS reverse proxy
Point the DNS record `<domain>` (A, and AAAA if used) at `<server-ip>` first. Ports 80 and 443 must be reachable
(there is no server firewall yet: 1.4 is deferred).

**SHARED: decide after step 0.** If a web server of another project already holds 80/443, do not install Caddy or
nginx next to it: add our `<domain>` as one more site in that web server, proxying to `127.0.0.1:8000` (TO DECIDE with
the owner and that project). Never `rm` its default site.

### 7.1 Caddy (recommended: automatic Let's Encrypt certificates and renewal)
```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
sudo apt update && sudo apt install -y caddy
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
{
    email <admin-email>          # Let's Encrypt expiry notices
}
<domain> {
    encode zstd gzip
    request_body {
        max_size 210MB           # MAX_UPLOAD_MB is 200
    }
    reverse_proxy 127.0.0.1:8000 # the app's port, bound to the loopback only
}
EOF
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
curl -sI https://<domain>/api/health | head -1        # expect HTTP/2 200
```
- Caddy sets `X-Forwarded-For` and `X-Forwarded-Proto` itself, replacing anything the client sent.
- It streams the assistant's answers without buffering.
- The app sends HSTS itself once `PUBLIC_BASE_URL` is https.

### 7.2 nginx (alternative)
```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo tee /etc/nginx/sites-available/ellementry >/dev/null <<'EOF'
server {
    listen 80;
    server_name <domain>;
    client_max_body_size 210m;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;      # the real client only, never the client's own header
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;                                 # streamed assistant answers
        proxy_read_timeout 300s;
    }
}
EOF
sudo ln -s /etc/nginx/sites-available/ellementry /etc/nginx/sites-enabled/ && sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d <domain> --redirect -m <admin-email> --agree-tos
```

### 7.3 `FORWARDED_ALLOW_IPS`
- Both proxies connect to `127.0.0.1:8000`. That port is published by Docker, so the container sees the connection
  coming from the compose network's gateway, `172.30.0.1` from 6.1, not from `127.0.0.1`.
- Set `FORWARDED_ALLOW_IPS=172.30.0.1` in `.env`, then run `docker compose up -d --force-recreate app`.
- Only local processes can reach that port, so trusting the gateway trusts the proxy. Never use `*`.
- **TO TEST:** sign in, then check that Administration → audit shows the real client IP, not 172.30.0.1:
  - if it shows the proxy, the source address differs: `docker compose logs app | tail` shows what uvicorn sees;
  - if it shows a forged `X-Forwarded-For`, the proxy is not overwriting it.

---

## 8. Google sign-in (the owner, in Google Cloud)
These are the steps in `analytics/docs/context/07-operations.md` ("Company sign-in"), with the server's address. Only
the owner can do them: they need the company Google admin account, and they produce a secret.
1. In console.cloud.google.com, signed in with the company Google Workspace account, open or create the project
   (e.g. "Ellementry Analytics").
2. **APIs & Services → OAuth consent screen:**
   - user type **Internal** (only company accounts can ever sign in);
   - app name "Ellementry Analytics";
   - the support email;
   - scopes `openid`, `email`, `profile`.
3. **Credentials → Create credentials → OAuth client ID → Web application.** Authorised redirect URI:
   `https://<domain>/api/auth/callback`. Keep `http://localhost:8000/api/auth/callback` only if the laptop still needs
   it.
4. The owner writes `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_ALLOWED_DOMAIN`, `BOOTSTRAP_ADMINS`,
   `AUTH_MODE=google` and `PUBLIC_BASE_URL=https://<domain>` into `analytics/.env` on the server, never in chat.
5. Recreate the app and sign in:
   ```bash
   docker compose up -d --force-recreate app && docker compose logs --tail 50 app
   ```
   Open `https://<domain>` and sign in. The bootstrap admin becomes platform admin and admin of every workspace.
6. **Administration → API tokens:** create one for the host scripts, saved as `~/.config/ellementry/api_token`
   (0600, owner `deploy`).
7. Add the COO and others as workspace members (company emails), with access rules where needed.

Checklist item: confirm that the **Gmail OAuth** client used for the emailed codes (a different client, "Desktop app")
also has an **Internal** consent screen.

---

## 9. Daily job (systemd)
The service and timer files, `sync/daily.py` and `sync.env.example` are written by another helper in
`expand-data-sync/deploy/linux/` and `expand-data-sync/sync/`. The units are `ellementry-daily.service` and `.timer`.
- The units should run as `ellementry-sync`, with `UMask=0077`, `EnvironmentFile=/etc/ellementry/sync.env`, the
  working directory `/opt/ellementry/repo/expand-data-sync` and the timer at 07:07 IST.
- They should also run `dw.py agents run all` after a successful build (checklist D6).
- Check the files against these points before installing them.
```bash
cd /opt/ellementry/repo/expand-data-sync/deploy/linux
sudo cp ./*.service ./*.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/ellementry-daily.service /etc/systemd/system/ellementry-daily.timer
sudo systemctl daemon-reload
```
**First manual runs**, in this order:
```bash
# 1. Expand sign-in only
sudo -u ellementry-sync -H sh -c 'cd /opt/ellementry/repo/expand-data-sync && set -a && . /etc/ellementry/sync.env && set +a && .venv/bin/python -m sync.run login-test'
#    expect: login ok; 296 Dynamic Reports visible
# 2. one report into a scratch folder, checked by the loader without loading
sudo -u ellementry-sync -H sh -c 'cd /opt/ellementry/repo/expand-data-sync && set -a && . /etc/ellementry/sync.env && set +a && .venv/bin/python -m sync.run daily --only retail_sales --out-dir /srv/ellementry/logs/try'
# 3. the whole job once, through systemd, while watching the log
sudo systemctl start ellementry-daily.service && journalctl -u ellementry-daily.service -f
# 4. then the timer
sudo systemctl enable --now ellementry-daily.timer && systemctl list-timers 'ellementry-daily*'
```
**First portal sign-in from the server's IP (the owner present).**
- A new IP can bring a captcha, a new-device check, or a "too many attempts" lock. The run then stops for that portal
  with exit code 3. Someone has to look at a real browser once.
- The server has no screen, so use a virtual one and view it over an SSH tunnel. **TO TEST.**
```bash
sudo apt install -y xvfb x11vnc
sudo -u ellementry-sync -H sh -c 'Xvfb :99 -screen 0 1400x900x24 >/dev/null 2>&1 & sleep 1; x11vnc -display :99 -localhost -once -nopw -quiet >/dev/null 2>&1 &
  cd /opt/ellementry/repo/expand-data-sync && set -a && . /etc/ellementry/sync.env && set +a && DISPLAY=:99 .venv/bin/python -m sync.portals login blinkit'
# on the laptop: ssh -L 5900:localhost:5900 deploy@<server-ip>   then a VNC viewer on localhost:5900; the owner signs in
# repeat with "instamart"; for Expand, the same with the command the sync README gives for a visible sign-in
```
- `-localhost -once` lets one viewer in, only through the tunnel, and only once.
- Stop `Xvfb` afterwards: `sudo pkill -u ellementry-sync Xvfb`.

**Reading the logs:**
```bash
journalctl -u ellementry-daily.service --since today          # what systemd saw, the exit code
sudo -u ellementry-sync cat /srv/ellementry/logs/sync/last_run.txt     # one line: how the last run went
sudo -u ellementry-sync less /srv/ellementry/logs/sync/run_$(date +%F).log
systemctl list-timers 'ellementry-daily*'                     # next and last run
```
The exact log names are the ones `sync/daily.py` writes. `last_run.txt` and `run_<date>.log` are the Windows job's
names.

---

## 10. Backups

The scripts are files in the repo (pre-cloud checklist Phase 6, 3 Dec 2026), not typed in here:
- `deploy/linux/ellementry-backup`: the nightly backup;
- `deploy/linux/ellementry-disk-check`: the hourly disk check;
- `deploy/linux/backup.conf.example`: their settings;
- `deploy/backup_retention.py`: the retention rule (tested: `deploy/tests/`);
- `deploy/windows/pull_backups.ps1`: the off-server copy, run on the laptop.

### 10.1 What, where, how often
- **Vault (step 5):** after every change of a secret, and at least monthly, the owner saves a snapshot and encrypts it
  to the same age key, into the outbox: `vault operator raft snapshot save /tmp/vault.snap && age -R /etc/ellementry/backup-recipients.txt
  -o /srv/outbox/backups/vault_$(date +%F).snap.age /tmp/vault.snap && shred -u /tmp/vault.snap` (the same recipients
  file as the nightly dumps). A snapshot is useless without 3 unseal shares, which never go into any backup.
- **Warehouse:**
  - nightly at 01:30, `dw.py backup` as `ellementry-sync` (dumps `0600` in `/srv/ellementry/backups`);
  - the daily job also backs up before each load (`ellementry_dw_auto_*`; it keeps the newest 5 and removes the rest
    after 14 days).
- **App database:** a nightly `pg_dump` from the compose `db` container, checked with `pg_restore --list`.
- **Encryption:** each new dump is encrypted with `age` to the owner's public key, into `/srv/outbox/backups`
  (group `ellementry-out`, which `deploy` joins; read-only). Only these `.age` files leave the server.
- **The private key never stays on the server.** Keep it on the owner's machine and on paper or in a password manager.
- **Retention** (owner decision; proposed values in `backup.conf`): per family, the newest 3 dumps plus the newest of
  each of the last 12 months. `.age` files in the outbox go after 7 days, logs after 30 (`problems.log` stays).
  It is a **dry run** until `RETENTION=apply`: until then the script only logs what it would remove
  (`/srv/ellementry/logs/backup.log`). Nothing is removed from a family whose newest dump is older than 3 days.
- **Log:** `/srv/ellementry/logs/backup.log`; failures also go to `problems.log` and syslog.
```bash
sudo apt-get install -y age
cd /opt/ellementry/repo
sudo install -m 0644 /dev/stdin /etc/ellementry/backup-recipients.txt <<'EOF'
<age-recipient>
EOF
sudo install -m 0644 deploy/linux/backup.conf.example /etc/ellementry/backup.conf      # then set the owner's values
sudo install -m 0750 deploy/linux/ellementry-backup /usr/local/sbin/ellementry-backup
sudo install -m 0755 deploy/linux/ellementry-disk-check /usr/local/sbin/ellementry-disk-check
sudo install -m 0644 deploy/linux/ellementry-backup.service deploy/linux/ellementry-backup.timer \
     deploy/linux/ellementry-disk-check.service deploy/linux/ellementry-disk-check.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ellementry-backup.timer ellementry-disk-check.timer
sudo systemctl start ellementry-backup.service; sudo tail -20 /srv/ellementry/logs/backup.log
sudo ls -l /srv/ellementry/backups /srv/outbox/backups
```
The age key pair is made on the owner's machine (`age-keygen -o ellementry-backup.key`); only the `age1...` public
line goes into `backup-recipients.txt`.

**TO TEST:** `docker exec -i ... pg_restore --list` reads the dump from stdin. If it does not, check it with the host's
pg_restore 18 instead.

### 10.2 Off the server (owner decision: where)
- A backup kept only on the server is not a backup. Only the `.age` files are copied.
- The off-site machine **pulls**, so the server holds no credentials for it. On the laptop (Windows has `ssh` and
  `scp` built in), a daily scheduled task or by hand:
  ```powershell
  powershell -ExecutionPolicy Bypass -File deploy\windows\pull_backups.ps1 -Source deploy@<server-ip>:/srv/outbox/backups -Prune
  ```
  - It copies only new files and checks each one's sha256 against the server's.
  - It refuses a folder inside OneDrive (backups hold customer data).
  - `-Prune` applies the same retention rule to the copies there.
  - It saves to `%USERPROFILE%\ellementry_backups` (owner, 3 Dec 2026; `-Dest` for another folder); its log is
    `pull_backups.log` there.
- The laptop must be on at least once every 7 days (`OUTBOX_DAYS`), or the outbox copies it missed are gone. The
  dumps themselves stay on the server under the retention rule.
- Or the server pushes to `<offsite-target>` with a restricted key or `rclone`: add it as a step in
  `ellementry-backup`.

### 10.3 Restore test (monthly; at least once before the switch)
Done on the laptop on 3 Dec 2026 (checklist, Phase 6): every table of both databases matched live row for row, and
reconcile on the restored warehouse agreed. On the server:
```bash
# warehouse: restore into a scratch database, compare with the live one, drop it
# (to test an off-site .age copy instead, decrypt it on the owner's machine first: age -d -i <key-file> -o x.dump x.dump.age)
sudo -u postgres createdb -p 5434 -O dw_owner ellementry_dw_restoretest
sudo install -m 0600 -o postgres -g postgres /srv/ellementry/backups/ellementry_dw_<date>.dump /var/lib/postgresql/restore.dump
sudo -u postgres sh -c 'pg_restore -l /var/lib/postgresql/restore.dump | grep -v "DEFAULT ACL" > /var/lib/postgresql/restore.list'
sudo -u postgres pg_restore -p 5434 --no-owner --role=dw_owner --exit-on-error -L /var/lib/postgresql/restore.list \
  -d ellementry_dw_restoretest /var/lib/postgresql/restore.dump
sudo rm /var/lib/postgresql/restore.dump /var/lib/postgresql/restore.list
for db in ellementry_dw ellementry_dw_restoretest; do
  sudo -u postgres psql -p 5434 -d $db -At -c "SELECT '$db', (SELECT count(*) FROM mart.v_net_sales_daily), (SELECT round(sum(net_sales)) FROM mart.v_net_sales_daily)"
done
sudo -u postgres dropdb -p 5434 ellementry_dw_restoretest
# app database: into a scratch database inside the compose db
docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db createdb -U ellementry restoretest
sudo cat /srv/ellementry/backups/ellementry_analytics_<date>.dump \
  | docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db pg_restore -U ellementry -d restoretest --no-owner --no-acl --exit-on-error
docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db psql -U ellementry -d restoretest -c "SELECT count(*) FROM ellementry_meta.dashboards"
docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db dropdb -U ellementry restoretest
```
- The two totals are examples: `mart.v_net_sales_daily.net_sales` and the number of dashboards. The totals that
  `reconcile.py` prints are just as good.
- Equal numbers mean the restore is good. A restore made while the daily job loads can differ from live: compare a
  dump taken when nothing was loading.

### 10.4 Disk-space alert
- Installed in 10.1 (`ellementry-disk-check`, hourly).
- It checks `/`, `/srv/ellementry`, `/var/lib/postgresql` and `/var/lib/docker` against `LIMIT` (80%).
- It writes one line per full filesystem per day to `problems.log` and syslog, and a mail when `ALERT_EMAIL` is set
  and a mail relay works (owner decision).
- Try it once with `LIMIT=1` in `backup.conf`, then set it back.

**Space plan** (measured on the laptop, 3 Dec 2026; checklist Phase 6):

| Item | Now | Growth |
|---|---|---|
| Warehouse `ellementry_dw` | 2.8 GB | about 1.5 GB a month (mostly the daily stock snapshot, about 135,000 rows a day, kept for history) |
| App database | 0.2 GB | small |
| `exports/` | 2.9 GB (incl. `_originals` 1.0 GB, `_inbox` 0.9 GB) | about 2 GB a month, almost all `_inbox`: about 65 MB of raw downloads a day (measured 1–3 Dec) |
| Warehouse dumps (each) | 0.17 GB | grows with the warehouse |
| Dumps kept (3 + 12 monthly + 5 auto + 1 nightly) | about 3.5 GB | grows with the warehouse |
| Docker images and build cache | a few GB | `docker builder prune` after builds |

- On a 100 GB disk that is about 10 GB now.
- After a year: about 60 GB if nothing is cleaned, or about 35 GB with the `_inbox` retention rule (step 4, owner
  decision: the raw downloads are filed and loaded the same day, so they can go after a few weeks).
- The growth figures are estimates from 8 days of data. Check them after the first month on the server.
- Not needed on the server: the trial copy `ellementry_dw_trial` (2.7 GB) and the test databases.

### 10.5 The laptop's copy of every download (owner, 3 Dec 2026)
- **The server keeps 90 days; the laptop keeps every file.**
- After each run the daily job copies every new download into `/srv/outbox/exports`, sorted as
  `<source>/<type>/<YYYY>/<YYYY-MM>/<YYYY-MM-DD>__<file>` (`deploy/export_archive.py`; `ARCHIVE_INDEX.tsv` lists
  each file with its sha256).
- The laptop pulls them into its archive (`%USERPROFILE%\ellementry_archive`, the same one the laptop's own daily
  job fills), checks each sha256, and then confirms it in the outbox's `RECEIVED.tsv`.
- The next daily run removes the outbox copies the laptop has confirmed, and the working downloads older than 90 days
  that the laptop has confirmed. **A file the laptop has not confirmed is never removed**, so a laptop that is off for
  a week loses nothing.
- Settings in `/etc/ellementry/sync.env`: `EXPORT_ARCHIVE_DIR=/srv/outbox/exports`, `EXPORT_KEEP_DAYS=90`,
  `EXPORT_PRUNE=apply` (after a few dry runs).

On the laptop, by hand or as a daily scheduled task after 08:00:
```powershell
powershell -ExecutionPolicy Bypass -File deploy\windows\pull_exports.ps1 -Source deploy@<server-ip>:/srv/outbox/exports
```
Its log is `pull_exports.log` in the archive. It refuses a folder inside OneDrive.

---

## 11. Side-by-side run, then the switch

### 11.1 Side by side (3–5 days)
- The laptop keeps its 07:07 task as the system of record. The server runs the same job on its own warehouse.
- **Expand:** one login runs one report at a time, and an aborted request blocks the session for minutes. Do not run
  both at the same time with the same Expand user:
  - give the server's timer another time, e.g. `<09:30>`, for these days;
  - or use a second, view-only Expand user (owner).
- **Blinkit / Instamart:** both machines signing in with emailed codes may sign each other out, and repeated codes can
  lock a portal. Owner decision: run the portals on only one machine during these days, or stagger them.
- **Compare every day,** and write the results in the checklist:
  - each machine's run summary (`last_run.txt`): the same reports arrived;
  - `reconcile.py` on both: the same "N of N agree";
  - mart totals on both (the query in 10.3), for the same as-of date;
  - the widget check on the server app: 0 problems and the same headline values as the laptop;
  - the backups ran, the `.age` copies left the server, and one restore test passed.

### 11.2 Switch-over checklist
1. [ ] The owner agrees that the side-by-side numbers match.
2. [ ] Laptop: disable the "Expand daily export" task (`Disable-ScheduledTask`) so that only one job runs from now on.
3. [ ] Laptop: final `python dw.py backup` and a fresh app-database dump (6.3), with the app stopped.
4. [ ] Server: stop the timer, restore both dumps (2.5, 6.3), run `995_roles.sql`, then reconcile and the widget check.
       Or keep the server's own warehouse if the side-by-side showed it identical (owner decision).
5. [ ] Server: `sudo systemctl enable --now ellementry-daily.timer` at 07:07, then check the next morning's run.
6. [ ] DNS for `<domain>` final. Google sign-in (step 8) works for the owner and the COO.
7. [ ] `BOOTSTRAP_ADMINS`, workspace members and access rules checked.
8. [ ] Re-check the query tables saved before S1 against the new SQL guard (checklist "Still open").
9. [ ] Laptop: the copies of `.env` and the DPAPI stores are no longer needed for production. The owner decides what
       to delete, item by item, after the usual holding period.
10. [ ] Update `analytics/docs/context/07-operations.md` (server operations) and add a line to 09's decision log.

---

## Other distributions
- **Ubuntu 22.04:**
  - `python3.12` is not in the archive: use the deadsnakes PPA, or `uv python install 3.12`;
  - everything else is the same.
- **Debian 12:**
  - the PGDG script, the Docker repository (`linux/debian`), Caddy, ufw and fail2ban are the same;
  - Python 3.11 is the default, so install 3.12 with `uv` or pyenv;
  - the SSH service is `ssh`.
- **RHEL / Rocky / Alma:**
  - `dnf`, with the PGDG yum repository (`postgresql18-server`, data in `/var/lib/pgsql/18/data`, `postgresql-18-setup
    initdb`, settings in that folder, not `/etc/postgresql`);
  - `firewalld` instead of ufw, and `dnf-automatic` instead of unattended-upgrades;
  - fail2ban from EPEL;
  - SELinux: the socket mount (6.1) and the Docker volumes may need `:z` labels or a policy, so test option A carefully;
  - the SSH service is `sshd`.
