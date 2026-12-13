"""Folder budgets and conservative detection of rebuildable project output."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import analyzer, links, safety
from .fsutil import folder_size


@dataclass(frozen=True)
class BudgetReading:
    path: str
    limit: int
    used: int | None
    biggest: tuple[tuple[str, int], ...] = ()
    skipped: int = 0


def _plain_directory(path: Path) -> bool:
    return path.is_dir() and not any(links.link_kind(str(p)) for p in (path, *path.parents))


def read_budgets(limits: dict[str, int], cancel=None) -> list[BudgetReading]:
    out = []
    for path, limit in limits.items():
        if not _plain_directory(Path(path)):
            out.append(BudgetReading(path, limit, None))
            continue
        report = analyzer.analyze(path, cancel=cancel)
        entries = [(n.path, n.size) for n in report.root.children if n.is_dir]
        try:
            with os.scandir(path) as items:
                for item in items:
                    if item.is_file(follow_symlinks=False) and not links.link_kind(item.path):
                        entries.append((item.path, item.stat(follow_symlinks=False).st_size))
        except OSError:
            pass  # An unreadable budget root is reported by the analyzer.
        biggest = tuple(sorted(set(entries), key=lambda row: (-row[1], row[0]))[:5])
        out.append(BudgetReading(path, limit, None if report.root.error else report.root.size, biggest, report.skipped))
    return out


@dataclass(frozen=True)
class ProjectOutput:
    path: str
    project_type: str
    size: int
    processes: tuple[str, ...]


def project_candidates(root: str) -> dict[str, tuple[str, tuple[str, ...]]]:
    """Return only known output directories at a positively identified project root."""
    project = Path(os.path.abspath(root))
    if not _plain_directory(project) or project == project.parent:
        return {}
    if any(safety.is_within(str(project), path) for path, _ in safety.protected_trees()):
        return {}
    if any(safety.norm(str(project)) == safety.norm(path) for path, _ in safety.protected_exact()):
        return {}

    def file(name: str) -> bool:
        marker = project / name
        return _plain_directory(marker.parent) and marker.is_file() and not links.link_kind(str(marker))

    results = {}

    def add(kind: str, names: tuple[str, ...], processes: tuple[str, ...] = ()) -> None:
        for name in names:
            path = project / name
            if _plain_directory(path):
                results[str(path)] = (kind, processes)

    if any(file(p.name) for p in project.glob("*.uproject")):
        add("Unreal", ("Intermediate", "DerivedDataCache"), ("UnrealEditor", "UnrealBuildTool", "zenserver"))
    if _plain_directory(project / "Assets") and file("ProjectSettings/ProjectVersion.txt"):
        add("Unity", ("Library", "Temp", "obj"), ("Unity", "UnityShaderCompiler"))
    if file("package.json") and any(file(n) for n in ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb")):
        add("Node", ("node_modules",), ("node", "bun"))
    if any(file(n) for n in ("pyproject.toml", "setup.py", "setup.cfg")):
        add("Python", ("__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"), ("python", "pythonw", "pytest"))
    if file("Cargo.toml"):
        add("Rust", ("target",), ("cargo", "rustc"))
    if any(file(p.name) for pattern in ("*.csproj", "*.fsproj", "*.vbproj") for p in project.glob(pattern)):
        add(".NET", ("bin", "obj"), ("dotnet", "MSBuild", "devenv"))
    if any(file(n) for n in ("settings.gradle", "settings.gradle.kts")) and file("app/src/main/AndroidManifest.xml"):
        add("Android", (".gradle", "app/build"), ("studio64", "java", "javaw"))
    if file("pubspec.yaml") and file(".metadata"):
        add("Flutter", (".dart_tool", "build"), ("dart", "dartaotruntime", "flutter"))
    return results


def scan_project(root: str) -> list[ProjectOutput]:
    return sorted((ProjectOutput(path, kind, folder_size(path).bytes, processes)
                   for path, (kind, processes) in project_candidates(root).items()), key=lambda row: -row.size)


_DEVELOPER_CACHES = {"node_modules", "bower_components", ".pnpm-store", "site-packages", "dist-packages",
                     "__pycache__", ".venv", ".tox", ".nox",
                     ".pytest_cache", ".ruff_cache", ".mypy_cache", ".gradle", ".dart_tool", ".next", ".nuxt",
                     ".svelte-kit", ".turbo", ".angular", ".parcel-cache"}
_PROJECT_OUTPUT_NAMES = {"build", "dist", "target", "bin", "obj", "library", "temp", "intermediate",
                         "deriveddatacache"}


def is_developer_output(folder: Path) -> bool:
    name = folder.name.casefold()
    parent = folder.parent
    if name in _DEVELOPER_CACHES:
        return True
    if name == "vendor":
        return (parent / "composer.json").is_file() or (parent / "go.mod").is_file()
    if name in ("venv", "env"):
        return (folder / "pyvenv.cfg").is_file()
    if (parent.name.casefold(), name) in {(".yarn", "cache"), (".yarn", "unplugged"), (".npm", "_cacache"),
                                         (".m2", "repository"), (".nuget", "packages"), (".cargo", "registry"),
                                         (".cargo", "git")}:
        return True
    if name.startswith("cmake-build-"):
        return (folder / "CMakeCache.txt").is_file()
    if name not in _PROJECT_OUTPUT_NAMES:
        return False
    if name in ("build", "dist") and (parent / "package.json").is_file():
        return True
    if (folder / "CMakeCache.txt").is_file():
        return True
    roots = (parent, parent.parent) if name == "build" and parent.name.casefold() == "app" else (parent,)
    return any(safety.norm(str(folder)) in map(safety.norm, project_candidates(str(root))) for root in roots)
