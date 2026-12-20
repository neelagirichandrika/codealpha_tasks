# Data Redundancy Removal System

A cloud-ready **Data Redundancy Removal System** built for the **CodeAlpha Cloud Computing Internship**. It validates incoming records, detects exact and fuzzy duplicates, quarantines potential false positives for human review, protects database integrity with PostgreSQL `UNIQUE` constraints, and maintains an immutable audit log.

---

## Features & CodeAlpha Requirements

| # | Requirement | How This Project Solves It |
| --- | --- | --- |
| 1 | Identify duplicate and potentially false-positive records | Exact checks (`record_hash`, `normalized_email`) reject true duplicates; fuzzy similarity scoring and shared-phone checks flag near-matches & possible false positives in a Review Queue. |
| 2 | Validate new data before insertion | Stage 1 Pydantic validation checks names, email format (`EmailStr`), phone digits (10–15), and required fields before duplicate detection runs. |
| 3 | Compare incoming records against existing database records | Candidate blocking queries likely rows in PostgreSQL, scores similarity (`0.00`–`1.00`), and displays side-by-side comparison cards in the dashboard. |
| 4 | Prevent duplicate records from being inserted | Two layers of defense: FastAPI pre-insert checks **plus** PostgreSQL `UNIQUE` constraints (`normalized_email`, `record_hash`) catching concurrent race conditions (`IntegrityError`). |
| 5 | Store only unique and verified records | `verified_records` stores strictly validated, unique, and reviewer-approved records; uncertain records stay quarantined in `pending_reviews`. |
| 6 | Maintain an audit log of rejected and accepted records | Append-only `audit_logs` records every `ACCEPTED`, `REJECTED_DUPLICATE`, `REJECTED_INVALID`, `FLAGGED_REVIEW`, `REVIEW_APPROVED`, and `REVIEW_REJECTED` event. |

---

## Architecture

```mermaid
flowchart LR
    U["User / Evaluator (Browser)"] --> FE["Web Dashboard (HTML / CSS / JS)"]
    FE -->|"REST API (JSON)"| API["FastAPI Backend (Python)"]
    API --> V["1. Validator & Normalizer"]
    V --> D["2. Duplicate Detection Engine"]
    D --> DB[("PostgreSQL Database")]
    API -->|"Every outcome logged"| DB

    subgraph AWS["AWS Cloud Deployment"]
        ECR["Amazon ECR (Docker Image)"] -.-> EC2["Amazon EC2 (Docker Container)"]
        EC2 --> RDS["Amazon RDS (PostgreSQL)"]
        EC2 -.-> CW["CloudWatch Logs"]
    end
```

### Tech Stack
- **Backend:** Python 3.12+ (FastAPI, SQLAlchemy 2, Pydantic v2, Psycopg v3)
- **Database:** PostgreSQL 16
- **Frontend:** HTML, CSS, Vanilla JavaScript (served directly from FastAPI)
- **Testing:** Pytest + FastAPI `TestClient`
- **Containerization:** Docker & Docker Compose
- **Cloud:** AWS (ECR, RDS for PostgreSQL, EC2, Security Groups, CloudWatch)

---

## Project Structure

```text
CodeAlpha_Data_Redundancy_Removal/
├── app/
│   ├── main.py                # FastAPI entrypoint, static UI, validation audit handler
│   ├── config.py              # Environment variable configuration
│   ├── database.py            # SQLAlchemy engine, session dependency, init/health helpers
│   ├── models.py              # ORM models: verified_records, pending_reviews, audit_logs
│   ├── schemas.py             # Pydantic validation & API response schemas
│   ├── routers/
│   │   ├── records.py         # POST /records, GET /records, GET /records/{id}
│   │   ├── reviews.py         # GET /reviews, approve & reject false positives
│   │   └── audit.py           # GET /audit-logs, GET /stats
│   └── services/
│       ├── normalizer.py      # Text cleaning, phone digit normalization, SHA-256 hash
│       ├── deduplicator.py    # Exact matching, candidate blocking, weighted fuzzy scoring
│       └── audit_service.py   # Centralized append-only audit log writer
├── frontend/
│   ├── index.html             # Single-page dashboard (4 tabs + KPI cards)
│   ├── styles.css             # Responsive light UI theme (no external CDN required)
│   └── app.js                 # API client, presets, CSV importer, review controls
├── sample_data/
│   └── demo_records.csv       # 8-row demo CSV showcasing every decision path
├── tests/
│   ├── conftest.py            # Isolated in-memory DB pytest fixtures
│   ├── test_validation.py     # Validation & invalid-data audit tests
│   └── test_deduplication.py  # Exact, fuzzy, review, DB constraint, & race tests
├── Dockerfile                 # Production container image (non-root user + healthcheck)
├── docker-compose.yml         # Full local stack: FastAPI api + PostgreSQL db
├── .dockerignore
├── .env.example
├── .gitignore
└── requirements.txt
```

---

## Duplicate Detection Algorithm

Every `POST /records` submission passes through 5 stages:

1. **Stage 1 — Validation:** Rejects blank/numeric names, malformed emails, missing fields, or invalid phones (must have 10–15 digits). Returns HTTP `422` and logs `REJECTED_INVALID`.
2. **Stage 2 — Normalization:** Collapses whitespace, lowercases comparison fields, strips non-digits from phone numbers, and generates a SHA-256 `record_hash` from `name|email|phone|city`.
3. **Stage 3 — Exact Duplicate Check:** Queries indexed `UNIQUE` columns (`record_hash`, `normalized_email`). Matches return HTTP `409` and log `REJECTED_DUPLICATE`.
4. **Stage 4 — Candidate Blocking & Weighted Similarity:** Fetches likely candidates by phone (or last 10 digits), name prefix, city, or organization, then scores:
   - Name similarity: **0.45**
   - Email local-part similarity: **0.35**
   - City / Organization similarity: **0.20**
5. **Stage 5 — Decision & Safety Net:**
   - **Shared phone number** OR **similarity ≥ `0.72`** (`SIMILARITY_THRESHOLD`) → quarantined in `pending_reviews` (`202 FLAGGED_REVIEW`) so a human reviewer can approve false positives (e.g., shared family/office phone) or reject true duplicates.
   - **Similarity < `0.72`** → inserted into `verified_records` (`201 ACCEPTED`) inside one transaction with its audit log.
   - **Concurrency safety:** PostgreSQL `UNIQUE` constraints catch simultaneous identical requests (`IntegrityError`), roll back cleanly, log `CONCURRENT_DUPLICATE`, and return `409`.

---

## Database Schema

- **`verified_records`** — holds *only* unique, validated, approved records.
  - `UNIQUE` constraints: `normalized_email`, `record_hash`
  - Indexed: `normalized_name`, `normalized_phone` (not hard-blocked at DB level so shared family/office phones can be reviewed instead of falsely rejected)
- **`pending_reviews`** — quarantine queue for near-duplicates and possible false positives (`PENDING`, `APPROVED`, `REJECTED`), with `UNIQUE candidate_hash` to prevent queue spam.
- **`audit_logs`** — append-only history capturing `event_type`, `reason_code`, `decision_source` (`SYSTEM` / `REVIEWER`), `payload_snapshot` (`JSONB` on PostgreSQL), `matched_record_id`, `review_id`, `similarity_score`, `details`, and `created_at`.

---

## Quick Start

### Option 1: Docker Compose (Recommended)

Make sure **Docker Desktop** is running, then run:

```bash
cp .env.example .env
docker compose up --build
```

Open:
- **Dashboard:** http://localhost:8000
- **Interactive API Docs (Swagger):** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/health

Stop containers when done:
```bash
docker compose down
```

### Option 2: Local Python + PostgreSQL

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

*(Ensure PostgreSQL is running and matches `DATABASE_URL` in `.env`.)*

---

## API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Web dashboard (HTML/CSS/JS) |
| `GET` | `/api/info` | App metadata JSON |
| `GET` | `/health` | Live API & PostgreSQL connectivity check |
| `POST` | `/records` | Validate, deduplicate, insert/flag, and audit a record (`201`, `202`, `409`, `422`) |
| `GET` | `/records?search=` | List/search unique verified records |
| `GET` | `/records/{id}` | Fetch one verified record |
| `GET` | `/reviews?status=PENDING` | List flagged items with side-by-side matched records |
| `POST` | `/reviews/{id}/approve` | Mark false positive as unique & move to `verified_records` |
| `POST` | `/reviews/{id}/reject` | Confirm duplicate & block future resubmissions |
| `GET` | `/audit-logs?event_type=` | Query append-only audit log |
| `GET` | `/stats` | Live KPI counts for dashboard cards |

---

## Running Automated Tests

```bash
pytest -v
```

Tests run against an isolated in-memory database per test function and cover validation, normalization, exact duplicates, fuzzy typo matching, shared-phone false positives, manual review decisions, direct DB `UNIQUE` constraints, simulated concurrent race conditions, and `sample_data/demo_records.csv`.

---

## How to Demo All 6 Requirements

1. Start the app and open http://localhost:8000.
2. On **Submit Record**, click the **Quick Demo Presets** in order (1 → 5) and submit each — **or** upload [`sample_data/demo_records.csv`](sample_data/demo_records.csv) via **Bulk CSV Demo Import**.
3. Open **Review Queue** to show side-by-side matching fields and similarity scores:
   - Click **Confirm Duplicate** on `Rahul Shrama` (typo duplicate).
   - Click **Approve as Unique** on `Priya Sharma` (shared-phone false positive).
4. Open **Verified Records** to confirm only clean, unique, and approved records are stored.
5. Open **Audit Log** and filter by `ACCEPTED`, `REJECTED_DUPLICATE`, `REJECTED_INVALID`, `FLAGGED_REVIEW`, `REVIEW_APPROVED`, and `REVIEW_REJECTED`.

---

## AWS Cloud Deployment Guide (ECR + RDS + EC2)

> **Beginner Cost Tip:** Use AWS Free Tier eligible tiers (`t2.micro` or `t3.micro` EC2, `db.t3.micro` or `db.t4g.micro` RDS) and **delete/stop resources after recording your internship demo** to avoid ongoing charges.

### Step 1 — Create Security Groups
1. **`redundancy-app-sg` (for EC2):**
   - Inbound: `TCP 22` (SSH) from **My IP** only.
   - Inbound: `TCP 8000` (or `TCP 80` if mapping `-p 80:8000`) from `0.0.0.0/0` (for demo access).
2. **`redundancy-db-sg` (for RDS):**
   - Inbound: `TCP 5432` (PostgreSQL) from **`redundancy-app-sg`** only (never expose RDS directly to `0.0.0.0/0`).

### Step 2 — Launch Amazon RDS for PostgreSQL
1. Go to **RDS → Create database → Standard create → PostgreSQL 16**.
2. Choose **Free tier** template, set DB identifier (e.g., `redundancy-db`), master username (`postgres`), and a strong password.
3. Attach **`redundancy-db-sg`**, set **Public access: No**, and set initial database name to `redundancy_db`.
4. After creation, copy the **RDS Endpoint** (e.g., `redundancy-db.xxxxxx.ap-south-1.rds.amazonaws.com`).

### Step 3 — Push Docker Image to Amazon ECR
1. Create a private ECR repository named `data-redundancy-system`.
2. Authenticate, build, tag, and push (replace `<ACCOUNT_ID>` and `<REGION>`):
   ```bash
   aws ecr get-login-password --region <REGION> | docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com
   docker build -t data-redundancy-system .
   docker tag data-redundancy-system:latest <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/data-redundancy-system:latest
   docker push <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/data-redundancy-system:latest
   ```

### Step 4 — Launch EC2 & Run the Container
1. Launch an **Amazon Linux 2023** or **Ubuntu 22.04/24.04** EC2 instance in the **same VPC** as your RDS database, attaching **`redundancy-app-sg`**.
2. Attach an IAM role to EC2 with `AmazonEC2ContainerRegistryReadOnly` so it can pull from ECR without storing AWS keys.
3. SSH into EC2, install Docker, pull your image, and run it pointing `DATABASE_URL` at RDS:
   ```bash
   docker run -d --name redundancy-api --restart unless-stopped \
     -p 80:8000 \
     -e APP_ENV=production \
     -e SIMILARITY_THRESHOLD=0.72 \
     -e DATABASE_URL="postgresql+psycopg://postgres:<YOUR_PASSWORD>@<RDS_ENDPOINT>:5432/redundancy_db?sslmode=require" \
     <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/data-redundancy-system:latest
   ```
   *(Optional: add `--log-driver=awslogs` with CloudWatch Logs permissions to view container logs in AWS CloudWatch.)*

### Step 5 — Verify Live Deployment
- Open `http://<EC2_PUBLIC_IP>/health` → confirm `{"status":"healthy","database":"connected"}`.
- Open `http://<EC2_PUBLIC_IP>/` → run the demo presets / CSV upload and capture screenshots for your CodeAlpha submission!

### Cleanup Checklist (After Demo)
1. Terminate the **EC2** instance.
2. Delete the **RDS** database (disable deletion protection and skip final snapshot if temporary).
3. Delete the **ECR** repository/images.
4. Remove temporary Security Groups if no longer needed.
