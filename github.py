import os
import re
import base64
import httpx
from typing import Optional

GITHUB_API = "https://api.github.com"

SKIP_DIRS = {
    "node_modules", ".git", "dist", "build", "__pycache__",
    ".venv", "vendor", "target", ".gradle", "bin", "obj",
    ".egg-info"
}

SKIP_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".svg", ".ico", ".woff", ".woff2",
    ".ttf", ".pdf", ".class", ".jar", ".dll", ".exe", ".pyc",
    ".min.js", ".min.css"
}

SKIP_FILENAMES = {
    "package-lock.json", "yarn.lock", "poetry.lock",
    "uv.lock", "go.sum", "Pipfile.lock"
}


def parse_github_url(url: str) -> tuple[str, str]:
    """Extract owner and repo from a GitHub URL."""
    url = url.rstrip("/").removesuffix(".git")
    match = re.search(r"github\.com/([^/]+)/([^/]+)", url)
    if not match:
        raise ValueError(f"Invalid GitHub URL: {url}")
    return match.group(1), match.group(2)


def get_headers() -> dict:
    token = os.getenv("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class GitHubClient:
    def __init__(self):
        self.headers = get_headers()

    def get_default_branch(self, owner: str, repo: str) -> str:
        """Fetch repo metadata to get the default branch."""
        url = f"{GITHUB_API}/repos/{owner}/{repo}"
        response = httpx.get(url, headers=self.headers)

        if response.status_code == 404:
            raise ValueError(f"Repository {owner}/{repo} not found or is private")
        if response.status_code != 200:
            raise RuntimeError(f"GitHub API error: {response.status_code}")

        return response.json()["default_branch"]

    def get_tree(self, owner: str, repo: str, branch: str) -> tuple[str, list[dict]]:
        """Fetch full tree, return structure string and filtered file list."""
        url = f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/{branch}"
        response = httpx.get(url, headers=self.headers, params={"recursive": "1"})

        if response.status_code != 200:
            raise RuntimeError(f"Failed to fetch tree: {response.status_code}")

        tree = response.json().get("tree", [])

        structure = self._build_structure(tree)
        filtered = [
            item for item in tree
            if item["type"] == "blob" and self._should_include(item)
        ]

        return structure, filtered

    def fetch_file(self, owner: str, repo: str, path: str, max_chars: int) -> Optional[str]:
        """Fetch raw content of a single file, truncated to max_chars."""
        url = f"{GITHUB_API}/repos/{owner}/{repo}/contents/{path}"
        response = httpx.get(url, headers=self.headers)

        if response.status_code != 200:
            return None

        data = response.json()
        if data.get("encoding") == "base64":
            try:
                content = base64.b64decode(data["content"]).decode("utf-8")
                if len(content) > max_chars:
                    return content[:max_chars] + "\n... [truncated]"
                return content
            except UnicodeDecodeError:
                return None  # Binary file that slipped through extension filter

        return None

    def _build_structure(self, tree: list[dict]) -> str:
        """Build a readable directory tree string from the raw GitHub tree."""
        lines = []
        for item in tree:
            path = item["path"]
            parts = path.split("/")

            # Skip internals of skip dirs but keep the dir itself
            if any(part in SKIP_DIRS for part in parts):
                continue

            depth = len(parts) - 1
            indent = "    " * depth
            name = parts[-1]

            if item["type"] == "tree":
                lines.append(f"{indent}{name}/")
            else:
                lines.append(f"{indent}{name}")

        return "\n".join(lines)

    def _should_include(self, item: dict) -> bool:
        """Filter tree items based on skip rules."""
        path = item["path"]
        parts = path.split("/")
        filename = parts[-1]
        ext = os.path.splitext(filename)[1].lower()

        # Skip if any parent directory is in skip list
        if any(part in SKIP_DIRS for part in parts[:-1]):
            return False

        # Skip by filename
        if filename in SKIP_FILENAMES:
            return False

        # Skip by extension
        if ext in SKIP_EXTENSIONS:
            return False

        return True
