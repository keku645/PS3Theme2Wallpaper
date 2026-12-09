"""PS3 CXML containers: P3TF (theme) and RAFO (dynamic scene).

0x40 header: magic, version, and six (offset, size) pairs: tree, id table, string table,
int array, float array and file area. 28-byte nodes (name, attribute count, parent,
previous, next, first child, last child) followed by 16-byte attributes (name, type, v1, v2).
"""
import struct
import zlib

T_INT, T_FLOAT, T_STRING, T_INTS, T_FLOATS, T_FILE, T_ID, T_IDREF = 1, 2, 3, 4, 5, 6, 7, 8


class Attr:
    __slots__ = ("name", "type", "value", "file_off", "file_size")

    def __repr__(self):
        return "Attr(%s=%r)" % (self.name, self.value)


class Node:
    def __init__(self, tag, offset):
        self.tag = tag
        self.offset = offset
        self.attrs = {}
        self.children = []
        self.parent = None

    def get(self, name, default=None):
        a = self.attrs.get(name)
        return a.value if a is not None else default

    def attr(self, name):
        return self.attrs.get(name)

    def find_all(self, tag):
        out = []
        stack = [self]
        while stack:
            n = stack.pop()
            if n.tag == tag:
                out.append(n)
            stack.extend(reversed(n.children))
        return out

    def find(self, tag):
        r = self.find_all(tag)
        return r[0] if r else None


class Container:
    def __init__(self, data):
        self.data = data
        self.magic = data[:4].decode("latin1")
        if self.magic not in ("P3TF", "RAFO", "QRCF"):
            raise ValueError("not a P3TF/RAFO/QRCF container: %r" % data[:4])
        f = struct.unpack(">13I", data[4:56])
        self.version = f[0]
        (self.tree_off, self.tree_size, self.id_off, self.id_size, self.str_off, self.str_size,
         self.int_off, self.int_size, self.flt_off, self.flt_size, self.file_off, self.file_size) = f[1:]
        self.nodes = {}
        self.root = self._parse()

    def _cstr(self, base, off):
        end = self.data.index(b"\0", base + off)
        return self.data[base + off:end].decode("utf-8", "replace")

    def _parse(self):
        d = self.data
        pos, end = self.tree_off, self.tree_off + self.tree_size
        parents = {}
        while pos < end:
            name_off, nattr, parent = struct.unpack(">3I", d[pos:pos + 12])
            node = Node(self._cstr(self.str_off, name_off), pos - self.tree_off)
            pos += 28
            for _ in range(nattr):
                an, at, v1, v2 = struct.unpack(">4I", d[pos:pos + 16])
                pos += 16
                a = Attr()
                a.name = self._cstr(self.str_off, an)
                a.type = at
                a.file_off = a.file_size = 0
                if at == T_INT:
                    a.value = struct.unpack(">i", struct.pack(">I", v1))[0]
                elif at == T_FLOAT:
                    a.value = struct.unpack(">f", struct.pack(">I", v1))[0]
                elif at == T_STRING:
                    a.value = d[self.str_off + v1:self.str_off + v1 + v2].decode("utf-8", "replace") if v2 else ""
                elif at == T_INTS:
                    o = self.int_off + 4 * v1
                    a.value = list(struct.unpack(">%di" % v2, d[o:o + 4 * v2]))
                elif at == T_FLOATS:
                    o = self.flt_off + 4 * v1
                    a.value = list(struct.unpack(">%df" % v2, d[o:o + 4 * v2]))
                elif at == T_FILE:
                    a.file_off, a.file_size = v1, v2
                    a.value = None
                elif at in (T_ID, T_IDREF):
                    a.value = self._cstr(self.id_off, v1 + 4)
                else:
                    a.value = (at, v1, v2)
                node.attrs[a.name] = a
            self.nodes[node.offset] = node
            parents[node.offset] = parent
        for off, node in self.nodes.items():
            p = parents[off]
            if p != 0xFFFFFFFF and p in self.nodes and p != off:
                node.parent = self.nodes[p]
                self.nodes[p].children.append(node)
        return self.nodes[0]

    def file_bytes(self, attr):
        o = self.file_off + attr.file_off
        return self.data[o:o + attr.file_size]


def raf_from_anim_blob(blob):
    """The dynamic background is stored as '_RAF' + u32 size + zlib -> RAFO container."""
    if blob[:4] != b"_RAF":
        raise ValueError("the background is not a RAF: %r" % blob[:4])
    return zlib.decompress(blob[8:])
