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
- `<server-ip>`;
- `<company-domain>`: the Google Workspace domain;
- `<admin-email>`;
- `<offsite-target>`: where backups are copied;
- `<age-recipient>`: the public key backups are encrypted to;
- `<daily>`: the unit name chosen in `expand-data-sync/deploy/linux/`.

Never put a real password, key or token in this file, in git or in chat.

**Layout on the server:**

| Path | Owner, mode | What |
|---|---|---|
| `/opt/ellementry/repo` | `deploy`, 0755 | Clone of the main repo. `expand-data-sync/` is cloned inside it, as on the laptop. |
| `/srv/ellementry/{exports,backups,logs}` | `ellementry-sync`, 0700 | Customer data, dumps, logs. The repo's `exports` and `backups` are symlinks to these. |
| `/etc/ellementry/sync.env` | `root:ellementry-sync`, 0640 | The daily job's secrets. |
| `/opt/ellementry/repo/analytics/.env` | `deploy`, 0600 | The app's secrets, for Docker Compose. |
| Docker volumes `ellementry_pgdata`, `ellementry_uploads` | Docker | The app's database and uploads. |

---

## 1. Base system

### 1.1 Packages, time zone, security upgrades
```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git curl ca-certificates gnupg rsync age ufw fail2ban unattended-upgrades \
                    python3.12 python3.12-venv acl
# The 07:07 run and PostgreSQL's default time zone depend on this. Set it BEFORE installing PostgreSQL (step 2):
# initdb copies the system time zone into the new cluster.
sudo timedatectl set-timezone Asia/Kolkata
timedatectl                       # expect: Time zone: Asia/Kolkata (IST, +0530); NTP service: active
# Security updates every day. Automatic reboots stay off unless the owner decides otherwise.
sudo dpkg-reconfigure -plow unattended-upgrades          # answer Yes
cat /etc/apt/apt.conf.d/20auto-upgrades                  # expect both lines "1"
```

### 1.2 Users
- `deploy`: the only login, with an SSH key only. It pulls the code and runs `docker compose`.
- `ellementry-sync`: a system user with no login. It runs the daily job and `dw.py`, and owns the data folders.
- The app runs in Docker as the image's own non-root `ellementry` user. It needs no host user.

```bash
# deploy: no password login. sudo still asks for a password: set one, kept by the owner.
sudo adduser --disabled-password --gecos "" deploy
sudo usermod -aG sudo deploy
sudo passwd deploy                # for sudo only; SSH will not accept passwords (1.3)
sudo install -d -m 0700 -o deploy -g deploy /home/deploy/.ssh
echo '<deploy-ssh-public-key>' | sudo tee /home/deploy/.ssh/authorized_keys >/dev/null   # public key only
sudo chown deploy:deploy /home/deploy/.ssh/authorized_keys && sudo chmod 0600 /home/deploy/.ssh/authorized_keys

# ellementry-sync: no shell, private home (Playwright cache, .pgpass, portal profiles)
sudo adduser --system --group --home /var/lib/ellementry-sync --shell /usr/sbin/nologin ellementry-sync
sudo chmod 0700 /var/lib/ellementry-sync
```
Create the key on the owner's own machine (`ssh-keygen -t ed25519`). Only the `.pub` line goes to the server.

### 1.3 SSH hardening
Keep the current session open until a new login with the key works.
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

### 1.4 Firewall and fail2ban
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
```bash
sudo apt install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
sudo apt install -y postgresql-18 postgresql-client-18
pg_lsclusters                     # expect: 18 main 5432 online
sudo -u postgres psql -c "SHOW timezone"      # expect Asia/Kolkata (step 1.1 ran first)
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
sudo -u postgres psql -c "SELECT line_number, type, database, user_name, auth_method, error FROM pg_hba_file_rules"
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
  (step 2.4), and `ADMIN_DATABASE_URL=postgresql://dw_owner@localhost:5432/ellementry_dw`.
- After that, delete the line and the `.pgpass` file.

### 2.4 Roles (no passwords in this file)
`sql/995_roles.sql` creates missing roles too, but the restore (2.5) needs them first, because the dump's grants name
them.
```bash
sudo -u postgres psql -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE dw_owner LOGIN;             -- owns ellementry_dw and every warehouse object
CREATE ROLE ellementry_metrics LOGIN;   -- the app's read-only login (mart only)
CREATE ROLE ellementry_app NOLOGIN;     -- the old portal's app schema
SQL
# Set the passwords interactively (typed twice, hidden). New passwords on the server, not the laptop's.
sudo -u postgres psql -c '\password ellementry_metrics'   # also goes into analytics/.env (step 5.2)
sudo -u postgres psql -c '\password dw_owner'             # only for the interim TCP line in 2.3
# .pgpass for ellementry-sync (interim). The owner types the line in the editor: localhost:5432:*:dw_owner:<password>
sudo -u ellementry-sync sh -c 'umask 077; touch /var/lib/ellementry-sync/.pgpass'
sudo -u ellementry-sync -s -- sh -c 'nano /var/lib/ellementry-sync/.pgpass'   # 0600, owner ellementry-sync
```

### 2.5 Restore the warehouse from the latest dump, then the roles file
Copy the dump with the exports (step 4). Use the newest `backups/ellementry_dw_*.dump` taken after 3 Dec 00:03, which
is already schema 2.31: `ellementry_dw_2026-12-03_0003_pre995.dump` is the dump taken *before* 995.

At switch-over (step 11) take a fresh one on the laptop with `python dw.py backup`.
```bash
sudo -u postgres createdb -O dw_owner ellementry_dw
# /srv/ellementry/backups is 0700 ellementry-sync, so the file is read by that user and piped in
sudo -u ellementry-sync cat /srv/ellementry/backups/ellementry_dw_<date>.dump \
  | sudo -u postgres pg_restore --no-owner --role=dw_owner --exit-on-error -d ellementry_dw
# grants, REVOKEs from PUBLIC, default privileges and ownership in code (S7); must run as a superuser
sudo -u postgres psql -d ellementry_dw -v ON_ERROR_STOP=1 --single-transaction -f - \
  < /opt/ellementry/repo/warehouse/sql/995_roles.sql
```
The trial copy, if wanted on the server: `sudo -u postgres createdb -O dw_owner ellementry_dw_trial`, then the same
`pg_restore` into it.

**Re-grant notes.**
- `995_roles.sql` is safe to run again. Run it after every restore, and after any migration applied as `postgres`.
- 09 'NEW LAPTOP' describes the manual `GRANT USAGE/SELECT ... mart` after a restore. 995 now covers it, including the
  default privileges for new mart views.

**Checks** (expected values from the 3 Dec live run):
```bash
sudo -u postgres psql -d ellementry_dw -At <<'SQL'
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
psql "host=/run/postgresql dbname=ellementry_dw user=ellementry_metrics" -c "SELECT count(*) FROM mart.v_net_sales_daily"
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
- `analytics/backend` is **not fully pinned** yet (see the pinning list in the review).
- `warehouse/requirements.txt` lacks `python-dotenv`, which `dw.py` imports, so it is installed here by name until the
  file is fixed.
```bash
cd /opt/ellementry/repo
# warehouse (dw.py, loader, transform, reconcile, agents)
python3.12 -m venv warehouse/.venv
warehouse/.venv/bin/pip install -r warehouse/requirements.txt python-dotenv==1.2.4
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
- **Owner decision first:** the whole folder (2.7 GB, `_originals/` included), only what `reconcile.py` and future
  re-loads need (`MANIFEST.tsv` and the canonical folders), or nothing (the warehouse only; then reconcile cannot run).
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

**Retention rule (placeholder: owner decision).** About 65 MB of raw files a day.
```bash
# Example only; do not enable until the owner sets the rule. Raw daily downloads already filed and loaded:
# sudo -u ellementry-sync find /srv/ellementry/exports/_inbox -type f -mtime +<days> -delete
# Logs: keep 30 days (checklist C10)
# sudo -u ellementry-sync find /srv/ellementry/logs -type f -mtime +30 -delete
```

---

## 5. Secrets

### 5.1 The daily job: `/etc/ellementry/sync.env` (or Vault)
- Owner decision (checklist question 4): an env file readable by `root` and the `ellementry-sync` group only (below), or
  Vault / systemd credentials (`LoadCredential=`).
- The template is `expand-data-sync/deploy/linux/sync.env.example`, written by the other helper. It is the source for
  the exact names.
```bash
sudo install -d -m 0750 -o root -g ellementry-sync /etc/ellementry
sudo install -m 0640 -o root -g ellementry-sync /opt/ellementry/repo/expand-data-sync/deploy/linux/sync.env.example /etc/ellementry/sync.env
sudoedit /etc/ellementry/sync.env        # the owner types the values; never pasted into chat
```
Names the code reads today, for checking against the template. These are names only.

**Expand:**
- `EXPAND_URL`, `EXPAND_USER`, `EXPAND_PASS`;
- the franchise Expand (server10) uses the same three names in its own run (see the template).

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
  - interim: `postgresql://dw_owner@localhost:5432/ellementry_dw`, with no password in it: `.pgpass` supplies it
    (step 2.4);
  - target, peer authentication: `postgresql://dw_owner@/ellementry_dw` (see the note in 2.3);
- optional `PG_BIN` (`dw.py` finds `psql` on `PATH`).

**Paths and runtime:**
- `LOCALAPPDATA`: the portal profiles go to `$LOCALAPPDATA/expand-sync/profiles`. Point it at
  `/var/lib/ellementry-sync`.
- `PLAYWRIGHT_BROWSERS_PATH=/opt/ellementry/ms-playwright`;
- `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1`;
- leave `EXPAND_BROWSER_CHANNEL` unset.

The Windows `.xml` stores (`creds.xml`, `amazon.xml`, `mailcode.xml`, `franchise.xml`) are DPAPI-encrypted for the
laptop's Windows user. They cannot be copied over: the owner re-enters each value on the server.

### 5.2 The app: `analytics/.env` for Docker Compose
```bash
cd /opt/ellementry/repo/analytics
umask 077
cp .env.docker.example .env && chmod 0600 .env
openssl rand -base64 33        # a value for POSTGRES_PASSWORD (before the first "up": initdb uses it once)
nano .env
```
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
- optional `ELLEMENTRY_CONN_ELLEMENTRY_PORT=5432`, `ELLEMENTRY_CONN_ELLEMENTRY_DATABASE=ellementry_dw`;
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

Compose passes everything in `.env` to the app (`env_file`), and the names above reach the container that way. The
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
  - the container user (`ellementry`, a system uid) must be able to connect to `/run/postgresql/.s.PGSQL.5432`. The
    folder is `postgres:postgres 2775` and the socket `0777`, so it should;
  - if PostgreSQL restarts, the new socket appears in the mounted folder.
- **Option B,** if A fails:
  - `listen_addresses = 'localhost,172.17.0.1'` (docker0; check with `ip -4 addr show docker0`);
  - the commented pg_hba line in 2.3;
  - `sudo ufw allow in on br-ellementry to 172.17.0.1 port 5432 proto tcp`;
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
# the read-only login for user and AI queries (Phase 8): new password, written into .env
umask 077 && python3 scripts/setup_readonly_role.py && rm -f .env.bak
docker compose up -d --force-recreate app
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
- The widget check script is `scratchpad/widget_check.py` (HANDOFF_2026-12-02). It is **not in the repo**. Add it to
  `analytics/scripts/` before the server trial.
- What it checks: every widget of workspace 34; an error or 0 rows counts as a problem.
- Expect 0 problems, and the same headline values as on the laptop (warehouse stock value at cost).
```bash
cd /opt/ellementry/repo/analytics
export ELLEMENTRY_API_TOKEN="$(cat ~/.config/ellementry/api_token)"     # after step 8; google mode needs it
python3 scripts/configure_warehouse_workspace.py --base http://127.0.0.1:8000 --workspace 34   # re-sync datasets
python3 scripts/widget_check.py                                                                  # once it is in the repo
unset ELLEMENTRY_API_TOKEN
```
Then open every dashboard in the browser through `https://<domain>`.

---

## 7. HTTPS reverse proxy
Point the DNS record `<domain>` (A, and AAAA if used) at `<server-ip>` first. Ports 80 and 443 must be open (1.4).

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
`expand-data-sync/deploy/linux/` and `expand-data-sync/sync/`. Below, `<daily>` is the unit name used there.
- The units should run as `ellementry-sync`, with `UMask=0077`, `EnvironmentFile=/etc/ellementry/sync.env`, the
  working directory `/opt/ellementry/repo/expand-data-sync` and the timer at 07:07 IST.
- They should also run `dw.py agents run all` after a successful build (checklist D6).
- Check the files against these points before installing them.
```bash
cd /opt/ellementry/repo/expand-data-sync/deploy/linux
sudo cp ./*.service ./*.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/<daily>.service /etc/systemd/system/<daily>.timer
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
sudo systemctl start <daily>.service && journalctl -u <daily>.service -f
# 4. then the timer
sudo systemctl enable --now <daily>.timer && systemctl list-timers '<daily>*'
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
journalctl -u <daily>.service --since today          # what systemd saw, the exit code
sudo -u ellementry-sync cat /srv/ellementry/logs/sync/last_run.txt     # one line: how the last run went
sudo -u ellementry-sync less /srv/ellementry/logs/sync/run_$(date +%F).log
systemctl list-timers '<daily>*'                     # next and last run
```
The exact log names are the ones `sync/daily.py` writes. `last_run.txt` and `run_<date>.log` are the Windows job's
names.

---

## 10. Backups

### 10.1 What, where, how often
- **Warehouse:**
  - nightly `dw.py backup`, as `ellementry-sync` (dumps `0600` in `/srv/ellementry/backups`);
  - the daily job also backs up before each load.
- **App database:** a nightly `pg_dump` from the compose `db` container, as root (Docker access).
- **Encryption:** each dump is encrypted with `age` to the owner's public key. Only the `.age` file leaves the server.
- **The private key never stays on the server.** Keep it on the owner's machine and on paper or in a password manager.
```bash
sudo install -m 0644 /dev/stdin /etc/ellementry/backup-recipients.txt <<'EOF'
<age-recipient>
EOF
sudo tee /usr/local/sbin/ellementry-backup >/dev/null <<'EOF'
#!/bin/sh
# Nightly backups (deploy/SERVER_SETUP.md step 10). Writes one line to the problems log on any failure.
set -u
umask 077
B=/srv/ellementry/backups
LOG=/srv/ellementry/logs/problems.log
STAMP=$(date +%Y-%m-%d_%H%M)
fail() { echo "$(date '+%F %T') BACKUP PROBLEM: $1" >> "$LOG"; logger -p user.err -t ellementry-backup "$1"; }

# 1. warehouse, through dw.py (verified dump, 0600)
runuser -u ellementry-sync -- sh -c 'set -a; . /etc/ellementry/sync.env; set +a; cd /opt/ellementry/repo/warehouse && PYTHONDONTWRITEBYTECODE=1 .venv/bin/python dw.py backup' \
  || fail "dw.py backup failed"

# 2. the app's database from the compose container
APP="$B/ellementry_analytics_$STAMP.dump"
if docker exec ellementry-db-1 sh -c 'pg_dump -U "$POSTGRES_USER" -Fc ellementry_analytics' > "$APP.partial" \
   && docker exec -i ellementry-db-1 pg_restore --list < "$APP.partial" > /dev/null; then
  mv "$APP.partial" "$APP"; chown ellementry-sync:ellementry-sync "$APP"
else
  rm -f "$APP.partial"; fail "app database dump failed"
fi

# 3. encrypt tonight's dumps for the off-server copy
for f in $(find "$B" -maxdepth 1 -name '*.dump' -newermt '-1 day'); do
  [ -f "$f.age" ] || age -R /etc/ellementry/backup-recipients.txt -o "$f.age" "$f" || fail "age failed for $(basename "$f")"
done
chown ellementry-sync:ellementry-sync "$B"/*.age 2>/dev/null

# 4. off the server: OWNER DECISION (see 10.2)
# <copy command to <offsite-target>> || fail "off-server copy failed"

# 5. retention: OWNER DECISION (proposed: the latest 3 plus one per month; the daily job keeps its own 10 "auto" dumps)
# find "$B" -maxdepth 1 -name 'ellementry_*' -mtime +<days> -delete
exit 0
EOF
sudo chmod 0750 /usr/local/sbin/ellementry-backup
sudo tee /etc/systemd/system/ellementry-backup.service >/dev/null <<'EOF'
[Unit]
Description=Ellementry nightly backups (warehouse and app database)
After=postgresql@18-main.service docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ellementry-backup
EOF
sudo tee /etc/systemd/system/ellementry-backup.timer >/dev/null <<'EOF'
[Unit]
Description=Ellementry nightly backups
[Timer]
OnCalendar=*-*-* 01:30:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now ellementry-backup.timer
sudo systemctl start ellementry-backup.service && sudo ls -l /srv/ellementry/backups | tail
```
**TO TEST:** `docker exec -i ... pg_restore --list` reads the dump from stdin. If it does not, check it with the host's
pg_restore 18 instead.

### 10.2 Off the server (owner decision: where)
- A backup kept only on the server is not a backup. Copy only the `.age` files.
- Preferred: the off-site machine **pulls**, so the server holds no credentials for it. For example, from the laptop or
  a storage box:
  ```bash
  rsync -a deploy@<server-ip>:/srv/ellementry/backups/*.age <local-folder>/
  ```
  This needs `deploy` to have read access, e.g. a `backups-out` folder that the backup script copies the `.age` files
  into.
- Or the server pushes to `<offsite-target>` with a restricted key or `rclone`. Fill in step 4 of the script.

### 10.3 Restore test (monthly; at least once before the switch)
```bash
# warehouse: restore into a scratch database, compare with the live one, drop it
# (to test an off-site .age copy instead, decrypt it on the owner's machine first: age -d -i <key-file> -o x.dump x.dump.age)
sudo -u postgres createdb -O dw_owner ellementry_dw_restoretest
sudo -u ellementry-sync cat /srv/ellementry/backups/ellementry_dw_<date>.dump \
  | sudo -u postgres pg_restore --no-owner --role=dw_owner --exit-on-error -d ellementry_dw_restoretest
for db in ellementry_dw ellementry_dw_restoretest; do
  sudo -u postgres psql -d $db -At -c "SELECT '$db', (SELECT count(*) FROM mart.v_net_sales_daily), (SELECT round(sum(net_sales)) FROM mart.v_net_sales_daily)"
done
sudo -u postgres dropdb ellementry_dw_restoretest
# app database: into a scratch database inside the compose db
docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db createdb -U ellementry restoretest
sudo cat /srv/ellementry/backups/ellementry_analytics_<date>.dump \
  | docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db pg_restore -U ellementry -d restoretest --no-owner --no-acl --exit-on-error
docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db psql -U ellementry -d restoretest -c "SELECT count(*) FROM ellementry_meta.dashboards"
docker compose -f /opt/ellementry/repo/analytics/docker-compose.yml exec -T db dropdb -U ellementry restoretest
```
- The two totals are examples: `mart.v_net_sales_daily.net_sales` and the number of dashboards. The totals that
  `reconcile.py` prints are just as good.
- Equal numbers mean the restore is good.

### 10.4 Disk-space alert
```bash
sudo tee /usr/local/sbin/ellementry-disk-check >/dev/null <<'EOF'
#!/bin/sh
# Writes a problem line (and optionally a mail) when a filesystem the project uses is fuller than LIMIT percent.
LIMIT=<80>
LOG=/srv/ellementry/logs/problems.log
for p in / /srv/ellementry /var/lib/postgresql /var/lib/docker; do
  use=$(df --output=pcent "$p" 2>/dev/null | tail -1 | tr -dc '0-9')
  [ -n "$use" ] && [ "$use" -ge "$LIMIT" ] || continue
  msg="DISK PROBLEM: $p is ${use}% full (limit ${LIMIT}%)"
  echo "$(date '+%F %T') $msg" >> "$LOG"
  logger -p user.err -t ellementry-disk "$msg"
  # optional mail, once a mail relay is set up (owner decision):
  # echo "$msg" | mail -s "ellementry server disk" <alert-email>
done
EOF
sudo chmod 0755 /usr/local/sbin/ellementry-disk-check
sudo tee /etc/systemd/system/ellementry-disk-check.service >/dev/null <<'EOF'
[Unit]
Description=Ellementry disk-space check
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ellementry-disk-check
EOF
sudo tee /etc/systemd/system/ellementry-disk-check.timer >/dev/null <<'EOF'
[Unit]
Description=Ellementry disk-space check, hourly
[Timer]
OnCalendar=hourly
Persistent=true
[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now ellementry-disk-check.timer
sudo /usr/local/sbin/ellementry-disk-check && sudo tail -3 /srv/ellementry/logs/problems.log 2>/dev/null
```
Space plan from the checklist:
- today: databases about 7.7 GB and exports 2.7 GB;
- growth: about 2 GB a month on the 100 GB disk;
- Docker images and build cache also grow: `docker system df`, and `docker builder prune` after builds.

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
5. [ ] Server: `sudo systemctl enable --now <daily>.timer` at 07:07, then check the next morning's run.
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
