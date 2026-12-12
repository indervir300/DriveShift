"""Check a configured GitHub release and stage a publisher-verified executable."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .. import __version__
from .appdata import data_dir
from .sysinfo import powershell

_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:\.0)?")
_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}


def valid_repo(value: str) -> bool:
    return bool(_REPO.fullmatch(value)) and value.split("/")[-1] not in (".", "..")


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


_SIGNATURE = r"""
$path = Get-Content -Raw -Encoding UTF8 $args[0] | ConvertFrom-Json
$signature = Get-AuthenticodeSignature -LiteralPath $path
@{ valid = ([string]$signature.Status -eq 'Valid');
   signer = [string]$signature.SignerCertificate.Thumbprint;
   version = [string](Get-Item -LiteralPath $path).VersionInfo.ProductVersion } | ConvertTo-Json -Compress
"""


def _signature(path: str) -> dict:
    result = powershell(_SIGNATURE, path, timeout=30)
    return result if isinstance(result, dict) else {}


def check_release(repo: str) -> str:
    """Stage a verified newer release. The caller never runs or replaces executables."""
    if not valid_repo(repo):
        raise ValueError("Use GitHub's owner/repository format.")
    if not getattr(sys, "frozen", False):
        raise ValueError("Verified updates require a signed portable build of DriveShift.")
    installed = _signature(sys.executable)
    if not installed.get("valid") or not installed.get("signer"):
        raise ValueError("This DriveShift build has no trusted signature to verify an update against.")
    with _open(f"https://api.github.com/repos/{repo}/releases/latest") as response:
        release = json.loads(response.read(4 * 1024 * 1024))
    version = version_of(release.get("tag_name", ""))
    if version <= version_of(__version__):
        return "This is the latest release."
    asset = next((a for a in release.get("assets", []) if a.get("name") == "DriveShift.exe"), None)
    if not asset:
        raise ValueError("The release has no DriveShift.exe asset.")
    url = asset.get("browser_download_url", "")
    root = Path(data_dir()) / "updates"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        candidate = Path(temp) / "DriveShift.exe"
        size = 0
        digest = hashlib.sha256()
        with _open(url) as response, candidate.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > 256 * 1024 * 1024:
                    raise OSError("The update is larger than the allowed download size.")
                digest.update(chunk)
                output.write(chunk)
        if asset.get("size") != size or (asset.get("digest") and asset["digest"] != "sha256:" + digest.hexdigest()):
            raise OSError("The downloaded file did not match the published asset.")
        signature = _signature(str(candidate))
        if not signature.get("valid") or signature.get("signer") != installed["signer"]:
            raise OSError("The release did not have this build's trusted publisher signature.")
        if version_of(signature.get("version", "")) != version:
            raise OSError("The signed executable version did not match the release tag.")
        destination = root / ("DriveShift-" + ".".join(map(str, version)) + ".exe")
        os.replace(candidate, destination)
    return f"Verified update saved to {destination}"
