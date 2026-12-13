"""Deep space analysis of a drive or folder.

One pass over the tree collects:
  * a size tree for the treemap (small children are folded into one "smaller items" node),
  * the largest files,
  * "cold" folders: big folders whose newest file has not changed for months,
  * file-type totals (by extension group),
  * hidden heavy folders in AppData/ProgramData that no catalog entry knows about.

Links are never followed, so moved folders are not counted twice. Folders that cannot be read
(permissions) are counted in `skipped`.
"""

from __future__ import annotations

import heapq
import os
import stat
import time
from dataclasses import dataclass, field
from typing import Callable

from .fsutil import Cancelled

KEEP_CHILDREN = 48            # treemap children kept per folder
MIN_FRACTION = 0.002          # children smaller than this share of their parent are folded
COLD_DAYS = 180
COLD_MIN = 512 * 1024 * 1024
TOP_FILES = 200

TYPE_GROUPS = {
    "Video": {".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".m4v"},
    "Images": {".png", ".jpg", ".jpeg", ".tga", ".exr", ".psd", ".tif", ".tiff", ".bmp", ".dds", ".hdr", ".webp",
               ".raw", ".cr2", ".nef", ".heic", ".kra"},
    "Audio": {".wav", ".mp3", ".flac", ".ogg", ".aac", ".m4a", ".bank", ".wem"},
    "Archives": {".zip", ".7z", ".rar", ".tar", ".gz", ".xz", ".zst", ".cab", ".pak", ".utoc", ".ucas"},
    "Disk images": {".iso", ".vhd", ".vhdx", ".vmdk", ".img", ".qcow2", ".wim", ".esd"},
    "Installers": {".msi", ".msp", ".msix", ".appx"},
    "Programs & libraries": {".exe", ".dll", ".sys", ".so", ".node", ".asar", ".pyd", ".mui"},
    "Developer files": {".pdb", ".obj", ".lib", ".pch", ".ipch", ".o", ".a", ".class", ".jar", ".pyc", ".map",
                        ".js", ".ts", ".py", ".cpp", ".h", ".cs", ".java", ".go", ".rs", ".json", ".xml"},
    "3D & game assets": {".uasset", ".umap", ".fbx", ".blend", ".obj3d", ".gltf", ".glb", ".usd", ".abc",
                         ".bundle", ".assets", ".resource", ".vpk", ".forge"},
    "Documents": {".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".txt", ".md", ".epub"},
    "Databases & logs": {".db", ".sqlite", ".ldb", ".log", ".etl", ".dmp", ".mdmp", ".evtx", ".edb"},
}
_EXT_GROUP = {ext: g for g, exts in TYPE_GROUPS.items() for ext in exts}


@dataclass(eq=False)
class Node:
    name: str
    path: str
    size: int = 0
    files: int = 0
    folders: int = 0
    newest: float = 0.0              # newest mtime of any file below
    children: list["Node"] = field(default_factory=list)
    is_dir: bool = True
    is_link: bool = False
    folded: int = 0                  # number of items folded into an "others" child
    error: bool = False

    def find(self, path: str) -> "Node | None":
        key = os.path.normcase(path.rstrip("\\/"))
        node = self
        while node:
            if os.path.normcase(node.path.rstrip("\\/")) == key:
                return node
            nxt = None
            for c in node.children:
                cp = os.path.normcase(c.path.rstrip("\\/"))
                if c.is_dir and (key == cp or key.startswith(cp + "\\")):
                    nxt = c
                    break
            node = nxt
        return None


@dataclass
class FileInfo:
    path: str
    size: int
    mtime: float


@dataclass
class Analysis:
    root: Node
    files: list[FileInfo]                 # largest first
    cold: list[Node]                      # largest first
    types: dict[str, tuple[int, int]]     # group -> (bytes, files)
    skipped: int
    seconds: float
    scanned_files: int


def _is_reparse(st_res) -> bool:
    return bool(getattr(st_res, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def analyze(root: str, progress: Callable[[int, int, str], None] | None = None,
            cancel: Callable[[], bool] | None = None) -> Analysis:
    t0 = time.monotonic()
    root = os.path.normpath(root)
    if len(root) == 2 and root[1] == ":":
        root += "\\"
    heap: list[tuple[int, str, float]] = []
    types: dict[str, list[int]] = {}
    cold: list[Node] = []
    counters = {"files": 0, "bytes": 0, "skipped": 0, "last": 0.0}
    now = time.time()
    cold_before = now - COLD_DAYS * 86400

    def walk(path: str, name: str, depth: int) -> Node:
        node = Node(name, path)
        try:
            it = os.scandir(path)
        except OSError:
            node.error = True
            counters["skipped"] += 1
            return node
        children: list[Node] = []
        with it:
            for e in it:
                if cancel and counters["files"] % 2048 == 0 and cancel():
                    raise Cancelled()
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if _is_reparse(st):
                    children.append(Node(e.name, e.path, 0, is_link=True, is_dir=False))
                    continue
                if stat.S_ISDIR(st.st_mode):
                    child = walk(e.path, e.name, depth + 1)
                    children.append(child)
                    node.size += child.size
                    node.files += child.files
                    node.folders += child.folders + 1
                    node.newest = max(node.newest, child.newest)
                else:
                    size = st.st_size
                    node.size += size
                    node.files += 1
                    node.newest = max(node.newest, st.st_mtime)
                    counters["files"] += 1
                    counters["bytes"] += size
                    ext = os.path.splitext(e.name)[1].lower()
                    grp = _EXT_GROUP.get(ext, "Other")
                    t = types.setdefault(grp, [0, 0])
                    t[0] += size
                    t[1] += 1
                    if size > 1024 * 1024:
                        if len(heap) < TOP_FILES:
                            heapq.heappush(heap, (size, e.path, st.st_mtime))
                        elif size > heap[0][0]:
                            heapq.heapreplace(heap, (size, e.path, st.st_mtime))
                    if size >= 64 * 1024 * 1024:
                        children.append(Node(e.name, e.path, size, 1, newest=st.st_mtime, is_dir=False))
        if progress:
            tnow = time.monotonic()
            if tnow - counters["last"] > 0.15:
                counters["last"] = tnow
                progress(counters["files"], counters["bytes"], path)
        # folders that are big and untouched for months (report the topmost one only)
        if node.size >= COLD_MIN and 0 < node.newest < cold_before and depth > 0:
            cold[:] = [c for c in cold if not c.path.lower().startswith(path.lower() + "\\")]
            cold.append(node)
        node.children = _fold(children, node)
        return node

    rootnode = walk(root, root, 0)
    files = [FileInfo(p, s, m) for s, p, m in sorted(heap, reverse=True)]
    cold.sort(key=lambda n: n.size, reverse=True)
    return Analysis(rootnode, files, cold, {k: (v[0], v[1]) for k, v in types.items()}, counters["skipped"],
                    time.monotonic() - t0, counters["files"])


def _fold(children: list[Node], parent: Node) -> list[Node]:
    """Keep the biggest children; fold the long tail into one node so the tree stays small."""
    sized = [c for c in children if c.size > 0]
    sized.sort(key=lambda c: c.size, reverse=True)
    small_limit = parent.size * MIN_FRACTION
    keep = [c for c in sized[:KEEP_CHILDREN] if c.size >= small_limit]
    rest = sized[len(keep):]
    # files are listed individually only when large; the remaining file bytes go into "files"
    accounted = sum(c.size for c in sized)
    loose = parent.size - accounted
    other_size = sum(c.size for c in rest) + max(loose, 0)
    if other_size > 0:
        keep.append(Node("Smaller items", parent.path, other_size, is_dir=False,
                         folded=len(rest) + (1 if loose > 0 else 0)))
    for c in keep:
        if c.is_dir:
            # free memory deeper down: very small subtrees do not need their children
            if c.size < 8 * 1024 * 1024:
                c.children = []
    return keep


# ----------------------------------------------------------------------- hidden heavy folders
@dataclass
class Discovery:
    path: str
    size: int
    files: int
    newest: float
    where: str       # "AppData\\Local", ...


def discover_hidden(catalog_paths: set[str], min_size: int = 500 * 1024 * 1024,
                    cancel: Callable[[], bool] | None = None,
                    on_item: Callable[[Discovery], None] | None = None) -> list[Discovery]:
    """Heavy folders in hidden places (AppData, LocalLow, ProgramData, dot-folders in the profile)
    that the catalog does not know. Catalog paths and their parents/children are skipped."""
    from concurrent.futures import ThreadPoolExecutor

    from .fsutil import folder_size

    home = os.path.expanduser("~")
    roots = [(os.environ.get("LOCALAPPDATA", ""), "AppData\\Local"),
             (os.environ.get("APPDATA", ""), "AppData\\Roaming"),
             (os.path.join(home, "AppData", "LocalLow"), "AppData\\LocalLow"),
             (os.environ.get("ProgramData", ""), "ProgramData")]
    skip_names = {"temp", "packages", "microsoft", "programs", "driveshift", "claude", "claude-data"}
    known = {os.path.normcase(p) for p in catalog_paths}
    cands: list[tuple[str, str]] = []
    for root, where in roots:
        if not root or not os.path.isdir(root):
            continue
        try:
            for e in os.scandir(root):
                if not e.is_dir(follow_symlinks=False) or e.name.lower() in skip_names:
                    continue
                try:
                    if _is_reparse(e.stat(follow_symlinks=False)):
                        continue
                except OSError:
                    continue
                cands.append((e.path, where))
        except OSError:
            pass
    try:
        for e in os.scandir(home):
            if e.name.startswith(".") and e.is_dir(follow_symlinks=False):
                try:
                    if _is_reparse(e.stat(follow_symlinks=False)):
                        continue
                except OSError:
                    continue
                cands.append((e.path, "User profile"))
    except OSError:
        pass

    def inside_known(p: str) -> bool:
        n = os.path.normcase(p)
        return any(n == k or n.startswith(k + "\\") for k in known)

    def has_known_child(p: str) -> bool:
        n = os.path.normcase(p)
        return any(k.startswith(n + "\\") for k in known)

    out: list[Discovery] = []

    def work(c):
        path, where = c
        try:
            r = folder_size(path, cancel)
        except OSError:
            return None
        if r.bytes < min_size:
            return None
        return Discovery(path, r.bytes, r.files, 0.0, where)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for d in pool.map(work, cands):
            if d is None:
                continue
            if inside_known(d.path):
                continue
            if has_known_child(d.path):
                # a catalog entry lives inside: report the remainder only if it is still large
                inner = sum(_size_quiet(k) for k in known if k.startswith(os.path.normcase(d.path) + "\\"))
                if d.size - inner < min_size:
                    continue
                d.size -= inner
            out.append(d)
            if on_item:
                on_item(d)
    out.sort(key=lambda d: d.size, reverse=True)
    return out


def _size_quiet(path: str) -> int:
    from .fsutil import folder_size
    try:
        return folder_size(path).bytes
    except OSError:
        return 0
