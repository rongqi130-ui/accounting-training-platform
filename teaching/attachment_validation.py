from io import BytesIO
from pathlib import PurePath
from struct import error as StructError
from zlib import error as ZlibError

from django.core.exceptions import ValidationError
from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, NullObject, StreamObject


ATTACHMENT_LIMIT = 2 * 1024 * 1024
ATTACHMENT_FORMATS = {
    ".png": ("image/png", "PNG", b"\x89PNG\r\n\x1a\n", b"\0\0\0\0IEND\xaeB`\x82"),
    ".jpg": ("image/jpeg", "JPEG", b"\xff\xd8\xff", b"\xff\xd9"),
    ".pdf": ("application/pdf", "PDF", b"%PDF-", b"%%EOF"),
}
ATTACHMENT_FORMATS[".jpeg"] = ATTACHMENT_FORMATS[".jpg"]


def validate_image(data, image_format):
    # verify checks the encoded container; reopening and loading checks pixels.
    with Image.open(BytesIO(data), formats=[image_format]) as image:
        image.verify()
    with Image.open(BytesIO(data), formats=[image_format]) as image:
        width, height = image.size
        frames = getattr(image, "n_frames", 1)
        pixel_limit = Image.MAX_IMAGE_PIXELS
        if pixel_limit is not None and width * height * frames > pixel_limit:
            raise ValidationError("附件图像解码尺寸过大。", code="image_size")
        for index in range(frames):
            image.seek(index)
            image.load()


def validate_pdf(data):
    with BytesIO(data) as stream:
        reader = PdfReader(stream, strict=True)
        if reader.is_encrypted:
            raise ValidationError("无法解析加密的 PDF 附件，请上传可直接打开的文件。", code="encrypted_pdf")
        if not reader.pages:
            raise ValidationError("PDF 附件没有可读取的页面。", code="empty_pdf")
        for page in reader.pages:
            if page.mediabox.width <= 0 or page.mediabox.height <= 0:
                raise ValidationError("PDF 附件的页面尺寸无效。", code="invalid_pdf_page")
            reference = page.get("/Contents")
            if reference is not None:
                value = reference.get_object()
                streams = value if isinstance(value, ArrayObject) else [value]
                if not isinstance(value, NullObject) and any(
                    not isinstance(item.get_object(), StreamObject) for item in streams
                ):
                    raise ValidationError("PDF 附件的页面内容结构无效。", code="invalid_pdf_contents")
            contents = page.get_contents()
            if contents is not None:
                # Force parsing instead of only loading the PDF header and page tree.
                _ = contents.operations


def validate_attachment(filename, data, content_type=None):
    """Validate uploaded or stored attachment bytes and return the canonical MIME type."""
    if (not filename or not filename.isprintable() or len(filename) > 180
            or PurePath(filename.replace("\\", "/")).name != filename):
        raise ValidationError("附件名称无效。", code="invalid_attachment_name")
    allowed = ATTACHMENT_FORMATS.get(PurePath(filename).suffix.lower())
    if allowed is None:
        raise ValidationError("附件只接受 PDF、PNG 或 JPEG。", code="invalid_attachment_extension")
    if not isinstance(data, (bytes, memoryview)) or not data:
        raise ValidationError("附件为空或文件内容缺失。", code="missing_attachment_bytes")
    if len(data) > ATTACHMENT_LIMIT:
        raise ValidationError("附件不能超过 2 MiB。", code="attachment_too_large")
    mime, file_format, start, end = allowed
    data = bytes(data)
    if content_type not in ("", None, "application/octet-stream", mime) or not data.startswith(start):
        raise ValidationError("文件内容与附件类型不符。", code="attachment_type_mismatch")
    tail = data.rstrip() if file_format == "PDF" else data
    if not tail.endswith(end):
        raise ValidationError(f"{file_format} 附件不完整或已截断。", code="truncated_attachment")
    try:
        if file_format == "PDF":
            validate_pdf(data)
        else:
            validate_image(data, file_format)
    except (PyPdfError, Image.DecompressionBombError, StructError, ZlibError, OSError, SyntaxError, ValueError, TypeError,
            KeyError, IndexError, AttributeError, OverflowError, RecursionError, NotImplementedError) as error:
        raise ValidationError(f"{file_format} 附件损坏或无法解析。", code="damaged_attachment") from error
    return mime
