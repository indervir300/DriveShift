"""Check DriveShift's GitHub repository for a newer release and download it on request."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .. import __version__
from .appdata import data_dir

REPO = "indervir300/DriveShift"     # where DriveShift releases are published
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:\.0)?")
_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}


def version_of(value: str) -> tuple[int, int, int]:
    match = _VERSION.fullmatch(value)
    if not match:
        raise ValueError("Only stable numeric release versions are supported.")
    return tuple(map(int, match.groups()))


def _allowed_url(url: str) -> bool:
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname in _HOSTS and parsed.port in (None, 443)
            and parsed.username is None and parsed.password is None)


class _GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed_url(newurl):
            raise OSError("The release redirected outside GitHub's HTTPS download hosts.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str):
    if not _allowed_url(url):
        raise OSError("The release URL is outside GitHub's HTTPS download hosts.")
    return build_opener(_GitHubRedirect()).open(Request(url, headers={"User-Agent": "DriveShift"}), timeout=15)


@dataclass(frozen=True)
class Release:
    version: str            # "1.2.0"
    newer: bool             # newer than the running build
    page: str               # the release page on GitHub
    notes: str = ""
    asset_url: str = ""     # DriveShift.exe, when the release has one
    asset_size: int = 0
    digest: str = ""        # "sha256:…" as GitHub publishes it


def check(repo: str = REPO) -> Release | None:
    """The latest published release, or None when the repository has no release yet."""
    try:
        with _open(f"https://api.github.com/repos/{repo}/releases/latest") as response:
            data = json.loads(response.read(4 * 1024 * 1024))
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise OSError(f"GitHub answered {exc.code}. Try again later.") from exc
    version = version_of(data.get("tag_name", ""))
    asset = next((a for a in data.get("assets", []) if a.get("name") == "DriveShift.exe"), {})
    return Release(".".join(map(str, version)), version > version_of(__version__),
                   data.get("html_url") or RELEASES_PAGE, (data.get("body") or "").strip(),
                   asset.get("browser_download_url", ""), int(asset.get("size") or 0), asset.get("digest") or "")


def download(release: Release, cancel=None) -> str:
    """Save the release's DriveShift.exe next to the settings, checked against GitHub's published size and
    SHA-256. The running program is never replaced: the user starts the new file when ready."""
    if not release.asset_url:
        raise ValueError("This release has no DriveShift.exe to download. Open the release page instead.")
    root = Path(data_dir()) / "updates"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        candidate = Path(temp) / "DriveShift.exe"
        size = 0
        digest = hashlib.sha256()
        with _open(release.asset_url) as response, candidate.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                if cancel and cancel():
                    raise OSError("Download cancelled.")
                size += len(chunk)
                if size > 256 * 1024 * 1024:
                    raise OSError("The update is larger than the allowed download size.")
                digest.update(chunk)
                output.write(chunk)
        if release.asset_size and release.asset_size != size:
            raise OSError("The download was incomplete. Try again.")
        if release.digest and release.digest != "sha256:" + digest.hexdigest():
            raise OSError("The downloaded file did not match the published checksum.")
        destination = root / f"DriveShift-{release.version}.exe"
        os.replace(candidate, destination)
    return str(destination)
