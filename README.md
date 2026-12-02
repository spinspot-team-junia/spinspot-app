# SpinSpot 🧺 — application repository

A web app for a student residence: see which **washers and dryers** are free before going
down to the laundry room, in **your own colour**.

- **Sign in** with your first name, apartment (e.g. `B12`) and the **residence code** posted
  in the laundry rooms, and **pick your colour**: Pink, Blue or Green gingham, or **No colour**
  (plain white and grey). The whole interface
  follows your choice; switch it anytime from the account menu (tap your avatar).
- **Room Status**: every washer and dryer of the chosen room, **Available** (green) or
  **"45 min left"** (red) with who started it. Your own machines are highlighted.
- **Start a machine**: tap a free one, pick a program, the countdown starts for everybody.
- **🔔 Reminder** when a cycle ends (browser notification, while the page is open).
  Only the person who started a machine can "Mark as finished".
- **Best time to come**: quiet and busy hours of the room over the last 7 days.

Infrastructure lives in the separate repo **`spinspot-infra`** (Terraform).

To rename the app, change `APP_NAME` in `app.py`. To add a colour: add it to `THEMES` in
`app.py`, the list in `templates/login.html` and `THEME_LABEL` in `templates/index.html`, a
`[data-theme="..."]` block in `static/style.css` and a gingham image in `static/img/`.

## How it works

| Piece | What it does |
|---|---|
| `app.py` | Flask: `/login`, `/logout`, page `/`, `GET /api/rooms/<room>`, `POST .../machines/<id>/start` and `/stop`, `GET /api/rooms/<room>/usage`, `POST /theme`, `GET /health` |
| `machines.py` | rooms, machines and programs of the residence (hard-coded) |
| `storage.py` | Table Storage (machine state + cycle log) and Blob Storage (reports), via the **managed identity**; in memory when run locally |
| `report.py` | builds the usage report (cycles per hour and room) |
| `reporter.py` | scheduled job (every hour): last 7 days of cycles → report → Blob Storage |

**Machine state:** Table `machines`, one entity per machine (PartitionKey = room,
RowKey = machine id) with `ends_at` and `started_by`. Remaining time is computed from
`ends_at`, so nothing has to run when a cycle ends. Starting a machine uses an **ETag check**
(optimistic concurrency): if two residents tap the same washer at the same second, only one
wins; the other gets *"already running"* (HTTP 409).

**Usage report:** every start is appended to Table `cycles` (PartitionKey = date). The
reporter job reads the last 7 partitions, counts cycles per hour, and writes
`reports/latest.json` (+ a dated copy, moved to Cool then deleted by a lifecycle rule).

Same Docker image, two processes:
- web: `gunicorn app:app` (default `CMD`) → Azure Container App
- job: `python reporter.py` → Azure Container Apps Job (cron)

## Configuration (environment variables only)

| Variable | Used for | Set by |
|---|---|---|
| `PORT` | listening port (default 8000) | Dockerfile |
| `STORAGE_ACCOUNT_NAME` | storage account (empty = in memory) | Terraform |
| `MACHINES_TABLE` / `CYCLES_TABLE` | table names (default `machines` / `cycles`) | Terraform |
| `REPORTS_CONTAINER` | blob container (default `reports`) | Terraform |
| `AZURE_CLIENT_ID` | which managed identity to use | Terraform |
| `FLASK_SECRET_KEY` | signs the session cookie (login + colour) | Key Vault secret reference |
| `RESIDENCE_CODE` | access code checked at login (`1234` locally) | Key Vault secret reference |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | telemetry | Key Vault secret reference |

No secret is stored in this repository.

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python app.py                                           # http://localhost:8000 (code: 1234)
```

Docker: `docker build -t spinspot . && docker run -p 8000:8000 spinspot`

## Tests & lint

```bash
ruff check . && ruff format --check .
pytest -v        # 29 tests: login, 4 colours, machines, owner rule, concurrency, usage report
```

## CI/CD

- **CI** (`.github/workflows/ci.yml`) — every PR and push to `main`: ruff, pytest, gitleaks,
  Docker build. `main` is protected: PR + passing checks required.
- **CD** (`.github/workflows/cd.yml`, optional) — build, push to ACR, update the Container App
  and Job. Disabled unless the repo variable `AZURE_CD_ENABLED=true` exists.

### Push an image manually

```bash
az acr login --name <acr_name>                       # terraform output acr_name
docker build --platform linux/amd64 -t <acr_login_server>/spinspot:v1 .
docker push <acr_login_server>/spinspot:v1
```
Then `app_image_tag = "v1"` in the infra repo and `terraform apply`.

### Optional CD (OIDC, no stored secret)

1. App registration (or user-assigned identity) with a **federated credential** for
   `repo:<org>/spinspot-app:ref:refs/heads/main`.
2. Roles: `AcrPush` on the registry, `Contributor` on the resource group.
3. Repo **variables**: `AZURE_CD_ENABLED=true`, `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`,
   `AZURE_SUBSCRIPTION_ID`, `ACR_NAME`, `ACR_LOGIN_SERVER`, `RESOURCE_GROUP`,
   `CONTAINER_APP_NAME`, `CONTAINER_JOB_NAME`.

## Preview

| Sign in (green) | Room status (pink) | Room status (no colour) | Account menu |
|---|---|---|---|
| ![login](docs/preview-login.png) | ![pink](docs/preview-pink.png) | ![none](docs/preview-none.png) | ![account](docs/preview-account.png) |
