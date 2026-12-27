"""离线从 acoustic.svg 生成内嵌 PNG 帧的 Windows ICO。"""
from pathlib import Path
import struct
from PyQt5.QtCore import QBuffer, QIODevice, Qt
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtSvg import QSvgRenderer

SOURCE = Path(__file__).with_name("acoustic.svg")
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def frame(size):
    svg = SOURCE.read_text(encoding="utf-8-sig")
    if size <= 24:
        # 小尺寸加重波形，省略不足一像素的测量端线与点边框。
        svg = svg.replace('id="sensors"', 'id="sensors" opacity="0"')
        svg = svg.replace('stroke-width="8"', 'stroke-width="10"')
        svg = svg.replace('stroke-width="3"', 'stroke-width="0"')
    renderer = QSvgRenderer(svg.encode())
    if not renderer.isValid():
        raise ValueError("Invalid SVG")
    image = QImage(size*4, size*4, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not image.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).save(buf, "PNG"):
        raise RuntimeError("PNG encoding failed")
    return bytes(buf.data())


def build():
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    data = b""
    for size in SIZES:
        png = frame(size)
        offset = 6 + 16*len(SIZES) + len(data)
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        data += png
    SOURCE.with_suffix(".ico").write_bytes(header + data)


if __name__ == "__main__":
    build()
