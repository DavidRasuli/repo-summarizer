import os
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Total character budget for file contents (~20k tokens)
TOTAL_BUDGET = 80_000

# Budget shrinks by this factor per directory depth level
DEPTH_DECAY = 0.5

# Priority tiers
TIER_1 = 1  # Cross-language high signal
TIER_2 = 2  # Language manifests
TIER_3 = 3  # Entry points
TIER_4 = 4  # Source files

CROSS_LANGUAGE_MANIFESTS = {
    "readme.md", "readme.rst", "readme.txt", "readme",
    "dockerfile", "docker-compose.yml", "docker-compose.yaml",
    "makefile", ".env.example"
}

K8S_PATH_PATTERNS = {
    "k8s", "kubernetes", "helm", "deploy", "manifests", "charts"
}

K8S_FILENAMES = {
    "deployment.yaml", "deployment.yml",
    "service.yaml", "service.yml",
    "ingress.yaml", "ingress.yml",
    "values.yaml", "values.yml",
    "chart.yaml", "chart.yml"
}

LANGUAGE_MANIFESTS = {
    # Python
    "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt",
    "requirements-dev.txt", "requirements-prod.txt",
    # JS/TS
    "package.json", "tsconfig.json", ".nvmrc",
    # Go
    "go.mod",
    # Java
    "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle",
    # C#
    "nuget.config", "global.json"
}

LANGUAGE_ENTRY_POINTS = {
    # Python
    "main.py", "app.py", "wsgi.py", "asgi.py",
    # JS/TS
    "index.js", "index.ts", "app.js", "server.js", "main.js", "main.ts",
    # Go
    "main.go",
    # Java
    "main.java",
    # C#
    "program.cs", "startup.cs"
}

GITHUB_ACTIONS_DIR = ".github/workflows"

SOURCE_EXTENSIONS = {".py", ".js", ".ts", ".go", ".java", ".cs"}


@dataclass
class PrioritizedFile:
    path: str
    depth: int
    tier: int
    size: int           # original size from GitHub API
    allowed: int = 0    # how many characters we'll actually read


def prioritize_files(filtered_tree: list[dict]) -> list[PrioritizedFile]:
    """Assign tier and depth to each file, return sorted priority list."""
    prioritized = []

    for item in filtered_tree:
        path = item["path"]
        parts = path.split("/")
        filename = parts[-1].lower()
        depth = len(parts) - 1
        size = item.get("size", 0)

        tier = _assign_tier(path, filename, parts)
        if tier is not None:
            prioritized.append(PrioritizedFile(
                path=path,
                depth=depth,
                tier=tier,
                size=size
            ))

    # Sort by tier first, then depth (BFS style within each tier)
    prioritized = sorted(prioritized, key=lambda f: (f.tier, f.depth))

    logger.info("=== File Prioritization ===")
    logger.info(f"Total files after filtering: {len(filtered_tree)}")
    logger.info(f"Total files assigned a tier: {len(prioritized)}")
    tier_names = {1: "TIER_1 (cross-language)", 2: "TIER_2 (manifests)", 3: "TIER_3 (entry points)", 4: "TIER_4 (source files)"}
    for tier_num, tier_label in tier_names.items():
        files_in_tier = [f for f in prioritized if f.tier == tier_num]
        if files_in_tier:
            logger.info(f"  {tier_label}: {len(files_in_tier)} files")
            for f in files_in_tier:
                logger.info(f"    [{f.depth}] {f.path} ({f.size} bytes)")

    return prioritized


def _assign_tier(path: str, filename: str, parts: list[str]) -> int | None:
    """Assign a priority tier to a file. Returns None to skip entirely."""
    # Cross-language manifests
    if filename in CROSS_LANGUAGE_MANIFESTS:
        return TIER_1

    # GitHub Actions workflows
    if path.startswith(GITHUB_ACTIONS_DIR):
        return TIER_1

    # K8s/Helm files - path-aware
    if _is_k8s_file(path, filename, parts):
        return TIER_1

    # C# project files by extension
    if filename.endswith(".csproj") or filename.endswith(".sln"):
        return TIER_2

    # Language manifests
    if filename in LANGUAGE_MANIFESTS:
        return TIER_2

    # Entry points
    if filename in LANGUAGE_ENTRY_POINTS:
        return TIER_3

    # Remaining source files
    ext = os.path.splitext(filename)[1].lower()
    if ext in SOURCE_EXTENSIONS:
        return TIER_4

    return None  # skip everything else


def _is_k8s_file(path: str, filename: str, parts: list[str]) -> bool:
    """Check if a yaml file is k8s/helm related."""
    if not (filename.endswith(".yaml") or filename.endswith(".yml")):
        return False
    if filename in K8S_FILENAMES:
        return True
    return any(part.lower() in K8S_PATH_PATTERNS for part in parts[:-1])


def select_files_within_budget(
    prioritized: list[PrioritizedFile],
) -> list[PrioritizedFile]:
    """
    Walk prioritized files BFS-style, applying shrinking budget per depth.
    Returns selected files with their allowed character count populated.
    """
    depth_budgets: dict[int, float] = {}
    total_used = 0
    selected = []
    skipped = []

    for file in prioritized:
        if total_used >= TOTAL_BUDGET:
            skipped.append((file.path, "total budget exhausted"))
            continue

        depth = file.depth

        if depth not in depth_budgets:
            budget = TOTAL_BUDGET * (DEPTH_DECAY ** depth)
            depth_budgets[depth] = budget
            logger.info(f"  Depth {depth} budget initialized: {budget:,.0f} chars")

        if depth_budgets[depth] <= 0:
            skipped.append((file.path, f"depth {depth} budget exhausted"))
            continue

        allowed = int(min(file.size, depth_budgets[depth], TOTAL_BUDGET - total_used))

        if allowed <= 0:
            skipped.append((file.path, "zero allowed chars"))
            continue

        depth_budgets[depth] -= allowed
        total_used += allowed

        file.allowed = allowed
        selected.append(file)

        truncated = " [TRUNCATED]" if allowed < file.size else ""
        logger.info(f"  ✓ {file.path} — {allowed}/{file.size} chars{truncated}")

    logger.info("=== Budget Summary ===")
    logger.info(f"  Files selected: {len(selected)}")
    logger.info(f"  Files skipped:  {len(skipped)}")
    logger.info(f"  Total chars used: {total_used:,} / {TOTAL_BUDGET:,}")
    if skipped:
        logger.info("  Skipped files:")
        for path, reason in skipped:
            logger.info(f"    ✗ {path} ({reason})")

    return selected