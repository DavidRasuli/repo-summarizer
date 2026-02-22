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

**meta-llama/Llama-3.3-70B-Instruct** via Nebius Token Factory.

Several models were available on the platform — smaller ones like `Meta-Llama-3.1-8B-Instruct` and `Gemma-2-2b-it` are cheaper and faster, while `Llama-3.3-70B-Instruct` sits at the top of the available options in terms of capability.

For this task, model quality matters more than latency or cost. The service needs to synthesize multiple files, reason about project structure, infer technologies from indirect signals (e.g. a `go.mod` file or a `Dockerfile`), and produce structured JSON output reliably. Smaller models tend to struggle with all three simultaneously — they either miss nuances, produce inconsistent JSON, or hallucinate technologies.

`Llama-3.3-70B-Instruct` was chosen because it offers the best instruction-following and structured output quality among the available models, at a price ($0.25/1M input tokens) that is still very reasonable for this use case.

---

## Project Structure

This project intentionally uses a **flat file structure** rather than a full FastAPI application layout (routers, schemas, services, etc.).

A typical production FastAPI project might look like:
```
app/
  routers/
  schemas/
  services/
  dependencies.py
main.py
```

For this task, that structure would be over-engineering. The service has exactly one endpoint, one external dependency (GitHub), and one LLM call. Splitting that across routers and service layers would add indirection without adding clarity.

Instead, each file has a single, clearly named responsibility:

| File | Responsibility |
|------|----------------|
| `main.py` | FastAPI app, endpoint definition, request/response flow |
| `github.py` | GitHub API interaction — tree fetching and file retrieval |
| `processor.py` | File prioritization and BFS budget selection logic |
| `llm.py` | Nebius API call and prompt construction |

This makes the code easy to read top-to-bottom and straightforward for a reviewer to follow, which is the right tradeoff for a project of this scope.

---

## Logging

The service logs the full processing pipeline to stdout on every request, making it easy to understand and debug what happened during each summarization.

**What gets logged:**

Each request starts with a header line identifying the repository being processed. The prioritization phase then logs every file that was assigned a tier, grouped by tier, showing its depth in the directory tree and its size in bytes. This makes it immediately visible which files the algorithm considered important and why.

The budget selection phase logs each file that was accepted, showing how many characters were allocated vs the file's actual size — including a `[TRUNCATED]` marker when a file was too large to include in full. Files that were skipped are logged at the end with the reason (total budget exhausted, depth budget exhausted, etc.).

Finally, a budget summary shows total files selected vs skipped, and total characters used out of the 80,000 character budget.

**Example output:**
```
17:52:01 [__main__] === New Request: https://github.com/psf/requests ===
17:52:02 [processor] === File Prioritization ===
17:52:02 [processor]   Total files after filtering: 42
17:52:02 [processor]   Total files assigned a tier: 18
17:52:02 [processor]   TIER_1 (cross-language): 2 files
17:52:02 [processor]     [0] README.md (6200 bytes)
17:52:02 [processor]     [0] Makefile (1100 bytes)
17:52:02 [processor]   TIER_2 (manifests): 1 files
17:52:02 [processor]     [0] pyproject.toml (3400 bytes)
17:52:02 [processor]   Depth 0 budget initialized: 80,000 chars
17:52:02 [processor]   ✓ README.md — 6200/6200 chars
17:52:02 [processor]   ✓ pyproject.toml — 3400/3400 chars
17:52:02 [processor] === Budget Summary ===
17:52:02 [processor]   Files selected: 8
17:52:02 [processor]   Files skipped:  10
17:52:02 [processor]   Total chars used: 42,300 / 80,000
```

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