from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from dotenv import load_dotenv
import logging

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(message)s",
    datefmt="%H:%M:%S"
)

from github import GitHubClient, parse_github_url
from processor import prioritize_files, select_files_within_budget
from llm import call_llm

app = FastAPI()
client = GitHubClient()
logger = logging.getLogger(__name__)


class SummarizeRequest(BaseModel):
    github_url: str


@app.post("/summarize")
def summarize(request: SummarizeRequest):
    logger.info(f"=== New Request: {request.github_url} ===")
    # 1. Parse URL
    try:
        owner, repo = parse_github_url(request.github_url)
    except ValueError as e:
        return error_response(400, str(e))

    # 2. Fetch repo metadata
    try:
        branch = client.get_default_branch(owner, repo)
    except ValueError as e:
        return error_response(404, str(e))
    except RuntimeError as e:
        return error_response(502, str(e))

    # 3. Fetch tree
    try:
        structure, filtered_tree = client.get_tree(owner, repo, branch)
    except RuntimeError as e:
        return error_response(502, str(e))

    if not filtered_tree:
        return error_response(422, "Repository appears to be empty or contains no readable files")

    # 4. Prioritize and select files within budget
    prioritized = prioritize_files(filtered_tree)
    selected = select_files_within_budget(prioritized)

    # 5. Fetch file contents
    files = {}
    for file in selected:
        content = client.fetch_file(owner, repo, file.path, file.allowed)
        if content:
            files[file.path] = content

    if not files:
        return error_response(422, "Could not retrieve any file contents from the repository")

    # 6. Call LLM
    try:
        result = call_llm(structure, files)
    except RuntimeError as e:
        return error_response(502, str(e))

    # 7. Return response
    return {
        "summary": result.get("summary", ""),
        "technologies": result.get("technologies", []),
        "structure": result.get("structure", "")
    }


def error_response(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"status": "error", "message": message}
    )