"""VSMX scripts (PS3 compiled JavaScript, little-endian) of RAF scenes.

Header: 'VSMX', u32 version (0x20000), and u32 codeOff, codeLen, textOff, textLen, textCount, propOff,
propLen, propCount, namesOff, namesLen, namesCount. 8-byte instructions (u32 opword, u32 operand):
opcode = opword & 0xFF, extra = opword >> 8. Texts and properties in UTF-16LE, names in 8 bits.
"""
import struct

OPS = ("NOP ASSGN ADD SUB MUL DIV MOD TO_NUMBER CSIGN NOT INC DEC POST_INC POST_DEC CMPEQ CMPNEQ CMPSEQ "
       "CMPSNEQ CMPLT CMPLE CMPGE CMPGT INSTANCEOF IN TYPEOF BIT_AND BIT_XOR BIT_OR BIT_NOT LSHIFT S_RSHIFT "
       "U_RSHIFT COPY SWAP REMOVE PUSH_UNDEFINED PUSH_NULL PUSH_BOOL PUSH_INT PUSH_FLOAT PUSH_STRING "
       "PUSH_OBJECT PUSH_FUNC PUSH_ARRAY PUSH_THIS PUSH_LOCAL PUSH_GLOBAL GETATTR GETATTR_KEEPOBJ SETATTR "
       "DELATTR APPEND_ATTR GETITEM GETITEM_KEEPOBJ SETITEM DELITEM APPEND_ITEM JUMP JUMPT JUMPF CALL_FUNC "
       "CALL_METHOD CALL_CONSTRUCTOR RET THROW TRYBLK_IN TRYBLK_OUT CATCH_FINALLYBLK_IN CATCH_FINALLYBLK_OUT "
       "HALT DEBUG_FILE DEBUG_LINE GETITEM_KEEPOBJNAME PUSH_VECTOR GET_VECTOR_ELEMENT "
       "GET_VECTOR_ELEMENT_KEEPVECTOR ASSGN_VECTOR_ELEMENT SETATTR_VECTOR_ELEMENT SETITEM_VECTOR_ELEMENT").split()


def _table(d, off, length, count, wide):
    raw = d[off:off + length]
    s = raw.decode("utf-16le" if wide else "latin1")
    return s.split("\0")[:count]


def read_vsmx(d):
    if d[:4] != b"VSMX":
        raise ValueError("not VSMX")
    (_ver, co, cl, to, tl, tc, po, pl, pc, no, nl, nc) = struct.unpack("<12I", d[4:52])
    code = []
    for i in range(cl // 8):
        opw, val = struct.unpack_from("<II", d, co + 8 * i)
        op = opw & 0xFF
        f = struct.unpack("<f", struct.pack("<I", val))[0]
        code.append([op, opw >> 8, val, f if op == OPS.index("PUSH_FLOAT") else 0])
    return dict(code=code, text=_table(d, to, tl, tc, True), prop=_table(d, po, pl, pc, True),
                names=_table(d, no, nl, nc, False), ops=OPS)


def disassemble(v):
    out = []
    for i, (op, extra, val, f) in enumerate(v["code"]):
        name = OPS[op] if op < len(OPS) else "OP_%02x" % op
        if name == "PUSH_FLOAT":
            arg = "%g" % f
        elif name in ("PUSH_STRING", "DEBUG_FILE"):
            arg = repr(v["text"][val])
        elif name == "PUSH_GLOBAL":
            arg = v["names"][val]
        elif name in ("GETATTR", "GETATTR_KEEPOBJ", "SETATTR", "DELATTR", "APPEND_ATTR", "SETATTR_VECTOR_ELEMENT"):
            arg = "." + v["prop"][val] + (" [%d]" % extra if extra else "")
        elif name == "PUSH_FUNC":
            arg = "pc=%d argc=%d locals=%d" % (val, extra & 0xFFFF, extra >> 16)
        else:
            arg = str(val) if val else ""
        out.append("%4d  %-22s %s" % (i, name, arg))
    return "\n".join(out)
