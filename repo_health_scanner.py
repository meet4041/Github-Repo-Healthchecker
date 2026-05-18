import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


MAX_TEXT_BYTES = 1_000_000
LARGE_FILE_BYTES = 5 * 1024 * 1024
SKIP_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    ".next",
    ".venv",
    "venv",
    "coverage",
}
TEXT_EXTENSIONS = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".hpp",
    ".go",
    ".rs",
    ".php",
    ".rb",
    ".swift",
    ".kt",
    ".kts",
    ".m",
    ".mm",
    ".cs",
    ".scala",
    ".sh",
    ".zsh",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".ini",
    ".env",
    ".txt",
    ".md",
    ".html",
    ".css",
    ".scss",
    ".sql",
    ".xml",
}
DEPENDENCY_FILES = (
    "requirements.txt",
    "pyproject.toml",
    "Pipfile",
    "setup.py",
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "composer.json",
)
SECRET_PATTERNS = {
    "AWS Access Key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub Token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    "Google API Key": re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"),
    "Stripe Secret": re.compile(r"\bsk_(live|test)_[0-9A-Za-z]{16,}\b"),
    "Private Key Block": re.compile(r"-----BEGIN (RSA|DSA|EC|OPENSSH|PGP) PRIVATE KEY-----"),
    "Slack Token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    "Generic API Key": re.compile(
        r"(?i)\b(api[_-]?key|secret|token|password)\b\s*[:=]\s*['\"][A-Za-z0-9_\-\/+=]{16,}['\"]"
    ),
}


@dataclass
class RepoContext:
    input_value: str
    repo_path: Path
    repo_name: str
    cleanup_dir: str = ""


class CliStyle:
    reset = "\033[0m"
    bold = "\033[1m"
    dim = "\033[2m"
    cyan = "\033[96m"
    blue = "\033[94m"
    green = "\033[92m"
    yellow = "\033[93m"
    red = "\033[91m"
    white = "\033[97m"


def supports_color() -> bool:
    return os.getenv("TERM") not in (None, "dumb") and os.getenv("NO_COLOR") is None


USE_COLOR = supports_color()


def colorize(text: str, *styles: str) -> str:
    if not USE_COLOR or not styles:
        return text
    return "".join(styles) + text + CliStyle.reset


def terminal_width() -> int:
    return max(72, min(100, shutil.get_terminal_size((88, 20)).columns))


def rule(char: str = "─") -> str:
    return char * terminal_width()


def pad_line(text: str, width: int) -> str:
    visible = len(text)
    return text + (" " * max(0, width - visible))


def status_icon(ok: bool) -> str:
    return colorize("OK", CliStyle.green, CliStyle.bold) if ok else colorize("MISS", CliStyle.red, CliStyle.bold)


def score_badge(score: int) -> str:
    if score >= 85:
        tone = CliStyle.green
    elif score >= 70:
        tone = CliStyle.yellow
    elif score >= 50:
        tone = CliStyle.blue
    else:
        tone = CliStyle.red
    return colorize(f" {score}/100 ", CliStyle.bold, tone)


def print_banner() -> None:
    width = terminal_width()
    title = " Repo Health Scanner "
    print()
    print(colorize("╭" + ("─" * (width - 2)) + "╮", CliStyle.cyan))
    print(colorize("│", CliStyle.cyan) + colorize(title.center(width - 2), CliStyle.bold, CliStyle.white) + colorize("│", CliStyle.cyan))
    print(colorize("├" + ("─" * (width - 2)) + "┤", CliStyle.cyan))
    subtitle = "Scan a GitHub repository URL or a local project path"
    print(colorize("│", CliStyle.cyan) + colorize(pad_line(subtitle, width - 2), CliStyle.dim) + colorize("│", CliStyle.cyan))
    print(colorize("╰" + ("─" * (width - 2)) + "╯", CliStyle.cyan))


def print_section(title: str) -> None:
    print()
    print(colorize(title.upper(), CliStyle.bold, CliStyle.white))
    print(colorize(rule(), CliStyle.dim))


def print_kv(label: str, value: str) -> None:
    print(f"{colorize(label + ':', CliStyle.bold, CliStyle.cyan)} {value}")


def print_list(items: List[str], tone: str) -> None:
    for item in items:
        print(f"{colorize('•', tone, CliStyle.bold)} {item}")


def prompt_repo_input() -> str:
    print_banner()
    print()
    print(colorize("Enter a GitHub repo URL or local folder path", CliStyle.dim))
    return input(colorize("repo> ", CliStyle.bold, CliStyle.cyan)).strip()


def is_github_url(value: str) -> bool:
    return value.startswith("https://github.com/") or value.startswith("git@github.com:")


def normalize_repo_name(value: str) -> str:
    name = value.rstrip("/").split("/")[-1]
    if name.endswith(".git"):
        name = name[:-4]
    return slugify(name or "repository")


def prepare_repo(source: str) -> RepoContext:
    if is_github_url(source):
        print(colorize("\nCloning repository...", CliStyle.dim, CliStyle.cyan))
        temp_dir = tempfile.mkdtemp(prefix="repo-health-")
        repo_name = normalize_repo_name(source)
        target_dir = Path(temp_dir) / repo_name
        subprocess.run(
            ["git", "clone", "--depth", "1", source, str(target_dir)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        return RepoContext(source, target_dir, repo_name, temp_dir)

    repo_path = Path(source).expanduser().resolve()
    if not repo_path.exists() or not repo_path.is_dir():
        raise FileNotFoundError(f"Path not found: {repo_path}")
    return RepoContext(source, repo_path, repo_path.name)


def collect_files(repo_path: Path) -> List[Path]:
    files: List[Path] = []
    for root, dirs, filenames in os.walk(repo_path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for filename in filenames:
            files.append(Path(root) / filename)
    return files


def is_text_file(path: Path) -> bool:
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return True
    try:
        with path.open("rb") as file:
            chunk = file.read(2048)
        return b"\x00" not in chunk
    except OSError:
        return False


def read_text_safe(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def rel_path(path: Path, base: Path) -> str:
    return str(path.relative_to(base))


def find_first_matching(base: Path, names: Tuple[str, ...]) -> bool:
    available = {item.name.lower() for item in base.iterdir()}
    return any(name.lower() in available for name in names)


def run_git(repo_path: Path, args: List[str]) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), *args],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def load_gitignore_patterns(repo_path: Path) -> List[str]:
    gitignore = repo_path / ".gitignore"
    if not gitignore.exists():
        return []

    patterns = []
    for line in gitignore.read_text(encoding="utf-8", errors="ignore").splitlines():
        entry = line.strip()
        if entry and not entry.startswith("#"):
            patterns.append(entry.lower())
    return patterns


def is_source_file(path: Path) -> bool:
    return path.suffix.lower() in {
        ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".php",
        ".rb", ".swift", ".kt", ".kts", ".c", ".cpp", ".cs", ".scala"
    }


def is_test_file(path: Path) -> bool:
    value = str(path).lower()
    name = path.name.lower()
    return (
        "/tests/" in value
        or "/test/" in value
        or "__tests__" in value
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith(".test.js")
        or name.endswith(".test.ts")
        or name.endswith(".spec.js")
        or name.endswith(".spec.ts")
    )


def build_score_breakdown(
    has_readme: bool,
    has_gitignore: bool,
    has_dependencies: bool,
    has_license: bool,
    has_env_example: bool,
    has_tests: bool,
    largest_files: List[Dict],
    todo_hits: List[Dict],
    secret_hits: List[Dict],
) -> List[Dict]:
    structure_penalty = 0
    security_penalty = 0
    maintainability_penalty = 0
    size_penalty = 0

    if not has_readme:
        structure_penalty += 15
    if not has_gitignore:
        structure_penalty += 10
    if not has_dependencies:
        structure_penalty += 10
    if not has_license:
        structure_penalty += 8
    if not has_env_example:
        security_penalty += 5
    if not has_tests:
        maintainability_penalty += 10
    if largest_files:
        size_penalty += min(12, len(largest_files) * 4)
    if todo_hits:
        maintainability_penalty += min(10, len(todo_hits))
    if secret_hits:
        security_penalty += min(25, 15 + (len(secret_hits) - 1) * 5)

    breakdown = [
        {"category": "Structure", "penalty": structure_penalty},
        {"category": "Security", "penalty": security_penalty},
        {"category": "Maintainability", "penalty": maintainability_penalty},
        {"category": "Size", "penalty": size_penalty},
    ]
    for item in breakdown:
        item["score"] = max(0, 100 - item["penalty"])
    return breakdown


def build_recommendations(
    missing: List[str],
    warnings: List[str],
    env_ignored: bool,
    build_artifacts_ignored: bool,
    lockfile_present: bool,
    source_count: int,
    test_count: int,
    secret_hits: List[Dict],
) -> List[str]:
    recommendations = []
    for item in missing:
        if item == "LICENSE":
            recommendations.append("Add a LICENSE file so usage and redistribution are clear.")
        elif item == ".env.example":
            recommendations.append("Add .env.example with safe placeholder values for local setup.")
        elif item == "Tests folder":
            recommendations.append("Create a tests folder and add at least a smoke test before sharing.")
        elif item == "README":
            recommendations.append("Add a README with setup, usage, and project purpose.")
        elif item == ".gitignore":
            recommendations.append("Add a .gitignore to keep generated and sensitive files out of version control.")
        elif item == "Dependency file":
            recommendations.append("Add a dependency manifest like requirements.txt or package.json.")

    if secret_hits:
        recommendations.append("Move detected secrets to environment variables and rotate any exposed keys.")
    if warnings:
        recommendations.append("Resolve or review TODO/FIXME comments before pushing publicly.")
    if not env_ignored:
        recommendations.append("Ignore .env files in .gitignore to reduce accidental secret commits.")
    if not build_artifacts_ignored:
        recommendations.append("Ignore build, dist, coverage, and cache outputs in .gitignore.")
    if source_count > 0 and test_count == 0:
        recommendations.append("Add tests to improve confidence before shipping or sharing the repo.")
    if source_count > 0 and 0 < test_count < max(1, source_count // 4):
        recommendations.append("Increase test coverage; the current source-to-test ratio is still low.")
    if not lockfile_present:
        recommendations.append("Commit the package lockfile if your stack uses one for reproducible installs.")

    return recommendations[:8]


def scan_repository(ctx: RepoContext) -> Dict:
    print(colorize("Scanning files and signals...", CliStyle.dim, CliStyle.cyan))
    files = collect_files(ctx.repo_path)
    total_bytes = 0
    largest_files = []
    todo_hits = []
    secret_hits = []
    ext_counter = Counter()
    todo_by_file = Counter()
    binary_file_count = 0
    source_count = 0
    test_count = 0

    for path in files:
        try:
            size = path.stat().st_size
        except OSError:
            continue

        total_bytes += size
        ext_counter[path.suffix.lower() or "[no-ext]"] += 1
        if is_source_file(path):
            source_count += 1
        if is_test_file(path):
            test_count += 1

        if size >= LARGE_FILE_BYTES:
            largest_files.append(
                {
                    "path": rel_path(path, ctx.repo_path),
                    "size_bytes": size,
                    "size_mb": round(size / (1024 * 1024), 2),
                }
            )

        if not is_text_file(path):
            binary_file_count += 1
            continue

        text = read_text_safe(path)
        if not text:
            continue

        for line_number, line in enumerate(text.splitlines(), start=1):
            if "TODO" in line or "FIXME" in line:
                relative = rel_path(path, ctx.repo_path)
                todo_hits.append(
                    {
                        "path": relative,
                        "line": line_number,
                        "text": line.strip()[:120],
                    }
                )
                todo_by_file[relative] += 1
            for label, pattern in SECRET_PATTERNS.items():
                if pattern.search(line):
                    secret_hits.append(
                        {
                            "type": label,
                            "path": rel_path(path, ctx.repo_path),
                            "line": line_number,
                            "snippet": line.strip()[:120],
                        }
                    )

    has_readme = find_first_matching(ctx.repo_path, ("README", "README.md", "README.txt"))
    has_gitignore = (ctx.repo_path / ".gitignore").exists()
    has_dependencies = any((ctx.repo_path / name).exists() for name in DEPENDENCY_FILES)
    has_license = find_first_matching(ctx.repo_path, ("LICENSE", "LICENSE.md", "LICENSE.txt"))
    has_env_example = any((ctx.repo_path / name).exists() for name in (".env.example", ".env.sample"))
    has_tests = any((ctx.repo_path / name).exists() for name in ("tests", "test", "__tests__"))
    gitignore_patterns = load_gitignore_patterns(ctx.repo_path)
    env_ignored = any(pattern in {".env", ".env*", "*.env"} or ".env" in pattern for pattern in gitignore_patterns)
    build_artifacts_ignored = any(
        marker in pattern
        for pattern in gitignore_patterns
        for marker in ("build", "dist", "coverage", "__pycache__", ".next", "node_modules")
    )
    lockfile_present = any((ctx.repo_path / name).exists() for name in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock", "Cargo.lock"))

    checks = [
        ("README", has_readme),
        (".gitignore", has_gitignore),
        ("Dependency file", has_dependencies),
        ("LICENSE", has_license),
        (".env.example", has_env_example),
        ("Tests folder", has_tests),
    ]

    missing = [name for name, ok in checks if not ok]
    warnings = []
    if todo_hits:
        warnings.append(f"{len(todo_hits)} TODO/FIXME comments found")
    if largest_files:
        warnings.append(f"{len(largest_files)} file(s) exceed 5 MB")
    if secret_hits:
        warnings.append(f"{len(secret_hits)} possible secret(s) detected")
    if has_gitignore and not env_ignored:
        warnings.append(".env files may not be ignored")
    if has_gitignore and not build_artifacts_ignored:
        warnings.append("build/cache folders may not be ignored")

    score_breakdown = build_score_breakdown(
        has_readme,
        has_gitignore,
        has_dependencies,
        has_license,
        has_env_example,
        has_tests,
        largest_files,
        todo_hits,
        secret_hits,
    )
    score = 100 - sum(item["penalty"] for item in score_breakdown)
    score = max(0, min(100, score))

    top_extensions = [{"extension": ext, "count": count} for ext, count in ext_counter.most_common(8)]
    top_todo_files = [{"path": path, "count": count} for path, count in todo_by_file.most_common(5)]
    secret_summary = [{"type": kind, "count": count} for kind, count in Counter(item["type"] for item in secret_hits).most_common()]
    default_branch = run_git(ctx.repo_path, ["branch", "--show-current"]) or run_git(ctx.repo_path, ["rev-parse", "--abbrev-ref", "HEAD"])
    last_commit_date = run_git(ctx.repo_path, ["log", "-1", "--date=short", "--pretty=format:%cd"])
    commit_count = run_git(ctx.repo_path, ["rev-list", "--count", "HEAD"])
    recommendations = build_recommendations(
        missing,
        warnings,
        env_ignored,
        build_artifacts_ignored,
        lockfile_present,
        source_count,
        test_count,
        secret_hits,
    )

    return {
        "repo_name": ctx.repo_name,
        "source": ctx.input_value,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "score": score,
        "score_label": score_label(score),
        "summary": summary_text(score, missing, warnings),
        "checks": [{"name": name, "status": ok} for name, ok in checks],
        "missing": missing,
        "warnings": warnings,
        "recommendations": recommendations,
        "todo_hits": todo_hits[:25],
        "todo_count": len(todo_hits),
        "top_todo_files": top_todo_files,
        "secret_hits": secret_hits[:25],
        "secret_count": len(secret_hits),
        "secret_summary": secret_summary,
        "large_files": sorted(largest_files, key=lambda item: item["size_bytes"], reverse=True)[:15],
        "project_size": {
            "file_count": len(files),
            "binary_file_count": binary_file_count,
            "source_count": source_count,
            "test_count": test_count,
            "source_test_ratio": f"{source_count}:{test_count}" if test_count else f"{source_count}:0",
            "size_bytes": total_bytes,
            "size_mb": round(total_bytes / (1024 * 1024), 2),
        },
        "top_extensions": top_extensions,
        "git": {
            "default_branch": default_branch or "N/A",
            "last_commit_date": last_commit_date or "N/A",
            "commit_count": commit_count or "N/A",
        },
        "hygiene": {
            "env_ignored": env_ignored,
            "build_artifacts_ignored": build_artifacts_ignored,
            "lockfile_present": lockfile_present,
        },
        "score_breakdown": score_breakdown,
    }


def score_label(score: int) -> str:
    if score >= 85:
        return "Excellent"
    if score >= 70:
        return "Good"
    if score >= 50:
        return "Needs Work"
    return "High Risk"


def summary_text(score: int, missing: List[str], warnings: List[str]) -> str:
    if score >= 85:
        lead = "This repository is in strong shape."
    elif score >= 70:
        lead = "This repository is mostly healthy with a few cleanup areas."
    elif score >= 50:
        lead = "This repository should be cleaned up before sharing or pushing."
    else:
        lead = "This repository has important health issues that should be fixed first."

    tail = []
    if missing:
        tail.append(f"Missing: {', '.join(missing[:4])}")
    if warnings:
        tail.append(f"Warnings: {', '.join(warnings[:3])}")
    return " ".join([lead] + tail)


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "repo"


def score_color(score: int):
    if score >= 85:
        return colors.HexColor("#17803d")
    if score >= 70:
        return colors.HexColor("#d98f00")
    if score >= 50:
        return colors.HexColor("#d96b00")
    return colors.HexColor("#b42318")


def build_pdf(report: Dict, output_path: Path) -> None:
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=42,
        bottomMargin=36,
    )
    styles = get_styles()
    story = []

    story.extend(build_cover(report, styles))
    story.append(PageBreak())
    story.extend(build_body(report, styles))

    doc.build(story, onFirstPage=draw_page_frame, onLaterPages=draw_page_frame)


def get_styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "title",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=28,
            leading=34,
            textColor=colors.HexColor("#0f172a"),
            alignment=TA_LEFT,
        ),
        "subtitle": ParagraphStyle(
            "subtitle",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=11,
            leading=15,
            textColor=colors.HexColor("#475467"),
        ),
        "section": ParagraphStyle(
            "section",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=16,
            leading=20,
            textColor=colors.HexColor("#101828"),
            spaceAfter=8,
        ),
        "body": ParagraphStyle(
            "body",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#344054"),
        ),
        "small": ParagraphStyle(
            "small",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#667085"),
        ),
        "score": ParagraphStyle(
            "score",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=34,
            leading=38,
            textColor=colors.white,
            alignment=TA_CENTER,
        ),
        "score_label": ParagraphStyle(
            "score_label",
            parent=base["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=14,
            textColor=colors.white,
            alignment=TA_CENTER,
        ),
        "cell": ParagraphStyle(
            "cell",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#344054"),
        ),
    }


def build_cover(report: Dict, styles: Dict):
    score_fill = score_color(report["score"])
    score_box = Table(
        [[Paragraph(f'{report["score"]}/100', styles["score"])], [Paragraph(report["score_label"], styles["score_label"])]],
        colWidths=[2.3 * inch],
        rowHeights=[0.7 * inch, 0.35 * inch],
    )
    score_box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), score_fill),
                ("BOX", (0, 0), (-1, -1), 0, score_fill),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ("ROUNDEDCORNERS", [14, 14, 14, 14]),
            ]
        )
    )

    meta = Table(
        [
            ["Repository", report["repo_name"]],
            ["Source", report["source"]],
            ["Scanned At", report["scanned_at"]],
        ],
        colWidths=[1.1 * inch, 4.5 * inch],
    )
    meta.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#475467")),
                ("TEXTCOLOR", (1, 0), (1, -1), colors.HexColor("#101828")),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#d0d5dd")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )

    return [
        Spacer(1, 0.4 * inch),
        Paragraph("Repository Health Report", styles["title"]),
        Spacer(1, 0.12 * inch),
        Paragraph(report["summary"], styles["subtitle"]),
        Spacer(1, 0.32 * inch),
        score_box,
        Spacer(1, 0.3 * inch),
        meta,
    ]


def build_body(report: Dict, styles: Dict):
    story = [
        Paragraph("Checklist", styles["section"]),
        status_table(report["checks"], styles),
        Spacer(1, 0.18 * inch),
        Paragraph("Score Breakdown", styles["section"]),
        score_breakdown_table(report["score_breakdown"], styles),
        Spacer(1, 0.18 * inch),
        Paragraph("Repository Metadata", styles["section"]),
        metadata_table(report, styles),
        Spacer(1, 0.18 * inch),
        Paragraph("Project Metrics", styles["section"]),
        metrics_table(report, styles),
        Spacer(1, 0.18 * inch),
        Paragraph("Git Hygiene", styles["section"]),
        hygiene_table(report["hygiene"], styles),
        Spacer(1, 0.18 * inch),
        Paragraph("Missing Items", styles["section"]),
        bullet_table(report["missing"] or ["No required items missing."], styles, tint="#fff7ed"),
        Spacer(1, 0.18 * inch),
        Paragraph("Warnings", styles["section"]),
        bullet_table(report["warnings"] or ["No active warnings detected."], styles, tint="#fffbeb"),
        Spacer(1, 0.18 * inch),
        Paragraph("Recommended Next Steps", styles["section"]),
        bullet_table(report["recommendations"] or ["No immediate follow-up actions recommended."], styles, tint="#eff6ff"),
        Spacer(1, 0.18 * inch),
        Paragraph("Large Files", styles["section"]),
        large_files_table(report["large_files"], styles),
        Spacer(1, 0.18 * inch),
        Paragraph("Top TODO Files", styles["section"]),
        todo_summary_table(report["top_todo_files"], styles),
        Spacer(1, 0.18 * inch),
        Paragraph("TODO / FIXME", styles["section"]),
        findings_table(report["todo_hits"], ["File", "Line", "Snippet"], styles, empty_text="No TODO or FIXME comments found."),
        Spacer(1, 0.18 * inch),
        Paragraph("Secret Summary", styles["section"]),
        secret_summary_table(report["secret_summary"], styles),
        Spacer(1, 0.18 * inch),
        Paragraph("Possible Secrets", styles["section"]),
        findings_table(report["secret_hits"], ["Type", "File", "Line", "Snippet"], styles, empty_text="No obvious secrets detected."),
    ]
    return story


def status_table(checks: List[Dict], styles: Dict):
    rows = [["Check", "Status"]]
    for item in checks:
        rows.append(
            [
                Paragraph(item["name"], styles["body"]),
                Paragraph("Pass" if item["status"] else "Missing", styles["body"]),
            ]
        )
    table = Table(rows, colWidths=[4.9 * inch, 1.3 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d0d5dd")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def metrics_table(report: Dict, styles: Dict):
    metrics = [
        ["Health Score", f'{report["score"]}/100'],
        ["Files Scanned", str(report["project_size"]["file_count"])],
        ["Project Size", f'{report["project_size"]["size_mb"]} MB'],
        ["Binary Files", str(report["project_size"]["binary_file_count"])],
        ["Source/Test Ratio", report["project_size"]["source_test_ratio"]],
        ["TODO/FIXME Count", str(report["todo_count"])],
        ["Possible Secrets", str(report["secret_count"])],
        ["Top File Types", ", ".join(f'{item["extension"]} ({item["count"]})' for item in report["top_extensions"][:5]) or "N/A"],
    ]
    table = Table(metrics, colWidths=[1.8 * inch, 4.4 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d0d5dd")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (1, 0), (1, -1), "Helvetica"),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#101828")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return table


def bullet_table(items: List[str], styles: Dict, tint: str):
    rows = [[Paragraph(f"&bull; {escape_text(item)}", styles["body"])] for item in items]
    table = Table(rows, colWidths=[6.2 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(tint)),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#fed7aa")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return table


def score_breakdown_table(items: List[Dict], styles: Dict):
    rows = [["Category", "Score", "Penalty"]]
    for item in items:
        rows.append([item["category"], str(item["score"]), f'-{item["penalty"]}'])
    table = Table(rows, colWidths=[3.5 * inch, 1.1 * inch, 1.6 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102a43")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#eef4ff"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def metadata_table(report: Dict, styles: Dict):
    rows = [
        ["Default Branch", report["git"]["default_branch"]],
        ["Last Commit Date", report["git"]["last_commit_date"]],
        ["Total Commits", report["git"]["commit_count"]],
        ["Primary File Types", ", ".join(f'{item["extension"]} ({item["count"]})' for item in report["top_extensions"][:4]) or "N/A"],
    ]
    table = Table(rows, colWidths=[1.8 * inch, 4.4 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d0d5dd")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return table


def hygiene_table(hygiene: Dict, styles: Dict):
    rows = [["Rule", "Status"]]
    rows.extend(
        [
            ["`.env` ignored", "Yes" if hygiene["env_ignored"] else "No"],
            ["Build/cache ignored", "Yes" if hygiene["build_artifacts_ignored"] else "No"],
            ["Lockfile present", "Yes" if hygiene["lockfile_present"] else "No"],
        ]
    )
    table = Table(rows, colWidths=[4.8 * inch, 1.4 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#d0d5dd")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def todo_summary_table(items: List[Dict], styles: Dict):
    if not items:
        return bullet_table(["No concentrated TODO hotspots found."], styles, "#ecfdf3")

    rows = [["File", "TODO Count"]]
    for item in items:
        rows.append([Paragraph(escape_text(item["path"]), styles["cell"]), str(item["count"])])
    table = Table(rows, colWidths=[5.1 * inch, 1.1 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102a43")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#d0d5dd")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def secret_summary_table(items: List[Dict], styles: Dict):
    if not items:
        return bullet_table(["No secret patterns were grouped."], styles, "#ecfdf3")

    rows = [["Secret Type", "Count"]]
    for item in items:
        rows.append([Paragraph(escape_text(item["type"]), styles["cell"]), str(item["count"])])
    table = Table(rows, colWidths=[5.1 * inch, 1.1 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#7a271a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#fff7ed"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#fdba74")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def large_files_table(items: List[Dict], styles: Dict):
    if not items:
        return bullet_table(["No oversized files found."], styles, "#ecfdf3")

    rows = [["File", "Size (MB)"]]
    for item in items:
        rows.append([Paragraph(escape_text(item["path"]), styles["cell"]), f'{item["size_mb"]}'])
    table = Table(rows, colWidths=[5.1 * inch, 1.1 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111827")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f9fafb"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d0d5dd")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def findings_table(items: List[Dict], columns: List[str], styles: Dict, empty_text: str):
    if not items:
        return bullet_table([empty_text], styles, "#ecfdf3")

    rows = [columns]
    for item in items:
        if columns == ["File", "Line", "Snippet"]:
            rows.append(
                [
                    Paragraph(escape_text(item["path"]), styles["cell"]),
                    str(item["line"]),
                    Paragraph(escape_text(item["text"]), styles["cell"]),
                ]
            )
        else:
            rows.append(
                [
                    Paragraph(escape_text(item["type"]), styles["cell"]),
                    Paragraph(escape_text(item["path"]), styles["cell"]),
                    str(item["line"]),
                    Paragraph(escape_text(item["snippet"]), styles["cell"]),
                ]
            )

    widths = [1.8 * inch, 0.65 * inch, 3.75 * inch] if len(columns) == 3 else [1.25 * inch, 1.8 * inch, 0.55 * inch, 2.6 * inch]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#f8fafc"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#d0d5dd")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def escape_text(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def draw_page_frame(canvas, doc):
    canvas.saveState()
    width, height = A4
    canvas.setFillColor(colors.HexColor("#f8fafc"))
    canvas.rect(0, 0, width, height, stroke=0, fill=1)
    canvas.setStrokeColor(colors.HexColor("#e4e7ec"))
    canvas.line(doc.leftMargin, height - 24, width - doc.rightMargin, height - 24)
    canvas.setFillColor(colors.HexColor("#667085"))
    canvas.setFont("Helvetica", 8)
    canvas.drawRightString(width - doc.rightMargin, 18, f"Page {canvas.getPageNumber()}")
    canvas.restoreState()


def print_console_summary(report: Dict, output_path: Path) -> None:
    print()
    print(colorize(rule("═"), CliStyle.cyan))
    print(
        f"{colorize('Repository Health Score', CliStyle.bold, CliStyle.white)} "
        f"{score_badge(report['score'])} "
        f"{colorize(report['score_label'], CliStyle.bold)}"
    )
    print(colorize(rule("═"), CliStyle.cyan))

    print_section("Overview")
    print_kv("Repository", report["repo_name"])
    print_kv("Files scanned", str(report["project_size"]["file_count"]))
    print_kv("Project size", f'{report["project_size"]["size_mb"]} MB')
    print_kv("TODO/FIXME", str(report["todo_count"]))
    print_kv("Possible secrets", str(report["secret_count"]))

    print_section("Checks")
    for item in report["checks"]:
        print(f"{status_icon(item['status'])}  {item['name']}")

    print_section("Missing")
    if report["missing"]:
        print_list(report["missing"], CliStyle.red)
    else:
        print(colorize("• Nothing missing", CliStyle.green, CliStyle.bold))

    print_section("Warnings")
    if report["warnings"]:
        print_list(report["warnings"], CliStyle.yellow)
    else:
        print(colorize("• No active warnings", CliStyle.green, CliStyle.bold))

    print_section("Output")
    print_kv("PDF saved to", str(output_path))


def main():
    source = prompt_repo_input()
    if not source:
        print("No input provided.")
        return

    ctx = None
    try:
        ctx = prepare_repo(source)
        report = scan_repository(ctx)
        output_dir = Path.cwd() / "output"
        output_dir.mkdir(exist_ok=True)
        output_path = output_dir / f"{slugify(report['repo_name'])}-health-report.pdf"
        build_pdf(report, output_path)
        print_console_summary(report, output_path)
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() if exc.stderr else str(exc)
        print(f"Git clone failed: {message}")
    except Exception as exc:
        print(f"Error: {exc}")
    finally:
        if ctx and ctx.cleanup_dir:
            shutil.rmtree(ctx.cleanup_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
