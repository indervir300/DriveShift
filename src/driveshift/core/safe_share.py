"""Inspect supported metadata, then export clean copies as an atomic ZIP archive."""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from PIL import Image, ImageCms, ImageOps

from .inspection import checkpoint, local_path

_IMAGES = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
_DOCUMENTS = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".pptx": "ppt/presentation.xml"}
_PROPERTIES = {
    "docProps/core.xml": b'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"/>',
    "docProps/app.xml": b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"/>',
    "docProps/custom.xml": b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"/>',
}
_PROPERTY_PARTS = {name.casefold(): xml for name, xml in _PROPERTIES.items()}
_MAX_PIXELS = 48_000_000
_MAX_PACKAGE = 512 * 1024 * 1024
_MAX_XML = 16 * 1024 * 1024


@dataclass(frozen=True)
class ShareItem:
    path: str
    stamp: tuple[int, int, int, int] | None
    detected: tuple[str, ...]
    blocked: str = ""


def _stamp(path: Path) -> tuple[int, int, int, int]:
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino


def _image_metadata(image: Image.Image, expected: str) -> tuple[str, ...]:
    if image.format != expected or getattr(image, "n_frames", 1) != 1:
        raise ValueError("Supported inputs are still JPEG, PNG, and WebP images.")
    if image.width * image.height > _MAX_PIXELS:
        raise ValueError("Image exceeds the 48 megapixel review limit.")
    kinds = []
    exif = image.getexif()
    for shown, present in (("EXIF", exif), ("GPS", exif.get(34853)), ("Color profile", image.info.get("icc_profile")),
                           ("XMP", any("xmp" in k.casefold() for k in image.info)),
                           ("Comments or text", image.info.get("comment") or getattr(image, "text", {}))):
        if present:
            kinds.append(shown)
    return tuple(kinds)


def _clean_image(source, output, expected: str) -> None:
    with Image.open(source, formats=[expected]) as image:
        _image_metadata(image, expected)
        pixels = ImageOps.exif_transpose(image)
        transparent = "A" in pixels.getbands() or "transparency" in pixels.info
        alpha = pixels.convert("RGBA").getchannel("A") if transparent else None
        icc = pixels.info.get("icc_profile")
        if icc:
            prepared = pixels if pixels.mode in ("RGB", "CMYK", "L", "LAB") else pixels.convert("RGB")
            try:
                pixels = ImageCms.profileToProfile(prepared, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                                   ImageCms.createProfile("sRGB"), outputMode="RGB")
            except ImageCms.PyCMSError:
                if prepared.mode != "RGB":
                    try:
                        pixels = ImageCms.profileToProfile(prepared.convert("RGB"),
                                                           ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                                           ImageCms.createProfile("sRGB"), outputMode="RGB")
                    except ImageCms.PyCMSError:
                        pixels = pixels.convert("RGB")
                else:
                    pixels = pixels.convert("RGB")
        else:
            pixels = pixels.convert("RGB")
        if alpha is not None and expected != "JPEG":
            pixels.putalpha(alpha)
        pixels.info.clear()
        options = {"quality": 95, "subsampling": 0} if expected == "JPEG" else {"lossless": True} if expected == "WEBP" else {}
        pixels.save(output, format=expected, **options)
    output.seek(0)
    with Image.open(output, formats=[expected]) as checked:
        checked.verify()
    output.seek(0)
    with Image.open(output, formats=[expected]) as checked:
        if _image_metadata(checked, expected):
            raise OSError("The exported image still contains recognized private metadata.")


def _xml(package: zipfile.ZipFile, name: str) -> ET.Element:
    info = package.getinfo(name)
    if info.file_size > _MAX_XML:
        raise ValueError("An Office XML part exceeds the review limit.")
    text = package.read(info).decode("utf-8-sig")
    if "<!doctype" in text.casefold() or "<!entity" in text.casefold():
        raise ValueError("Custom XML declarations require manual review.")
    return ET.fromstring(text)


def _is_embedded_picture(name: str) -> bool:
    key = name.casefold()
    return not key.endswith("/") and ("/media/" in key or key.startswith("docprops/thumbnail."))


def _document_review(package: zipfile.ZipFile, suffix: str, cancel) -> tuple[str, ...]:
    members = package.infolist()
    if len(members) > 8000 or sum(i.file_size for i in members) > _MAX_PACKAGE:
        raise ValueError("Office package exceeds the review limit.")
    seen, blockers, names = set(), set(), {}
    embedded_metadata = False
    for item in members:
        checkpoint(cancel)
        name = item.filename
        key = name.casefold()
        parts = PurePosixPath(name).parts
        if (not parts or parts[0] == "/" or ".." in parts or "\\" in name or ":" in name or key in seen
                or item.flag_bits & 1):
            raise ValueError("Encrypted or invalid Office package entries are unsupported.")
        seen.add(key)
        names[key] = name
        if key.startswith(("_xmlsignatures/", "customxml/")) or "vbaproject" in key:
            blockers.add("digital signatures, macros, or custom XML")
        if "/embeddings/" in key or "/activex/" in key:
            blockers.add("embedded objects")
        if "comment" in key and key.endswith(".xml"):
            blockers.add("comments")
        if key.startswith("ppt/notesslides/") and key.endswith(".xml") and "/_rels/" not in key:
            blockers.add("speaker notes")
        if key.endswith(".rels"):
            if any(node.get("TargetMode", "").casefold() == "external" for node in _xml(package, name)):
                blockers.add("external links")
        if _is_embedded_picture(name):
            image_format = _IMAGES.get(PurePosixPath(name).suffix.casefold())
            if image_format is None:
                blockers.add("unsupported embedded media")
            else:
                with package.open(item) as media, Image.open(media, formats=[image_format]) as image:
                    embedded_metadata |= bool(_image_metadata(image, image_format))
        if key.startswith("word/") and key.endswith(".xml"):
            revision = {"ins", "del", "moveFrom", "moveTo", "docVars", "permStart"}
            if any(node.tag.rsplit("}", 1)[-1] in revision for node in _xml(package, name).iter()):
                blockers.add("tracked edits or document variables")
        if key == "xl/workbook.xml" and any(node.get("state") in ("hidden", "veryHidden") for node in _xml(package, name).iter()):
            blockers.add("hidden sheets")
    if "[content_types].xml" not in seen or _DOCUMENTS[suffix] not in seen:
        raise ValueError("The file is not a matching Office document package.")
    for part in _xml(package, names["[content_types].xml"]):
        typ = part.get("ContentType", "").casefold()
        if typ.endswith(("core-properties+xml", "extended-properties+xml", "custom-properties+xml")):
            if part.get("PartName", "").lstrip("/").casefold() not in _PROPERTY_PARTS:
                blockers.add("nonstandard document properties")
    if blockers:
        raise ValueError("Review in Office first: " + ", ".join(sorted(blockers)) + ".")
    kinds = []
    for name, label in zip(_PROPERTIES, ("Author and document properties", "Application properties", "Custom properties")):
        if name.casefold() in names and len(_xml(package, names[name.casefold()])):
            kinds.append(label)
    if embedded_metadata:
        kinds.append("Embedded image metadata")
    return tuple(kinds)


def _clean_document(path: Path, output, cancel) -> None:
    suffix = path.suffix.lower()
    with zipfile.ZipFile(path) as original, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as clean:
        _document_review(original, suffix, cancel)
        for item in original.infolist():
            checkpoint(cancel)
            name = item.filename
            normalized = zipfile.ZipInfo(name)
            normalized.compress_type = zipfile.ZIP_DEFLATED
            if name.casefold() in _PROPERTY_PARTS:
                clean.writestr(normalized, _PROPERTY_PARTS[name.casefold()])
            elif _is_embedded_picture(name):
                expected = _IMAGES[PurePosixPath(name).suffix.casefold()]
                with original.open(item) as source, tempfile.TemporaryFile() as image:
                    _clean_image(source, image, expected)
                    image.seek(0)
                    with clean.open(normalized, "w") as destination:
                        shutil.copyfileobj(image, destination, 1024 * 1024)
            else:
                with original.open(item) as source, clean.open(normalized, "w") as destination:
                    shutil.copyfileobj(source, destination, 1024 * 1024)
    output.seek(0)
    with zipfile.ZipFile(output) as checked:
        if checked.testzip() or _document_review(checked, suffix, cancel):
            raise OSError("The exported Office package failed verification.")


def review_files(paths: tuple[str, ...], *, cancel=None) -> tuple[ShareItem, ...]:
    items = []
    for source in dict.fromkeys(paths):
        checkpoint(cancel)
        try:
            path = local_path(source)
            suffix = path.suffix.lower()
            stamp = _stamp(path)
            if not path.is_file() or stamp[0] > _MAX_PACKAGE:
                raise ValueError("Choose a regular file within the 512 MB limit.")
            if suffix in _IMAGES:
                with Image.open(path, formats=[_IMAGES[suffix]]) as image:
                    kinds = _image_metadata(image, _IMAGES[suffix])
            elif suffix in _DOCUMENTS:
                with zipfile.ZipFile(path) as package:
                    kinds = _document_review(package, suffix, cancel)
            else:
                raise ValueError("Use JPEG, PNG, WebP, DOCX, XLSX, or PPTX.")
            if _stamp(path) != stamp:
                raise OSError("File changed during review.")
            items.append(ShareItem(str(path), stamp, kinds))
        except (OSError, ValueError, Image.DecompressionBombError, zipfile.BadZipFile, ET.ParseError) as exc:
            items.append(ShareItem(source, None, (), str(exc)))
    return tuple(items)


def export_zip(items: tuple[ShareItem, ...], destination: str, anonymize: bool = True, *, cancel=None) -> str:
    selected = [item for item in items if item.stamp is not None and not item.blocked]
    if not selected:
        raise ValueError("There are no reviewed files to export.")
    target = Path(os.path.abspath(destination))
    if target.suffix.lower() != ".zip":
        raise ValueError("Choose a .zip destination.")
    if any(os.path.normcase(item.path) == os.path.normcase(str(target)) or (
            target.exists() and os.path.samefile(target, item.path)) for item in selected):
        raise ValueError("Choose a destination separate from the original files.")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="driveshift-share-") as temp:
        staged = Path(temp) / "bundle.zip"
        used_names = set()
        with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as bundle:
            for index, item in enumerate(selected, 1):
                checkpoint(cancel)
                path = local_path(item.path)
                if _stamp(path) != item.stamp:
                    raise OSError(f"{path.name} changed after review. Review the files again.")
                stem = f"file-{index:03}" if anonymize else path.stem
                suffix = path.suffix.lower()
                name = stem + suffix
                serial = 2
                while name.casefold() in used_names:
                    name = f"{stem}-{serial}{suffix}"
                    serial += 1
                used_names.add(name.casefold())
                with tempfile.TemporaryFile(dir=temp) as result:
                    if suffix in _IMAGES:
                        _clean_image(path, result, _IMAGES[suffix])
                    elif suffix in _DOCUMENTS:
                        _clean_document(path, result, cancel)
                    else:
                        raise ValueError(f"Unsupported file: {path.name}")
                    if _stamp(path) != item.stamp:
                        raise OSError(f"{path.name} changed during export.")
                    result.seek(0)
                    info = zipfile.ZipInfo(name)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with bundle.open(info, "w") as target_file:
                        shutil.copyfileobj(result, target_file, 1024 * 1024)
        checkpoint(cancel)
        with zipfile.ZipFile(staged) as checked:
            if checked.testzip():
                raise OSError("The export archive failed its integrity check.")
        checkpoint(cancel)
        os.replace(staged, target)
    return str(target)
