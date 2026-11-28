# AutoTest – Render deployment (split UI / Browser Runner)

## Why the deployment is split

The Render Free UI instance has 512 MB RAM. Running Streamlit and Chromium in the same container caused confirmed OOM restarts. The UI service therefore no longer installs or launches Playwright. Chromium runs in a separate, single-request Browser Runner service.

The SQLite fallback remains for local development only. On Render, configure PostgreSQL before creating test projects. Render Free filesystems are ephemeral.

## 1. Create a Neon PostgreSQL database

1. Create a Neon project in the Singapore region (or the closest available region).
2. Copy the PostgreSQL connection string. Keep it private.
3. Use the connection string as the `DATABASE_URL` environment variable in both Render services.
4. Do not commit the connection string to GitHub or paste it into chat.

The app initializes its schema automatically. If the new database has no projects, the UI service seeds the default project **OAP Meta - CCM Bank Guarantee** and imports the built-in CCM Guarantee catalogue (10 requirement groups and 75 test cases). Existing projects are not overwritten.

## 2. Generate a private Runner token

Generate a random token locally, for example:

```powershell
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$token = [Convert]::ToBase64String($bytes)
$token
```

Use the same token in both services. Do not put it in source code or share it in a screenshot.

## 3. Keep the existing UI service

Service: `oap-autotest-ccm`

Runtime remains Docker. Keep the current branch:

`feat/srs-autotest-mvp`

Set these Environment Variables:

- `DATABASE_URL` = Neon PostgreSQL connection string
- `RUNNER_URL` = public HTTPS URL of the Browser Runner service, e.g. `https://oap-autotest-runner.onrender.com`
- `RUNNER_API_TOKEN` = the private token generated above

The UI Dockerfile is `./Dockerfile`. It no longer installs Chromium or Playwright. The Runner Dockerfile is `./Dockerfile.runner` and installs only Playwright's Chromium headless shell (`playwright install chromium --only-shell`) to reduce the browser footprint on the 512 MB Free instance. It also bounds V8 heap, diagnostic buffers, DOM/frame collection and uses an 800x600 viewport.

## 4. Create a separate Browser Runner Web Service

Create another Render **Web Service** from the same GitHub repository.

- Name: `oap-autotest-runner`
- Branch: `feat/srs-autotest-mvp`
- Runtime: Docker
- Dockerfile Path: `./Dockerfile.runner`
- Docker Context: `.`
- Region: Singapore
- Instance: Free (512 MB RAM)
- Health Check Path: `/health`

Set these Environment Variables:

- `DATABASE_URL` = the same Neon PostgreSQL connection string
- `RUNNER_API_TOKEN` = the same private token as the UI service

The runner processes one browser job at a time and rejects batches larger than five test cases. Requests other than `/health` require the private token.

## 5. Configure Gemini AI (UI service only)

AutoTest uses Google Gemini as its default AI provider. It does not require an OpenAI account, OpenAI API key, or OpenAI SDK.

Set these variables on the `oap-autotest-ccm` Render service:

- `AI_PROVIDER` = `gemini`
- `GEMINI_MODEL` = `gemini-3.5-flash-lite`
- `GEMINI_API_KEY` = API key created in Google AI Studio

Do not add the Gemini key to the Browser Runner service. The UI service calls Gemini for SRS extraction and Test Case design; the Runner only executes browser workflows.

The model ID is the stable Gemini API model code `gemini-3.5-flash-lite`. Its Free Tier offers free input/output tokens but still has request/rate quotas. When quota is exhausted, AutoTest shows a quota message; it does not silently switch providers or fabricate AI output. Google states that Free Tier content may be used to improve its products. Do not send confidential bank documents, customer data, credentials or other restricted information through the Free Tier unless your organization's policy explicitly permits it; use a sanitized copy.

## 6. Verify

1. Open `https://<runner-host>.onrender.com/health`. It should return JSON with `ok: true`, `database_configured: true`, and `token_configured: true`. The endpoint also reports `peak_process_rss_mb` and `browser_job_active` for runtime memory diagnostics.
2. Confirm the UI service Environment Variables are saved and redeploy both services.
3. Open the UI. The sidebar should show PostgreSQL and Browser Runner as configured.
4. Confirm the project and 75 test cases have been seeded.
5. Run Browser Inspector before running any Test Cases.

## Free-tier notes

- Render Free services spin down after 15 minutes idle. The first request to the Browser Runner can take around a minute to wake up.
- Render's 750 Free instance hours are shared by services in the workspace. Two Free services running simultaneously consume hours twice as fast.
- Neon Free includes 1 GB per project and 100 compute-hours per project per month; the database can scale to zero after inactivity.
- This is a test/staging setup, not a production-grade availability guarantee.

## Security notes

- Never commit `DATABASE_URL` or `RUNNER_API_TOKEN`.
- Use a dedicated, least-privilege staging account for OAP Meta.
- Credentials are sent from the UI service to the Browser Runner over HTTPS and are not intentionally printed or stored by the Runner API.
- The Browser Runner is not a public anonymous execution API: the `X-Runner-Token` header is required for `/inspect` and `/run`.


## 7. Multi-System E2E platform — staging rollout only

The new platform is isolated from the existing MVP schema and deployment. Do not change the live feat/srs-autotest-mvp service to this branch until staging acceptance is complete.

### 7.1 Take and verify a Neon backup, then apply additive migrations

The platform UI and worker require migrations 0001, 0002 and 0003. The migration runner is dry-run by default and does not connect to Neon unless --apply is supplied.

1. Create a Neon backup/restore point and verify it is available.
2. Test all three SQL migrations against a disposable PostgreSQL database first.
3. On a controlled one-off shell with the intended DATABASE_URL, run:

    python scripts/apply_platform_migrations.py
    python scripts/apply_platform_migrations.py --apply --confirm-backup

4. Verify the three migration versions exist in platform_schema_migrations.

Do not run this command during normal application startup. The UI and worker refuse to start platform operations until all three migration versions are present.

### 7.2 Create a separate staging UI service

Create a new Render Web Service from this repository:

- Name: oap-autotest-platform-staging
- Branch: feat/multi-system-e2e-platform
- Runtime: Docker
- Dockerfile: ./Dockerfile

Set the existing UI variables (DATABASE_URL, Gemini settings and Runner variables) plus:

- PLATFORM_UI_ENABLED=true
- PLATFORM_BOOTSTRAP_OWNER_EMAIL=<verified OIDC email of the initial Workspace Owner>

Configure Streamlit OIDC through a Render Secret File mounted at /etc/secrets/secrets.toml. Example structure (replace every placeholder; never commit this file):

    [auth]
    redirect_uri = "https://<staging-ui-host>/oauth2callback"
    cookie_secret = "<long-random-cookie-secret>"
    client_id = "<OIDC-client-id>"
    client_secret = "<OIDC-client-secret>"
    server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

Register the exact redirect URI with the OIDC provider. The UI uses the authenticated email as the actor ID. The bootstrap email can create the first Workspace; subsequent users must be granted project roles by a Project Admin. Do not configure a shared actor ID.

### 7.3 Create the separate platform worker service

Create another Render Web Service (always-on plan; a Free web service may spin down while idle and stop polling the queue):

- Name: oap-autotest-platform-worker
- Branch: feat/multi-system-e2e-platform
- Runtime: Docker
- Dockerfile: ./Dockerfile.platform-worker
- Docker Context: .
- Health Check Path: /health

Set:

- DATABASE_URL = same Neon connection string as staging UI
- PLATFORM_WORKER_LEASE_SECONDS=90
- PLATFORM_WORKER_POLL_SECONDS=2
- PLATFORM_ALLOW_UI_STATE_CHANGES=false
- PLATFORM_ALLOW_API_WRITES=false

Keep write actions disabled for the first deployment. The worker health endpoint reports database connectivity, worker thread state and whether write actions are enabled.

### 7.4 Register system secrets without storing secret values

For each project, register a secret reference using provider render_env. Set its external key to the name of an environment variable on the worker service (for example ERP_API_TOKEN), then add that variable's actual value only in Render Environment settings. Never put the value in Workflow JSON, system settings or the database.

For database adapter access, configure each system's non-secret settings in this shape:

    {
      "database": {
        "secret_ref": "secret://sit/erp-readonly-dsn",
        "query_catalog": {
          "find_test_record": "SELECT status FROM qa_test_records WHERE reference = %(reference)s"
        },
        "row_limit": 100,
        "statement_timeout_ms": 5000
      },
      "api": {
        "default_headers": {}
      }
    }

The database credential must be a dedicated read-only SIT/UAT account. Only named queries in query_catalog can execute; writes and arbitrary SQL are blocked.

For UI execution, create an approved Application Profile and verified semantic targets. If the target application requires login, store a Playwright storage-state JSON as an external secret and reference it from the profile definition using storage_state_secret_ref. Do not paste cookies or tokens into the profile JSON.

Message/Event steps remain BLOCKED until a real approved message reader connector is configured. The current worker does not pretend that a broker is connected.

### 7.5 First acceptance sequence

1. Log in to the staging UI with the bootstrap owner email and create the first Workspace/Project.
2. Register one SIT environment and one non-production system.
3. Register its modules and allowlisted HTTPS connection.
4. Create and approve an Application Profile with at least one observed page; verify each semantic target manually.
5. Import legacy Requirements, review them, and approve them.
6. Generate Scenario drafts, save them, and create Test Cases.
7. Draft a read-only workflow (assertion/API GET/database SELECT), review and approve it.
8. Enqueue one job and verify the worker /health, job status, step history and evidence metadata.
9. Only after read-only acceptance, review the risk and enable write actions for a dedicated non-production environment if needed.

The current quality page intentionally reports INCOMPLETE until requirement coverage is loaded into the release-gate view. A green step result alone is not a release approval.
