"""A2 pure-math backend: 33^3 LUT handling, simple adjustments, preview, PF3 export.

Axis convention everywhere: ``lut[r, g, b, channel]`` float32 in [0, 1], identical to
``pf3_codec.table_bytes_to_array`` (Canon index = (r*33 + g)*33 + b).
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from app.core import pf3_codec as pc

N = pc.TABLE_GRID                     # 33
LUMA_709 = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class LutError(pc.Pf3Error):
    """Error with a ``code`` (strings_ko.ERRORS key or pf3_codec code)."""


class CubeError(LutError):
    def __init__(self, message: str):
        super().__init__(message, "cube_invalid")


def user_error_key(exc: BaseException) -> str:
    """Resolve any A2 exception to a strings_ko.ERRORS key."""
    from app.core import strings_ko
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code in strings_ko.ERRORS:
        return code
    from app.core.registrar import map_exception_to_error_code
    return map_exception_to_error_code(exc)


# ---------------------------------------------------------------------------
# Adjustments
# ---------------------------------------------------------------------------
def _clamp(value: object, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(round(float(value)))))


@dataclass(frozen=True)
class Adjustments:
    strength: int = 100      # 0..100
    brightness: int = 0      # -50..+50 -> offset -0.25..+0.25
    contrast: int = 0        # -50..+50 -> gain 0.5..1.5
    saturation: int = 0      # -50..+50 -> factor 0.0..2.0

    def clamped(self) -> "Adjustments":
        return Adjustments(_clamp(self.strength, 0, 100), _clamp(self.brightness, -50, 50),
                           _clamp(self.contrast, -50, 50), _clamp(self.saturation, -50, 50))

    @property
    def is_identity(self) -> bool:
        return (self.strength == 100 and self.brightness == 0
                and self.contrast == 0 and self.saturation == 0)


# ---------------------------------------------------------------------------
# LUT basics
# ---------------------------------------------------------------------------
def identity_lut33() -> np.ndarray:
    axis = np.linspace(0.0, 1.0, N, dtype=np.float32)
    r, g, b = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack((r, g, b), axis=-1).astype(np.float32)


_IDENTITY = identity_lut33()
_IDENTITY.setflags(write=False)


def _check_lut(lut33: np.ndarray) -> np.ndarray:
    arr = np.asarray(lut33, dtype=np.float32)
    if arr.shape != (N, N, N, 3):
        raise LutError(f"LUT shape {arr.shape}; expected {(N, N, N, 3)}.", "pf3_table")
    return arr


def monotone_own(lut33: np.ndarray) -> np.ndarray:
    """Make output channel c non-decreasing along input axis c (Canon table spec).

    Mean of the forward running max and backward running min, the same projection
    Track B uses; already-monotone channels are returned unchanged.
    """
    out = np.array(lut33, dtype=np.float32, copy=True)
    for c in range(3):
        a = np.moveaxis(out[..., c], c, -1)
        up = np.maximum.accumulate(a, axis=-1)
        dn = np.minimum.accumulate(a[..., ::-1], axis=-1)[..., ::-1]
        out[..., c] = np.moveaxis(np.float32(0.5) * (up + dn), -1, c)
    return out


def apply_adjustments(lut33: np.ndarray, adj: Adjustments) -> np.ndarray:
    """Strength -> brightness -> contrast -> saturation (Rec.709 luma). Neutral steps are skipped.

    Strength, brightness and contrast keep each channel monotone along its own axis.
    Saturation mixes channels through luma, which can invert a channel when the source
    look has cross-channel terms, so its result is projected back to own-channel monotone.
    """
    a = adj.clamped()
    out = _check_lut(lut33).copy()
    if a.strength != 100:
        s = np.float32(a.strength / 100.0)
        out = (np.float32(1.0) - s) * _IDENTITY + s * out
    if a.brightness:
        out = out + np.float32(a.brightness / 200.0)
    if a.contrast:
        out = (np.clip(out, 0.0, 1.0) - 0.5) * np.float32(1.0 + a.contrast / 100.0) + 0.5
    if a.saturation:
        out = np.clip(out, 0.0, 1.0)
        y = (out @ LUMA_709)[..., None]
        out = y + (out - y) * np.float32(1.0 + a.saturation / 50.0)
        out = monotone_own(np.clip(out, 0.0, 1.0))
    return np.clip(out, 0.0, 1.0).astype(np.float32, copy=False)


# ---------------------------------------------------------------------------
# .cube parsing
# ---------------------------------------------------------------------------
_NUMERIC_START = re.compile(r"^[-+.\d]")


def _resample_axis(arr: np.ndarray, positions: np.ndarray, axis: int) -> np.ndarray:
    n = arr.shape[axis]
    pos = np.clip(positions, 0.0, n - 1)
    lo = np.minimum(np.floor(pos).astype(np.intp), n - 2)
    w = (pos - lo).astype(np.float32)
    shape = [1] * arr.ndim
    shape[axis] = -1
    a = np.take(arr, lo, axis=axis)
    b = np.take(arr, lo + 1, axis=axis)
    return a + (b - a) * w.reshape(shape)


def parse_cube_file(path: os.PathLike | str) -> tuple[np.ndarray, str]:
    """Standard 3D .cube (R fastest) -> (lut[r, g, b, c] 33^3 float32, title or stem)."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise CubeError(f"{path.name}: unreadable ({exc}).") from exc
    size = None
    title = ""
    dmin, dmax = [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
    rows: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if _NUMERIC_START.match(line):
            rows.append(line)
            continue
        parts = line.split()
        key = parts[0].upper()
        try:
            if key == "TITLE":
                m = re.search(r'"(.*)"', line)
                title = m.group(1) if m else " ".join(parts[1:])
            elif key == "LUT_3D_SIZE":
                size = int(parts[1])
            elif key == "LUT_1D_SIZE":
                raise CubeError(f"{path.name}: 1D .cube LUTs are not supported.")
            elif key == "DOMAIN_MIN":
                dmin = [float(v) for v in parts[1:4]]
            elif key == "DOMAIN_MAX":
                dmax = [float(v) for v in parts[1:4]]
        except (IndexError, ValueError) as exc:
            raise CubeError(f"{path.name}: malformed '{key}' line.") from exc
    if size is None or not 2 <= size <= 256:
        raise CubeError(f"{path.name}: missing or invalid LUT_3D_SIZE.")
    if len(dmin) != 3 or len(dmax) != 3 or any(hi <= lo for lo, hi in zip(dmin, dmax)):
        raise CubeError(f"{path.name}: invalid DOMAIN_MIN / DOMAIN_MAX.")
    if len(rows) != size ** 3:
        raise CubeError(f"{path.name}: expected {size ** 3} rows, found {len(rows)}.")
    try:
        values = np.array(" ".join(rows).split(), dtype=np.float32)
    except ValueError as exc:
        raise CubeError(f"{path.name}: non-numeric LUT data.") from exc
    if values.size != size ** 3 * 3 or not np.all(np.isfinite(values)):
        raise CubeError(f"{path.name}: malformed LUT rows.")

    # File order: for b: for g: for r  ->  [b, g, r, c]  ->  [r, g, b, c]
    lut = values.reshape(size, size, size, 3).transpose(2, 1, 0, 3)
    grid = np.linspace(0.0, 1.0, N, dtype=np.float64)
    for axis in range(3):
        pos = (grid - dmin[axis]) / (dmax[axis] - dmin[axis]) * (size - 1)
        if size == N and np.allclose(pos, np.arange(N)):
            continue
        lut = _resample_axis(lut, pos, axis)
    lut = np.clip(np.ascontiguousarray(lut, dtype=np.float32), 0.0, 1.0)
    clean = "".join(ch for ch in title if " " <= ch <= "~").strip()
    return lut, (clean or path.stem)


# ---------------------------------------------------------------------------
# Image preview (trilinear)
# ---------------------------------------------------------------------------
_POS = np.arange(256, dtype=np.float32) * np.float32((N - 1) / 255.0)
_LO = np.minimum(_POS.astype(np.int32), N - 2)
_FRAC = (_POS - _LO).astype(np.float32)[:, None]
_LO_R, _LO_G, _LO_B = _LO * (N * N), _LO * N, _LO
_OFFSETS = (0, 1, N, N + 1, N * N, N * N + 1, N * N + N, N * N + N + 1)


def apply_lut33_to_image(rgb_u8: np.ndarray, lut33: np.ndarray) -> np.ndarray:
    img = np.asarray(rgb_u8)
    if img.dtype != np.uint8 or img.ndim != 3 or img.shape[2] != 3:
        raise ValueError("expected (H, W, 3) uint8 RGB image")
    flat = np.ascontiguousarray(_check_lut(lut33)).reshape(-1, 3)
    h, w = img.shape[:2]
    pix = img.reshape(-1, 3)
    r, g, b = pix[:, 0], pix[:, 1], pix[:, 2]
    base = _LO_R[r] + _LO_G[g] + _LO_B[b]
    fr, fg, fb = _FRAC[r], _FRAC[g], _FRAC[b]
    c000, c001, c010, c011, c100, c101, c110, c111 = (flat[base + o] for o in _OFFSETS)
    c00 = c000 + (c001 - c000) * fb
    c01 = c010 + (c011 - c010) * fb
    c10 = c100 + (c101 - c100) * fb
    c11 = c110 + (c111 - c110) * fb
    c0 = c00 + (c01 - c00) * fg
    c1 = c10 + (c11 - c10) * fg
    out = c0 + (c1 - c0) * fr
    out = np.clip(out * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    return out.reshape(h, w, 3)


# ---------------------------------------------------------------------------
# Documents: load / export
# ---------------------------------------------------------------------------
def _table_to_float(data: bytes) -> np.ndarray:
    return pc.table_bytes_to_array(data).astype(np.float32) / np.float32(pc.TABLE_MAX)


@dataclass
class LutDocument:
    path: Path
    kind: str                                  # "pf3" | "cube"
    style_name: str
    table_a: np.ndarray                        # [r, g, b, c] float32 (preview uses table_b)
    table_b: np.ndarray
    props: Optional[dict[int, bytes]] = None   # PF3 only, None when Canon software unavailable
    raw_bytes: Optional[bytes] = None          # PF3 original bytes (lossless fast path)
    codec: object = field(default=None, repr=False)
    unavailable_code: Optional[str] = None     # why props could not be read

    @property
    def is_pf3(self) -> bool:
        return self.kind == "pf3"

    @property
    def is_cube(self) -> bool:
        return self.kind == "cube"

    @property
    def tables_available(self) -> bool:
        return self.is_cube or self.props is not None

    @property
    def preview_lut(self) -> np.ndarray:
        return self.table_b


def _discover_codec():
    """(codec, None) or (None, error code) without raising."""
    try:
        return pc.EdsCFParseCodec.from_environment(), None
    except pc.Pf3Error as exc:
        return None, exc.code
    except Exception:  # noqa: BLE001 - environment probing must never crash loading
        return None, "canon_dll_missing"


def load_lut_document(path: os.PathLike | str, codec=None) -> LutDocument:
    path = Path(path)
    if not path.is_file():
        raise LutError(f"{path.name}: not found.", "file_not_found")
    suffix = path.suffix.lower()
    if suffix == ".cube":
        lut, title = parse_cube_file(path)
        return LutDocument(path=path, kind="cube", style_name=title, table_a=lut, table_b=lut, codec=codec)
    if suffix != ".pf3":
        raise LutError(f"{path.name}: unsupported type.", "unsupported_file_type")

    pc.validate_pf3_envelope(path)
    raw = path.read_bytes()
    unavailable = None
    if codec is None:
        codec, unavailable = _discover_codec()
    if codec is None:
        # Fallback: envelope-valid PF3 can still be saved losslessly (byte copy),
        # but tables are unknown, so the preview stays neutral and adjustments are blocked.
        return LutDocument(path=path, kind="pf3", style_name=path.stem, table_a=_IDENTITY.copy(),
                           table_b=_IDENTITY.copy(), props=None, raw_bytes=raw,
                           unavailable_code=unavailable or "canon_dll_missing")
    props = codec.read_all(path)
    pc.check_properties(props)
    name = pc.extract_style_name(props[pc.STYLE_NAME_PROP]) or path.stem
    return LutDocument(path=path, kind="pf3", style_name=name,
                       table_a=_table_to_float(props[pc.TABLE_A]),
                       table_b=_table_to_float(props[pc.TABLE_B]),
                       props=dict(props), raw_bytes=raw, codec=codec)


def _atomic_copy_bytes(data: bytes, dst: Path) -> Path:
    pc.validate_pf3_envelope_bytes(data, dst.name)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        pc.validate_pf3_envelope(tmp)
        os.replace(tmp, dst)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return dst


def export_adjusted_pf3(doc: LutDocument, adj: Adjustments, style_name: Optional[str],
                        dst_path: os.PathLike | str, codec=None, base_style: str = "Standard") -> Path:
    """Write the adjusted style. Unchanged PF3 => exact byte copy; else Canon codec write."""
    dst = Path(dst_path)
    adj = adj.clamped()
    name = doc.style_name if style_name is None else style_name
    name_unchanged = pc.encode_style_name(name) == pc.encode_style_name(doc.style_name)

    if doc.is_pf3 and adj.is_identity and name_unchanged and doc.raw_bytes is not None:
        return _atomic_copy_bytes(doc.raw_bytes, dst)

    codec = codec or doc.codec
    if codec is None:
        codec, code = _discover_codec()
        if codec is None:
            raise LutError("Canon software is required to write this style.", code or "canon_dll_missing")

    if doc.is_pf3:
        if doc.props is None:
            raise LutError("PF3 tables are unavailable.", doc.unavailable_code or "canon_dll_missing")
        props = dict(doc.props)
        if not adj.is_identity:
            for prop, table in ((pc.TABLE_A, doc.table_a), (pc.TABLE_B, doc.table_b)):
                props[prop] = pc.array_to_table_bytes(apply_adjustments(table, adj))
    else:
        props = pc.generated_pf3_properties(base_style, name)
        table = pc.array_to_table_bytes(apply_adjustments(doc.table_b, adj))
        props[pc.TABLE_A] = table
        props[pc.TABLE_B] = table
    props[pc.STYLE_NAME_PROP] = pc.encode_style_name(name)
    result = codec.write_all(dst, props)
    return Path(result) if result is not None else dst


__all__ = [
    "Adjustments", "LutError", "CubeError", "LutDocument", "user_error_key",
    "identity_lut33", "monotone_own", "apply_adjustments", "parse_cube_file", "apply_lut33_to_image",
    "load_lut_document", "export_adjusted_pf3", "LUMA_709",
]
