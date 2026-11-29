"""Pure-Python SVG QR code generator (ISO/IEC 18004, byte mode, ECC Level L)."""

from __future__ import annotations

# Versions 1..6 ECC-L capacity: (version, size, data_codewords, ec_codewords)
_VERSIONS: list[tuple[int, int, int, int]] = [
    (1, 21, 19, 7),
    (2, 25, 34, 10),
    (3, 29, 55, 15),
    (4, 33, 80, 20),
    (5, 37, 108, 26),
    (6, 41, 136, 18),  # Version 6-L uses 2 blocks of (68 data, 18 ec)
]

_ALIGNMENT_CENTERS: dict[int, list[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
}

# GF(256) with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        root = _EXP[i]
        for j, coeff in enumerate(poly):
            next_poly[j] ^= coeff
            next_poly[j + 1] ^= _gf_mul(coeff, root)
        poly = next_poly
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j, g in enumerate(gen):
                rem[i + j] ^= _gf_mul(g, coef)
    return rem[len(data) :]


def _encode_bytes(payload: bytes) -> tuple[int, int, list[int]]:
    # Byte mode: 4-bit mode (0100) + 8-bit length + payload + 4-bit terminator
    needed_bits = 4 + 8 + len(payload) * 8
    chosen = None
    for ver, size, data_cw, ec_cw in _VERSIONS:
        if needed_bits <= data_cw * 8:
            chosen = (ver, size, data_cw, ec_cw)
            break
    if chosen is None:
        # Truncate gracefully if an unusually long URL exceeds Version 6-L
        ver, size, data_cw, ec_cw = _VERSIONS[-1]
        payload = payload[: data_cw - 2]
    else:
        ver, size, data_cw, ec_cw = chosen

    bits: list[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)
    push(len(payload), 8)
    for b in payload:
        push(b, 8)
    # Terminator up to 4 zero bits
    term = min(4, data_cw * 8 - len(bits))
    bits.extend([0] * term)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes = [
        int("".join(str(b) for b in bits[i : i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]
    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(data_bytes) < data_cw:
        data_bytes.append(pad_bytes[idx % 2])
        idx += 1

    if ver == 6:
        # 2 blocks of 68 data + 18 EC
        b1, b2 = data_bytes[:68], data_bytes[68:]
        e1, e2 = _rs_remainder(b1, ec_cw), _rs_remainder(b2, ec_cw)
        interleaved: list[int] = []
        for i in range(68):
            interleaved.extend((b1[i], b2[i]))
        for i in range(ec_cw):
            interleaved.extend((e1[i], e2[i]))
        return ver, size, interleaved

    ec_bytes = _rs_remainder(data_bytes, ec_cw)
    return ver, size, data_bytes + ec_bytes


def _build_matrix(ver: int, size: int, codewords: list[int]) -> list[list[int]]:
    # -1 = empty, 0 = light, 1 = dark; track reserved modules separately
    grid = [[-1] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: int) -> None:
        grid[r][c] = val
        reserved[r][c] = True

    def place_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_mod(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_mod(r, c, 1)
                else:
                    set_mod(r, c, 0)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        set_mod(6, i, val)
        set_mod(i, 6, val)

    # Alignment patterns
    centers = _ALIGNMENT_CENTERS[ver]
    for r0 in centers:
        for c0 in centers:
            if reserved[r0][c0]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_mod(r0 + dr, c0 + dc, val)

    # Reserve format info + dark module
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(size - 8, size):
        reserved[8][i] = True
    for i in range(size - 7, size):
        reserved[i][8] = True
    set_mod(size - 8, 8, 1)

    # Data bits zig-zag
    bitstream: list[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bitstream.append((cw >> shift) & 1)

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    bit = bitstream[bit_idx] if bit_idx < len(bitstream) else 0
                    bit_idx += 1
                    grid[r][c] = bit ^ (1 if (r + c) % 2 == 0 else 0)  # Mask pattern 0
        upward = not upward
        col -= 2

    # Format info for ECC-L (01) + Mask 0 (000) -> 15-bit BCH + mask 0x5412 = 0b111011111000100
    fmt = 0b111011111000100
    fmt_bits = [(fmt >> i) & 1 for i in range(14, -1, -1)]
    coords_a = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    coords_b = [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + i) for i in range(8)]
    for b, (r, c) in zip(fmt_bits, coords_a):
        grid[r][c] = b
    for b, (r, c) in zip(fmt_bits, coords_b):
        grid[r][c] = b

    return grid


def render_qr_svg(data: str, box_size: int = 160) -> str:
    """Render a crisp, scannable SVG QR code for ``data``."""
    payload = (data or "https://khotels.ug/hotel/guest").encode("utf-8")
    ver, size, codewords = _encode_bytes(payload)
    matrix = _build_matrix(ver, size, codewords)
    quiet = 4
    total = size + quiet * 2
    paths: list[str] = []
    for r in range(size):
        for c in range(size):
            if matrix[r][c] == 1:
                paths.append(f"M{c + quiet},{r + quiet}h1v1h-1z")
    d_attr = "".join(paths)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="{box_size}" height="{box_size}" shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="#FFFFFF"/>'
        f'<path d="{d_attr}" fill="#111111"/>'
        f"</svg>"
    )
