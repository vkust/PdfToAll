"""Image file inputs: native image pages and temporary PDFs for OCR/LibreOffice.

A PDF-only pipeline can accept PNG/JPEG/WebP/BMP/TIFF/GIF by turning each image
into one document page. Native output keeps the original image bytes (and
resolution) embedded as a picture; OCR engines and the LibreOffice bridge get a
temporary PDF whose long side is normalised to A4, so all existing engines and
renderers work without engine-specific image branches.
"""

from __future__ import annotations

import io
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .model import Block, Document, ImageAsset, Page

IMAGE_EXTENSIONS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif")
SUPPORTED_IMAGE_EXTENSIONS = frozenset(IMAGE_EXTENSIONS)
IMAGE_PAGE_WIDTH = 595.28
IMAGE_PAGE_HEIGHT = 841.89
IMAGE_MARGIN = 18.0


class ImageInputError(ValueError):
    """The input file cannot be decoded as an image."""


def is_image_file(path: str) -> bool:
    return Path(str(path)).suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS


def is_supported_input_name(name: str) -> bool:
    suffix = Path(str(name)).suffix.lower()
    return suffix == ".pdf" or suffix in SUPPORTED_IMAGE_EXTENSIONS


def image_input_error(path: str, exc: Exception) -> ImageInputError:
    return ImageInputError(f"cannot read image: {exc}")


def _open_frames(src: str) -> tuple[str, list[Image.Image], bytes, bool]:
    """Decode all frames with EXIF orientation applied; keep original bytes when safe."""
    try:
        raw = Path(src).read_bytes()
        img = Image.open(io.BytesIO(raw))
    except (OSError, UnidentifiedImageError) as exc:
        raise image_input_error(src, exc) from exc
    with img:
        fmt = (img.format or "").upper()
        original_mode = img.mode
        frames: list[Image.Image] = []
        try:
            count = max(1, int(getattr(img, "n_frames", 1) or 1))
        except Exception:
            count = 1
        for index in range(count):
            try:
                img.seek(index)
                frame = img.copy()
            except EOFError:
                break
            except Exception as exc:
                if frames:
                    break
                raise image_input_error(src, exc) from exc
            with suppress(Exception):
                frame = ImageOps.exif_transpose(frame)
            frames.append(frame)
        if not frames:
            raise ImageInputError("cannot read image: no frames found")
        orientation = 1
        try:
            orientation = int(img.getexif().get(0x0112, 1) or 1)
        except Exception:
            orientation = 1
        preserve_original = (
            len(frames) == 1
            and orientation in (0, 1)
            and (
                (fmt == "PNG" and original_mode in ("RGB", "RGBA", "L", "LA", "P"))
                or (fmt == "JPEG" and original_mode in ("RGB", "L"))
            )
        )
        return fmt, frames, raw, preserve_original


def image_page_count(src: str) -> int:
    _, frames, _, _ = _open_frames(src)
    return len(frames)


def _has_transparency(frame: Image.Image) -> bool:
    if frame.mode == "P":
        return "transparency" in frame.info
    return "A" in frame.getbands()


def _frame_bytes(
    frame: Image.Image, fmt: str, original: bytes | None
) -> tuple[bytes, str]:
    if original is not None:
        return original, ("jpg" if fmt == "JPEG" else "png")
    buffer = io.BytesIO()
    if _has_transparency(frame):
        out = frame if frame.mode == "RGBA" else frame.convert("RGBA")
        out.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue(), "png"
    if fmt == "JPEG" or max(frame.size) > 1600:
        out = frame if frame.mode == "RGB" else frame.convert("RGB")
        out.save(buffer, format="JPEG", quality=92, optimize=True)
        return buffer.getvalue(), "jpg"
    out = frame if frame.mode in ("RGB", "L") else frame.convert("RGB")
    out.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue(), "png"


def _flatten_frame(frame: Image.Image) -> Image.Image:
    """Flatten transparency onto white; OCR/PDF pages are opaque RGB/L."""
    if _has_transparency(frame):
        rgba = frame if frame.mode == "RGBA" else frame.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if frame.mode in ("RGB", "L"):
        return frame
    if frame.mode == "1":
        return frame.convert("L")
    return frame.convert("RGB")


def image_to_document(src: str) -> Document:
    """Build a native one-page-per-image (or per-frame) document."""
    fmt, frames, raw, preserve_original = _open_frames(src)
    pages: list[Page] = []
    for index, frame in enumerate(frames):
        width, height = frame.size
        if width <= 0 or height <= 0:
            continue
        data, ext = _frame_bytes(
            frame,
            fmt,
            raw if preserve_original and index == 0 else None,
        )
        page_w, page_h = (
            (IMAGE_PAGE_HEIGHT, IMAGE_PAGE_WIDTH)
            if width > height
            else (IMAGE_PAGE_WIDTH, IMAGE_PAGE_HEIGHT)
        )
        avail_w = max(1.0, page_w - 2.0 * IMAGE_MARGIN)
        avail_h = max(1.0, page_h - 2.0 * IMAGE_MARGIN)
        scale = min(avail_w / width, avail_h / height)
        draw_w = width * scale
        draw_h = height * scale
        left = (page_w - draw_w) / 2.0
        top = (page_h - draw_h) / 2.0
        block = Block(
            kind="image",
            bbox=(
                round(left, 2),
                round(top, 2),
                round(left + draw_w, 2),
                round(top + draw_h, 2),
            ),
            image=ImageAsset(data=data, ext=ext, width=int(width), height=int(height)),
        )
        pages.append(
            Page(
                number=index + 1,
                width=round(page_w, 2),
                height=round(page_h, 2),
                blocks=[block],
            )
        )
    if not pages:
        raise ImageInputError("cannot read image: no frames found")
    return Document(pages=pages, source=src, engine="native", title="", scanned=True)


def image_to_pdf(src: str, dst: str) -> str:
    """Write image frames to a PDF whose long page side is at most A4."""
    _, frames, _, _ = _open_frames(src)
    pdf_frames = [_flatten_frame(frame) for frame in frames]
    if not pdf_frames:
        raise ImageInputError("cannot read image: no frames found")
    long_side = max(max(frame.size) for frame in pdf_frames)
    resolution = max(24.0, long_side / (IMAGE_PAGE_HEIGHT / 72.0))
    try:
        if len(pdf_frames) == 1:
            pdf_frames[0].save(dst, "PDF", resolution=resolution, quality=95)
        else:
            pdf_frames[0].save(
                dst,
                "PDF",
                save_all=True,
                append_images=pdf_frames[1:],
                resolution=resolution,
                quality=95,
            )
    except Exception as exc:
        raise ImageInputError(f"cannot convert image to PDF: {exc}") from exc
    return dst


@contextmanager
def image_as_pdf(src: str, *, stem: str | None = None) -> Iterator[str]:
    """Yield a temporary PDF for image inputs; removed on exit."""
    tmp_dir = tempfile.mkdtemp(prefix="pdftoall-image-")
    name = Path(str(stem or Path(src).stem or "image")).name
    pdf_path = os.path.join(tmp_dir, f"{name}.pdf")
    try:
        image_to_pdf(src, pdf_path)
        yield pdf_path
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
