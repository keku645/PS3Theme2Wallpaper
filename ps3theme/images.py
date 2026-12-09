"""PS3 images: GTF (RSX textures of RAF scenes) and GIM (icons and previews in the P3T)."""
import io
import struct
import zlib
from PIL import Image

# CellGcm formats without the LN (0x20) and UN (0x40) bits
GCM_B8, GCM_A1R5G5B5, GCM_A4R4G4B4, GCM_R5G6B5, GCM_A8R8G8B8 = 0x81, 0x82, 0x83, 0x84, 0x85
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


def gtf_to_image(data):
    _ver, _size, ntex = struct.unpack(">3I", data[:12])
    _tid, off, tsize = struct.unpack(">3I", data[12:24])
    fmt = data[24]
    w, h = struct.unpack(">HH", data[32:36])
    base = fmt & ~0x60
    linear = bool(fmt & 0x20)
    px = data[off:off + tsize]
    if base in (GCM_DXT1, GCM_DXT23, GCM_DXT45):
        bs = 8 if base == GCM_DXT1 else 16
        first = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * bs
        cc = {GCM_DXT1: b"DXT1", GCM_DXT23: b"DXT3", GCM_DXT45: b"DXT5"}[base]
        return Image.open(io.BytesIO(_dds(w, h, cc, px[:first]))).convert("RGBA")
    if base == GCM_A8R8G8B8:
        raw = px[:w * h * 4]
        if not linear:
            raw = _morton_deswizzle(raw, w, h, 4)
        return Image.frombuffer("RGBA", (w, h), raw, "raw", "ARGB", 0, 1).copy()
    if base == GCM_B8:
        raw = px[:w * h]
        if not linear:
            raw = _morton_deswizzle(raw, w, h, 1)
        return Image.frombuffer("L", (w, h), raw, "raw", "L", 0, 1).convert("RGBA")
    raise ValueError("unsupported GTF format: 0x%02x" % fmt)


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
