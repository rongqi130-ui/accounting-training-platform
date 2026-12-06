from io import BytesIO

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import ContentStream, DecodedStreamObject, NameObject, NumberObject


def image_bytes(image_format):
    data = BytesIO()
    with Image.new("RGB", (32, 24), (23, 64, 120)) as image:
        image.save(data, image_format)
    return data.getvalue()


def pdf_bytes(*, corrupt_page=False):
    data = BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(width=100, height=100)
    if corrupt_page:
        page[NameObject("/Contents")] = NumberObject(42)
    else:
        contents = DecodedStreamObject()
        contents.set_data(b"0 0 10 10 re S\n")
        page.replace_contents(ContentStream(contents, writer))
    writer.write(data)
    return data.getvalue()


PNG = image_bytes("PNG")
JPEG = image_bytes("JPEG")
PDF = pdf_bytes()
AUDIT_TRUNCATED_PNG = b"\x89PNG\r\n\x1a\n\0\0\0\0IEND\xaeB`\x82"
