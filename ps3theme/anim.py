"""Reader for Edge Animation EA03 (.anim) and ES01 skeletons (.skel) in PS3 RAF themes.
Format per the specification in jwfeniello/dynamicthemer docs/ea03-format.md and docs/formats.md."""
import struct, math

EXP_BIAS = [128] + [128 - (1 << (e - 1)) for e in range(1, 16)]


class BitReader:
    def __init__(self, data, start=0):
        self.d = data
        self.p = start * 8

    def read(self, n):
        v = 0
        for _ in range(n):
            byte = self.d[self.p >> 3]
            v = (v << 1) | ((byte >> (7 - (self.p & 7))) & 1)
            self.p += 1
        return v


def spec_components(word):
    comps = []
    for shift in (22, 12, 2):
        c = (word >> shift) & 0x3FF
        comps.append(((c >> 9) & 1, (c >> 5) & 0xF, c & 0x1F))
    return comps, word & 3


def dequant(v, s, e, m):
    if e == 0 and m == 0:
        return 0.0
    if e > 0:
        exp = ((v >> m) & ((1 << e) - 1)) + EXP_BIAS[e]
        mant = (v & ((1 << m) - 1)) << (23 - m) if m <= 23 else (v & ((1 << m) - 1)) >> (m - 23)
        sign = (v >> (m + e)) & ((1 << s) - 1) if s else 0
        if exp < 0:
            return 0.0
        if exp >= 256:
            exp, mant = 0xFF, 0x7FFFFF
        return struct.unpack(">f", struct.pack(">I", (sign << 31) | (exp << 23) | mant))[0]
    if s:
        if v & (1 << m):
            v |= ~((1 << m) - 1)
            v = v  # Python: negative integer after the OR
        return v / float((1 << m) - 1)
    return v / float((1 << m) - 1)


def read_spec_value(br, spec_word, kind):
    comps, extra = spec_components(spec_word)
    vals = []
    for s, e, m in comps:
        w = s + e + m
        v = br.read(w) if w else 0
        vals.append(dequant(v, s, e, m))
    if kind == "R":
        drop = extra
        q = [0.0] * 4
        others = [i for i in range(4) if i != drop]
        for i, val in zip(others, vals):
            q[i] = val
        q[drop] = math.sqrt(max(0.0, 1.0 - sum(x * x for x in vals)))
        return tuple(q)
    return tuple(vals)


def read_smallest3(br):
    v = br.read(48)
    i = v & 3
    a = (v >> 32) & 0x7FFF
    b = (v >> 17) & 0x7FFF
    c = (v >> 2) & 0x7FFF
    f = lambda x: (x - 16383.5) / 23169.77
    vals = [f(a), f(b), f(c)]
    q = [0.0] * 4
    others = [k for k in range(4) if k != i]
    for k, val in zip(others, vals):
        q[k] = val
    q[i] = math.sqrt(max(0.0, 1.0 - sum(x * x for x in vals)))
    return tuple(q)


def rel(d, off):
    v = struct.unpack(">I", d[off:off + 4])[0]
    return off + v if v else 0


def align(x, a):
    return (x + a - 1) & ~(a - 1)


class Animation:
    def __init__(self, d):
        assert d[:4] == b"EA03", d[:4]
        self.d = d
        self.duration, self.fps = struct.unpack(">ff", d[4:12])
        (self.header_size, self.num_joints, self.num_frames, self.num_sets, _eval,
         cR, cT, cS, cU, aR, aT, aS, aU, self.flags) = struct.unpack(">14H", d[0x0C:0x28])
        self.counts = dict(cR=cR, cT=cT, cS=cS, cU=cU, aR=aR, aT=aT, aS=aS, aU=aU)
        # channel tables from 0x60
        p = 0x60
        self.tables = {}
        for key, padto in (("cR", 8), ("cT", 4), ("cS", 4), ("cU", 4), ("aR", 4), ("aT", 4), ("aS", 4), ("aU", 4)):
            n = self.counts[key]
            npad = align(n, padto) if n else 0
            self.tables[key] = list(struct.unpack(">%dH" % n, d[p:p + 2 * n])) if n else []
            p += 2 * npad
        self.dma = rel(d, 0x34)
        self.setinfo = rel(d, 0x38)
        self.constR, self.constT, self.constS, self.constU = (rel(d, o) for o in (0x3C, 0x40, 0x44, 0x48))
        self.specs_off = rel(d, 0x4C)
        self._read_specs()
        self._read_constants()
        self._read_sets()

    def _bitpacked(self, kind):
        return bool(self.flags & {"R": 1, "T": 2, "S": 4, "U": 8}[kind])

    def _read_specs(self):
        d = self.d
        p = self.specs_off
        self.global_spec = {}
        self.chan_spec = {}
        for kind in "RTSU":
            if not self._bitpacked(kind):
                continue
            self.global_spec[kind] = struct.unpack(">I", d[p:p + 4])[0]; p += 4
            n = self.counts["a" + kind]
            self.chan_spec[kind] = list(struct.unpack(">%dI" % n, d[p:p + 4 * n])) if n else []
            p += 4 * n

    def _read_value(self, br, kind, spec):
        if kind == "R":
            return read_spec_value(br, spec, "R") if self._bitpacked("R") else read_smallest3(br)
        if self._bitpacked(kind):
            v = read_spec_value(br, spec, kind)
            return v if kind != "U" else (v[0],)
        n = 3 if kind in "TS" else 1
        return tuple(struct.unpack(">f", struct.pack(">I", br.read(32)))[0] for _ in range(n))

    def _read_constants(self):
        self.const = {}
        for kind, off in (("R", self.constR), ("T", self.constT), ("S", self.constS), ("U", self.constU)):
            joints = self.tables["c" + kind]
            if not joints:
                continue
            br = BitReader(self.d, off)
            for j in joints:
                self.const[(kind, j)] = self._read_value(br, kind, self.global_spec.get(kind, 0))

    def _read_sets(self):
        d = self.d
        infos = [struct.unpack(">HH", d[self.setinfo + 4 * i:self.setinfo + 4 * i + 4]) for i in range(self.num_sets)]
        offs = [struct.unpack(">I", d[self.dma + 8 * i + 4:self.dma + 8 * i + 8])[0] for i in range(self.num_sets)]
        chans = [(k, j, idx) for k in "RTSU" for idx, j in enumerate(self.tables["a" + k])]
        self.keys = {(k, j): [] for k, j, _ in chans}
        for (base, nintra), off in zip(infos, offs):
            sizes = struct.unpack(">8H", d[off:off + 16])
            p = off + 16
            # initial pose
            init_off = {}
            for i, k in enumerate("RTSU"):
                init_off[k] = p
                p += sizes[i]
            for k in "RTSU":
                br = BitReader(d, init_off[k])
                for kk, j, idx in chans:
                    if kk != k:
                        continue
                    spec = self.chan_spec.get(k, [0] * 999)[idx]
                    self.keys[(k, j)].append((base, self._read_value(br, k, spec)))
            # bitmap of intermediate keys
            nchan = len(chans)
            bm_len = (nchan * nintra + 7) // 8
            bmr = BitReader(d, p)
            bitmaps = [[bmr.read(1) for _ in range(nintra)] for _ in range(nchan)]
            p += bm_len
            intra_off = {}
            for i, k in enumerate("RTSU"):
                intra_off[k] = p
                p += sizes[4 + i]
            for k in "RTSU":
                br = BitReader(d, intra_off[k])
                for ci, (kk, j, idx) in enumerate(chans):
                    if kk != k:
                        continue
                    spec = self.chan_spec.get(k, [0] * 999)[idx]
                    for fk, bit in enumerate(bitmaps[ci]):
                        if bit:
                            self.keys[(k, j)].append((base + 1 + fk, self._read_value(br, k, spec)))
        for k in self.keys:
            self.keys[k].sort(key=lambda x: x[0])

    def sample(self, kind, joint, frame):
        if (kind, joint) in self.const:
            return self.const[(kind, joint)]
        ks = self.keys.get((kind, joint))
        if not ks:
            return None
        if frame <= ks[0][0]:
            return ks[0][1]
        for (f0, v0), (f1, v1) in zip(ks, ks[1:]):
            if f0 <= frame <= f1:
                t = (frame - f0) / (f1 - f0) if f1 > f0 else 0.0
                if kind == "R":
                    dot = sum(a * b for a, b in zip(v0, v1))
                    v1s = v1 if dot >= 0 else tuple(-x for x in v1)
                    q = [a + (b - a) * t for a, b in zip(v0, v1s)]
                    n = math.sqrt(sum(x * x for x in q)) or 1.0
                    return tuple(x / n for x in q)
                return tuple(a + (b - a) * t for a, b in zip(v0, v1))
        return ks[-1][1]


class Skeleton:
    def __init__(self, d):
        assert d[:4] == b"ES01", d[:4]
        self.num_joints = struct.unpack(">H", d[0x0C:0x0E])[0]
        bp, par, names = rel(d, 0x14), rel(d, 0x18), rel(d, 0x1C)
        self.base = []
        for j in range(self.num_joints):
            q = struct.unpack(">4f", d[bp + 48 * j:bp + 48 * j + 16])
            t = struct.unpack(">4f", d[bp + 48 * j + 16:bp + 48 * j + 32])[:3]
            s = struct.unpack(">4f", d[bp + 48 * j + 32:bp + 48 * j + 48])[:3]
            self.base.append((q, t, s))
        self.parents = [struct.unpack(">H", d[par + 2 * j:par + 2 * j + 2])[0] for j in range(self.num_joints)]
        self.parents = [-1 if p == 0xFFFF else p for p in self.parents]
        self.hashes = [struct.unpack(">I", d[names + 4 * j:names + 4 * j + 4])[0] for j in range(self.num_joints)]


def read_invbind(d, n):
    out = []
    for j in range(n):
        m = struct.unpack(">12f", d[48 * j:48 * j + 48])
        out.append([m[0:4], m[4:8], m[8:12]])
    return out
