"""Pure-Python zero-dependency QR Code SVG generator (Versions 1-6, Byte Mode, EC Level L)."""

from __future__ import annotations

# GF(256) with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _EXP[_i + 255] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_gen_poly(nsym: int) -> list[int]:
    g = [1]
    for i in range(nsym):
        ng = [0] * (len(g) + 1)
        for j, gj in enumerate(g):
            ng[j] ^= gj
            ng[j + 1] ^= _gf_mul(gj, _EXP[i])
        g = ng
    return g


def _rs_encode(data: list[int], nsym: int) -> list[int]:
    gen = _rs_gen_poly(nsym)
    res = data + [0] * nsym
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data) :]


# (version, total_data_codewords, ec_codewords_per_block, align_positions) - EC Level L, 1 block for V1-5, 2 blocks for V6
_VERSIONS = [
    (1, 19, 7, []),
    (2, 34, 10, [6, 18]),
    (3, 55, 15, [6, 22]),
    (4, 80, 20, [6, 26]),
    (5, 108, 26, [6, 30]),
    (6, 136, 18, [6, 34]),  # 2 blocks of 68 data + 18 EC each
]


def make_qr_matrix(text: str) -> list[list[bool]]:
    raw = text.encode("utf-8")
    chosen = None
    for ver, data_cw, ec_cw, align in _VERSIONS:
        if len(raw) + 2 <= data_cw:
            chosen = (ver, data_cw, ec_cw, align)
            break
    if chosen is None:
        raw = raw[:134]
        chosen = _VERSIONS[-1]

    ver, data_cw, ec_cw, align = chosen
    size = 17 + 4 * ver

    # Encode byte mode bitstream
    bits: list[int] = [0, 1, 0, 0]  # Byte mode indicator
    for b in range(7, -1, -1):
        bits.append((len(raw) >> b) & 1)
    for byte in raw:
        for b in range(7, -1, -1):
            bits.append((byte >> b) & 1)
    # Terminator
    for _ in range(min(4, data_cw * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)
    codewords = [
        sum(bits[i + j] << (7 - j) for j in range(8))
        for i in range(0, len(bits), 8)
    ]
    pad_bytes = [0xEC, 0x11]
    idx = 0
    while len(codewords) < data_cw:
        codewords.append(pad_bytes[idx % 2])
        idx += 1

    # Error correction & interleaving
    if ver < 6:
        ec = _rs_encode(codewords, ec_cw)
        final_cw = codewords + ec
    else:
        b1, b2 = codewords[:68], codewords[68:136]
        e1, e2 = _rs_encode(b1, ec_cw), _rs_encode(b2, ec_cw)
        final_cw = []
        for i in range(68):
            final_cw.extend([b1[i], b2[i]])
        for i in range(ec_cw):
            final_cw.extend([e1[i], e2[i]])

    grid = [[False] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            reserved[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r < 7 and 0 <= c < 7:
                    dark = r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4)
                    set_mod(fr + r, fc + c, dark)
                else:
                    set_mod(fr + r, fc + c, False)

    # Alignment patterns
    for ar in align:
        for ac in align:
            if reserved[ar][ac]:
                continue
            for r in range(-2, 3):
                for c in range(-2, 3):
                    set_mod(ar + r, ac + c, abs(r) == 2 or abs(c) == 2 or (r == 0 and c == 0))

    # Timing patterns
    for i in range(8, size - 8):
        set_mod(6, i, i % 2 == 0)
        set_mod(i, 6, i % 2 == 0)

    # Dark module & reserve format info
    set_mod(size - 8, 8, True)
    for i in range(9):
        if not reserved[8][i]:
            reserved[8][i] = True
        if not reserved[i][8]:
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Place data bits (zig-zag upward/downward)
    bit_stream = [(cw >> b) & 1 for cw in final_cw for b in range(7, -1, -1)]
    bi = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    val = bool(bit_stream[bi]) if bi < len(bit_stream) else False
                    bi += 1
                    # Mask pattern 0: (r + c) % 2 == 0
                    grid[r][c] = val ^ (((r + c) % 2) == 0)
        up = not up
        col -= 2

    # Format information for EC Level L (01) + Mask 0 (000) -> BCH + XOR 0x5412 = 0x77C4 (15 bits)
    fmt = 0x77C4
    for i in range(6):
        bit = bool((fmt >> (14 - i)) & 1)
        grid[8][i] = bit
        grid[size - 1 - i][8] = bit
    grid[8][7] = bool((fmt >> 8) & 1)
    grid[8][8] = bool((fmt >> 7) & 1)
    grid[7][8] = bool((fmt >> 6) & 1)
    for i in range(6):
        bit = bool((fmt >> (5 - i)) & 1)
        grid[5 - i][8] = bit
        grid[8][size - 6 + i] = bit
    grid[size - 7][8] = bool((fmt >> 7) & 1)

    return grid


def render_qr_svg(text: str, size_px: int = 180) -> str:
    matrix = make_qr_matrix(text)
    n = len(matrix)
    quiet = 2
    total = n + quiet * 2
    rects = []
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                rects.append(f'<rect x="{c + quiet}" y="{r + quiet}" width="1" height="1"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="{size_px}" height="{size_px}" shape-rendering="crispEdges" '
        f'style="background:#ffffff;border-radius:12px;display:block">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<g fill="#111111">{"".join(rects)}</g></svg>'
    )
