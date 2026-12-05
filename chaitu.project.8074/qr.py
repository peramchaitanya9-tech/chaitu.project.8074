"""
Minimal pure-Python ISO/IEC 18004 QR Code SVG generator (Versions 1-4, Level L, Byte mode).
Generates crisp scannable SVG QR codes for LAN URLs with zero external dependencies.
"""

from __future__ import annotations

# (version, total_data_codewords, ec_codewords, align_centers)
_VERSION_SPECS = [
    (1, 19, 7, []),
    (2, 34, 10, [6, 18]),
    (3, 55, 15, [6, 22]),
    (4, 80, 20, [6, 26]),
]

# Precompute GF(256) exp/log tables for primitive polynomial 0x11d
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        next_poly = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            next_poly[j] ^= coeff
            next_poly[j + 1] ^= _gf_mul(coeff, root)
        poly = next_poly
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    res = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = res[i]
        if factor != 0:
            for j, g in enumerate(gen):
                res[i + j] ^= _gf_mul(g, factor)
    return res[len(data) :]


def _format_bits(mask: int) -> int:
    # EC Level L = 0b01
    data = (0b01 << 3) | (mask & 0b111)
    rem = data << 10
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= 0x537 << (shift - 10)
    return ((data << 10) | rem) ^ 0x5412


def _encode_bytes(payload: bytes) -> tuple[int, list[int]]:
    for version, data_cw, ec_cw, _ in _VERSION_SPECS:
        max_bytes = (data_cw * 8 - 12) // 8
        if len(payload) <= max_bytes:
            bits: list[int] = []
            # Mode 0100 (Byte)
            bits.extend([0, 1, 0, 0])
            # 8-bit character count
            for b in range(7, -1, -1):
                bits.append((len(payload) >> b) & 1)
            # Data bytes
            for byte in payload:
                for b in range(7, -1, -1):
                    bits.append((byte >> b) & 1)
            # Terminator (up to 4 zeros)
            term = min(4, data_cw * 8 - len(bits))
            bits.extend([0] * term)
            # Byte align
            while len(bits) % 8 != 0:
                bits.append(0)
            codewords = []
            for i in range(0, len(bits), 8):
                val = 0
                for bit in bits[i : i + 8]:
                    val = (val << 1) | bit
                codewords.append(val)
            pad_bytes = (0xEC, 0x11)
            p_idx = 0
            while len(codewords) < data_cw:
                codewords.append(pad_bytes[p_idx % 2])
                p_idx += 1
            ec = _rs_remainder(codewords, ec_cw)
            return version, codewords + ec
    raise ValueError("Payload too long for QR Version 1-4")


def _build_matrix(version: int, all_codewords: list[int]) -> list[list[int]]:
    size = 17 + 4 * version
    grid: list[list[int | None]] = [[None] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            func[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_func(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_func(r, c, 1)
                else:
                    set_func(r, c, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        set_func(6, i, val)
        set_func(i, 6, val)

    # Alignment patterns
    centers = _VERSION_SPECS[version - 1][3]
    for ar in centers:
        for ac in centers:
            if func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_func(ar + dr, ac + dc, val)

    # Dark module
    set_func(4 * version + 9, 8, 1)

    # Reserve format info cells
    for i in range(9):
        if not func[8][i]:
            set_func(8, i, 0)
        if not func[i][8]:
            set_func(i, 8, 0)
    for i in range(size - 8, size):
        if not func[8][i]:
            set_func(8, i, 0)
    for i in range(size - 7, size):
        if not func[i][8]:
            set_func(i, 8, 0)

    # Place data bits in zig-zag order
    bit_stream = []
    for cw in all_codewords:
        for b in range(7, -1, -1):
            bit_stream.append((cw >> b) & 1)

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[row][c]:
                    grid[row][c] = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    bit_idx += 1
        upward = not upward
        col -= 2

    # Evaluate masks 0..7
    def mask_cond(m: int, r: int, c: int) -> bool:
        if m == 0:
            return (r + c) % 2 == 0
        if m == 1:
            return r % 2 == 0
        if m == 2:
            return c % 3 == 0
        if m == 3:
            return (r + c) % 3 == 0
        if m == 4:
            return ((r // 2) + (c // 3)) % 2 == 0
        if m == 5:
            return ((r * c) % 2 + (r * c) % 3) == 0
        if m == 6:
            return (((r * c) % 2 + (r * c) % 3) % 2) == 0
        return (((r + c) % 2 + (r * c) % 3) % 2) == 0

    best_grid: list[list[int]] | None = None
    best_penalty = float("inf")

    for m in range(8):
        cand = [
            [
                (grid[r][c] ^ 1) if (not func[r][c] and mask_cond(m, r, c)) else int(grid[r][c] or 0)
                for c in range(size)
            ]
            for r in range(size)
        ]
        # Apply format bits
        fmt = _format_bits(m)
        fmt_bits = [(fmt >> i) & 1 for i in range(15)]  # LSB first
        # Top-left & top-right horizontal (bits 14..0 -> 7 left + 8 right)
        coords_h = [0, 1, 2, 3, 4, 5, 7, size - 8, size - 7, size - 6, size - 5, size - 4, size - 3, size - 2, size - 1]
        # Bottom-left & top-left vertical (bits 14..0 -> 7 bottom + 8 top)
        coords_v = [size - 1, size - 2, size - 3, size - 4, size - 5, size - 6, size - 7, 8, 7, 5, 4, 3, 2, 1, 0]
        for idx in range(15):
            bit = fmt_bits[14 - idx]
            cand[8][coords_h[idx]] = bit
            cand[coords_v[idx]][8] = bit

        penalty = _penalty_score(cand)
        if penalty < best_penalty:
            best_penalty = penalty
            best_grid = cand

    assert best_grid is not None
    return best_grid


def _penalty_score(grid: list[list[int]]) -> int:
    size = len(grid)
    score = 0
    # Rule 1: 5+ consecutive same-color modules in rows/cols
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if grid[r][c + 1] == v and grid[r + 1][c] == v and grid[r + 1][c + 1] == v:
                score += 3
    return score


def render_qr_svg(text: str, box_size: int = 8, border: int = 3) -> str:
    """Render text as a crisp white-backed SVG QR code."""
    version, codewords = _encode_bytes(text.encode("utf-8"))
    matrix = _build_matrix(version, codewords)
    n = len(matrix)
    dim = (n + border * 2) * box_size

    rects = []
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if val:
                x = (c + border) * box_size
                y = (r + border) * box_size
                rects.append(f'<rect x="{x}" y="{y}" width="{box_size}" height="{box_size}"/>')

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" shape-rendering="crispEdges">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<g fill="#0f172a">{"".join(rects)}</g>'
        f"</svg>"
    )
