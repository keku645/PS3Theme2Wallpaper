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


_BPP = {GCM_B8: 1, GCM_A1R5G5B5: 2, GCM_A4R4G4B4: 2, GCM_R5G6B5: 2, GCM_A8R8G8B8: 4}


def _unpack16(raw, base):
    """Big-endian 16-bit RSX texels -> RGBA bytes (channels expanded by bit replication)."""
    vals = struct.unpack(">%dH" % (len(raw) // 2), raw)
    out = bytearray(len(vals) * 4)

    def ex(v, bits):
        return (v << (8 - bits)) | (v >> (2 * bits - 8)) if bits < 8 else v
    for i, v in enumerate(vals):
        if base == GCM_A1R5G5B5:
            px = (ex((v >> 10) & 31, 5), ex((v >> 5) & 31, 5), ex(v & 31, 5), 255 if v >> 15 else 0)
        elif base == GCM_A4R4G4B4:
            px = (((v >> 8) & 15) * 17, ((v >> 4) & 15) * 17, (v & 15) * 17, (v >> 12) * 17)
        else:   # R5G6B5
            px = (ex(v >> 11, 5), ex((v >> 5) & 63, 6), ex(v & 31, 5), 255)
        out[4 * i:4 * i + 4] = bytes(px)
    return bytes(out)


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
            elif base == GCM_B8:
                im = Image.frombuffer("L", (lw, lh), raw, "raw", "L", 0, 1).convert("RGBA")
            else:
                im = Image.frombuffer("RGBA", (lw, lh), _unpack16(raw, base), "raw", "RGBA", 0, 1).copy()
        else:
            raise ValueError("unsupported GTF format: 0x%02x" % fmt)
        levels.append(_remap(im, remap))
        pos += n
    return levels


def gtf_to_image(data):
    return gtf_levels(data)[0]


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
