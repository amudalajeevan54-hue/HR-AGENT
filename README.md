# HireGenius AI — Intelligent HR Recruitment Agent

HireGenius AI is a full-stack, AI-powered enterprise HR recruitment platform built with **FastAPI**, **SQLite**, **Google Gemini API (`google-genai`)**, **PyMuPDF**, **python-docx**, and a modern **HTML5 / CSS3 / Vanilla JS / Chart.js** SaaS dashboard.

---

## Key Capabilities

1. **Batch AI Resume Screening (`screening.html`)**
   - Upload multiple `.pdf` and `.docx` resumes simultaneously (drag-and-drop or file browser).
   - Extract text securely using **PyMuPDF** and **python-docx** (including DOCX tables).
   - Mask personal contact information (emails, phone numbers, national IDs, demographic labels) and sanitize delimiter characters before AI processing.
   - Analyze and rank candidates in descending order against pasted, uploaded, or saved Job Descriptions using **Google Gemini** structured JSON outputs validated via **Pydantic**.
   - Produce explainable weighted score breakdowns (`skills_match`, `experience_match`, `project_relevance`, `education_cert_match`), matched/missing requirements, strengths, areas requiring evaluation, and tailored interview questions.

2. **AI Job Description Generator & Platform Advisor (`job-generator.html`)**
   - Generate complete, inclusive Job Descriptions from role inputs (`job_title`, `company_name`, `required_skills`, `experience_level`, `salary_range`, `location`, `job_type`).
   - Edit, save changes to SQLite, regenerate, copy to clipboard, or launch directly into Resume Screening.
   - Recommend suitable recruitment channels (**LinkedIn**, **Naukri**, **Indeed**, **Internshala**, **Wellfound**), explicitly distinguishing AI-generated recommendations from verified platform scope and clearly stating that jobs are **not** auto-published.

3. **Recruiter Analytics Dashboard (`dashboard.html`)**
   - Real-time KPIs queried from SQLite: Total Resumes Uploaded, Resumes Analysed, Shortlisted Candidates, Average Matching Score, and Candidates Needing Manual Review.
   - Interactive **Chart.js** Candidate Ranking bar chart and Skills Distribution doughnut chart, plus Recent Screening Activity and Recent Job Descriptions.

4. **Candidate Management (`candidates.html`)**
   - Search by name, ID (`HG-0001`), skill, or role; filter by status or matching score; sort by score, upload recency, or name.
   - Inspect full candidate details, shortlist/reject/flag for manual review, add persisted recruiter notes, and permanently delete candidate records along with their uploaded resume files.

---

## Security, Privacy & Fairness Controls

- **API Key Protection:** `GEMINI_API_KEY` is loaded exclusively on the backend from `HireGenius-AI/.env`, never exposed to frontend JavaScript, never logged, and `.env` is excluded in `.gitignore`.
- **File Upload Validation:** Enforces `.pdf` / `.docx` extensions, file size limits (`MAX_UPLOAD_SIZE_MB`), magic-byte signatures (`%PDF` / `PK\x03\x04`), and randomized UUID filenames in `uploads/`.
- **PII Masking & Anti-Bias:** Emails, phone numbers, IDs, and demographic/protected attributes are redacted before Gemini sees resume text. Prompts instruct Gemini to evaluate strictly on documented, job-related qualifications and never use gender, religion, caste, age, disability, or photographs.
- **Prompt Injection Defense:** Untrusted resume content is sanitized and wrapped inside `<UNTRUSTED_RESUME_CONTENT>` delimiters; prompt-injection phrasing triggers automatic `needs_manual_review = true`.
- **No Fabricated Results:** If `GEMINI_API_KEY` is missing or an API call fails, the backend returns a clear HTTP error and the UI displays an informative error banner without mocking AI outputs.

---

## Project Structure

```text
HireGenius-AI/
├── backend/
│   ├── ai_client.py             # Google Gen AI SDK wrapper & error sanitization
│   ├── candidate_matcher.py     # Structured Gemini candidate evaluation & scoring
│   ├── database.py              # SQLite initialization & serialization helpers
│   ├── jd_analyzer.py           # Job Description parsing & extraction
│   ├── job_generator.py         # AI Job Description generation
│   ├── main.py                  # FastAPI application, endpoints & static serving
│   ├── platform_recommender.py  # Channel recommendation engine
│   ├── requirements.txt         # Python dependencies
│   └── resume_parser.py         # PDF/DOCX extraction, validation & PII masking
├── frontend/
│   ├── index.html               # Command Center overview
│   ├── dashboard.html           # Recruiter analytics dashboard
│   ├── screening.html           # Batch resume screening workspace
│   ├── candidates.html          # Candidate pipeline & notes management
│   ├── job-generator.html       # AI JD generator & platform advisor
│   ├── css/style.css            # Enterprise dark-navy glassmorphism UI
│   └── js/
│       ├── common.js            # Shared API client, toasts, health indicator
│       ├── dashboard.js
│       ├── screening.js
│       ├── candidates.js
│       └── job-generator.js
├── sample_data/
│   ├── Aarav_Mehta_Senior_Python_AI.pdf
│   ├── Priya_Nair_Backend_Developer.docx
│   ├── Rohan_Verma_Frontend_Intern.pdf
│   └── sample_job_description.txt
├── uploads/
├── .env.example
├── .gitignore
└── README.md
```

---

## Setup & Installation

### 1. Navigate to the project folder and install dependencies

```bash
cd HireGenius-AI
pip install -r backend/requirements.txt
```

### 2. Configure environment variables

Copy `.env.example` to `.env` inside `HireGenius-AI/`:

```bash
cp .env.example .env
```

Edit `HireGenius-AI/.env` and set your Google Gemini API key:

```env
GEMINI_API_KEY=your_actual_google_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
```

### 3. Initialize the Database

SQLite tables (`candidates`, `job_descriptions`, `screening_results`, `recruiter_notes`, `screening_batches`) are initialized automatically on backend startup, or you can initialize manually:

```bash
cd backend
python -c "from database import init_db; init_db(); print('SQLite initialized')"
```

---

## Running the Application

### Option A: Run Unified Backend + Frontend via FastAPI (Recommended)

From `HireGenius-AI/backend`:

```bash
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Open in your browser:
- Overview: `http://127.0.0.1:8000/`
- Recruiter Dashboard: `http://127.0.0.1:8000/dashboard.html`
- AI Resume Screening: `http://127.0.0.1:8000/screening.html`
- Candidate Management: `http://127.0.0.1:8000/candidates.html`
- Job Generator & Channels: `http://127.0.0.1:8000/job-generator.html`
- Interactive API Docs: `http://127.0.0.1:8000/docs`

### Option B: Run Frontend Separately (Optional)

If you prefer serving `frontend/` on a separate static port (e.g., port `5500`), CORS is preconfigured for `http://127.0.0.1:5500` and `http://localhost:5500`, and `frontend/js/common.js` automatically targets `http://127.0.0.1:8000`:

```bash
cd HireGenius-AI/frontend
python -m http.server 5500
```

---

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Backend, SQLite, storage, and Gemini key status |
| `GET` | `/api/dashboard/stats` | Real-time KPIs, charts, recent activity, recent jobs |
| `POST` | `/api/resumes/upload` | Batch upload & validate PDF/DOCX resumes |
| `POST` | `/api/screening/analyze` | Analyze & rank resumes against JD via Gemini |
| `GET` | `/api/candidates` | Search, filter, and sort candidates |
| `GET` | `/api/candidates/{candidate_id}` | Full candidate profile, AI analysis, and notes |
| `PUT` | `/api/candidates/{candidate_id}/status` | Update status (`Shortlisted`, `Rejected`, `Manual Review`, etc.) |
| `POST` | `/api/candidates/{candidate_id}/notes` | Add a recruiter evaluation note |
| `DELETE` | `/api/candidates/{candidate_id}` | Permanently delete candidate & uploaded resume file |
| `GET` | `/api/jobs` | List saved and generated job descriptions |
| `POST` | `/api/jobs/generate` | Generate a structured JD via Gemini |
| `PUT` | `/api/jobs/{job_id}` | Save recruiter edits to a JD |
| `POST` | `/api/jobs/recommend-platforms` | Recommend hiring platforms for a JD |

---

## End-to-End Test Demo

Sample files are included in `HireGenius-AI/sample_data/`:
- `Aarav_Mehta_Senior_Python_AI.pdf`
- `Priya_Nair_Backend_Developer.docx`
- `Rohan_Verma_Frontend_Intern.pdf`
- `sample_job_description.txt`

You can upload all three resumes on `screening.html`, paste the contents of `sample_job_description.txt`, and run Gemini AI screening to verify ranking, PII masking, explainable score breakdowns, and interview question generation.

---

## Deploying to Render (Public HTTPS URL)

HireGenius AI includes a ready-to-use `render.yaml` Blueprint for deploying both the FastAPI backend and frontend together on Render.

### 1. Push `HireGenius-AI/` to GitHub

From inside `HireGenius-AI/`:

```bash
git status   # verify .env and hiregenius.db are NOT staged
git remote add origin https://github.com/<your-username>/hiregenius-ai.git
git push -u origin main
```

### 2. Deploy on Render

1. Sign in to [Render](https://dashboard.render.com/) and click **New +** -> **Web Service** (or **Blueprint**).
2. Connect your GitHub repository (`hiregenius-ai`).
3. Configure (or auto-load from `render.yaml`):
   - **Name:** `hiregenius-ai`
   - **Runtime:** `Python`
   - **Build Command:** `pip install -r backend/requirements.txt`
   - **Start Command:** `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/api/health`
4. Add Environment Variables in Render:
   - `GEMINI_API_KEY` = your Google Gemini API key
   - `GEMINI_MODEL` = `gemini-3.5-flash-lite`
   - `PYTHON_VERSION` = `3.12.8`
5. Click **Deploy Web Service**.

### 3. Production Storage Note

- On **Render Free Tier**, the container filesystem is ephemeral — SQLite (`hiregenius.db`) and uploaded resumes (`uploads/`) reset on redeploy or inactivity spin-down. `/api/health` reports `"storage_mode": "ephemeral"` transparently.
- For **persistent production storage** across restarts and redeploys, upgrade to a **paid Render Web Service plan**, attach a Render Persistent Disk mounted at `/var/data`, and set `DATA_DIR=/var/data` in Render Environment Variables.

