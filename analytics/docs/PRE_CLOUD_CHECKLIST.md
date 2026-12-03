# Before moving to the cloud: checklist

Written 2 Dec 2026, from a survey of the folder and both repositories (main repo and `expand-data-sync`).
The target is the owner's Ubuntu 24.04 server (4 cores, 20 GB RAM, 100 GB disk).
Tick each item off as it is done.

**Rules for every phase:**
- Nothing is deleted without the owner's yes, item by item.
- Before anything is deleted, it is moved to a dated holding folder outside the project, so it can be undone.
- Warehouse changes follow the usual order: backup, trial, live, reconcile.

## Phase 0: finish what is in flight
**All done (ticked 3 Dec 2026 from HANDOFF_2026-12-02 and git):**
- [x] Live schema 2.30 rebuild finished: SUCCEEDED, reconcile 31/31, 0 unknown snapshot locations.
- [x] DEPL Lucknow / Delhi / Mumbai: on trial 2 Dec 14:13, on live 14:34 (backup first), reconcile 31/31, totals unchanged.
- [x] App datasets re-synced and the warehouse stock metric added (`configure_warehouse_workspace.py`).
- [x] The 13 stock widgets edited in place (`stock_warehouse_only.py`, now retired to `archive/retired_scripts_2026-12-03/`).
- [x] Widget check: 105 widgets, 0 problems.
- [x] Issue log: D-080 and D-071 solved, note on D-006 (115 solved / 14 unsolved).
- [x] Committed in both repos on the owner's yes (and pushed to GitHub, 3 Dec, owner's request).
- [x] 3 Dec run log read: it ran at 10:21 (laptop asleep at 07:07); every download worked.

## Phase 1: folder clean-up (about 9.8 GB today)
| What | Size | Found | Proposed |
|---|---|---|---|
| `.ua/` | 1.4 GB | A code-analysis tool's output from 12 Nov. Untracked, and nothing in the code uses it. | Owner to confirm what it is, then remove. |
| `backups/` | 5.3 GB, 75 files | Every dump since 21 Oct, one unfinished `.dump.partial`, and **4 copies of the app's `.env`**, which contain secrets. | Retention rule: keep the latest 3 plus one per month. Delete the `.partial`. Move the `.env` copies out of backups. |
| `analytics/.env.bak` | small | An old copy of the secrets file. | Remove after checking `.env` is complete. |
| `exports/` | 2.7 GB | Customer data, the source files. | Keep. Decide what the server needs (see Phase 5). |
| `archive/` | 12 MB | Superseded old project. | Keep on the laptop only; it does not go to the server. |
| `warehouse/docs/` | ~6 MB | 4 dated copies of the issue-log Excel, a draft mapping sheet, and PDFs with "(1)" in their names. | Keep the latest of each and move the rest to `archive/`. |
| `analytics/sample_data/` | 13 MB | Made-up demo data and its generator. | Keep only if the tests use it. Check first. |
| `expand-data-sync/logs`, `artifacts/failed.png` | <1 MB | Run logs, and a screenshot of a failed screen that may show customer data. | Set a log retention rule. Delete old failure screenshots. |
| Old git branches | — | Main repo: 23 branches, all merged. `expand-data-sync`: 9, all merged. | Delete the merged branches. History stays in `main`. |
| `__pycache__`, `.pytest_cache`, `frontend/dist`, `node_modules`, `.venv` | ~700 MB | Can be rebuilt. | Never copied to the server; rebuilt there. |

### Phase 1 detailed list (2 Dec, 14:40)
Each line waits for the owner's yes. Every delete goes first to a dated holding folder outside OneDrive, kept for 30 days.

| # | Item | Count / size | Proposal | Frees |
|---|---|---|---|---|
| C1 | Copies of the secrets file in `backups/` (`analytics.env*`, `ellementry_source_code.env.bak-2026-10-21`) and `analytics/.env.bak` | 6 small files | **Delete.** The current `.env` works: the app started with it today. The project folder syncs to OneDrive, so these copies are also in the cloud. | – |
| C2 | Unfinished backup `ellementry_dw_2026-11-02_1731.dump.partial` | 1 / 62 MB | Delete. It cannot be restored. | 0.06 GB |
| C3 | Warehouse backups `ellementry_dw_*.dump` | 46 / 4.40 GB | **Keep 5:**<br>• `2026-12-02_1434` (latest)<br>• `2026-12-02_1345` (before 2.30)<br>• `2026-12-01_2055`<br>• `2026-11-30_1953` (November)<br>• `2026-10-30_1226` (October)<br>Delete the other 41. | ~3.7 GB |
| C4 | Daily-job backups `ellementry_dw_auto_*` | 10 / 1.29 GB | Keep as they are. `run_daily.ps1` already keeps only the newest 10. | – |
| C5 | App database backups `ellementry_analytics_*` | 13 / 0.16 GB | Keep the newest 3 (17 Nov, and the two from 26 Nov). Delete the 10 taken before each phase (4–10 Nov). | 0.12 GB |
| C6 | `backups/git_before_combine_2026-10-26`, `backups/rename_from_lumen_2026-10-26` | 16 MB | Delete. They are one-time copies from the October repository merge and rename, and git now holds that history. | 0.02 GB |
| C7 | Merged git branches: 23 in the main repo, 9 in `expand-data-sync` | – | Delete. `git branch --no-merged main` lists none, so nothing is lost. | – |
| C8 | `warehouse/docs`: older issue-log Excel copies, PDFs named "(1)" | ~3 MB | **Keep.** They are small, and the docs and the review-workbook script refer to them. | – |
| C9 | `.ua/` | 1.4 GB | **Keep** (owner, 2 Dec). It does not go to the server. | – |
| C10 | `expand-data-sync/logs` | 18 files, <1 MB | Keep. On the server, keep 30 days of logs. | – |

**Total freed with C1–C7: about 3.9 GB of the 9.8 GB.**

**DONE 2 Dec ~14:50 (owner: "go ahead"):**
- C1–C6 were moved to `C:\Users\rajat\ellementry_holding_2026-12-02\`, outside OneDrive, one subfolder per item. Delete that folder after 2 Jan 2027 if nothing was missed.
- `backups/` went from 5.3 GB to 2.0 GB.
- C7 deleted 22 branches in the main repo and 8 in `expand-data-sync`. Each branch name and commit is listed in `C7_branches_*.txt` in the holding folder.
- The four branches that also exist on GitHub were deleted only locally. The GitHub copies are untouched.
- OneDrive's own recycle bin may still hold the moved secrets-file copies for up to 30 days. Empty it to remove them from the cloud.

## Phase 2: dead code

### Scan result (2 Dec, ~14:55)
The scan read and searched the code only, with no tools installed. **There is very little dead code.**
- Every Python module nobody imports is an entry point that the docs describe.
- Every frontend file is used.
- There are no `console.log` or debugger leftovers, and no blocks of commented-out code.

| # | Item | Finding (checked) | Proposal |
|---|---|---|---|
| D1 | `backend/app/services/expressions.py:92` `referenced_columns()` | Nothing calls it. | Remove. |
| D2 | `backend/app/services/ingest.py:246` `coerce_preview()` | Nothing calls it. | Remove. |
| D3 | `expand-data-sync/sync/dates.py:53,57` `ddmmyyyy` / `mmddyyyy` | Only tests use them. | Owner, 3 Dec 2026: **keep them.** |
| D4 | `analytics/scripts/stock_warehouse_only.py` | A one-off; it has now been run on live. | Move to `archive/` after the commit. |
| D5 | `analytics/scripts/import_issue_log.py` | A one-off import, done 7 Nov. | Keep. The docs and the data-issues code point to it. |
| D6 | **Daily job never runs `dw.py agents run all`** | `07-operations.md:118` says to run it after every rebuild, but `run_daily.ps1` doesn't, so the stock and operations alerts go stale. | **A bug: add it to the daily job.** It goes into Phase 5 on the server, or into the laptop's daily job now. |
| D7 | `warehouse/dw.py:28` Windows default `PG_BIN` | `psql`, `backup`, `transform` and `reconcile` fail on Linux. | Fall back to `PATH` when that folder is missing (Phase 5). |
| D8 | `run_daily.ps1:189` fixed database address | It points at the laptop's database. | Make it a setting (Phase 5). |
| D9 | `analytics/sample_data/*.csv/xlsx` | Only `generate.py` is in git, and the Dockerfile rebuilds the data files. | Don't copy them to the server. |

Kept on purpose: `update_dashboard_widgets.py` (the only way to edit the Stock and Fulfilment dashboards in place), `load_test.py` (useful for sizing the server), `check_reorder_engine.py`, `warehouse/agents/`, `demo.py` (the tests use it), and `try.ps1` (a manual tool).

### Phase 2 done (3 Dec 2026)
- [x] Dead-code finders (owner's OK to install them in a scratch environment, not the project's):
  - `vulture --min-confidence 80` on `analytics/backend/app`, `analytics/scripts`, `warehouse` and
    `expand-data-sync/sync`: one hit, a false positive (the `exc` argument a FastAPI error handler must take).
  - Frontend: `tsc --noUnusedLocals` (instead of `knip`, nothing to install): no unused code.
- [x] D1, D2: already removed (2 Dec, commit 24f4939d). D3: kept (owner, 3 Dec 2026).
- [x] D4: `stock_warehouse_only.py` moved to `archive/retired_scripts_2026-12-03/` (out of git; in git history too).
- [x] D6 (alerts step in the daily job), D7 (`PG_BIN` falls back to `PATH`), D8 (`ADMIN_DATABASE_URL` is a setting in
  `sync.daily`; `run_daily.ps1` stays laptop-only): all done.
- [x] `build_executive_dashboards.py`: locked (code review A17): an existing dashboard is skipped unless
  `--replace-existing`, and Stock / Fulfilment are never rebuilt. Kept: it is the only way to add a new dashboard.
- [x] `update_dashboard_widgets.py`, `load_test.py`, `warehouse/agents/` (run by `dw.py agents run all` in the daily
  job): kept on purpose.
- [ ] `/simplify` on the parts kept: **not run, on purpose.** The finders found almost nothing to remove, and a broad
  clean-up just before the move would change code that is tested and on live. Better after the switch.

## Phase 3: bugs and tests
**2 Dec:**
- The code review of every area is done. The results are in [`CODE_REVIEW_2026-12-02.md`](CODE_REVIEW_2026-12-02.md):
  - Batch A: 17 items (wrong numbers or blocks the server);
  - Batch B: 18 items (safety and robustness);
  - Batch C: minor.
- `expand-data-sync`: 7 issues, all fixed and tested (45 tests pass).
- Jaipur C-Scheme closed: on live since 2 Dec 16:27.
- **Batch live run done, 2 Dec ~16:45:** the full tests passed, then backup, trial, live, reconcile 31/31, app re-sync, and 105 widgets with 0 problems. Batches A, B and C are on live. Not committed yet. See HANDOFF_2026-12-02 'LATEST'.
- **Batch A: all 17 fixed** (tests pass, SQL tested on trial). Not committed and not on live yet; it goes out with the batch live run.
- **Batch B: 15 fixed, 3 not a bug after checking (B8, B9, B12).** Tests pass, and the SQL was tested on trial. Not committed and not on live yet.
- **Batch C: all fixed, plus the 4 Batch B leftovers.** Tests pass. Not committed and not on live yet.
**Known bugs to fix:**
- [x] `run_daily.ps1`: the status line names only the last problem. It now lists every problem (fixed with the 7 sync issues).
- [x] Fix any bugs the Phase 2 finders or the `/code-review` runs below turn up (Phase 2 finders: none).

**Code review (3 Dec 2026), of everything since the 2 Dec review:**
- [x] `/code-review high` on `expand-data-sync`: 6 findings, all fixed with tests (see Phase 5 additions).
- [x] `/code-review high` on the main repo (warehouse, app backend and frontend, deploy): 12 findings, all fixed:
  - 1 `dw.py backup` writes `<file>.partial` and gives it the real name only after `pg_restore --list` passes;
  - 2 a stock-date filter set back to "Newest" no longer falls back to the saved day (checked in the browser);
  - 3, 12 tiles are hidden as "no record" only for one-day stock tiles, never while loading or after an error, and
    they reload after "Refresh data";
  - 4 the stock-date list asks for the newest days first, so the 500-value cap drops the oldest;
  - 5 Ask AI on the Stock dashboard uses the picked stock day (or the newest) unless the question is a trend or
    names its own day;
  - 6, 7, 8 `deploy/export_archive.py`: one index row per file as soon as it is placed; the 90-day clean-up also
    removes the `_originals/` copy, removes a filed download only once the laptop has it, and removes nothing filed
    while the outbox has no index (4 new tests, 23 pass);
  - 9 `pull_backups.ps1` no longer reports a problem when the server's backup outbox is empty;
  - 10 Enter on the SKU picker opens a SKU only from the open list;
  - 11 `mart.v_stock_by_date` also requires `is_stock_holding` for ERP and franchise stock, as the latest-stock view
    does. Backup `ellementry_dw_2026-12-03_1236.dump`, then trial, then live: every stock group has the same days,
    rows and units before and after (no such rows today; it is a guard).
- [x] Each fix has a test where one can be written (the frontend fixes were checked in the browser).

**One full test run of everything** (not mid-round), all on the trial copy:

| Suite | Expected | Result (3 Dec 2026, after the review fixes) |
|---|---|---|
| warehouse | about 2.5 h | **193 passed, 7 skipped, 2 failed** (2 h 31 min); both fixed, `test_roles_sql.py` then **14 passed**. (1) `test_schema_version_row_is_the_next_one` still expected 995 to carry the newest version, which stopped being true when 390 took 2.32: the test now checks 995 = 2.31 and unique. (2) the metrics role could not read `mart.v_stock_by_date` on the trial copy, built there as postgres; 995 run again on the trial copy, as its header says to. Live had 0 such objects. |
| app backend | 658+ passed | **867 passed, 1 skipped** |
| frontend | `typecheck` and `build` pass | **pass** (`npm run build`, which type-checks first) |
| sync | 43 passed | **103 passed** |
| deploy (`deploy/tests`) | – | **23 passed** |

**Dependency check:**
- [x] `pip-audit` on the 3 requirements files (3 Dec): **no known vulnerabilities.**
- [x] `npm audit` on the frontend (3 Dec): 2 high advisories, both in `react-router` 7.18.4 (pinned): a denial of
  service in server-side rendering and prototype pollution in its data-loader deserialiser. This app renders only in
  the browser and uses neither, so the practical risk is low. The fix is the patch release 7.18.7: owner's OK
  (3 Dec 2026), **done**: `react-router-dom` pinned to 7.18.7 (with `react-router` 7.18.7 and `set-cookie-parser`
  2.7.3, nothing else moved); `npm run build` (type check first) passes; all 22 pages opened in the app, no error
  (the only 403s are the switched-off memory, data issues and alerts features).
- [x] New since: `npm audit` showed **1 moderate**, `postcss-selector-parser` 6.1.4 (GHSA-rj75-hqrm-r3gf, slow
  parsing of a huge flat CSS selector). Build time only: Tailwind parses our own CSS with it; it is not in the app
  users load. Owner's OK (3 Dec 2026), **done**: `npm audit fix` took it to 6.1.6 (which drops its `cssesc`
  dependency); nothing else moved. `npm audit`: **0 vulnerabilities**. Build passes; the generated CSS is
  byte-for-byte the same as before the fix.
- [x] Exact versions pinned (Phase 5, 3 Dec).

## Phase 4: security
- [x] Security review of all three code areas (2 Dec; results below). Fixes S1–S9 done 3 Dec (not committed).
- [x] Scan both repos' full git history for secrets (2 Dec, own scanner): none ever committed. (gitleaks itself is optional; it needs a download.)
- [x] Make a list of every secret: name, where it is kept today, and who can change it.
  - The list covers: Anthropic key, database passwords, Expand, Amazon SP-API, Gmail OAuth, and the portals.
  - It becomes the input for Vault.
- [x] Check the database roles against `warehouse/docs/RELEASE_CHECKLIST.md` (2 Dec): correct; gap = 52 objects owned by `postgres` (S7).
- [x] App sign-in: built and enforced. In `dev` mode the app refuses any address that is not localhost, and
  `AUTH_MODE=google` refuses to start without the Google settings (tests in `test_identity.py`, `test_security_*`).
  It is switched on at server step 8, with a Google sign-in client the owner creates; nothing more to do on the laptop.
- [x] Gmail OAuth consent screen set to **Internal** (Google Cloud console -> APIs & Services -> OAuth consent screen
  -> "User type"): owner, 3 Dec 2026, done.
- [x] Customer data on the server (owner, 3 Dec): the loaded warehouse only; downloads kept 90 days there.

### Phase 4 results (2 Dec 2026, evening)
- **Security review:** two read-only reviewers (the app; the warehouse and daily export), ranked findings below. Nothing is fixed yet; it waits for the owner. Today the app is reachable only on this PC (dev mode, localhost), so nothing below is exposed yet. **All must be fixed before the server is public.**
- **Git history secret scan:** both repos, every object ever committed, with our own pattern scanner (gitleaks needs a download): **no real secret was ever committed.**
  - The `sk-ant-...` matches are a fake 29-character string in a redaction test (`test_phase8.py`).
  - The database URLs are test placeholders.
  - `GOOGLE_TOKEN` is Google's public token address.
  - Only `.env.example` files were ever committed, and nothing from `exports/`.
- **Database roles (live, read-only check):** these match `RELEASE_CHECKLIST.md`:
  - `ellementry_metrics` can only SELECT from `mart` (44/44), with no write and no other schema;
  - `ellementry_app` uses only `app`;
  - PUBLIC cannot create in `public`;
  - no non-superuser can read server files;
  - `pg_hba` allows only this PC (127.0.0.1 / ::1) with scram-sha-256.

  **Gap:** 52 objects (`stg` 24, `raw` 13, `mart` 11, `core` 4) are owned by the `postgres` superuser, not `dw_owner`, because the laptop runs the daily job as `postgres`. On the server, run as `dw_owner` and fix ownership.
- **App sign-in:** the code is ready: Google Workspace OIDC with PKCE, a secure cookie, and idle and absolute expiry; in google mode the X-User-Email header is ignored. To turn it on, the owner needs:
  - a Google OAuth client with redirect `https://<server>/api/auth/callback`;
  - `GOOGLE_ALLOWED_DOMAIN`;
  - the first admin (`BOOTSTRAP_ADMINS`).

#### Security fixes status (3 Dec 2026, ~01:00): S1–S9 ALL FIXED, not committed
- **Full tests:** app 863 passed / 1 skipped; warehouse 149 passed / 53 skipped (the database tests need `DW_TEST_DATABASE`); daily export 70 passed; website type check and build pass.
- **S1:**
  - The SQL guard is now a function allow-list: `ts_stat`, `ts_rewrite`, every SQL-string function, quoted, qualified and `reg*` casts are refused (checked by hand).
  - Query-table probe, rows, profile, stats, export and vocab all run on the read-only path.
  - Query-table views use `security_invoker`.
- **S2:**
  - Connectors are admin-only in google mode.
  - Each password env is tied to `ELLEMENTRY_CONN_<NAME>_HOST/_USER`. Added to `backend/.env` for the warehouse: localhost / ellementry_metrics. Checked: connector 1 answers, no warning.
  - Private and loopback hosts are refused unless `CONNECTOR_ALLOWED_HOSTS` lists them.
  - `require_auth=scram-sha-256` is passed.
  - Errors are generic.
- **S3:** in google mode only platform admins create workspaces, and the UI hides the buttons.
- **S4:** dev mode refuses non-loopback clients, and the Dockerfile and compose default to `AUTH_MODE=google`.
- **S5:** on POSIX, backups, `exports` copies, profiles and `*.signin.json` are 0600/0700; README sections cover the Linux server (dedicated user, umask 077, age or gpg).
- **S6:**
  - Optional `MAILCODE_SENDERS_*` / `MAILCODE_DKIM_*` / `MAILCODE_WORDS_*` (off by default) and one log line per code with the sender domain only.
  - **After the 3 Dec run, read the sender domain and set them.**
  - The setup no longer prints the refresh token.
- **S7:**
  - `sql/995_roles.sql` (schema 2.31): roles, REVOKEs from PUBLIC, the metrics and app grants, and everything owned by `dw_owner`.
  - The transform runs `SET ROLE dw_owner` when it is safe.
  - Applied on trial, then on live, on 3 Dec 00:03. Backup: `ellementry_dw_2026-12-03_0003_pre995.dump`.
  - Live run 51 SUCCEEDED as `dw_owner`; 167/167 relations owned by `dw_owner`; metrics SELECT 44/44 `mart`, no `raw`; reconcile 31/31; agents OK; every number unchanged.
- **S8:** own query history only; generic database errors (`executor.client_message`, also in `datasets.py`); a login state cookie; rate limits on login, SQL and exports.
- **S9:**
  - App: docs off in google mode, HSTS, CORS empty in google mode, the history limit validated, uploads cleaned up and capped, `FORWARDED_ALLOW_IPS`.
  - Sync: a host check before typing a sign-in, and `defusedxml` pinned.
- **App check after the fixes:** 105 widgets, 0 problems (warehouse value unchanged ₹4,04,97,161). The app is stopped.
- **Still open:**
  - Query tables saved before S1 keep their old SQL until re-saved: re-check the stored SQL against the new guard once.
  - The generic SQLAlchemy connector kind is not pinned to the checked address.
  - Rate limits count per process.

#### Security findings to fix (verified items marked)
| # | Sev. | Area | Issue | Fix |
|---|---|---|---|---|
| S1 | **CRITICAL** (verified) | App SQL guard | `ts_stat('<sql>')` / `ts_rewrite(..., '<sql>')` pass `validate_select` and run any SQL inside the string, so `/sql`, AI SQL and query tables can read `ellementry_meta` (users, memories, conversations) and every workspace. Query-table rows, profile and probe run as the owner login. | Function allow-list (or at least block every function that runs a SQL string); run all user-defined SQL on the read-only login; views with `security_invoker`; the app's DB login not a superuser |
| S2 | HIGH | App connectors | An editor can create a connector naming the warehouse password env var and pointing at their own host (the password is sent), or at the real warehouse (all of `mart`, bypassing workspace access). Host and port are free-form (internal network probing). | Only platform admins manage connectors; each password env var tied to its host and user; block loopback and private hosts; `require_auth=scram-sha-256` |
| S3 | HIGH | App workspaces | Anyone signed in can create a workspace and becomes its admin (this is what makes S1/S2 reachable). | In google mode only platform admins create workspaces |
| S4 | HIGH | App dev mode | A server started without `AUTH_MODE` runs in dev mode, because `PUBLIC_BASE_URL` defaults to localhost; then any `X-User-Email` header is trusted. | Dev mode refuses non-loopback clients; the production image defaults to google mode |
| S5 | HIGH | Secrets on Linux | The `.xml` secret stores lose DPAPI protection on Linux; `*.signin.json` cookies, `backups/` and `exports/` (customer data) would be readable by other users (0644). | Vault or systemd credentials (0600); `umask 077`; 0700 folders; encrypt backups before they leave the server |
| S6 | MEDIUM (verified) | Emailed code | `mailcode.py` takes a code from any email mentioning "swiggy" or "zomato", with no sender check, so a food-order OTP could be typed into Instamart, and repeats lock the portal. | Allow-list of sender addresses / DKIM domain; drop the bare words; a mailbox used only for codes |
| S7 | MEDIUM | Warehouse | The daily load runs as the `postgres` superuser; grants are not in code (a fresh server gets none). | Run as `dw_owner` (peer auth on Linux); `sql/995_roles.sql` with the grants and REVOKEs, plus a test |
| S8 | MEDIUM | App | Every viewer sees everyone's query history; database error text is returned to the client; login CSRF (OAuth state not bound to the browser) and no rate limit on `/api/auth/login`. | Own history only (admins see all); generic errors; a state cookie; a rate limit |
| S9 | LOW | App / sync | Public `/docs` and `/openapi.json`; no HSTS; proxy IP in the audit log; CORS default allows localhost:5173; uploads never cleaned up; no rate limit on `/sql` and exports; negative history limit gives a 500; Playwright types sign-in details without checking the host; `defusedxml` not pinned; the setup prints the Gmail refresh token once. | Settings and small code changes |

**Checked and found safe (reviewers):**
- **App:** OIDC token checks; hashed session and API tokens; Origin check; every route has a role check; ids checked against the workspace; identifiers quoted and values bound; connector passwords encrypted and never returned; upload names cleaned; zip-bomb check; no XSS (CSP `script-src 'self'`); the container runs non-root and read-only.
- **Warehouse and sync:** no `shell=True` / `eval` / `pickle` / zip extraction; no secrets on command lines; parameterised SQL; TLS never disabled; Amazon tokens kept in memory; Gmail read-only with PKCE; nothing secret logged.

### Secrets inventory (2 Dec; names and places only, no values)
| Secret | Used by | Kept today (laptop) | Who renews it | On the server |
|---|---|---|---|---|
| `ANTHROPIC_API_KEY` | App: Ask AI and the assistants | `analytics/.env`, `analytics/backend/.env` (plain text, inside OneDrive) | Owner (Anthropic console) | Vault or a root-only env file |
| `ELLEMENTRY_CONN_*` (warehouse read-only connection), `READONLY_DATABASE_URL`, `DATABASE_URL` | App → warehouse and the app's own database | the same `.env` files | Us (database passwords) | Vault; new passwords on the server |
| `POSTGRES_PASSWORD` | Docker app database | `analytics/.env` | Us | Vault |
| `ELLEMENTRY_SECRET_KEY`, `ELLEMENTRY_API_TOKEN`, `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | App sign-in and sessions (needed once sign-in is on) | Not set yet | Owner (Google Cloud) and us | Vault |
| PostgreSQL `postgres` password | Daily job, `dw.py` | `%APPDATA%\postgresql\pgpass.conf` | Us | Server-only `.pgpass` (chmod 600), or Vault |
| Expand sign-in, main (server5) | Daily download | `%LOCALAPPDATA%\expand-sync\creds.xml` (Windows DPAPI) | Owner | Vault (Windows DPAPI doesn't exist on Linux) |
| Expand sign-in, franchise (server10) | Daily download | `...\franchise.xml` (DPAPI) | Owner | Vault |
| Amazon SP-API client id, secret and refresh token | Daily download | `...\amazon.xml` (DPAPI); the secret expires at least every 180 days | Owner (Seller Central) | Vault, with a renewal reminder |
| Gmail OAuth client and refresh token (code mailbox), Blinkit / Instamart sign-in addresses | Automatic portal sign-in | `...\mailcode.xml` (DPAPI) | Owner (Google) | Vault |
| Saved portal sessions (cookies) | Blinkit / Instamart downloads | `...\expand-sync\profiles\*.signin.json` | Renewed automatically by the emailed code | Server-only folder (chmod 700) |

Found: the two `.env` files hold real keys in plain text inside the OneDrive folder, so OneDrive copies them to the cloud. `.gitignore` keeps them out of git. Move them out of OneDrive, or into Vault on the server.

## Phase 5: make it run on Linux
| Piece | Today (Windows) | On the server |
|---|---|---|
| Saved keys and sign-ins | Windows encryption (DPAPI `.xml` files) in `local/*.ps1` | Vault, or encrypted env files readable only by the service user |
| Daily job | Task Scheduler, `run_daily.ps1` | A systemd timer and a shell or Python entry point |
| Expand / Blinkit / Instamart downloads | Playwright on the laptop, with a screen available | Playwright headless. Saved browser profiles start fresh, and a new IP may prompt new-device checks or a captcha, which need the owner at least once. |
| `warehouse/dw.py` | Default path `C:\Program Files\PostgreSQL\18\bin` | Set `PG_BIN`, or find the tools on `PATH` |
| `analytics/scripts/setup.ps1`, `start.ps1`, `start.bat` | Windows only | Docker Compose (decided 2 Dec, see below) |

**Docker plan** (owner, 2 Dec: Docker does not work on the laptop, so it runs on the server only):
- The **app** and **its own database** go in Docker, using the existing `Dockerfile` and `docker-compose.yml`.
- The **warehouse** runs on PostgreSQL installed directly on the server.
- The **daily download** runs directly on the server, with no Docker at first.
- The Docker setup has not been built since the laptop move on 17 Nov, and the app has changed a lot since then. The server trial must test it first:
  - build the image;
  - restore the app database (`ellementry_analytics_*.dump`) into the Docker volume;
  - run the backend tests inside the container;
  - open every dashboard and run the widget check.
| Python | 3.12.10 on the laptop (all three virtual environments) | **Install Python 3.12** (code review A13). Build the virtual environments from the pinned `requirements.txt` files. |
| Timezone | IST on the laptop | Set the server to Asia/Kolkata; the 07:07 run depends on it |
| Exports folder | `exports/` on OneDrive | A data folder on the server, plus a rule for how long raw files are kept (~65 MB a day) |

### Phase 5 status (3 Dec 2026, ~02:00): prepared on the laptop; the rest needs the server
- **Runbook:** `deploy/SERVER_SETUP.md` (new), steps 1–11:
  1. base and hardening;
  2. PostgreSQL 18 (PGDG) with the warehouse restore and `995_roles.sql`;
  3. Python 3.12 venvs and Playwright Chromium;
  4. `/srv/ellementry` folders (0700);
  5. secrets;
  6. the app in Docker;
  7. Caddy HTTPS;
  8. Google sign-in;
  9. the daily job;
  10. backups (age-encrypted, off the server) and a disk alert;
  11. the side-by-side run.

  It assumes Ubuntu 24.04 and no particular provider. Doubtful points are marked TO TEST.
- **Daily job on Linux:** `expand-data-sync/sync/daily.py` (`python -m sync.daily [--dry-run]`) does what `run_daily.ps1` does, in the same order with the same rules (22 tests; the dry run resolves every path here).
  - The systemd service and timer (07:07 IST) and `sync.env.example` (names only) are in `expand-data-sync/deploy/linux/`.
  - The Windows job is unchanged.
- **`dw.py`:** a URL with no host now uses the local socket (`/run/postgresql`), so `dw_owner` signs in by peer authentication on the server. Windows connects exactly as before (checked live).
- **Docker (static check; Docker cannot run here):**
  - compose now uses `postgres:18-alpine`, because the 26 Nov app dumps are archive 1.16, which PostgreSQL 16 cannot restore;
  - every security setting reaches the app;
  - the frontend path, health check, migrations, TZ and upload volume are right.

  To test on the server:
  - the OS timezone data in the slim image;
  - `FORWARDED_ALLOW_IPS` behind the Docker gateway (172.30.0.1);
  - how the container reaches the warehouse (option A: socket mount, recommended; connector 1's host must change either way);
  - the 2 GB memory limit.
- **Pinned:** all requirements files pin the laptop's exact versions. `python-dotenv` was missing from `warehouse/requirements.txt` and is now added.
- **Widget check** is now in the repo: `analytics/scripts/widget_check.py` (`--base`, `--workspace`, with `ELLEMENTRY_API_TOKEN` when sign-in is on).

### Phase 5 additions (3 Dec 2026, afternoon)
- [x] **Runbook step 5 rewritten for Vault** (owner: "Vault from the start"): Vault on the server, localhost only,
  integrated storage, audit log, KV `ellementry/sync` and `ellementry/app`, read-only policies, AppRole for Vault
  Agent. The Agent renders `/run/ellementry/sync.env` and `/run/ellementry/app.env`; the old paths
  (`/etc/ellementry/sync.env`, `analytics/.env`) are links to them, so the code and every other step stay as they
  were. The owner types each secret (`vault kv patch ... NAME=-`, from the keyboard). Manual unseal with 3 of 5 shares
  kept by the owner; the hourly check (`ellementry-disk-check`) now also alerts when Vault is sealed. Monthly Vault
  snapshot, age-encrypted, in 10.1. `setup_readonly_role.py --vault` writes its password into Vault. TO TEST on the
  server.
- [x] **Review of the work since the 2 Dec review** (sync repo), 6 findings, all fixed with tests (33 pass):
  - the daily unit pointed at `/srv/ellementry/expand-data-sync`, where `../warehouse` and `../deploy` do not exist
    and `logs/` was read-only: now `/opt/ellementry/repo/expand-data-sync`, as the runbook;
  - `PLAYWRIGHT_BROWSERS_PATH` and `LOCALAPPDATA` set in the unit (Chromium was installed where the job did not look);
  - `TimeoutStartSec` 5 h -> 7 h (worst case about 6 h; systemd would have stopped a load half-way);
  - no child process gets `CREDENTIALS_DIRECTORY`; a password in `ADMIN_DATABASE_URL` is refused in any form;
    `ELLEMENTRY_ARCHIVE_DIR` and `EXPORT_ARCHIVE_DIR` both work in both daily scripts (one archive, not two).
- Runbook step 3 corrected: everything is pinned, `python-dotenv` included.

## Phase 6: backups and space
- [x] Copy one backup off the server every night (3 Dec, ready for the server; not committed):
  - `deploy/linux/ellementry-backup` (nightly 01:30): warehouse and app dumps, verified, encrypted with age into
    `/srv/outbox/backups`;
  - the laptop pulls them with `deploy/windows/pull_backups.ps1` (sha256 checked; refuses a OneDrive folder; tested
    on a local folder);
  - retention `deploy/backup_retention.py` (owner, 3 Dec: newest 3 plus one per month for 12 months; 8 tests).
    Dry run on the laptop's `backups/`: 23 old dumps (1.5 GB) would go. Nothing removed.
- [x] Test a restore into a new database and compare totals (3 Dec, 11:11–11:30, laptop):
  - **warehouse:** fresh dump (185 MB) restored into `ellementry_dw_restoretest`. All 122 tables equal to live, row
    for row (11.4 million rows); reconcile on the restored copy: 31 of 31.
  - **app database:** all 81 tables equal (10 dashboards, 105 widgets).
  - **Found:** the dump's 2 `DEFAULT ACL` entries (one FOR ROLE postgres) stop a `--role=dw_owner --exit-on-error`
    restore. The runbook's restore commands (steps 2.5 and 10.3) now leave them out (`pg_restore -l | grep -v`);
    `995_roles.sql` sets the right ones. Tested.
  - Both test databases dropped afterwards.
- [x] Space plan and disk alert (3 Dec): runbook step 10.4 table. About 10 GB now, about 35 GB after a year with
  the 90-day download rule. Hourly `deploy/linux/ellementry-disk-check` (80%).
- [x] **Downloads (owner, 3 Dec): the server keeps 90 days, the laptop keeps every file.**
  - `deploy/export_archive.py` sorts every download into `<source>/<type>/<YYYY>/<YYYY-MM>/<YYYY-MM-DD>__<file>`
    (11 tests).
  - The laptop's archive is `C:\Users\rajat\ellementry_archive`, outside OneDrive. The 180 downloads since October
    are already copied in (938 MB, each sha256-checked).
  - `run_daily.ps1` adds each new day's files to it.
  - On the server, `sync.daily` fills `/srv/outbox/exports`; the laptop pulls with `deploy/windows/pull_exports.ps1`
    and confirms each file.
  - Only confirmed files are removed from the server (end-to-end test on local folders passed).
  - `reconcile.py --files-window` (server only) compares just the dates the files cover. Without the flag its output
    is identical to the 11:09 run.
- [x] **On hold (owner, 3 Dec 2026), logged as D-130 in `warehouse/docs/ISSUE_LOG.md`.** Found by the server-like reconcile test: 39 October retail lines (30 bills, ₹98,823,
  08 Jaipur Branch online orders) are in the warehouse from the 21 Oct hand export but in no daily Expand export
  since. Possibly cancelled in Expand later; to confirm there. The warehouse keeps a bill until a newer file lists it,
  so it still counts them. On the server, reconcile will show this as 3 DIFF lines until it is settled.
- Also fixed: `ellementry-daily.service` named a log folder that does not exist (`/srv/ellementry/expand-data-sync/logs`),
  so systemd would not have started it. It is now `/srv/ellementry/logs`, plus `/srv/outbox/exports`.

## Phase 7: documents
- [x] Bring the warehouse README and context 08 up to date: both now at schema 2.32 (3 Dec 2026). Found on the way and
  fixed: `build_db.sh` did not list `390_stock_by_date.sql` (a fresh build would not have recorded 2.32); context 08
  still described the old laptop's Docker connector and password file.
- [x] Write a server runbook: [`deploy/SERVER_RUNBOOK.md`](../../deploy/SERVER_RUNBOOK.md) (3 Dec 2026): what runs
  where, start/stop/status, after a reboot (unseal), logs and a healthy day, the daily job, signing the portals back
  in, backups and restore, disk and the 90-day clean-up, updating the code, a symptom table. Linked from RUNBOOKS.md.
- [x] Update context 07 (operations) for the server: new section "On the server (planned, 3 Dec 2026)"; the daily
  export, backups, test counts and reconcile (31/31) brought up to date.
- Also corrected in SERVER_SETUP: step 5.5 now names `EXPAND_FRANCHISE_URL/USER/PASS` (the franchise password goes
  into Vault too); 6.6 `widget_check.py` is in the repo; `<daily>` is `ellementry-daily`; the Vault trade-off note
  says the nightly backup also waits for the unseal. `sync.env.example`'s header now matches the Vault setup.

**Gaps the runbook found, to settle before or on the server (not decided; no step written yet):**
- How to update the code on the server (git pull, rebuild, restart, pausing the daily timer meanwhile).
- Restoring a Vault snapshot; restoring the warehouse over an existing `ellementry_dw` (2.5 assumes an empty server).
- A systemd unit that starts the app only after Vault has rendered `app.env` (5.4 suggests one; TO TEST).
- A mail relay for `ALERT_EMAIL` (owner decision 10.4): until then alerts only reach `problems.log` and syslog.
- The daily job writes failures only to `last_run.txt` and the journal: no `problems.log` line or mail
  (an `OnFailure=` unit would add one).
- The encrypted backups in `/srv/outbox/backups` are deleted after 7 days whether or not the laptop pulled them.
- Server command lines for `sync.portals check` / `signin` and `sync.daily --dry-run`.

## Decisions needed from the owner
1. ~~`.ua/` (1.4 GB): what is it? Can it go?~~ Owner, 2 Dec: **keep it for now.** It stays on the laptop and does not go to the server.
2. ~~The backup retention rule.~~ Owner, 3 Dec: **the proposal** (newest 3 plus one per month for 12 months; outbox
   copies 7 days; logs 30 days). Set as `RETENTION=apply` in `backup.conf` on the server. ~~Where the off-server
   copy goes.~~ Owner, 3 Dec: **the laptop** keeps every file, organised (backups with `pull_backups.ps1` into
   `%USERPROFILE%\ellementry_backups`, now its default; downloads with `pull_exports.ps1` into `%USERPROFILE%\ellementry_archive`).
3. ~~Do raw customer exports go to the server, or only the loaded warehouse?~~ Owner, 3 Dec: **the warehouse, plus
   the downloads for 90 days**; the laptop keeps every file. The reconcile point is settled by
   `reconcile.py --files-window` on the server (only the dates the server's files cover).
4. ~~Vault now, or encrypted env files first?~~ Owner, 3 Dec: **Vault from the start.** Runbook step 5 rewritten
   for it (3 Dec).
5. ~~Who signs the portals in once from the server, if they ask for new-device checks?~~ Owner, 3 Dec: **the
   automation, no person.** The current sign-in (emailed codes read automatically) is used as it is; if a portal
   blocks it on the server, it is dealt with then (runbook section on signing the portals back in).
6. ~~Can I create the SSH key, and make the server security changes?~~ ~~Where is the server located?~~ Owner, 3 Dec:
   **India.** Owner, 3 Dec: **the server is shared with other projects, so for now only what affects our project:**
   - create our own SSH key on the laptop and add it to the server; password login stays on for everyone else;
   - run our project under its own user accounts and folders;
   - keep our database and app closed to the internet, set inside our project only (no server firewall change).

   **Deferred** until the other projects on the server agree (NOT done at setup): turning off password login and root
   login; the server firewall; automatic security updates; fail2ban.

   **Before setup:** only look at the server, changing nothing: what runs there, which ports are in use, who logs in
   and how (SERVER_SETUP step 0, new). SERVER_SETUP 1.1, 1.3 and 1.4 and the runbook mark the deferred steps.

   Found while updating the documents; to settle after step 0 (not decided):
   - Other steps that touch the whole server are marked **SHARED: decide after step 0**: the time zone (our 07:07 run
     needs IST), a full `apt upgrade`, Docker's `daemon.json` and restart, an existing PostgreSQL (use our own cluster
     on a free port), an existing web server on 80/443 (add our site to it instead of Caddy), ports already in use.
   - While password login is on server-wide, `deploy` (sudo) can also be logged into with its password. Limiting
     only `deploy` to its key needs a `Match User deploy` block in the shared sshd settings. Owner, 3 Dec 2026: **keep it
     as it is for now; the change is made later** (with the deferred SSH steps).

   **Access (3 Dec 2026):** our key `ellementry_server` (laptop, ED25519, no passphrase for the scheduled pulls) was
   added by the owner to **root's** `authorized_keys` (the only login available; the person who manages the server is
   on leave). SSH listens on **port 2232**, not 22; the laptop's `~/.ssh/config` names the port and key for this
   server. Interim: once our `deploy` user exists, our key moves there and comes out of root's list (owner's yes then).

   **Step 0 result (3 Dec 2026, read only, nothing changed):**
   - Ubuntu 24.04.1, 4 cores, 19 GB RAM (18 free), disk 97 GB (72 GB free), 11 GB swap. **Time zone already
     Asia/Kolkata (IST)**, NTP on: no change needed.
   - Other projects running: a Next.js app (`command-center`, 127.0.0.1:3000), **Caddy on 80/443** (public; admin API
     127.0.0.1:2019), **PostgreSQL 16** cluster `main` on 127.0.0.1:5432, a Zabbix monitoring agent (10050, open to
     the internet). Folders `/srv/app`, `/srv/erp` (user `app`), `/srv/backups`. `/opt` is empty; `/srv/ellementry`
     and `/srv/outbox` are free.
   - **No Docker** installed. Not installed: `age`, `vault`. Present: Python 3.12.3, git, psql 16.
   - Free for us: 8000, 8200, 5433. Taken: 5432 (their PostgreSQL 16), 3000, 80/443 (their Caddy).
   - Logins: root (all of the last 7 days' logins: 457 by key, 3 by password, 0 failed password attempts) and one
     other user with sudo. Root login and password login are on; port 2232.
   - Already set server-wide by someone else: **automatic security updates are on** (`unattended-upgrades` active,
     both lines "1"). Firewall (ufw) inactive, `iptables` INPUT accepts everything. No fail2ban.

   **To decide with the owner from this (not decided):**
   - ~~**Docker:** not on the server.~~ Owner, 3 Dec 2026: **install it. Done (3 Dec 2026, SERVER_SETUP 1.5):**
     Docker 29.10.1, Compose 5.8.1 from Docker's apt repository (key fingerprint checked:
     9DC8 5822 9FC7 DD38 854A E2D8 8D81 803C 0EBF CD88); 7 new packages, nothing existing upgraded;
     `/etc/docker/daemon.json` log rotation (20 MB x 5). Docker turned on IP forwarding and set the FORWARD chain to
     DROP (its normal rules); INPUT is unchanged (accept all, as before). Checked after: the other project's services
     were not restarted (same start times), their site answers 200 through Caddy, the public ports are the same
     (2232, 80, 443, 10050). Firewall rules before the install were empty (saved on the laptop). `deploy` is not in
     the docker group yet (it does not exist yet).
   - ~~**PostgreSQL:**~~ the warehouse runs on 18 and its dumps are made by pg_dump 18, which PostgreSQL 16 cannot
     restore. Owner, 3 Dec 2026: **add PostgreSQL 18 as a second cluster. Done (SERVER_SETUP 2.1):** `postgresql-18`
     and `postgresql-client-18` from the PGDG repository already on the server (3 new packages, nothing upgraded);
     cluster `18/main` on **127.0.0.1:5434**, 18.7, UTF-8, `en_US.UTF-8` (as the laptop), Asia/Kolkata, starts on
     boot. Their 16 (5432) was not restarted; their site still answers 200; their nightly `pg_dump` (02:30) still
     runs version 16 for their cluster. Plain `psql` is now the 18 client (works with their 16). Every host
     PostgreSQL command in SERVER_SETUP and the runbook now has `-p 5434`, and the URLs, `.pgpass` line, socket name
     and `ELLEMENTRY_CONN_ELLEMENTRY_PORT` say 5434. Empty so far: no roles, no database (steps 2.2–2.5 next).
   - **Web:** their Caddy already holds 80/443. Our site would be one more block in their Caddyfile (agreement of
     whoever runs it), not a second web server.

## Suggested order and rough effort
| Phase | Effort | Notes |
|---|---|---|
| 0 | today | |
| 1 | half a day | Needs the owner's yes on each item. |
| 2 + 3 | 2–3 days | Includes the 2.5 h full warehouse test run. |
| 4 | 1 day | |
| 5 | 2–3 days | Can begin on the server while Phases 2–4 finish on the laptop. |
| 6 + 7 | 1 day | |
| Side-by-side run | 3–5 days | Laptop and server run in parallel before the switch. |
