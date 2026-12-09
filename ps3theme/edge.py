"""PLAYSTATION Edge geometry from the .edge files of RAF themes.

File: u32 segment count, u32 0x10, u32 ?, u32 size; 0x80-byte segments (EdgeGeomPpuConfigInfo)
from 0x10. Compressed indices: FiveFury's algorithm (Hancapo/fivefury, Unlicense): control bits
(1 = explicit index), 2 bits per triangle, and explicit indices as deltas accumulated in 8 lanes.
X11Y11Z10 normals with x in the low bits (verified on RAF themes: unit length).
"""
import math
import struct

FMT_I16N, FMT_F32, FMT_F16, FMT_U8N, FMT_I16, FMT_X11Y11Z10N, FMT_U8, FMT_FIXED, FMT_UNITVEC = range(1, 10)
SEM_POSITION, SEM_NORMAL, SEM_TANGENT = 1, 2, 3
SEM_UV0 = 5


def _msb(data, bit, width):
    v = 0
    for i in range(width):
        a = bit + i
        v = (v << 1) | ((data[a >> 3] >> (7 - (a & 7))) & 1)
    return v


def _sext(v, w):
    return v - (1 << w) if v & (1 << (w - 1)) else v


def decompress_indices(raw, index_count):
    if index_count <= 0:
        return []
    n_exp, bias, ctrl_bytes = struct.unpack_from(">3H", raw, 0)
    bits = raw[6]
    tris = index_count // 3
    codes_off = 8 + ctrl_bytes
    exp_off = codes_off + (tris * 2 + 7) // 8
    acc = [0] * 8
    explicit = []
    for i in range(n_exp):
        lane = i & 7
        acc[lane] = (_msb(raw[exp_off:], i * bits, bits) - bias + acc[lane]) & 0xFFFF
        explicit.append(acc[lane])
    seq, nxt, ei = [], 0, 0
    for b in range(ctrl_bytes * 8):
        if (raw[8 + (b >> 3)] >> (7 - (b & 7))) & 1:
            seq.append(explicit[ei]); ei += 1
        else:
            seq.append(nxt); nxt += 1
    out, si = [], 0
    for t in range(tris):
        code = (raw[codes_off + (t >> 2)] >> (6 - 2 * (t & 3))) & 3
        if code == 3:
            out.extend(seq[si:si + 3]); si += 3
            continue
        if code == 2:
            out.extend((out[-2], out[-3], seq[si]))
        elif code == 1:
            out.extend((out[-1], out[-2], seq[si]))
        else:
            out.extend((out[-3], out[-1], seq[si]))
        si += 1
    return out[:index_count]


def parse_stream_desc(data, off):
    if not off:
        return None
    count, stride, blocks = data[off], data[off + 1], data[off + 2]
    attrs = []
    for i in range(count):
        v = data[off + 8 + 8 * i:off + 16 + 8 * i]
        # v[5] = vertexProgramSlotIndex: the RSX vertex program input the attribute is fed to
        a = dict(offset=v[0], fmt=v[1], comps=v[2], semantic=v[3], size=v[4], slot=v[5], fixed_block=v[6], fixed_bits=())
        if a["fmt"] == FMT_FIXED:
            fo = off + 8 + v[6]
            a["fixed_bits"] = tuple(data[fo:fo + 8])
        attrs.append(a)
    return dict(stride=stride, attrs=attrs)


def _decode_attr(raw, base, a, fixed_offsets):
    o, n, f = base + a["offset"], a["comps"], a["fmt"]
    if f == FMT_F32:
        return struct.unpack_from(">%df" % n, raw, o)
    if f == FMT_F16:
        return struct.unpack_from(">%de" % n, raw, o)
    if f == FMT_I16:
        return tuple(float(x) for x in struct.unpack_from(">%dh" % n, raw, o))
    if f == FMT_I16N:
        return tuple((x * 2.0 + 1.0) / 65535.0 for x in struct.unpack_from(">%dh" % n, raw, o))
    if f == FMT_U8:
        return tuple(float(x) for x in raw[o:o + n])
    if f == FMT_U8N:
        return tuple(x / 255.0 for x in raw[o:o + n])
    if f == FMT_X11Y11Z10N:
        v = struct.unpack_from(">I", raw, o)[0]
        return (max(-1.0, _sext(v & 0x7FF, 11) / 1023.0), max(-1.0, _sext((v >> 11) & 0x7FF, 11) / 1023.0),
                max(-1.0, _sext((v >> 22) & 0x3FF, 10) / 511.0))
    if f == FMT_UNITVEC:
        v = int.from_bytes(raw[o:o + 3], "big")
        p = ((v >> 14) & 0x3FF) / 511.5 - 1.0
        q = ((v >> 4) & 0x3FF) / 511.5 - 1.0
        r = math.sqrt(max(0.0, 1.0 - p * p - q * q)) * (1 if v & 1 else -1)
        miss = (v >> 2) & 3
        return (r, p, q) if miss == 0 else (p, r, q) if miss == 1 else (p, q, r)
    if f == FMT_FIXED:
        bits = a["fixed_bits"]
        packed = raw[o:o + a["size"]]
        vals, bo = [], 0
        for i in range(n):
            ib, fb = bits[2 * i], bits[2 * i + 1]
            w = ib + fb
            enc = _sext(_msb(packed, bo, w), w) if w else 0
            off = fixed_offsets[i] if i < len(fixed_offsets) else 0
            vals.append((enc + off) / float(1 << fb))
            bo += w
        return tuple(vals)
    raise ValueError("unsupported Edge attribute format: %d" % f)


def _decode_stream(raw, count, desc, fixed_offsets=()):
    out = {}
    fi = 0
    for a in desc["attrs"]:
        fo = ()
        if a["fmt"] == FMT_FIXED:
            fo = fixed_offsets[fi:fi + a["comps"]]
            fi += 4
        out.setdefault(a["semantic"], []).extend(
            _decode_attr(raw, v * desc["stride"], a, fo) for v in range(count))
    return out


class Segment:
    pass


def read_edge(data):
    nseg = struct.unpack(">I", data[:4])[0]
    segs = []
    for s in range(nseg):
        b = 0x10 + 0x80 * s
        u8 = lambda o: data[b + o]
        u16 = lambda o: struct.unpack_from(">H", data, b + o)[0]
        u32 = lambda o: struct.unpack_from(">I", data, b + o)[0]
        g = Segment()
        g.index_flavor = u8(6) >> 4
        g.skin_flavor = u8(6) & 0xF
        g.vertex_count, g.index_count = u16(8), u16(10)
        idx_ptr, idx_size = u32(0x10), u16(0x14) + u16(0x16)
        raw_idx = data[idx_ptr:idx_ptr + idx_size]
        if g.index_count == 0:
            g.indices = []
        elif g.index_flavor in (0, 1):   # uncompressed u16
            g.indices = list(struct.unpack_from(">%dH" % g.index_count, raw_idx, 0))
        else:
            g.indices = decompress_indices(raw_idx, g.index_count)
        sizes = [u16(0x20 + 2 * i) for i in range(6)]
        prim_ptr, sec_ptr = u32(0x18), u32(0x1C)
        rsx_ptr, rsx_size = u32(0x2C), u32(0x30)
        fixed_sizes = (u32(0x58), u32(0x5C))
        fixed_ptrs = (u32(0x60), u32(0x64))
        d_prim, d_sec, d_rsx = parse_stream_desc(data, u32(0x68)), parse_stream_desc(data, u32(0x6C)), \
            parse_stream_desc(data, u32(0x74))
        d_out = parse_stream_desc(data, u32(0x70))   # what the SPU writes for the RSX (after skinning)
        V = g.vertex_count
        attrs = {}

        def fixed(k):
            if not fixed_ptrs[k] or not fixed_sizes[k]:
                return ()
            raw = data[fixed_ptrs[k]:fixed_ptrs[k] + fixed_sizes[k]]
            return struct.unpack(">%di" % (len(raw) // 4), raw)

        # primary stream: with its own descriptor or, by default, f32×3 positions
        prim = data[prim_ptr:prim_ptr + sum(sizes[:3])]
        if d_prim:
            attrs.update(_decode_stream(prim, V, d_prim, fixed(0)))
        else:
            attrs[SEM_POSITION] = [struct.unpack_from(">3f", prim, 12 * v) for v in range(V)]
        if d_sec and sec_ptr:
            for k, v in _decode_stream(data[sec_ptr:sec_ptr + sum(sizes[3:])], V, d_sec, fixed(1)).items():
                attrs.setdefault(k, v)
        if d_rsx and rsx_ptr:
            for k, v in _decode_stream(data[rsx_ptr:rsx_ptr + rsx_size], V, d_rsx).items():
                attrs.setdefault(k, v)
        g.attrs = attrs
        # semantic -> RSX input slot; the SPU output and RSX-only descriptions are the ones the RSX reads
        slot_of = {SEM_POSITION: 0} if not d_prim else {}
        for d in (d_prim, d_sec, d_out, d_rsx):
            for a in (d["attrs"] if d else ()):
                slot_of[a["semantic"]] = a["slot"]
        g.slots = {slot_of[sem]: vals for sem, vals in attrs.items() if sem in slot_of}
        # skinning: 8 bytes/vertex = 4 × (u8 weight, u8 local index)
        g.joints, g.weights = None, None
        if g.skin_flavor:
            moff = (u16(0x34) // 48, u16(0x36) // 48)
            mcnt = (u16(0x38) // 48, u16(0x3A) // 48)
            sk_ptr, sk_size = u32(0x40), u16(0x3C) + u16(0x3E)
            sk = data[sk_ptr:sk_ptr + sk_size]
            single = len(sk) < V * 8
            remap = lambda i: moff[0] + i if i < mcnt[0] else moff[1] + i - mcnt[0]
            g.joints, g.weights = [], []
            for v in range(V):
                if single:
                    g.joints.append((remap(sk[v]), 0, 0, 0)); g.weights.append((1.0, 0, 0, 0))
                    continue
                e = sk[8 * v:8 * v + 8]
                if e[1] == 0xFF:
                    g.joints.append((0, 0, 0, 0)); g.weights.append((1.0, 0, 0, 0))
                else:
                    g.joints.append(tuple(remap(e[k]) for k in (1, 3, 5, 7)))
                    g.weights.append(tuple(e[k] / 255.0 for k in (0, 2, 4, 6)))
        segs.append(g)
    return segs
