"""Monochrome QR PNG, four-module quiet zone. No payload leaves this process."""
from io import BytesIO
import struct
import zlib

from vendor.qrcodegen import QrCode, DataTooLongError


def encode_png(text):
    raw = text.encode("ascii")
    if len(raw) > 2331:
        raise ValueError("use the copy button for a long invoice")
    try:
        qr = QrCode.encode_binary(raw, QrCode.Ecc.MEDIUM)
    except DataTooLongError as exc:
        raise ValueError("invoice too long for QR") from exc
    n = qr.get_size()
    scale = max(4, 500 // (n + 8))
    width = (n + 8) * scale
    image = BytesIO()
    image.write(b"\x89PNG\r\n\x1a\n")

    def chunk(kind, data):
        image.write(struct.pack(">I", len(data)))
        image.write(kind + data)
        image.write(struct.pack(">I", zlib.crc32(kind + data)))

    chunk(b"IHDR", struct.pack(">2I5B", width, width, 8, 0, 0, 0, 0))
    rows = bytearray()
    for y in range(-4, n + 4):
        line = b"".join((b"\x00" if qr.get_module(x, y) else b"\xff") * scale
                        for x in range(-4, n + 4))
        rows.extend((b"\x00" + line) * scale)
    chunk(b"IDAT", zlib.compress(bytes(rows)))
    chunk(b"IEND", b"")
    return image.getvalue()
