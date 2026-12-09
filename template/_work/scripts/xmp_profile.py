"""Import-only Adobe Camera Raw / Lightroom XMP Creative Profile (crs:RGBTable) decoder.

Decodes embedded DNG/ACR 'big table' RGBTable payloads (Adobe Base85 -> u32 size + zlib ->
16-bit modular delta 3D LUT) and converts the declared color space to a 33^3 display-sRGB
T table compatible with build_T.py / build_lut.py (cache/G_T33.npy).

Policy boundaries (docs/product-direction.md §5.3):
  - Import ONLY (no XMP export).
  - Creative profiles with crs:RGBTable ONLY (no approximate develop-slider simulation;
    slider-only develop presets must use the standard Lightroom Hald/TIFF pipeline).
  - Security limits: <=16 MiB XML, <=8 MiB decompressed payload, DOCTYPE/ENTITY rejected,
    declared uncompressed size verified against actual zlib output.
"""
from __future__ import annotations

import hashlib
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import numpy as np

import color

CRS_NS = "http://ns.adobe.com/camera-raw-settings/1.0/"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"

# Exact 85-character Adobe DNG SDK (dng_big_table) Base85 alphabet.
ADOBE85_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-:+=^!/*?`'|()[]{}@%$#"
_ADOBE85_DECODE = {ch: idx for idx, ch in enumerate(ADOBE85_ALPHABET)}

MAX_XMP_BYTES = 16 * 1024 * 1024
MAX_BINARY_BYTES = 8 * 1024 * 1024

PRIMS = {0: "sRGB", 1: "AdobeRGB", 2: "ProPhoto", 3: "DisplayP3", 4: "Rec2020"}
GAMMAS = {0: "linear", 1: "sRGB", 2: "gamma1.8", 3: "gamma2.2", 4: "Rec2020"}

# Non-RGBTable develop keys that are NOT reproduced by direct RGBTable import.
_EXTRA_DEVELOP_PREFIXES = (
    "Exposure", "Contrast", "Highlights", "Shadows", "Whites", "Blacks",
    "ToneCurve", "Parametric", "HueAdjustment", "SaturationAdjustment", "LuminanceAdjustment",
    "Saturation", "Vibrance", "ColorGrade", "SplitToning", "Clarity", "Texture", "Dehaze",
    "Grain", "Lens", "Sharpen", "Sharpness", "Mask", "Correction", "Local",
    "CameraCalibration", "Temperature", "Tint",
)


# ---------------------------------------------------------------------------
# Color space conversion matrices (D65 linear sRGB <-> table primaries)
# ---------------------------------------------------------------------------
_W_D65 = color.WHITE  # [0.95047, 1.0, 1.08883]
_W_D50 = np.array([0.96422, 1.0, 0.82521], dtype=np.float64)
_M_BRADFORD = np.array([
    [0.8951, 0.2664, -0.1614],
    [-0.7502, 1.7135, 0.0367],
    [0.0389, -0.0685, 1.0296],
], dtype=np.float64)


def _bradford_adapt(src_white: np.ndarray, dst_white: np.ndarray) -> np.ndarray:
    src_cone = _M_BRADFORD @ src_white
    dst_cone = _M_BRADFORD @ dst_white
    scale = np.diag(dst_cone / src_cone)
    return np.linalg.inv(_M_BRADFORD) @ scale @ _M_BRADFORD


def _rgb_to_xyz_matrix(primaries_xy: tuple[tuple[float, float], ...], white_xyz: np.ndarray) -> np.ndarray:
    cols = []
    for x, y in primaries_xy:
        cols.append([x / y, 1.0, (1.0 - x - y) / y])
    m = np.array(cols, dtype=np.float64).T
    s = np.linalg.solve(m, white_xyz)
    return m * s[None, :]


_D50_TO_D65 = _bradford_adapt(_W_D50, _W_D65)
_PROPHOTO_D50_TO_XYZ = _rgb_to_xyz_matrix(((0.7347, 0.2653), (0.1596, 0.8404), (0.0366, 0.0001)), _W_D50)
_PROPHOTO_TO_XYZ_D65 = _D50_TO_D65 @ _PROPHOTO_D50_TO_XYZ
_DISPLAY_P3_TO_XYZ_D65 = _rgb_to_xyz_matrix(((0.680, 0.320), (0.265, 0.690), (0.150, 0.060)), _W_D65)
_REC2020_TO_XYZ_D65 = _rgb_to_xyz_matrix(((0.708, 0.292), (0.170, 0.797), (0.131, 0.046)), _W_D65)

_PRIM_TO_SRGB = {
    0: np.eye(3, dtype=np.float64),
    1: color.ADOBE2SRGB.astype(np.float64),
    2: color.XYZ2SRGB @ _PROPHOTO_TO_XYZ_D65,
    3: color.XYZ2SRGB @ _DISPLAY_P3_TO_XYZ_D65,
    4: color.XYZ2SRGB @ _REC2020_TO_XYZ_D65,
}
_SRGB_TO_PRIM = {k: np.linalg.inv(m) for k, m in _PRIM_TO_SRGB.items()}


def _rec2020_enc(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    a = 1.09929682680944
    b = 0.018053968510807
    av = np.abs(v)
    return np.sign(v) * np.where(av < b, 4.5 * av, a * (av ** 0.45) - (a - 1.0))


def _rec2020_dec(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    a = 1.09929682680944
    b = 0.018053968510807
    av = np.abs(v)
    return np.sign(v) * np.where(av < 4.5 * b, av / 4.5, ((av + (a - 1.0)) / a) ** (1.0 / 0.45))


def _gamma_encode(v: np.ndarray, gamma_id: int) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    if gamma_id == 0:
        return v
    if gamma_id == 1:
        return color.srgb_enc(v)
    if gamma_id == 2:
        return np.sign(v) * (np.abs(v) ** (1.0 / 1.8))
    if gamma_id == 3:
        return np.sign(v) * (np.abs(v) ** (1.0 / 2.2))
    if gamma_id == 4:
        return _rec2020_enc(v)
    raise ValueError(f"지원하지 않는 RGBTable gamma 코드: {gamma_id}")


def _gamma_decode(v: np.ndarray, gamma_id: int) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    if gamma_id == 0:
        return v
    if gamma_id == 1:
        return color.srgb_dec(v)
    if gamma_id == 2:
        return np.sign(v) * (np.abs(v) ** 1.8)
    if gamma_id == 3:
        return np.sign(v) * (np.abs(v) ** 2.2)
    if gamma_id == 4:
        return _rec2020_dec(v)
    raise ValueError(f"지원하지 않는 RGBTable gamma 코드: {gamma_id}")


# ---------------------------------------------------------------------------
# Pure-NumPy tetrahedral LUT interpolation (no scipy dependency)
# ---------------------------------------------------------------------------
def apply_lut_tetra(table: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """Tetrahedral interpolation on an (N, N, N, 3) table with R-major, B-minor axes."""
    n = table.shape[0]
    x = np.asarray(pts, dtype=np.float64)
    orig_shape = x.shape
    x = x.reshape(-1, 3)
    t = np.clip(x, 0.0, 1.0) * (n - 1)
    idx = np.clip(np.floor(t).astype(np.int64), 0, n - 2)
    f = t - idx
    r, g, b = f[:, 0], f[:, 1], f[:, 2]

    def v(dr: int, dg: int, db: int) -> np.ndarray:
        return table[idx[:, 0] + dr, idx[:, 1] + dg, idx[:, 2] + db]

    c000 = v(0, 0, 0)
    c111 = v(1, 1, 1)
    out = np.empty_like(x)
    conds = [
        (r >= g) & (g >= b),
        (r >= b) & (b > g),
        (b > r) & (r >= g),
        (g > r) & (r >= b),
        (g >= b) & (b > r),
        (b > g) & (g > r),
    ]
    seq = [
        ((1, 0, 0), (1, 1, 0), r, g, b),
        ((1, 0, 0), (1, 0, 1), r, b, g),
        ((0, 0, 1), (1, 0, 1), b, r, g),
        ((0, 1, 0), (1, 1, 0), g, r, b),
        ((0, 1, 0), (0, 1, 1), g, b, r),
        ((0, 0, 1), (0, 1, 1), b, g, r),
    ]
    done = np.zeros(len(x), dtype=bool)
    for cond, (p1, p2, wa, wb, wc) in zip(conds, seq):
        m = cond & ~done
        done |= m
        if not m.any():
            continue
        vp1 = v(*p1)[m]
        vp2 = v(*p2)[m]
        out[m] = (
            c000[m]
            + wa[m, None] * (vp1 - c000[m])
            + wb[m, None] * (vp2 - vp1)
            + wc[m, None] * (c111[m] - vp2)
        )
    return out.reshape(orig_shape)


def _grid(n: int) -> np.ndarray:
    axis = np.linspace(0.0, 1.0, n, dtype=np.float64)
    return np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), axis=-1)


# ---------------------------------------------------------------------------
# Adobe Base85 + zlib + RGBTable binary codec (decode; internal encoder for tests)
# ---------------------------------------------------------------------------
def adobe85_decode(text: str) -> bytes:
    """Decode Adobe DNG SDK Base85 (LSB-first 5-char groups -> 4-byte LE uint32)."""
    out = bytearray()
    digits: list[int] = []
    for ch in text:
        if ch.isspace():
            continue
        val = _ADOBE85_DECODE.get(ch)
        if val is None:
            raise ValueError(f"유효하지 않은 Adobe Base85 문자: {ch!r}")
        digits.append(val)
        if len(digits) == 5:
            n = digits[0] + digits[1] * 85 + digits[2] * 7225 + digits[3] * 614125 + digits[4] * 52200625
            if n > 0xFFFFFFFF:
                raise ValueError("Adobe Base85 32-bit 오버플로")
            out.extend(struct.pack("<I", n))
            digits.clear()
    if digits:
        if len(digits) == 1:
            raise ValueError("잘못된 Adobe Base85 부분 블록 (길이 1)")
        n = sum(d * (85 ** i) for i, d in enumerate(digits))
        if n > 0xFFFFFFFF:
            raise ValueError("Adobe Base85 부분 블록 32-bit 오버플로")
        out.extend(struct.pack("<I", n)[: len(digits) - 1])
    return bytes(out)


def _adobe85_encode(raw: bytes) -> str:
    """Internal helper for unit tests only (XMP export is intentionally not exposed)."""
    chars: list[str] = []
    for start in range(0, len(raw), 4):
        chunk = raw[start : start + 4]
        n = int.from_bytes(chunk.ljust(4, b"\x00"), "little")
        block = []
        for _ in range(5):
            block.append(ADOBE85_ALPHABET[n % 85])
            n //= 85
        chars.extend(block[: len(chunk) + 1])
    return "".join(chars)


def decode_rgb_table_binary(raw: bytes) -> tuple[np.ndarray, dict]:
    """Decode an uncompressed ACR/DNG RGBTable body into (samples[r,g,b,3], metadata)."""
    if len(raw) < 16 + 28:
        raise ValueError(f"RGBTable 바이너리가 너무 짧습니다 ({len(raw)} B)")
    kind, ver, dims, div = struct.unpack_from("<4I", raw, 0)
    if kind != 1 or dims != 3:
        raise ValueError(f"지원하지 않는 RGBTable 헤더: kind={kind}, dims={dims} (기대값: 1, 3)")
    if not (2 <= div <= 64):
        raise ValueError(f"허용 범위를 벗어난 RGBTable 격자 크기: {div} (허용: 2..64)")
    n_vals = (div ** 3) * 3
    table_bytes = n_vals * 2
    min_len = 16 + table_bytes + 28
    if len(raw) < min_len:
        raise ValueError(f"RGBTable 데이터 길이 부족: {len(raw)} B < {min_len} B (div={div})")
    deltas = np.frombuffer(raw, dtype="<i2", count=n_vals, offset=16).reshape(div, div, div, 3).astype(np.int64)
    idx = np.arange(div, dtype=np.int64)
    nominal = (idx * 0xFFFF + (div >> 1)) // (div - 1)
    nom = np.stack(np.meshgrid(nominal, nominal, nominal, indexing="ij"), axis=-1)
    samples = ((nom + deltas) & 0xFFFF).astype(np.float64) / 65535.0
    off = 16 + table_bytes
    prim_id, gam_id, gamut = struct.unpack_from("<3I", raw, off)
    min_amt, max_amt = struct.unpack_from("<2d", raw, off + 12)
    if prim_id not in PRIMS:
        raise ValueError(f"알 수 없는 RGBTable primaries 코드: {prim_id}")
    if gam_id not in GAMMAS:
        raise ValueError(f"알 수 없는 RGBTable gamma 코드: {gam_id}")
    meta = {
        "version": int(ver),
        "divisions": int(div),
        "primaries_id": int(prim_id),
        "primaries": PRIMS[prim_id],
        "gamma_id": int(gam_id),
        "gamma": GAMMAS[gam_id],
        "gamut": int(gamut),
        "min_amount": float(min_amt),
        "max_amount": float(max_amt),
        "trailing_bytes": int(len(raw) - (off + 28)),
    }
    return samples, meta


def _decompress_table_payload(encoded: str) -> tuple[bytes, dict]:
    packed = adobe85_decode(encoded)
    if len(packed) < 6:
        raise ValueError(f"Base85 디코드 결과가 너무 짧습니다 ({len(packed)} B)")
    declared_size = struct.unpack_from("<I", packed, 0)[0]
    if declared_size == 0 or declared_size > MAX_BINARY_BYTES:
        raise ValueError(
            f"선언된 압축 해제 크기({declared_size:,} B)가 허용 범위(1..{MAX_BINARY_BYTES:,} B)를 벗어났습니다"
        )
    decomp = zlib.decompressobj()
    try:
        raw = decomp.decompress(packed[4:], MAX_BINARY_BYTES + 1)
        if decomp.unconsumed_tail:
            raise ValueError(f"압축 해제 데이터가 보안 한도({MAX_BINARY_BYTES:,} B)를 초과했습니다")
        raw += decomp.flush()
    except zlib.error as exc:
        raise ValueError(f"RGBTable zlib 압축 해제 실패: {exc}") from exc
    if len(raw) > MAX_BINARY_BYTES:
        raise ValueError(f"압축 해제 크기({len(raw):,} B)가 보안 한도({MAX_BINARY_BYTES:,} B)를 초과했습니다")
    if len(raw) != declared_size:
        raise ValueError(
            f"압축 해제 크기 불일치: 선언={declared_size:,} B, 실제={len(raw):,} B"
        )
    return raw, {"declared_bytes": int(declared_size), "compressed_bytes": int(len(packed) - 4)}


def _collect_crs_properties(root: ET.Element) -> tuple[dict[str, str], list[str]]:
    """Collect simple crs:* attributes and text elements across the XMP document."""
    props: dict[str, str] = {}
    extra_keys: list[str] = []
    crs_prefix = f"{{{CRS_NS}}}"
    for el in root.iter():
        for k, v in el.attrib.items():
            if k.startswith(crs_prefix):
                short = k[len(crs_prefix):]
                props.setdefault(short, v)
                if any(short.startswith(p) for p in _EXTRA_DEVELOP_PREFIXES):
                    extra_keys.append(short)
        if el.tag.startswith(crs_prefix):
            short = el.tag[len(crs_prefix):]
            text = (el.text or "").strip()
            if text:
                props.setdefault(short, text)
            if any(short.startswith(p) for p in _EXTRA_DEVELOP_PREFIXES):
                extra_keys.append(short)
    return props, sorted(set(extra_keys))


def _foreign_table_digests(root: ET.Element) -> set[str]:
    """Digests of crs:Table_<MD5> blobs referenced by attributes other than crs:RGBTable.

    Real Lightroom/ACR sidecars store other big tables the same way, e.g. local-mask
    settings (crs:CompressedSettings="<MD5>") next to crs:Table_<MD5>; those are never LUTs.
    """
    crs_prefix = f"{{{CRS_NS}}}"
    digests: set[str] = set()
    for el in root.iter():
        for k, v in el.attrib.items():
            if not k.startswith(crs_prefix):
                continue
            short = k[len(crs_prefix):]
            if short == "RGBTable" or short.startswith("Table_"):
                continue
            value = v.strip()
            if re.fullmatch(r"[0-9A-Fa-f]{32}", value):
                digests.add(value.upper())
    return digests


def _find_unreferenced_rgb_table(table_entries: dict[str, str], foreign: set[str]) -> tuple[str | None, str | None, list[str]]:
    """Fallback when crs:RGBTable is absent: first crs:Table_* that really decodes as an RGBTable.

    Returns (encoded_payload, digest, skipped_notes)."""
    skipped: list[str] = []
    for key in sorted(table_entries):
        digest = key[6:].upper()
        if digest in foreign:
            skipped.append(f"{key}: 다른 설정(예: 로컬 마스크)이 참조하는 데이터")
            continue
        try:
            body, _ = _decompress_table_payload(table_entries[key])
            decode_rgb_table_binary(body)
        except ValueError as exc:
            skipped.append(f"{key}: RGBTable 아님 ({exc})")
            continue
        return table_entries[key], (digest if re.fullmatch(r"[0-9A-F]{32}", digest) else None), skipped
    return None, None, skipped


def _extract_profile_name(root: ET.Element, props: dict[str, str], fallback: str) -> str:
    if props.get("Name"):
        return props["Name"]
    crs_prefix = f"{{{CRS_NS}}}"
    for el in root.iter(f"{crs_prefix}Name"):
        for li in el.iter(f"{{{RDF_NS}}}li"):
            if li.text and li.text.strip():
                return li.text.strip()
    return fallback


def parse_xmp_creative_profile(path: str | Path) -> tuple[np.ndarray, dict]:
    """Parse an Adobe Creative Profile .xmp containing crs:RGBTable (import-only).

    Returns (raw_table_in_declared_space[div,div,div,3], metadata_dict).
    Raises ValueError for invalid XML, security violations, or slider-only presets without RGBTable.
    """
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"XMP 파일을 찾을 수 없습니다: {p}")
    size = p.stat().st_size
    if size > MAX_XMP_BYTES:
        raise ValueError(f"XMP 파일 크기({size:,} B)가 보안 한도({MAX_XMP_BYTES:,} B)를 초과했습니다")
    raw_bytes = p.read_bytes()
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)\b", raw_bytes, flags=re.IGNORECASE):
        raise ValueError("보안 정책 위반: DOCTYPE 또는 ENTITY 선언이 포함된 XML은 거부됩니다")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = raw_bytes.decode("utf-8", errors="replace")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"XMP XML 파싱 실패: {exc}") from exc

    props, extra_develop = _collect_crs_properties(root)
    table_ref = (props.get("RGBTable") or "").strip()
    table_entries = {k: v for k, v in props.items() if k.startswith("Table_")}

    encoded_payload = None
    digest_expected = None
    skipped_tables: list[str] = []
    if table_ref and re.fullmatch(r"[0-9A-Fa-f]{32}", table_ref):
        digest_expected = table_ref.upper()
        for k, v in table_entries.items():
            if k[6:].upper() == digest_expected:
                encoded_payload = v
                break
        if encoded_payload is None:
            raise ValueError(
                f"crs:RGBTable='{table_ref}' 이 참조하는 crs:Table_{table_ref} 데이터를 찾을 수 없습니다. "
                "테이블 본문 없이 해시만 참조하는 프로필(예: Adobe 앱 내부 테이블을 쓰는 카메라 매칭 프로필)은 "
                "직접 임포트할 수 없으니 표준 Lightroom Hald/TIFF 파이프라인을 사용하세요."
            )
    elif table_ref and len(table_ref) > 32:
        encoded_payload = table_ref
    elif table_entries:
        encoded_payload, digest_expected, skipped_tables = _find_unreferenced_rgb_table(
            table_entries, _foreign_table_digests(root))

    if not encoded_payload:
        note = f" (제외한 crs:Table_ 데이터 {len(skipped_tables)}건: {'; '.join(skipped_tables[:3])})" if skipped_tables else ""
        raise ValueError(
            "이 XMP 파일에는 crs:RGBTable 이 없습니다(현상 슬라이더 프리셋이거나 LUT 미포함 프로필). "
            "슬라이더 프리셋은 근사 변환 대신 표준 Lightroom Hald/TIFF 파이프라인을 사용하세요." + note
        )

    body, comp_meta = _decompress_table_payload(encoded_payload)
    samples, table_meta = decode_rgb_table_binary(body)

    warnings: list[str] = []
    digest_actual = hashlib.md5(body).hexdigest().upper()
    if digest_expected and digest_actual != digest_expected:
        # Some Adobe tables hash the compressed stream or header+body; warn instead of failing.
        packed = adobe85_decode(encoded_payload)
        if hashlib.md5(packed).hexdigest().upper() != digest_expected:
            warnings.append(
                f"crs:RGBTable 참조 해시({digest_expected})가 테이블 본문 MD5({digest_actual})와 다릅니다."
            )

    if abs(table_meta["min_amount"]) > 1e-6 or abs(table_meta["max_amount"] - 2.0) > 1e-6:
        warnings.append(
            f"프로필 Amount 범위({table_meta['min_amount']}..{table_meta['max_amount']})는 "
            "100% 기준 LUT 로만 임포트되며 가변 Amount 슬라이더는 재현되지 않습니다."
        )
    else:
        warnings.append("프로필의 가변 Amount 범위(min/max amount)는 고정 100% 로 임포트됩니다.")

    base_profile = props.get("CameraProfile") or props.get("BaseProfile")
    if base_profile and base_profile != "Adobe Standard":
        warnings.append(
            f"베이스 프로필 참조({base_profile!r})는 RGBTable 만으로 재현되지 않습니다. "
            "프로필 색감까지 포함하려면 Lightroom 표준 경로(Hald + 사진 TIFF)를 사용하세요."
        )
    if extra_develop:
        warnings.append(
            f"RGBTable 외의 현상 설정({', '.join(extra_develop[:8])}"
            f"{' ...' if len(extra_develop) > 8 else ''})은 직접 임포트에서 제외됩니다."
        )

    meta = {
        "source_file": str(p),
        "profile_name": _extract_profile_name(root, props, p.stem),
        "base_profile": base_profile,
        "digest_expected": digest_expected,
        "digest_md5": digest_actual,
        "extra_develop_keys": extra_develop,
        "warnings": warnings,
        **comp_meta,
        **table_meta,
    }
    return samples, meta


def convert_table_to_srgb33(samples: np.ndarray, primaries_id: int, gamma_id: int, target_n: int = 33) -> tuple[np.ndarray, dict]:
    """Convert an RGBTable in (primaries_id, gamma_id) space into an sRGB-encoded (target_n^3) T LUT."""
    if primaries_id not in _SRGB_TO_PRIM:
        raise ValueError(f"지원하지 않는 primaries 코드: {primaries_id}")
    srgb_grid = _grid(target_n)
    pts_srgb_lin = color.srgb_dec(srgb_grid)
    pts_prim_lin = pts_srgb_lin @ _SRGB_TO_PRIM[primaries_id].T
    in_out_of_gamut = float(((pts_prim_lin < -1e-4) | (pts_prim_lin > 1.0 + 1e-4)).any(axis=-1).mean())
    pts_table_enc = _gamma_encode(np.clip(pts_prim_lin, 0.0, 1.0), gamma_id)

    out_table_enc = apply_lut_tetra(samples, pts_table_enc)
    out_prim_lin = _gamma_decode(np.clip(out_table_enc, 0.0, 1.0), gamma_id)
    out_srgb_lin = out_prim_lin @ _PRIM_TO_SRGB[primaries_id].T
    out_clipped = float(((out_srgb_lin < 0.0) | (out_srgb_lin > 1.0)).any(axis=-1).mean())
    out_srgb_enc = np.clip(color.srgb_enc(np.clip(out_srgb_lin, 0.0, 1.0)), 0.0, 1.0)

    # Measure resampling fidelity between native grid size and target_n (e.g., 32^3 -> 33^3).
    div = samples.shape[0]
    src_grid = _grid(div)
    src_lin = _gamma_decode(src_grid, gamma_id) @ _PRIM_TO_SRGB[primaries_id].T
    in_srgb_mask = ((src_lin >= 0.0) & (src_lin <= 1.0)).all(axis=-1)
    resample_report: dict[str, float | int] = {"source_divisions": int(div), "target_divisions": int(target_n)}
    if in_srgb_mask.any():
        probe_srgb = np.clip(color.srgb_enc(np.clip(src_lin[in_srgb_mask], 0.0, 1.0)), 0.0, 1.0)
        direct_out_lin = _gamma_decode(np.clip(samples[in_srgb_mask], 0.0, 1.0), gamma_id) @ _PRIM_TO_SRGB[primaries_id].T
        direct_srgb = np.clip(color.srgb_enc(np.clip(direct_out_lin, 0.0, 1.0)), 0.0, 1.0)
        resampled_srgb = apply_lut_tetra(out_srgb_enc, probe_srgb)
        diff_8bit = np.abs(resampled_srgb - direct_srgb) * 255.0
        resample_report["resample_mae_8bit"] = round(float(diff_8bit.mean()), 4)
        resample_report["resample_max_8bit"] = round(float(diff_8bit.max()), 4)
    resample_report["input_gamut_clip_frac"] = round(in_out_of_gamut, 5)
    resample_report["output_srgb_clip_frac"] = round(out_clipped, 5)
    return out_srgb_enc.astype(np.float64), resample_report


def load_xmp_profile_as_srgb33(path: str | Path, target_n: int = 33) -> tuple[np.ndarray, dict]:
    """High-level helper: parse XMP Creative Profile and return (G_T33[33,33,33,3], report_dict)."""
    samples, meta = parse_xmp_creative_profile(path)
    g33, conv_report = convert_table_to_srgb33(samples, meta["primaries_id"], meta["gamma_id"], target_n=target_n)
    meta["conversion"] = conv_report
    meta["grid_vs_identity_meanabs_8bit"] = round(float(np.abs(g33 - _grid(target_n)).mean() * 255.0), 3)
    return g33, meta


if __name__ == "__main__":
    import json

    if len(sys.argv) < 2:
        sys.exit("Usage: xmp_profile.py <creative_profile.xmp>")
    try:
        g, info = load_xmp_profile_as_srgb33(sys.argv[1])
    except (OSError, ValueError) as exc:
        sys.exit(f"XMP 임포트 거부: {exc}")
    print(json.dumps({"shape": list(g.shape), **info}, indent=2, ensure_ascii=False))
