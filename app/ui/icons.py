"""Minimal monochrome SVG icon set for Better Picture Style.

Rendered via QSvgRenderer at crisp HiDPI resolution with dynamic tinting.
"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer

_SVGS: dict[str, str] = {
    "aperture": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9.5"/>'
        '<path d="M14.31 8l5.74 9.94M9.69 8h11.48M7.38 12l5.74-9.94'
        'M9.69 16L3.95 6.06M14.31 16H2.83M16.62 12l-5.74 9.94"/>'
        "</svg>"
    ),
    "camera": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/>'
        '<circle cx="12" cy="13" r="4"/>'
        "</svg>"
    ),
    "refresh": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M21 12a9 9 0 1 1-2.64-6.36"/>'
        '<polyline points="21 3 21 9 15 9"/>'
        "</svg>"
    ),
    "info": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9.5"/>'
        '<line x1="12" y1="16" x2="12" y2="12"/>'
        '<circle cx="12" cy="8.2" r="0.6" fill="{color}"/>'
        "</svg>"
    ),
    "folder": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
        "</svg>"
    ),
    "image_plus": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="3" y="4" width="18" height="16" rx="2.5"/>'
        '<circle cx="8.5" cy="9.5" r="1.5"/>'
        '<path d="M21 15l-4.5-4.5L7 20"/>'
        "</svg>"
    ),
    "compare": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<line x1="12" y1="2" x2="12" y2="22"/>'
        "</svg>"
    ),
    "eye": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z"/>'
        '<circle cx="12" cy="12" r="3"/>'
        "</svg>"
    ),
    "strength": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 2.7l5.8 6.9a7.5 7.5 0 1 1-11.6 0L12 2.7z"/>'
        "</svg>"
    ),
    "brightness": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="4.2"/>'
        '<path d="M12 2.5v2.2M12 19.3v2.2M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6'
        'M2.5 12h2.2M19.3 12h2.2M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6"/>'
        "</svg>"
    ),
    "contrast": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M12 3a9 9 0 0 1 0 18z" fill="{color}" stroke="none"/>'
        "</svg>"
    ),
    "saturation": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="9.5" cy="10.5" r="4.5"/>'
        '<circle cx="14.5" cy="10.5" r="4.5"/>'
        '<circle cx="12" cy="14.8" r="4.5"/>'
        "</svg>"
    ),
    "reset": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/>'
        '<polyline points="3 3 3 8 8 8"/>'
        "</svg>"
    ),
    "save": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 3v12"/>'
        '<polyline points="7 11 12 16 17 11"/>'
        '<path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>'
        "</svg>"
    ),
    "send": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 19V5"/>'
        '<polyline points="6 11 12 5 18 11"/>'
        '<rect x="4" y="19" width="16" height="2" rx="1" fill="{color}" stroke="none"/>'
        "</svg>"
    ),
    "check": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2.2" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9.5"/>'
        '<polyline points="8.2 12.4 10.9 15 16 9.5"/>'
        "</svg>"
    ),
    "warn": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M10.3 3.9L2.2 18a2 2 0 0 0 1.7 3h16.2a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>'
        '<line x1="12" y1="9.5" x2="12" y2="14"/>'
        '<circle cx="12" cy="17.2" r="0.7" fill="{color}"/>'
        "</svg>"
    ),
    "tag": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V4h9l8.6 8.6a2 2 0 0 1 0 0.8z"/>'
        '<circle cx="7.5" cy="8.5" r="1.2" fill="{color}"/>'
        "</svg>"
    ),
    "plus": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" '
        'stroke-linecap="round">'
        '<line x1="12" y1="5" x2="12" y2="19"/>'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
        "</svg>"
    ),
    "file_text": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<line x1="8.5" y1="13" x2="15.5" y2="13"/>'
        '<line x1="8.5" y1="17" x2="13.5" y2="17"/>'
        "</svg>"
    ),
    "external": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
        '<polyline points="15 3 21 3 21 9"/>'
        '<line x1="10" y1="14" x2="21" y2="3"/>'
        "</svg>"
    ),
    "skip": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="5 5 14 12 5 19 5 5"/>'
        '<line x1="18.5" y1="5" x2="18.5" y2="19"/>'
        "</svg>"
    ),
    "usb": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 22V6"/>'
        '<polyline points="8.5 9.5 12 6 15.5 9.5"/>'
        '<circle cx="12" cy="19.5" r="2"/>'
        '<path d="M12 15l5-3.5V9.5"/>'
        '<rect x="15.5" y="7.5" width="3" height="3" rx="0.5"/>'
        '<path d="M12 17l-5-3.5V12"/>'
        '<circle cx="7" cy="10.5" r="1.5"/>'
        "</svg>"
    ),
}


def svg_pixmap(name: str, color: str = "#E6E8EE", size: int = 18, dpr: float = 2.0) -> QPixmap:
    svg = _SVGS[name].format(color=color)
    px = int(round(size * dpr))
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def svg_icon(name: str, color: str = "#E6E8EE", size: int = 18) -> QIcon:
    return QIcon(svg_pixmap(name, color=color, size=size))
