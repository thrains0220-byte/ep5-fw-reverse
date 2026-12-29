"""Pack, validate, fit and preview the fixed 576-byte E-P5 ``EP5QLUT`` format.

V1 carries one neutral-preserving signed Q8 3x3 matrix, one 256-entry 10-bit
monotone brightness curve, a 14-byte UTF-8 style short name and two CRC32
fields. No field has a variable-length encoding and no allocation is required
to decode it. See ``docs/EP5_QLUT_FORMAT.md`` for the byte contract.
"""
from __future__ import annotations

from dataclasses import dataclass
import struct
import zlib

import numpy as np

from ep5studio.cube import Cube, sample_cube


MAGIC = b"EP5QLUT1"
VERSION = 1
HEADER_BYTES = 32
TOTAL_BYTES = 576
MATRIX_OFFSET = 0x20
MATRIX_Q8_BYTES = 18
NAME_OFFSET = 0x32
NAME_BYTES = 14
TONE_OFFSET = 0x40
TONE_ENTRIES = 256
TONE_BYTES = 512
PAYLOAD_OFFSET = 0x20
PAYLOAD_BYTES = 544
HEADER_CRC_OFFSET = 0x1C
HEADER_CRC_BYTES = 28
MATRIX_FORMAT_Q8 = 1
MAX_SLOT = 13
FLAG_REQUIRES_REBOOT = 1

_HEADER = struct.Struct("<8sHHIBBBBIII")
_MATRIX = struct.Struct("<9h")
_TONE = struct.Struct("<256H")
_LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float64)
_TONE_INPUTS = np.linspace(0.0, 1.0, TONE_ENTRIES)


def _integer(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f"{label} must be an integer")
    result = int(value)
    if not low <= result <= high:
        raise ValueError(f"{label} must be within {low}..{high}")
    return result


def _coerce_matrix(matrix):
    if isinstance(matrix, (bytes, bytearray, memoryview)):
        raw = bytes(matrix)
        if len(raw) != MATRIX_Q8_BYTES:
            raise ValueError("Q8 matrix must be exactly 18 bytes")
        values = _MATRIX.unpack(raw)
    else:
        try:
            items = list(matrix)
        except TypeError as exc:
            raise ValueError("expected nine Q8 matrix coefficients") from exc
        if len(items) != 9:
            raise ValueError("Q8 matrix must contain exactly nine coefficients")
        values = tuple(_integer(v, "Q8 matrix coefficient", -32768, 32767) for v in items)
    if any(type(v) is not int for v in values):
        values = tuple(int(v) for v in values)
    if any(not -32768 <= v <= 32767 for v in values):
        raise ValueError("Q8 matrix coefficients must fit signed 16-bit integers")
    for row in range(3):
        if sum(values[3 * row:3 * row + 3]) != 256:
            raise ValueError(f"Q8 matrix row {row} must sum to 256")
    return tuple(values)


def _coerce_tone(tone):
    if isinstance(tone, (bytes, bytearray, memoryview)):
        raw = bytes(tone)
        if len(raw) != TONE_BYTES:
            raise ValueError("tone curve must be exactly 512 bytes")
        values = _TONE.unpack(raw)
    else:
        try:
            items = list(tone)
        except TypeError as exc:
            raise ValueError("expected 256 tone entries") from exc
        if len(items) != TONE_ENTRIES:
            raise ValueError("tone curve must contain exactly 256 entries")
        values = tuple(_integer(v, "tone entry", 0, 1023) for v in items)
    if any(not 0 <= v <= 1023 for v in values):
        raise ValueError("tone entries must be within 0..1023")
    if any(b < a for a, b in zip(values, values[1:])):
        raise ValueError("tone curve must be nondecreasing")
    if values[0] != 0 or values[-1] != 1023:
        raise ValueError("tone curve must start at 0 and end at 1023")
    return tuple(int(v) for v in values)


def encode_name(name):
    """Encode one 1..14 byte UTF-8 style short name with NUL tail padding."""
    if not isinstance(name, str):
        raise ValueError("short name must be a string")
    if "\x00" in name:
        raise ValueError("short name must not contain NUL")
    try:
        raw = name.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("short name must be valid UTF-8") from exc
    if not raw:
        raise ValueError("short name must not be empty")
    if len(raw) > NAME_BYTES:
        raise ValueError(f"short name exceeds {NAME_BYTES} UTF-8 bytes")
    return raw + bytes(NAME_BYTES - len(raw))


def decode_name(raw):
    raw = bytes(raw)
    if len(raw) != NAME_BYTES:
        raise ValueError("short name slot must be exactly 14 bytes")
    end = raw.find(b"\x00")
    if end != -1:
        if any(raw[end:]):
            raise ValueError("short name has data after NUL padding")
        body = raw[:end]
    else:
        body = raw
    if not body:
        raise ValueError("short name must not be empty")
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("short name is not valid UTF-8") from exc


def normalize_q7(matrix):
    """Model the E-P5 Q7 row-sum and parity normalization at 0x7e230306.

    The exact pooling of low bits and row completion matches
    ``tools/verify_picture_matrix.py:normalize``.
    """
    try:
        items = [_integer(v, "Q7 matrix coefficient", -32768, 32767) for v in matrix]
    except TypeError as exc:
        raise ValueError("expected nine Q7 matrix coefficients") from exc
    if len(items) != 9:
        raise ValueError("Q7 matrix must contain exactly nine coefficients")
    a = list(items)
    a[1] &= ~1
    a[0] = 128 - a[1] - a[2]
    if (a[3] + a[5]) & 1:
        a[3] &= ~1
        a[5] &= ~1
    a[4] = 128 - a[3] - a[5]
    a[7] &= ~1
    a[8] = 128 - a[6] - a[7]
    return tuple(a)


def validate_q7_invariants(matrix):
    """Raise unless a packed Q7 matrix has E-P5 row sums and parity bits."""
    values = [_integer(v, "Q7 matrix coefficient", -32768, 32767) for v in matrix]
    if len(values) != 9:
        raise ValueError("Q7 matrix must contain nine coefficients")
    for row in range(3):
        if sum(values[3 * row:3 * row + 3]) != 128:
            raise ValueError(f"Q7 matrix row {row} must sum to 128")
    if values[1] & 1 or values[7] & 1 or (values[3] + values[5]) & 1:
        raise ValueError("Q7 matrix violates E-P5 parity constraints")
    return tuple(values)


def compose_q8_q7(base_q7, table_q8):
    """Compose a stock Q7 base matrix with a Q8 table, then normalize Q7.

    The base only needs row sums of 128; parity is enforced by normalization
    after the Q8 composition, matching the E-P5 consumer at 0x7e230447.
    """
    base = [_integer(v, "base Q7 coefficient", -32768, 32767) for v in base_q7]
    if len(base) != 9:
        raise ValueError("base Q7 matrix must contain nine coefficients")
    for row in range(3):
        if sum(base[3 * row:3 * row + 3]) != 128:
            raise ValueError(f"base Q7 matrix row {row} must sum to 128")
    table = _coerce_matrix(table_q8)
    composed = tuple(
        sum(table[3 * r + k] * base[3 * k + c] for k in range(3)) // 256
        for r in range(3) for c in range(3)
    )
    packed = normalize_q7(composed)
    validate_q7_invariants(packed)
    return composed, packed


def pack_q7(matrix):
    """Pack nine Q7 coefficients plus the trailing zero u16 into 20 bytes."""
    values = validate_q7_invariants(matrix)
    if any(not -32768 <= v <= 32767 for v in values):
        raise ValueError("Q7 matrix coefficients must fit signed 16-bit integers")
    return struct.pack("<9hH", *values, 0)


def q8_to_q7(matrix):
    """Convert a standalone Q8 table through an identity Q7 stock matrix."""
    identity = (128, 0, 0, 0, 128, 0, 0, 0, 128)
    _, packed = compose_q8_q7(identity, matrix)
    return packed


@dataclass(frozen=True)
class Qlut:
    """Validated in-memory form of one fixed 576-byte EP5QLUT record."""

    name: str
    matrix: tuple
    tone: tuple
    slot: int = 0
    flags: int = 0
    sequence: int = 1
    version: int = VERSION
    matrix_format: int = MATRIX_FORMAT_Q8
    tone_entries: int = 0

    def __post_init__(self):
        if not isinstance(self.version, (int, np.integer)) or isinstance(self.version, bool):
            raise ValueError("version must be an integer")
        version = _integer(self.version, "version", VERSION, VERSION)
        matrix_format = _integer(self.matrix_format, "matrix_format", MATRIX_FORMAT_Q8,
                                 MATRIX_FORMAT_Q8)
        tone_entries = _integer(self.tone_entries, "tone_entries", 0, 0)
        flags = _integer(self.flags, "flags", 0, 0)
        slot = _integer(self.slot, "slot", 0, MAX_SLOT)
        sequence = _integer(self.sequence, "sequence", 1, 0xFFFFFFFF)
        matrix = _coerce_matrix(self.matrix)
        if not isinstance(self.name, str):
            raise ValueError("short name must be a string")
        encode_name(self.name)
        tone = _coerce_tone(self.tone)
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "matrix_format", matrix_format)
        object.__setattr__(self, "tone_entries", tone_entries)
        object.__setattr__(self, "flags", flags)
        object.__setattr__(self, "slot", slot)
        object.__setattr__(self, "sequence", sequence)
        object.__setattr__(self, "matrix", matrix)
        object.__setattr__(self, "tone", tone)

    @property
    def short_name(self):
        return self.name

    @property
    def matrix_q8(self):
        return self.matrix

    @property
    def matrix_q7(self):
        return q8_to_q7(self.matrix)

    def pack(self):
        return pack_qlut(self.name, self.matrix, self.tone, slot=self.slot,
                         sequence=self.sequence, flags=self.flags)

    to_bytes = pack

    @classmethod
    def unpack(cls, data):
        return unpack_qlut(data)


EP5QLUT = Qlut


def pack_qlut(name, matrix, tone, *, slot=0, flags=0, sequence=1):
    """Validate fields and return one exact 576-byte EP5QLUT binary."""
    name_raw = encode_name(name)
    matrix_values = _coerce_matrix(matrix)
    tone_values = _coerce_tone(tone)
    slot = _integer(slot, "slot", 0, MAX_SLOT)
    flags = _integer(flags, "flags", 0, 0xFF)
    if flags != 0:
        raise ValueError("V1 requires flags to be 0")
    sequence = _integer(sequence, "sequence", 1, 0xFFFFFFFF)
    # Slot layout: [0x20..0x31] 18 B matrix, [0x32..0x3F] 14 B name.
    payload = _MATRIX.pack(*matrix_values) + name_raw + _TONE.pack(*tone_values)
    if len(payload) != PAYLOAD_BYTES:
        raise AssertionError("internal payload length error")
    payload_crc = zlib.crc32(payload) & 0xFFFFFFFF
    head = _HEADER.pack(MAGIC, VERSION, HEADER_BYTES, TOTAL_BYTES, slot, flags,
                        MATRIX_FORMAT_Q8, 0, sequence, payload_crc, 0)[:HEADER_CRC_BYTES]
    header_crc = zlib.crc32(head) & 0xFFFFFFFF
    data = head + struct.pack("<I", header_crc) + payload
    if len(data) != TOTAL_BYTES:
        raise AssertionError("internal EP5QLUT length error")
    return data


def unpack_qlut(data):
    """Strictly validate and decode one 576-byte EP5QLUT binary."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("EP5QLUT input must be bytes")
    raw = bytes(data)
    if len(raw) != TOTAL_BYTES:
        raise ValueError(f"EP5QLUT length must be exactly {TOTAL_BYTES} bytes, got {len(raw)}")
    if raw[:8] != MAGIC:
        raise ValueError("bad EP5QLUT magic")
    (magic, version, header_bytes, total_bytes, slot, flags, matrix_format,
     tone_entries, sequence, payload_crc, header_crc) = _HEADER.unpack(raw[:HEADER_BYTES])
    if version != VERSION:
        raise ValueError(f"unsupported EP5QLUT version {version}")
    if header_bytes != HEADER_BYTES:
        raise ValueError(f"bad header_bytes {header_bytes}")
    if total_bytes != TOTAL_BYTES:
        raise ValueError(f"bad total_bytes {total_bytes}")
    expected_header_crc = zlib.crc32(raw[:HEADER_CRC_BYTES]) & 0xFFFFFFFF
    if header_crc != expected_header_crc:
        raise ValueError("header CRC32 mismatch")
    if flags != 0:
        raise ValueError("EP5QLUT flags require reboot or use reserved bits")
    if matrix_format != MATRIX_FORMAT_Q8:
        raise ValueError(f"unsupported matrix format (matrix_format={matrix_format})")
    if tone_entries != 0:
        raise ValueError(f"unsupported tone entry mode (tone_entries={tone_entries})")
    if not 0 <= slot <= MAX_SLOT:
        raise ValueError(f"slot {slot} outside 0..{MAX_SLOT}")
    if sequence == 0:
        raise ValueError("sequence 0 is the unloaded/invalid sentinel")
    expected_payload_crc = zlib.crc32(raw[PAYLOAD_OFFSET:]) & 0xFFFFFFFF
    if payload_crc != expected_payload_crc:
        raise ValueError("payload CRC32 mismatch")
    matrix = _coerce_matrix(raw[MATRIX_OFFSET:MATRIX_OFFSET + MATRIX_Q8_BYTES])
    name = decode_name(raw[NAME_OFFSET:NAME_OFFSET + NAME_BYTES])
    tone = _coerce_tone(raw[TONE_OFFSET:TONE_OFFSET + TONE_BYTES])
    return Qlut(name, matrix, tone, slot=slot, flags=flags, sequence=sequence,
                version=version, matrix_format=matrix_format, tone_entries=tone_entries)


def validate_qlut(data):
    return unpack_qlut(data)


pack = pack_qlut
unpack = unpack_qlut


def _coerce_qlut_matrix(matrix):
    if isinstance(matrix, Qlut):
        return matrix.matrix
    return _coerce_matrix(matrix)


def _coerce_qlut_tone(tone):
    if isinstance(tone, Qlut):
        return tone.tone
    return _coerce_tone(tone)


def preview_qlut(rgb, matrix, tone=None):
    """Apply matrix then shared additive luma curve, clipping to display gamut.

    ``matrix`` accepts a Qlut, 18-byte Q8 payload or nine coefficients;
    ``tone`` accepts a Qlut, 512-byte table or 256 entries and may be omitted
    when ``matrix`` itself is a :class:`Qlut`. An explicit matrix is never
    replaced by a Qlut passed in the ``tone`` position.
    """
    if isinstance(matrix, Qlut):
        if tone is None:
            tone = matrix.tone
        matrix = matrix.matrix
    if isinstance(tone, Qlut):
        tone = tone.tone
    if tone is None:
        raise ValueError("tone curve is required when matrix is not a Qlut")
    coeff = np.asarray(_coerce_qlut_matrix(matrix), dtype=np.float64).reshape(3, 3)
    table = np.asarray(_coerce_qlut_tone(tone), dtype=np.float64) / 1023.0
    if (not isinstance(rgb, np.ndarray) or rgb.ndim < 1 or rgb.shape[-1] != 3 or not rgb.size
            or rgb.dtype.kind != "f" or not np.isfinite(rgb).all()
            or rgb.min() < 0 or rgb.max() > 1):
        raise ValueError("expected finite normalized floating point RGB")
    mixed = np.clip(rgb @ (coeff.T / 256.0), 0.0, 1.0)
    luma = mixed @ _LUMA
    mapped = np.interp(luma, _TONE_INPUTS, table)
    return np.clip(mixed + (mapped - luma)[..., None], 0.0, 1.0)


def _rgb8(rgb):
    return np.floor(rgb * 255.0 + 0.5 + 1e-12)


def _monotone_response(data):
    """Equal-weight isotonic regression, same pooling rule as picture_tone."""
    means, counts = [], []
    for value in data:
        means.append(float(value))
        counts.append(1)
        while len(means) >= 2 and means[-2] > means[-1]:
            count = counts[-2] + counts[-1]
            means[-2:] = [(means[-2] * counts[-2] + means[-1] * counts[-1]) / count]
            counts[-2:] = [count]
    return np.repeat(means, counts)


def _srgb_to_lab(rgb):
    c = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    x = 0.4124564 * linear[..., 0] + 0.3575761 * linear[..., 1] + 0.1804375 * linear[..., 2]
    y = 0.2126729 * linear[..., 0] + 0.7151522 * linear[..., 1] + 0.0721750 * linear[..., 2]
    z = 0.0193339 * linear[..., 0] + 0.1191920 * linear[..., 1] + 0.9503041 * linear[..., 2]
    x, y, z = x / 0.95047, y / 1.0, z / 1.08883
    eps = 216.0 / 24389.0
    delta = 6.0 / 29.0
    def f(t):
        return np.where(t > eps, np.cbrt(t), t / (3.0 * delta * delta) + 4.0 / 29.0)
    fx, fy, fz = f(x), f(y), f(z)
    return np.stack((116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)), axis=-1)


def delta_e76(lab_a, lab_b):
    """CIE76 Delta E between two Lab arrays of equal shape."""
    return np.sqrt(np.sum((lab_a - lab_b) ** 2, axis=-1))


def fit_tone_curve(cube):
    """Extract the neutral-axis monotone 256-point 10-bit brightness curve."""
    if not isinstance(cube, Cube):
        raise TypeError("expected Cube")
    gray = np.repeat(_TONE_INPUTS[:, None], 3, axis=1)
    target_luma = np.clip(sample_cube(cube, gray) @ _LUMA, 0.0, 1.0)
    response = np.clip(_monotone_response(target_luma), 0.0, 1.0)
    values = np.rint(1023.0 * response).astype(np.int32)
    values = np.clip(values, 0, 1023)
    values = np.maximum.accumulate(values)
    values[0] = 0
    values[-1] = 1023
    return tuple(int(v) for v in values)


def _fit_matrix_q8(cube, tone):
    side = max(33, cube.side)
    axis = np.linspace(0.0, 1.0, side)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    rgb = np.stack((r, g, b), axis=-1).reshape(-1, 3)
    target = sample_cube(cube, rgb)
    design = rgb[:, :2] - rgb[:, 2:]
    table = np.asarray(tone, dtype=np.float64) / 1023.0
    linear = np.eye(3, dtype=np.float64)
    for _ in range(4):
        mixed = rgb @ linear.T
        index = np.clip(mixed @ _LUMA, 0.0, 1.0)
        delta = np.interp(index, _TONE_INPUTS, table) - index
        adjusted = target - delta[:, None]
        two, *_ = np.linalg.lstsq(design, adjusted - rgb[:, 2:], rcond=None)
        updated = np.column_stack((two.T, 1.0 - two.sum(axis=0)))
        if np.max(np.abs(updated - linear)) < 1e-10:
            linear = updated
            break
        linear = updated
    continuous = linear * 256.0
    coeff = np.floor(continuous).astype(np.int64)
    for row in range(3):
        count = 256 - int(coeff[row].sum())
        if count < 0 or count > 3:
            raise ValueError("matrix rounding failed row sum constraint")
        order = np.argsort(-(continuous[row] - coeff[row]), kind="stable")
        coeff[row, order[:count]] += 1
    if np.any(coeff < -32768) or np.any(coeff > 32767) or np.any(coeff.sum(axis=1) != 256):
        raise ValueError("fitted Q8 coefficients exceed signed row constraints")
    return tuple(int(v) for v in coeff.reshape(-1))


def fit_qlut(cube, name, *, slot=0, sequence=1, flags=0):
    """Fit a normalized sRGB .cube to an EP5QLUT record and error report.

    Returns ``(qlut, report)`` where ``qlut`` is a validated :class:`Qlut`.
    """
    if not isinstance(cube, Cube):
        raise TypeError("expected Cube")
    tone = fit_tone_curve(cube)
    matrix = _fit_matrix_q8(cube, tone)
    qlut = Qlut(name, matrix, tone, slot=slot, flags=flags, sequence=sequence)
    data = qlut.pack()
    decoded = unpack_qlut(data)
    if decoded.pack() != data:
        raise AssertionError("EP5QLUT round trip failed during fit")

    seed = 20261208
    rgb = np.random.Generator(np.random.PCG64(seed)).random((65536, 3))
    target = sample_cube(cube, rgb)
    actual = preview_qlut(rgb, qlut)
    diff = actual - target
    abs8 = np.abs(_rgb8(actual) - _rgb8(target))
    lab_target = _srgb_to_lab(target)
    lab_actual = _srgb_to_lab(actual)
    de = delta_e76(lab_actual, lab_target)

    gray = np.repeat(_TONE_INPUTS[:, None], 3, axis=1)
    gray_target = sample_cube(cube, gray)
    gray_actual = preview_qlut(gray, qlut)
    gray_abs8 = np.abs(_rgb8(gray_actual) - _rgb8(gray_target))
    gray_de = delta_e76(_srgb_to_lab(gray_actual), _srgb_to_lab(gray_target))

    node_axis = np.linspace(0.0, 1.0, cube.side)
    b, g, r = np.meshgrid(node_axis, node_axis, node_axis, indexing="ij")
    nodes = np.stack((r, g, b), axis=-1).reshape(-1, 3)
    node_target = sample_cube(cube, nodes)
    node_actual = preview_qlut(nodes, qlut)
    node_error = int(np.max(np.abs(_rgb8(node_actual) - _rgb8(node_target))))
    gray_target_luma = np.clip(gray_target @ _LUMA, 0.0, 1.0)
    gray_max_spread = int(np.max(np.abs(_rgb8(gray_target) -
                                         _rgb8(np.repeat(gray_target_luma[:, None], 3, axis=1)))))
    header_crc = struct.unpack_from("<I", data, HEADER_CRC_OFFSET)[0]
    payload_crc = struct.unpack_from("<I", data, 0x18)[0]
    report = {
        "format": "EP5QLUT",
        "name": qlut.name,
        "slot": qlut.slot,
        "sequence": qlut.sequence,
        "file_bytes": len(data),
        "payload_crc32": f"{payload_crc:08x}",
        "header_crc32": f"{header_crc:08x}",
        "matrix_q8": list(qlut.matrix),
        "matrix_q7_normalized": list(qlut.matrix_q7),
        "tone_range": [int(qlut.tone[0]), int(qlut.tone[-1])],
        "tone_monotone": all(a <= b for a, b in zip(qlut.tone, qlut.tone[1:])),
        "cube_title": cube.title,
        "cube_side": cube.side,
        "validation_sampling": "uniform independent normalized sRGB, NumPy PCG64",
        "validation_seed": seed,
        "validation_sample_count": len(rgb),
        "delta_e_method": "CIE76, sRGB to XYZ D65 white, 2-degree observer",
        "rgb_rmse": float(np.sqrt(np.mean(diff ** 2))),
        "rgb_rmse_rgb8": float(np.sqrt(np.mean((255.0 * diff) ** 2))),
        "rgb8_rmse": float(np.sqrt(np.mean((255.0 * diff) ** 2))),
        "mean_rgb8_error": float(abs8.mean()),
        "p95_rgb8_pixel_max_error": float(np.percentile(abs8.max(axis=1), 95)),
        "max_rgb8_error": int(abs8.max()),
        "delta_e_mean": float(de.mean()),
        "delta_e_p95": float(np.percentile(de, 95)),
        "delta_e_max": float(de.max()),
        "gray_axis_sample_count": len(gray),
        "gray_axis_rgb_rmse": float(np.sqrt(np.mean((gray_actual - gray_target) ** 2))),
        "gray_axis_mean_rgb8_error": float(gray_abs8.mean()),
        "gray_axis_max_rgb8_error": int(gray_abs8.max()),
        "gray_axis_delta_e_mean": float(gray_de.mean()),
        "gray_axis_delta_e_max": float(gray_de.max()),
        "gray_axis_source_tint_max_rgb8": gray_max_spread,
        "gray_axis_check_ok": bool(gray_abs8.max() <= 2),
        "gray_axis_monotone_output": bool(np.all(np.diff(gray_actual[:, 0]) >= -1e-12)),
        "input_grid_side": cube.side,
        "input_grid_max_rgb8_error": node_error,
        "model": "Normalized display sRGB. Apply Q8 matrix with unit row sums, clip, "
                 "then add (curve(BT.601 luma)-luma) equally to RGB and clip. "
                 "Tone curve is extracted from the neutral axis by isotonic regression; "
                 "neutral-preserving matrix fitted by iterative least squares with "
                 "largest-remainder Q8 quantization. E-P5 ISP ordering and physical "
                 "JPEG output are unverified.",
        "hardware_verified": False,
    }
    return qlut, report


def compile_cube(source, name=None, *, slot=0, sequence=1, flags=0):
    """Compile a .cube text/bytes/Cube into ``(binary, report)``."""
    from ep5studio.cube import parse_cube
    if isinstance(source, Cube):
        cube = source
        fallback = cube.title
    else:
        cube = parse_cube(source)
        fallback = cube.title
    if name is None:
        candidate = fallback.strip()
        if not candidate:
            candidate = "CUBE"
        raw = candidate.encode("utf-8")[:NAME_BYTES]
        # Do not split a multibyte UTF-8 sequence when deriving a short name.
        candidate = raw.decode("utf-8", errors="ignore") or "CUBE"
        candidate = candidate.replace("\x00", "")
        name = candidate if candidate else "CUBE"
    qlut, report = fit_qlut(cube, name, slot=slot, sequence=sequence, flags=flags)
    return qlut.pack(), report
