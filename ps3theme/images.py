"""PS3 images: GTF (RSX textures of RAF scenes) and GIM (icons and previews in the P3T)."""
import io
import struct
import zlib
from PIL import Image

# CellGcm formats without the LN (0x20) and UN (0x40) bits
GCM_B8, GCM_A8R8G8B8 = 0x81, 0x85
GCM_DXT1, GCM_DXT23, GCM_DXT45 = 0x86, 0x87, 0x88


def _dds(w, h, fourcc, data):
    hdr = b"DDS " + struct.pack("<7I", 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x80000, h, w, len(data), 0, 1)
    hdr += b"\0" * 44 + struct.pack("<2I4s5I", 32, 4, fourcc, 0, 0, 0, 0, 0) + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    return hdr + data


def _morton_deswizzle(src, w, h, bpp):
    """RSX stores non-LN textures in Z order (powers of 2)."""
    out = bytearray(len(src))
    bw, bh = (w - 1).bit_length(), (h - 1).bit_length()

    def morton(x, y):
        r, o = 0, 0
        for bit in range(max(bw, bh)):
            if bit < bw:
                r |= ((x >> bit) & 1) << o
                o += 1
            if bit < bh:
                r |= ((y >> bit) & 1) << o
                o += 1
        return r

    for y in range(h):
        for x in range(w):
            s = morton(x, y) * bpp
            dd = (y * w + x) * bpp
            out[dd:dd + bpp] = src[s:s + bpp]
    return bytes(out)


_BPP = {GCM_B8: 1, GCM_A8R8G8B8: 4}


class RejectedTexture(ValueError):
    """A texture the firmware's GTF check refuses: the theme does not load on the console."""


def _remap(im, remap):
    """Applies the CellGcmTexture component remap (0xAAE4 = identity). Low byte: source of A,R,G,B (2 bits each,
    0=A 1=R 2=G 3=B); next byte: per output A,R,G,B, 0 = constant 0, 1 = constant 1, 2 = remapped."""
    if remap & 0xFFFF == 0xAAE4:
        return im
    a, r, g, b = im.split()[3], *im.split()[:3]
    src = [a, r, g, b]
    outs = []
    for k in range(4):   # outputs in A, R, G, B order
        sel = (remap >> (2 * k)) & 3
        mode = (remap >> (8 + 2 * k)) & 3
        if mode == 0:
            outs.append(Image.new("L", im.size, 0))
        elif mode == 1:
            outs.append(Image.new("L", im.size, 255))
        else:
            outs.append(src[sel])
    return Image.merge("RGBA", (outs[1], outs[2], outs[3], outs[0]))


def gtf_levels(data):
    """All mip levels of the first texture of a GTF file, as RGBA images (level 0 first)."""
    _ver, _size, ntex = struct.unpack(">3I", data[:12])
    _tid, off, tsize = struct.unpack(">3I", data[12:24])
    fmt, mips = data[24], max(1, data[25])
    remap = struct.unpack(">I", data[28:32])[0]
    w, h = struct.unpack(">HH", data[32:36])
    pitch = struct.unpack(">I", data[40:44])[0]
    base = fmt & ~0x60
    linear = bool(fmt & 0x20)
    # the firmware accepts only these formats (LN/UN bits aside) and dimensions 1-3; anything else fails the load
    if base not in (GCM_B8, GCM_A8R8G8B8, GCM_DXT1, GCM_DXT23, GCM_DXT45) or data[26] not in (1, 2, 3):
        raise RejectedTexture("%02x" % fmt)
    px = data[off:off + tsize]
    levels = []
    pos = 0
    for lv in range(mips):
        lw, lh = max(1, w >> lv), max(1, h >> lv)
        if base in (GCM_DXT1, GCM_DXT23, GCM_DXT45):
            bs = 8 if base == GCM_DXT1 else 16
            n = max(1, (lw + 3) // 4) * max(1, (lh + 3) // 4) * bs
            cc = {GCM_DXT1: b"DXT1", GCM_DXT23: b"DXT3", GCM_DXT45: b"DXT5"}[base]
            im = Image.open(io.BytesIO(_dds(lw, lh, cc, px[pos:pos + n]))).convert("RGBA")
        elif base in _BPP:
            bpp = _BPP[base]
            row = pitch if (linear and pitch) else lw * bpp
            n = row * lh
            raw = px[pos:pos + n]
            if linear:
                raw = b"".join(raw[y * row:y * row + lw * bpp] for y in range(lh))
            else:
                raw = _morton_deswizzle(raw, lw, lh, bpp)
            if base == GCM_A8R8G8B8:
                im = Image.frombuffer("RGBA", (lw, lh), raw, "raw", "ARGB", 0, 1).copy()
            else:
                im = Image.frombuffer("L", (lw, lh), raw, "raw", "L", 0, 1).convert("RGBA")
        levels.append(_remap(im, remap))
        pos += n
    return levels


def gtf_to_image(data):
    return gtf_levels(data)[0]


TEXTURE_POOL = 15 * 1024 * 1024   # video memory the firmware reserves for a theme's textures


class JpegError(ValueError):
    """An ext 0 texture that is not a JPEG: the firmware only has a JPEG decoder for them."""


def firmware_mip_buffer(level0, w):
    """The firmware's mip loop for a square power-of-two decoded JPEG, run as it is: each pass averages 2x2 texels
    (sum >> 2) taking the next row at the ORIGINAL width, writes (rows * width / 2) texels right after its source, and
    the next pass reads that output. Returns the whole buffer (level 0 + every pass), checked byte for byte against
    an RSX capture."""
    buf = bytearray(level0) + bytearray(w * w * 4)
    src, dst, rows = 0, w * w * 4, w
    while rows > 1:
        n = (rows * w) >> 1
        for i in range(n):
            p, q, o = src + 8 * i, src + 8 * i + 4 * w, dst + 4 * i
            for c in range(4):
                buf[o + c] = (buf[p + c] + buf[p + 4 + c] + buf[q + 4 + c] + buf[q + c]) >> 2
        src, dst, rows = dst, dst + 4 * n, rows >> 1
    return bytes(buf)


# ---------------------------------------------------------------- the firmware's JPEG decoder (cellJpgDec on the PPU)
# raf.prx decodes ext 0 textures with cellJpgDec on the PPU. Its libjpeg 6b core runs a Sony DCT method: an AltiVec
# IDCT working on 16-bit lanes (dct_table = the raw quantization table), no fancy upsampling (chroma is replicated, the
# merged upsampler) and an AltiVec YCbCr -> RGBA conversion. Everything below follows that code instruction by
# instruction (saturating 16-bit arithmetic included) and matches an RSX capture byte for byte.

ZIGZAG = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14,
          21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60,
          61, 54, 47, 55, 62, 63)

# per-coefficient prescale (Q15) of the AltiVec IDCT, rows 0..7
_PRESCALE = (
    (4095, 5681, 5351, 4816, 4095, 4816, 5351, 5681),
    (5681, 7880, 7422, 6680, 5681, 6680, 7422, 7880),
    (5351, 7422, 6992, 6292, 5351, 6292, 6992, 7422),
    (4816, 6680, 6292, 5663, 4816, 5663, 6292, 6680),
    (4095, 5681, 5351, 4816, 4095, 4816, 5351, 5681),
    (4816, 6680, 6292, 5663, 4816, 5663, 6292, 6680),
    (5351, 7422, 6992, 6292, 5351, 6292, 6992, 7422),
    (5681, 7880, 7422, 6680, 5681, 6680, 7422, 7880))
_PRESCALE_FLAT = tuple(v for row in _PRESCALE for v in row)
_C4, _T1, _T2, _T3 = 23170, 6518, 13573, 21895   # cos(pi/4), tan(pi/16), tan(2pi/16), tan(3pi/16) in Q15


def _s(x):
    """Signed 16-bit saturation (vaddshs / vsubshs / vmhraddshs)."""
    return -32768 if x < -32768 else 32767 if x > 32767 else x


def _mr(a, b, c):
    """vmhraddshs: ((a * b + 0x4000) >> 15) + c, saturated."""
    return _s(((a * b + 0x4000) >> 15) + c)


def _idct_1d(x0, x1, x2, x3, x4, x5, x6, x7):
    t8 = _s(_mr(_T1, x1, 0) - x7)
    t1 = _mr(_T1, x7, x1)
    t7 = _mr(_T3, x5, x3)
    t3 = _mr(-_T3, x3, x5)
    t5 = _s(x0 + x4)
    t0 = _s(x0 - x4)
    t4 = _s(_mr(_T2, x2, 0) - x6)
    t2 = _mr(_T2, x6, x2)
    t6 = _s(t8 + t3)
    t3 = _s(t8 - t3)
    t8 = _s(t1 - t7)
    t1 = _s(t1 + t7)
    t7 = _s(t5 + t2)
    t2 = _s(t5 - t2)
    t5 = _s(t0 + t4)
    t0 = _s(t0 - t4)
    t4 = _s(t8 - t3)
    t3 = _s(t8 + t3)
    return (_s(t7 + t1), _mr(_C4, t3, t5), _mr(_C4, t4, t0), _s(t2 + t6),
            _s(t2 - t6), _mr(-_C4, t4, t0), _mr(-_C4, t3, t5), _s(t7 - t1))


def _idct_block(coef, quant):
    """coef, quant: 64 values in natural order. Returns 64 samples (rows of 8)."""
    d = []
    for c, q, p in zip(coef, quant, _PRESCALE_FLAT):
        v = (c * q) & 0xFFFF                  # vmladduhm keeps the low 16 bits
        if v & 0x8000:
            v -= 0x10000
        d.append(_s(((v * p + 0x4000) >> 15)))
    cols = [_idct_1d(*d[c::8]) for c in range(8)]                  # vertical pass, one column at a time
    out = [0] * 64
    for r in range(8):
        row = _idct_1d(*(cols[c][r] for c in range(8)))           # horizontal pass
        for c in range(8):
            v = ((row[c] + 128 + 0x8000) & 0xFFFF) - 0x8000      # vadduhm, then vpkshus clamps to 0..255
            out[r * 8 + c] = 0 if v < 0 else 255 if v > 255 else v
    return out


def _ycc_rgba(y, cb, cr):
    """The AltiVec YCbCr -> RGB of cellJpgDec: Y * 32 + 16, chroma (C - 128) * 64, Q14 coefficients, >> 5."""
    y = (y << 5) + 16
    cb = (cb - 128) << 6
    cr = (cr - 128) << 6
    r = _mr(22970, cr, y) >> 5
    g = _mr(-5638, cb, _mr(-11700, cr, y)) >> 5
    b = _mr(29032, cb, y) >> 5
    return (0 if r < 0 else 255 if r > 255 else r, 0 if g < 0 else 255 if g > 255 else g,
            0 if b < 0 else 255 if b > 255 else b)


class _Bits:
    """Entropy-coded segment reader (byte stuffing removed by the caller, zeros past the end as libjpeg does)."""

    def __init__(self, data):
        self.d, self.p, self.acc, self.n = data, 0, 0, 0

    def _fill(self, k):
        while self.n < k:
            self.acc = ((self.acc << 8) | (self.d[self.p] if self.p < len(self.d) else 0)) & 0xFFFFFFFFFF
            self.p += 1
            self.n += 8

    def get(self, k):
        if k == 0:
            return 0
        self._fill(k)
        self.n -= k
        return (self.acc >> self.n) & ((1 << k) - 1)

    def huff(self, table):
        self._fill(16)
        length, sym = table[(self.acc >> (self.n - 16)) & 0xFFFF]
        if not length:
            raise JpegError("bad Huffman code")
        self.n -= length
        return sym


def _huff_lookup(counts, symbols):
    """16-bit lookahead table: next 16 bits -> (code length, symbol)."""
    table = [(0, 0)] * 65536
    code, k = 0, 0
    for length in range(1, 17):
        for _ in range(counts[length - 1]):
            lo = code << (16 - length)
            hi = lo + (1 << (16 - length))
            table[lo:hi] = [(length, symbols[k])] * (hi - lo)
            k += 1
            code += 1
        code <<= 1
    return table


def _extend(v, t):
    return v - (1 << t) + 1 if t and v < (1 << (t - 1)) else v


def _segments(data, pos):
    """Splits entropy-coded data at RST markers, undoing 0xFF00 stuffing. Returns (segments, end position)."""
    segs, cur, i = [], bytearray(), pos
    while i < len(data):
        b = data[i]
        if b != 0xFF:
            cur.append(b)
            i += 1
            continue
        m = data[i + 1] if i + 1 < len(data) else 0xD9
        if m == 0x00:
            cur.append(0xFF)
            i += 2
        elif 0xD0 <= m <= 0xD7:
            segs.append(bytes(cur))
            cur = bytearray()
            i += 2
        elif m == 0xFF:
            i += 1
        else:
            break
    segs.append(bytes(cur))
    return segs, i


def decode_jpeg(data):
    """Decodes a baseline or progressive JPEG as the console's firmware does. Returns an RGBA image (alpha 255)."""
    if data[:2] != b"\xff\xd8":
        raise JpegError()
    quant, huff, comps, restart = {}, {}, [], 0
    width = height = 0
    pos = 2
    while pos < len(data):
        if data[pos] != 0xFF:
            raise JpegError("bad marker")
        m = data[pos + 1]
        pos += 2
        if m == 0xFF or m == 0x01 or 0xD0 <= m <= 0xD7:
            pos -= 1 if m == 0xFF else 0
            continue
        if m == 0xD9:
            break
        seg_len = struct.unpack(">H", data[pos:pos + 2])[0]
        seg = data[pos + 2:pos + seg_len]
        pos += seg_len
        if m == 0xDB:
            i = 0
            while i < len(seg):
                pq, tq = seg[i] >> 4, seg[i] & 15
                n = 128 if pq else 64
                vals = struct.unpack(">64H", seg[i + 1:i + 129]) if pq else seg[i + 1:i + 65]
                t = [0] * 64
                for k in range(64):
                    t[ZIGZAG[k]] = vals[k]
                quant[tq] = t
                i += 1 + n
        elif m == 0xC4:
            i = 0
            while i < len(seg):
                tc, th = seg[i] >> 4, seg[i] & 15
                counts = seg[i + 1:i + 17]
                syms = seg[i + 17:i + 17 + sum(counts)]
                huff[(tc, th)] = _huff_lookup(counts, syms)
                i += 17 + sum(counts)
        elif m == 0xDD:
            restart = struct.unpack(">H", seg[:2])[0]
        elif m in (0xC0, 0xC1, 0xC2):   # baseline, extended and progressive Huffman
            if seg[0] != 8:
                raise JpegError("only 8-bit samples")
            height, width = struct.unpack(">HH", seg[1:5])
            for c in range(seg[5]):
                cid, hv, tq = seg[6 + 3 * c:9 + 3 * c]
                comps.append(dict(id=cid, h=hv >> 4, v=hv & 15, tq=tq))
            hmax, vmax = max(c["h"] for c in comps), max(c["v"] for c in comps)
            mcux, mcuy = _ceil(width, 8 * hmax), _ceil(height, 8 * vmax)
            for c in comps:
                c["bw"], c["bh"] = mcux * c["h"], mcuy * c["v"]
                c["coef"] = [[[0] * 64 for _ in range(c["bw"])] for _ in range(c["bh"])]   # uncoded blocks stay 0
        elif 0xC3 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            raise JpegError("unsupported JPEG process")
        elif m == 0xDA:
            if not comps:
                raise JpegError("scan before frame")
            sc = []
            for k in range(seg[0]):
                c = next(c for c in comps if c["id"] == seg[1 + 2 * k])
                c["dc"], c["ac"] = huff.get((0, seg[2 + 2 * k] >> 4)), huff.get((1, seg[2 + 2 * k] & 15))
                sc.append(c)
            n = seg[0]
            ss, se, ah, al = seg[1 + 2 * n], seg[2 + 2 * n], seg[3 + 2 * n] >> 4, seg[3 + 2 * n] & 15
            segs, pos = _segments(data, pos)
            _decode_scan(sc, segs, restart, width, height, max(c["h"] for c in comps), max(c["v"] for c in comps),
                         ss, se, ah, al)
    if not comps or len(comps) not in (1, 3):
        raise JpegError("unsupported component count")
    planes = []
    for c in comps:
        q = quant[c["tq"]]
        pw = c["bw"] * 8
        plane = [bytearray(pw) for _ in range(c["bh"] * 8)]
        for by, row in enumerate(c["coef"]):
            for bx, blk in enumerate(row):
                px = _idct_block(blk, q)
                for r in range(8):
                    plane[by * 8 + r][bx * 8:bx * 8 + 8] = bytes(px[r * 8:r * 8 + 8])
        planes.append(plane)
    hmax, vmax = max(c["h"] for c in comps), max(c["v"] for c in comps)
    out = bytearray(width * height * 4)
    o = 0
    if len(comps) == 1:
        yp = planes[0]
        for y in range(height):
            row = yp[y]
            for x in range(width):
                v = row[x]
                out[o:o + 4] = bytes((v, v, v, 255))
                o += 4
    else:
        yp, cbp, crp = planes
        sy = [(vmax // c["v"], hmax // c["h"]) for c in comps]
        for y in range(height):
            yrow = yp[y // sy[0][0]]
            cbrow = cbp[y // sy[1][0]]
            crrow = crp[y // sy[2][0]]
            for x in range(width):
                r, g, b = _ycc_rgba(yrow[x // sy[0][1]], cbrow[x // sy[1][1]], crrow[x // sy[2][1]])
                out[o:o + 4] = bytes((r, g, b, 255))
                o += 4
    return Image.frombuffer("RGBA", (width, height), bytes(out), "raw", "RGBA", 0, 1).copy()


def _ceil(a, b):
    return -(-a // b)


def _decode_scan(sc, segs, restart, width, height, hmax, vmax, ss=0, se=63, ah=0, al=0):
    """Huffman-decodes one scan (sequential, or one progressive pass as libjpeg's jdphuff.c does) into each
    component's coefficient blocks (natural order). A fully decoded progressive image ends with the same
    coefficients as a baseline one: libjpeg's block smoothing only acts while coefficient bits are missing."""
    if len(sc) == 1:   # non-interleaved: the component's own block grid, no MCU padding
        c = sc[0]
        mcus = [[(c, by, bx)] for by in range(_ceil(_ceil(height * c["v"], vmax), 8))
                for bx in range(_ceil(_ceil(width * c["h"], hmax), 8))]
    else:
        mcus = []
        for my in range(_ceil(height, 8 * vmax)):
            for mx in range(_ceil(width, 8 * hmax)):
                mcus.append([(c, my * c["v"] + by, mx * c["h"] + bx)
                             for c in sc for by in range(c["v"]) for bx in range(c["h"])])
    progressive = not (ss == 0 and se == 63 and ah == 0 and al == 0)
    per = restart if restart else len(mcus)
    for s in range(0, len(mcus), per):
        bits = _Bits(segs[s // per] if s // per < len(segs) else b"")
        for c in sc:
            c["pred"] = 0
        state = [0]   # EOBRUN
        for mcu in mcus[s:s + per]:
            for c, by, bx in mcu:
                blk = c["coef"][by][bx]
                if not progressive:
                    _block_sequential(bits, c, blk)
                elif ss == 0:
                    if ah == 0:
                        t = bits.huff(c["dc"])
                        c["pred"] += _extend(bits.get(t), t)
                        blk[0] = c["pred"] << al
                    elif bits.get(1):
                        blk[0] |= 1 << al
                elif ah == 0:
                    _block_ac_first(bits, c["ac"], blk, ss, se, al, state)
                else:
                    _block_ac_refine(bits, c["ac"], blk, ss, se, al, state)


def _block_sequential(bits, c, blk):
    t = bits.huff(c["dc"])
    c["pred"] += _extend(bits.get(t), t)
    blk[0] = c["pred"]
    k = 1
    while k < 64:
        rs = bits.huff(c["ac"])
        r, sz = rs >> 4, rs & 15
        if sz == 0:
            if r != 15:
                break
            k += 16
            continue
        k += r
        if k > 63:
            break
        blk[ZIGZAG[k]] = _extend(bits.get(sz), sz)
        k += 1


def _block_ac_first(bits, table, blk, ss, se, al, state):
    if state[0] > 0:
        state[0] -= 1
        return
    k = ss
    while k <= se:
        rs = bits.huff(table)
        r, sz = rs >> 4, rs & 15
        if sz:
            k += r
            if k > 63:
                break
            blk[ZIGZAG[k]] = _extend(bits.get(sz), sz) << al
        elif r == 15:
            k += 15
        else:
            state[0] = (1 << r) + bits.get(r) - 1
            break
        k += 1


def _block_ac_refine(bits, table, blk, ss, se, al, state):
    p1, m1 = 1 << al, -1 << al
    k = ss
    if state[0] == 0:
        while k <= se:
            rs = bits.huff(table)
            r, sz = rs >> 4, rs & 15
            if sz:
                sz = p1 if bits.get(1) else m1
            elif r != 15:
                state[0] = (1 << r) + bits.get(r)
                break
            while k <= se:                       # skip r zero-history coefficients, correcting nonzero ones
                pos = ZIGZAG[k]
                if blk[pos]:
                    if bits.get(1) and not blk[pos] & p1:
                        blk[pos] += p1 if blk[pos] >= 0 else m1
                else:
                    r -= 1
                    if r < 0:
                        break
                k += 1
            if sz and k <= 63:
                blk[ZIGZAG[k]] = sz
            k += 1
    if state[0] > 0:
        while k <= se:
            pos = ZIGZAG[k]
            if blk[pos] and bits.get(1) and not blk[pos] & p1:
                blk[pos] += p1 if blk[pos] >= 0 else m1
            k += 1
        state[0] -= 1


def jpeg_levels(data):
    """An ext 0 texture as the firmware loads it: decoded to RGBA with alpha 255 (the RSX remap 0xAA93 reads those
    bytes as RGBA). A square power-of-two image gets log2(size) + 1 mip levels, which the RSX reads packed one after
    another from the firmware's mip buffer. Returns (levels, bytes allocated)."""
    im = decode_jpeg(data)
    w, h = im.size
    if w != h or w & (w - 1):
        return [im], w * h * 4
    buf = firmware_mip_buffer(im.tobytes(), w)
    levels, pos, side = [], 0, w
    while side >= 1:
        levels.append(Image.frombuffer("RGBA", (side, side), buf[pos:pos + side * side * 4], "raw", "RGBA", 0, 1).copy())
        pos += side * side * 4
        side >>= 1
    return levels, 2 * w * w * 4


def gim_to_image(data):
    """Big-endian GIM (PS3): finds the image block (id 0x04) and decodes RGBA8888/5650/5551/4444."""
    if data[:2] == b"\x78\xda":
        data = zlib.decompress(data)
    if not data.startswith(b".GIM1.00"):
        raise ValueError("not a GIM")
    pos = 0x10
    while pos < len(data):
        bid, _unk, size, nxt, dat = struct.unpack(">HHIII", data[pos:pos + 16])
        if bid == 0x04:
            ib = pos + dat
            (hsz, _ref, fmt, order, w, h, _bpp, _pw, _ph, _pal, _pal2, _x, plane_mask, lvl_type,
             lvl_cnt, frm_type, frm_cnt) = struct.unpack(">HHHHHHHHHHHHHHHHH", data[ib:ib + 34])
            pix_off = struct.unpack(">I", data[ib + 0x1C:ib + 0x20])[0]
            p = ib + pix_off
            if fmt == 3:
                raw = data[p:p + w * h * 4]
                return Image.frombuffer("RGBA", (w, h), raw, "raw", "RGBA", 0, 1).copy()
            if fmt in (0, 1, 2):
                n = w * h
                vals = struct.unpack(">%dH" % n, data[p:p + 2 * n])
                im = Image.new("RGBA", (w, h))
                pix = []
                for v in vals:
                    if fmt == 0:
                        pix.append(((v & 31) << 3, ((v >> 5) & 63) << 2, ((v >> 11) & 31) << 3, 255))
                    elif fmt == 1:
                        pix.append(((v & 31) << 3, ((v >> 5) & 31) << 3, ((v >> 10) & 31) << 3, 255 if v >> 15 else 0))
                    else:
                        pix.append(((v & 15) << 4, ((v >> 4) & 15) << 4, ((v >> 8) & 15) << 4, ((v >> 12) & 15) << 4))
                im.putdata(pix)
                return im
            raise ValueError("unsupported GIM format: %d" % fmt)
        if size == 0:
            break
        pos += nxt if bid in (0x02, 0x03) else size
    raise ValueError("GIM without an image block")
