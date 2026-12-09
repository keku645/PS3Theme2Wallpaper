"""Translation of RSX fragment programs (the firmware's CgBinaryProgram .fpo) to GLSL ES 3.0.

NV40/RSX instruction format: four 32-bit words with their 16-bit halves swapped; an instruction with any
type-2 source is followed by 16 bytes of constant. Constants filled in by the host program (uniforms) are
identified by the embedded locations of each Cg parameter.
"""
import struct

OPS = {0x00: "NOP", 0x01: "MOV", 0x02: "MUL", 0x03: "ADD", 0x04: "MAD", 0x05: "DP3", 0x06: "DP4", 0x07: "DST",
       0x08: "MIN", 0x09: "MAX", 0x0A: "SLT", 0x0B: "SGE", 0x0C: "SLE", 0x0D: "SGT", 0x0E: "SNE", 0x0F: "SEQ",
       0x10: "FRC", 0x11: "FLR", 0x12: "KIL", 0x15: "DDX", 0x16: "DDY", 0x17: "TEX", 0x18: "TXP", 0x1A: "RCP",
       0x1B: "RSQ", 0x1C: "EX2", 0x1D: "LG2", 0x1F: "LRP", 0x22: "COS", 0x23: "SIN", 0x26: "POW", 0x2F: "TXL",
       0x31: "TXB", 0x38: "DP2", 0x39: "NRM", 0x3A: "DIV", 0x3B: "DIVSQ", 0x3D: "FENCT", 0x3E: "FENCB"}
# rasterizer inputs (src_attr_reg_num)
INPUTS = {0: "gl_FragCoord", 1: "vCol0", 2: "vCol1", 3: "vFog", 4: "vTex0", 5: "vTex1", 6: "vTex2", 7: "vTex3",
          8: "vTex4", 9: "vTex5", 10: "vTex6", 11: "vTex7", 12: "vTex8", 13: "vTex9", 14: "vFacing"}
SW = "xyzw"
SCALAR = {"RCP", "RSQ", "EX2", "LG2", "COS", "SIN"}
ONE_SRC = {"MOV", "TEX", "TXP", "TXB", "TXL", "RCP", "RSQ", "EX2", "LG2", "FRC", "FLR", "NRM", "DDX", "DDY", "COS",
           "SIN", "KIL"}
THREE_SRC = {"MAD", "LRP"}


def _swap(w):
    return ((w << 16) | (w >> 16)) & 0xFFFFFFFF


def _cstr(b, o):
    return b[o:b.index(b"\0", o)].decode("latin1")


def cg_params(raw):
    prof, rev, total, pcount, parr, prog, psize, ucode, usize = struct.unpack(">9I", raw[:36])
    out = []
    for i in range(pcount):
        p = struct.unpack(">IIIiIIIIIiII", raw[parr + 48 * i:parr + 48 * i + 48])
        offs = []
        if p[6]:
            n = struct.unpack(">I", raw[p[6]:p[6] + 4])[0]
            offs = list(struct.unpack(">%dI" % n, raw[p[6] + 4:p[6] + 4 + 4 * n]))
        out.append(dict(name=_cstr(raw, p[4]) if p[4] else "", res=p[1], ref=p[10], embedded=offs))
    return prof, out, ucode


def _uniform_glsl(name):
    # "_Material[2]" -> "uMaterial[2]"
    base, _, idx = name.partition("[")
    base = "u" + base.lstrip("_")
    return base + ("[" + idx if idx else "")


def translate(raw):
    """Returns dict(glsl=body of main, samplers={name: unit}, uniforms={base: size}, inputs=set)."""
    prof, params, ucode = cg_params(raw)
    if prof != 0x1B5C:
        raise ValueError("not a fragment program")
    emb = {}
    uniforms = {}
    for p in params:
        for o in p["embedded"]:
            emb[o] = _uniform_glsl(p["name"])
            base, _, idx = _uniform_glsl(p["name"]).partition("[")
            uniforms[base] = max(uniforms.get(base, 0), int(idx.rstrip("]")) + 1 if idx else 1)
    samplers = {}
    for p in params:
        if 0x800 <= p["res"] < 0x810 and "[" not in p["name"] and p["ref"]:
            samplers[p["name"]] = p["res"] - 0x800
    code = raw[ucode:]
    lines, temps, inputs, used_units = [], set(), set(), set()
    pc = 0
    while pc + 16 <= len(code):
        d0, s0, s1, s2 = [_swap(x) for x in struct.unpack(">4I", code[pc:pc + 16])]
        op = OPS.get((d0 >> 24) & 0x3F)
        if op is None:
            raise ValueError("unsupported RSX opcode 0x%02x at 0x%x" % ((d0 >> 24) & 0x3F, pc))
        end = d0 & 1
        dest = (d0 >> 1) & 63
        half = (d0 >> 7) & 1
        mask = "".join(SW[k] for k in range(4) if (d0 >> (9 + k)) & 1)
        attr = (d0 >> 13) & 15
        tex = (d0 >> 17) & 15
        no_dest = (d0 >> 30) & 1
        sat = (d0 >> 31) & 1
        scale = (s1 >> 28) & 7
        # conditional execution: unless all three conditions are enabled, the program needs condition codes
        if ((s0 >> 18) & 7) != 7 and op not in ("FENCT", "FENCB", "NOP"):
            raise ValueError("unsupported conditional instruction at 0x%x" % pc)
        cval = None
        if pc + 32 <= len(code):
            cval = struct.unpack(">4f", struct.pack(">4I", *[_swap(x) for x in struct.unpack(">4I", code[pc + 16:pc + 32])]))
        cname = emb.get(pc + 16)
        uses_const = False

        def source(word, k):
            nonlocal uses_const
            rt = word & 3
            idx = (word >> 2) & 63
            h = (word >> 8) & 1
            sw = "".join(SW[(word >> (9 + 2 * i)) & 3] for i in range(4))
            neg = (word >> 17) & 1
            # bit 18: abs on SRC1/SRC2; on SRC0 those bits are the execution conditions
            absf = (word >> 18) & 1 if k > 0 else 0
            if rt == 0:
                r = ("H%d" if h else "R%d") % idx
                temps.add(r)
            elif rt == 1:
                r = INPUTS.get(attr, "vIn%d" % attr)
                inputs.add(r)
                if r == "vFacing":
                    r = "(gl_FrontFacing ? vec4(1.0) : vec4(-1.0))"
            elif rt == 2:
                uses_const = True
                r = cname if cname else "vec4(%s)" % ", ".join("%.9g" % v for v in cval)
            else:
                raise ValueError("register type %d" % rt)
            r = "(%s).%s" % (r, sw) if rt != 2 or cname else "%s.%s" % (r, sw)
            if absf:
                r = "abs(%s)" % r
            if neg:
                r = "(-%s)" % r
            return r

        name = op
        if name in ("NOP", "FENCT", "FENCB"):
            expr = None
        else:
            n = 1 if name in ONE_SRC else 3 if name in THREE_SRC else 2
            a = [source(w, k) for k, w in enumerate((s0, s1, s2)[:n])]
            if name == "MOV":
                expr = a[0]
            elif name == "MUL":
                expr = "%s * %s" % (a[0], a[1])
            elif name == "ADD":
                expr = "%s + %s" % (a[0], a[1])
            elif name == "MAD":
                expr = "%s * %s + %s" % (a[0], a[1], a[2])
            elif name == "DP3":
                expr = "vec4(dot((%s).xyz, (%s).xyz))" % (a[0], a[1])
            elif name == "DP4":
                expr = "vec4(dot(%s, %s))" % (a[0], a[1])
            elif name == "DP2":
                expr = "vec4(dot((%s).xy, (%s).xy))" % (a[0], a[1])
            elif name == "MIN":
                expr = "min(%s, %s)" % (a[0], a[1])
            elif name == "MAX":
                expr = "max(%s, %s)" % (a[0], a[1])
            elif name in ("SLT", "SGE", "SLE", "SGT", "SNE", "SEQ"):
                fn = {"SLT": "lessThan", "SGE": "greaterThanEqual", "SLE": "lessThanEqual", "SGT": "greaterThan",
                      "SNE": "notEqual", "SEQ": "equal"}[name]
                expr = "vec4(%s(%s, %s))" % (fn, a[0], a[1])
            elif name == "FRC":
                expr = "fract(%s)" % a[0]
            elif name == "FLR":
                expr = "floor(%s)" % a[0]
            elif name == "RCP":
                expr = "vec4(1.0 / (%s).x)" % a[0]
            elif name == "RSQ":
                expr = "vec4(inversesqrt((%s).x))" % a[0]
            elif name == "EX2":
                expr = "vec4(exp2((%s).x))" % a[0]
            elif name == "LG2":
                expr = "vec4(log2((%s).x))" % a[0]
            elif name == "COS":
                expr = "vec4(cos((%s).x))" % a[0]
            elif name == "SIN":
                expr = "vec4(sin((%s).x))" % a[0]
            elif name == "POW":
                expr = "vec4(pow((%s).x, (%s).x))" % (a[0], a[1])
            elif name == "LRP":
                expr = "mix(%s, %s, %s)" % (a[2], a[1], a[0])
            elif name == "DIV":
                expr = "%s / %s" % (a[0], a[1])
            elif name == "DIVSQ":
                expr = "%s / sqrt(%s)" % (a[0], a[1])
            elif name == "NRM":
                expr = "vec4(normalize((%s).xyz), 0.0)" % a[0]
            elif name == "DDX":
                expr = "dFdx(%s)" % a[0]
            elif name == "DDY":
                expr = "dFdy(%s)" % a[0]
            elif name in ("TEX", "TXP", "TXB", "TXL"):
                used_units.add(tex)
                if name == "TXP":
                    expr = "texture(uTex%d, (%s).xy / (%s).w)" % (tex, a[0], a[0])
                else:
                    expr = "texture(uTex%d, (%s).xy)" % (tex, a[0])
            elif name == "KIL":
                expr = None
                lines.append("    if (any(lessThan(%s, vec4(0.0)))) discard;" % a[0])
            else:
                raise ValueError("no translation for: %s" % name)
        if expr is not None and not no_dest and mask:
            if scale:
                expr = "(%s) * %s" % (expr, {1: "2.0", 2: "4.0", 3: "8.0", 5: "0.5", 6: "0.25", 7: "0.125"}[scale])
            if sat:
                expr = "clamp(%s, 0.0, 1.0)" % expr
            dst = ("H%d" if half else "R%d") % dest
            temps.add(dst)
            lines.append("    t = %s; %s.%s = t.%s;" % (expr, dst, mask, mask))
        pc += 32 if uses_const else 16
        if end:
            break
    decl = "    vec4 t;\n" + "".join("    vec4 %s = vec4(0.0);\n" % r for r in sorted(temps))
    return dict(body=decl + "\n".join(lines) + "\n    o = R0;\n", samplers=samplers, uniforms=uniforms,
                inputs=sorted(inputs), units=sorted(used_units))
