"""Small PDFs made by hand, so that the tests hold no binary files."""

import io
import zlib

from pypdf import PdfReader, PdfWriter


def assemble(objects: list[bytes]) -> bytes:
    """A PDF file from the bodies of its objects. The first one is the catalog."""
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    table = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n".encode()
    out += f"startxref\n{table}\n%%EOF\n".encode()
    return bytes(out)


def stream(content: bytes, extra: bytes = b"") -> bytes:
    return b"<< /Length %d %s>>\nstream\n%s\nendstream" % (len(content), extra, content)


def pdf_of(streams: list[bytes]) -> bytes:
    """One page for each content stream."""
    kids = " ".join(f"{4 + 2 * page} 0 R" for page in range(len(streams)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(streams)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for page, content in enumerate(streams):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * page} 0 R"
            " /Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )
        objects.append(content)
    return assemble(objects)


def writes(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()


def pdf(*pages: str) -> bytes:
    """A PDF with one line of text on each page."""
    return pdf_of([stream(writes(page)) for page in pages])


def encrypted_pdf() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf("secret"))))
    writer.encrypt("password", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def compressed_bomb(megabytes: int = 800) -> bytes:
    """A small file whose one page unpacks to a great deal of data."""
    pack = zlib.compressobj(9)
    piece = b" " * 1_000_000
    packed = b"".join(pack.compress(piece) for _ in range(megabytes)) + pack.flush()
    return pdf_of([stream(packed, b"/Filter /FlateDecode ")])
