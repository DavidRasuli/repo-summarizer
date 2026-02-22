# Repo Summarizer

A FastAPI service that takes a GitHub repository URL and returns a human-readable summary of the project: what it does, what technologies are used, and how it's structured.

---

## Setup & Run

### Prerequisites
- Python 3.10+
- [uv](https://docs.astral.sh/uv/getting-started/installation/) package manager

### 1. Clone the repository
```bash
git clone <your-repo-url>
cd repo-summarizer
```

### 2. Install dependencies
```bash
uv sync
```

### 3. Configure environment variables
```bash
cp .env.example .env
```

Edit `.env` and set your Nebius API key:
```
NEBIUS_API_KEY=your_key_here
```

Optionally, add a GitHub token to avoid rate limiting (60 req/hour unauthenticated vs 5000 with token):
```
GITHUB_TOKEN=your_github_token_here
```

### 4. Start the server
```bash
uv run uvicorn main:app --reload
```

The server will be available at `http://localhost:8000`.

---

## Usage

```bash
curl -X POST http://localhost:8000/summarize \
  -H "Content-Type: application/json" \
  -d '{"github_url": "https://github.com/psf/requests"}'
```

### Response format
```json
{
  "summary": "Requests is a popular Python library for making HTTP requests...",
  "technologies": ["Python", "urllib3", "certifi"],
  "structure": "The project follows a standard Python package layout with the main source code in src/requests/..."
}
```

### Error response format
```json
{
  "status": "error",
  "message": "Description of what went wrong"
}
```

---

## Model Choice

**meta-llama/Meta-Llama-3.1-70B-Instruct** via Nebius Token Factory.

Chosen for its strong instruction-following capabilities and reliable structured JSON output, while remaining cost-effective for this use case. The 70B parameter size provides sufficient reasoning ability to synthesize repository information accurately without the latency and cost of larger models.

---

## Repository Processing Approach

### What we include
The service builds a two-part payload for the LLM:

**1. Full directory structure** — the complete file tree (paths only, no content) of the entire repository, giving the LLM a map of the project even for files whose contents aren't fetched.

**2. Selected file contents** — prioritized by role and proximity to the project root, within a character budget.

### File prioritization (4 tiers)
| Tier | Files |
|------|-------|
| 1 — Highest | `README`, `Dockerfile`, `docker-compose.yml`, `Makefile`, GitHub Actions workflows, Kubernetes/Helm manifests |
| 2 | Language manifests: `pyproject.toml`, `package.json`, `go.mod`, `pom.xml`, `*.csproj`, etc. |
| 3 | Entry points: `main.py`, `app.py`, `index.ts`, `main.go`, `Program.cs`, etc. |
| 4 | Other source files in supported languages |

### Context management (BFS + shrinking budget)
Files are selected using a BFS traversal ordered by tier then depth, with a shrinking character budget per directory level:

- Root level (depth 0) gets the largest budget
- Each deeper level gets `50%` of the parent level's budget
- Files that exceed their allowed budget are **truncated** with a `[truncated]` marker, so the LLM knows it's seeing a partial file

This ensures root-level, project-wide files are always read in full, while deeply nested files get progressively less budget — reflecting their diminishing importance to the overall project summary.

### What we skip
- **Directories:** `node_modules`, `.git`, `dist`, `build`, `__pycache__`, `.venv`, `vendor`, `target`, `bin`, `obj`
- **Lock files:** `package-lock.json`, `yarn.lock`, `poetry.lock`, `uv.lock`, `go.sum`
- **Binary/asset extensions:** images, fonts, compiled binaries, minified files

### Supported languages
Python, JavaScript/TypeScript, Go, Java, C#

---

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `NEBIUS_API_KEY` | Yes | Your Nebius Token Factory API key |
| `GITHUB_TOKEN` | No | GitHub personal access token (increases rate limit from 60 to 5000 req/hour) |
