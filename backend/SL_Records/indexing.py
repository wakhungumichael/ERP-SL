"""Bounded offline text extraction. Files never leave the repository host."""
import hashlib
from itertools import islice
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageSequence
from django.conf import settings

from .models import DocumentVersion


def extract_version(version):
    partial = False
    try:
        capture = version.capture_settings or {}
        max_pages = max(1, min(50, int(capture.get("max_pages", 50))))
        ocr_enabled = capture.get("ocr_enabled", True)
        language = capture.get("ocr_language", "eng")
        from .capture import LANGUAGES
        if not isinstance(language, str) or not LANGUAGES.fullmatch(language):
            raise ValueError("Invalid OCR language")

        def ocr(image, timeout):
            import pytesseract
            pytesseract.pytesseract.tesseract_cmd = getattr(settings, "RECORDS_TESSERACT_COMMAND", "tesseract")
            return pytesseract.image_to_string(image, lang=language, timeout=timeout)
        with version.file.open("rb") as file:
            digest = hashlib.sha256()
            for chunk in file.chunks():
                digest.update(chunk)
            if digest.hexdigest() != version.sha256:
                raise ValueError("Integrity check failed")
            file.seek(0)
            suffix = Path(version.original_name).suffix.lower()
            if suffix in {".txt", ".csv", ".md"}:
                text = file.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
            elif suffix == ".eml":
                from .preview import email_text
                text = email_text(file.read(20 * 1024 * 1024 + 1))
                # MIME attachments remain in the original. They are not silently
                # expanded or OCRed as independently registered documents.
            elif suffix == ".pdf":
                from pypdf import PdfReader
                reader = PdfReader(file)
                if reader.is_encrypted:
                    raise ValueError("Encrypted PDF")
                pages = [page.extract_text() or "" for page in islice(reader.pages, max_pages)]
                partial = len(reader.pages) > max_pages
                missing = [index + 1 for index, text in enumerate(pages) if not text.strip()]
                if missing:
                    renderer = getattr(settings, "RECORDS_PDFTOPPM_COMMAND", "pdftoppm")
                    if not ocr_enabled:
                        if not any(page.strip() for page in pages):
                            DocumentVersion.objects.filter(pk=version.pk).update(extracted_text="", extraction_status="ocr_disabled")
                            from .search import update_search
                            update_search(version.document)
                            return "ocr_disabled"
                        partial = True
                    elif not shutil.which(renderer):
                        if not any(page.strip() for page in pages):
                            raise RuntimeError("Install Poppler for scanned PDF OCR")
                        partial = True
                    else:
                        deadline = time.monotonic() + 120
                        with TemporaryDirectory(prefix="records-ocr-") as temporary:
                            source = Path(temporary) / "source.pdf"
                            file.seek(0)
                            source.write_bytes(file.read())
                            for page in missing:
                                try:
                                    remaining = deadline - time.monotonic()
                                    if remaining <= 0:
                                        raise TimeoutError("OCR budget exhausted")
                                    target = Path(temporary) / f"page-{page}"
                                    subprocess.run([renderer, "-png", "-singlefile", "-scale-to", "2000", "-f", str(page), "-l", str(page), str(source), str(target)], check=True, timeout=min(120, remaining), capture_output=True)
                                    remaining = deadline - time.monotonic()
                                    if remaining <= 0:
                                        raise TimeoutError("OCR budget exhausted")
                                    with Image.open(target.with_suffix(".png")) as image:
                                        pages[page - 1] = ocr(image, min(30, remaining))
                                except Exception:
                                    if not any(text.strip() for text in pages):
                                        raise
                                    partial = True
                                    break
                text = "\n".join(pages)
            elif suffix in {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp"}:
                if not ocr_enabled:
                    DocumentVersion.objects.filter(pk=version.pk).update(extracted_text="", extraction_status="ocr_disabled")
                    from .search import update_search
                    update_search(version.document)
                    return "ocr_disabled"
                with Image.open(file) as image:
                    deadline = time.monotonic() + 120
                    parts = []
                    partial = getattr(image, "n_frames", 1) > max_pages
                    for frame in islice(ImageSequence.Iterator(image), max_pages):
                        try:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                raise TimeoutError("OCR budget exhausted")
                            parts.append(ocr(frame, min(30, remaining)))
                        except Exception:
                            if not parts:
                                raise
                            partial = True
                            break
                    text = "\n".join(parts)
            elif suffix == ".docx":
                # DOCX text is XML in a ZIP; cap uncompressed payload before reading.
                import zipfile
                from defusedxml import ElementTree
                with zipfile.ZipFile(file) as archive:
                    info = archive.getinfo("word/document.xml")
                    if info.file_size > 4 * 1024 * 1024:
                        raise ValueError("DOCX text too large")
                    root = ElementTree.fromstring(archive.read(info))
                    text = " ".join(root.itertext())
            else:
                DocumentVersion.objects.filter(pk=version.pk).update(extraction_status="unsupported")
                return "unsupported"
        status = "partial" if partial else "complete"
        DocumentVersion.objects.filter(pk=version.pk).update(extracted_text=text[:2 * 1024 * 1024].replace("\x00", ""), extraction_status=status)
        from .search import update_search
        update_search(version.document)
        return status
    except Exception:
        # Do not put file contents or confidential parser errors into logs/notifications.
        DocumentVersion.objects.filter(pk=version.pk).update(extraction_status="failed")
        return "failed"


def index_pending(*, tenant=None, limit=25, retry=False):
    qs = DocumentVersion.objects.filter(extraction_status__in=["pending", "failed", "partial"] if retry else ["pending"]).exclude(document__record_status="disposed")
    if tenant:
        qs = qs.filter(document__tenant=tenant)
    counts = {}
    for version in qs.order_by("pk")[:limit]:
        from .inspection import inspect_version, inspection_blocker
        inspect_version(version)
        if inspection_blocker(version):
            DocumentVersion.objects.filter(pk=version.pk).update(extraction_status="failed")
            from .search import update_search
            update_search(version.document)
            status = "inspection_blocked"
        else:
            status = extract_version(version)
        counts[status] = counts.get(status, 0) + 1
    return counts
