#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零依赖 PDF 文本抽取（只用 Python 标准库）。

用途：运行环境里没有 PyMuPDF / pypdf / pdfplumber，也没有 pdftotext 命令时的兜底后端，
保证“给论文、出笔记”的流程在任何 Python 3 环境下都能跑通。由 extract_pdf.py 自动调用，无需单独运行。

支持：FlateDecode / ASCIIHexDecode / ASCII85Decode 流；压缩对象流（ObjStm）；Type0（Identity-H，二字节码）
     与 TrueType / Type1 简单字体；ToUnicode CMap（bfchar / bfrange）；Differences 字形名；常见标准字形名。
不支持：加密文件（抛 Encrypted）；图片型扫描页；无 ToUnicode 且未内嵌标准编码的字体；LZW/DCT 等滤镜。

字间空格按字形位置启发式恢复，可能与原版有出入（多一个或少一个空格）。本 Skill 的引文校验在比对时忽略全部
空白字符，因此空格出入不影响“引文能否回到原文”的核验结果。
"""
import re
import struct
import zlib

WS = b"\x00\t\n\x0c\r "
ENCRIPTED_MARK = re.compile(rb"/Encrypt\b")


class Encrypted(Exception):
    pass


# ------------------------------------------------------------------ 对象与流

OBJ_RE = re.compile(rb"(\d{1,10})\s+(\d{1,5})\s+obj\b")
NUM_REF = re.compile(rb"(\d{1,10})\s+\d{1,5}\s+R\b")


def _matching_dict(data, start):
    """data[start:start+2] == b'<<'；返回字典结束后的下标（含 '>>'）。"""
    depth, i, n = 0, start, len(data)
    while i < n:
        if data.startswith(b"<<", i):
            depth += 1
            i += 2
        elif data.startswith(b">>", i):
            depth -= 1
            i += 2
            if depth == 0:
                return i
        elif data[i:i + 1] == b"(" and depth:            # 字典里出现字符串，跳过（极少见）
            i = _skip_string(data, i)
        else:
            i += 1
    return -1


def _skip_string(data, i):
    """i 指向 '('，返回配对的 ')' 之后的下标。"""
    depth, n = 1, len(data)
    i += 1
    while i < n and depth:
        c = data[i]
        if c == 0x5c:                                  # 反斜杠转义
            i += 2
            continue
        if c == 0x28:
            depth += 1
        elif c == 0x29:
            depth -= 1
        i += 1
    return i


def decode_stream(raw, filt):
    """按 /Filter 解码流内容；不认识的滤镜原样返回。"""
    filters = [f.strip() for f in re.findall(rb"/([A-Za-z0-9]+)", filt)] if filt else []
    for f in filters:
        try:
            if f in (b"FlateDecode", b"Fl"):
                raw = zlib.decompress(raw)
            elif f == b"ASCIIHexDecode":
                raw = bytes.fromhex(re.sub(rb"[^0-9A-Fa-f]", b"", raw.split(b">")[0]).decode() or "")
            elif f == b"ASCII85Decode":
                s = re.sub(rb"\s", b"", raw).strip(b"~>")
                if s.startswith(b"<~"):
                    s = s[2:]
                raw = _a85(s)
            elif f in (b"LZWDecode", b"DCTDecode", b"JPXDecode", b"CCITTFaxDecode", b"JBIG2Decode"):
                return None                              # 无法解码：调用方按“无文本”处理
        except Exception:
            return None
    return raw


def _a85(s):
    out = bytearray()
    grp = []
    for ch in s:
        if ch == 0x7a and not grp:                      # 'z'
            out += b"\0\0\0\0"
            continue
        grp.append(ch - 33)
        if len(grp) == 5:
            v = 0
            for g in grp:
                v = v * 85 + g
            out += struct.pack(">I", v)
            grp = []
    if grp:
        k = len(grp)
        v = 0
        for g in grp + [84] * (5 - k):
            v = v * 85 + g
        out += struct.pack(">I", v)[:k - 1]
    return bytes(out)


def load_objects(data):
    """返回 {对象号: {'dict': 字典字节, 'stream': 解码后的流或 None}}。含对象流展开。"""
    objs = {}
    for m in OBJ_RE.finditer(data):
        num = int(m.group(1))
        body = m.end()
        end = data.find(b"endobj", body)
        if end < 0:
            continue
        chunk = data[body:end]
        objs[num] = _parse_obj(chunk)
    # 对象流：把其中打包的对象展开进 objs
    for num, o in list(objs.items()):
        d = o["dict"]
        if not re.search(rb"/Type\s*/ObjStm", d) or o["stream"] is None:
            continue
        n = int(_num(d, b"/N", 0))
        first = int(_num(d, b"/First", 0))
        head = o["stream"][:first].split()
        if len(head) < 2 * n:
            continue
        for i in range(n):
            onum, off = int(head[2 * i]), int(head[2 * i + 1])
            nxt = int(head[2 * i + 3]) if i + 1 < n else len(o["stream"]) - first
            seg = o["stream"][first + off:first + nxt]
            j = seg.find(b"endobj")
            if j >= 0:
                seg = seg[:j]
            if onum not in objs:
                objs[onum] = _parse_obj(seg)
    return objs


def _parse_obj(chunk):
    i = 0
    n = len(chunk)
    while i < n and chunk[i:i + 1] in (b" ", b"\n", b"\r"):
        i += 1
    if not chunk.startswith(b"<<", i):
        return {"dict": b"", "stream": None}
    j = _matching_dict(chunk, i)
    if j < 0:
        return {"dict": chunk, "stream": None}
    d = chunk[i:j]
    k = chunk.find(b"stream", j)
    stream = None
    if k >= 0 and re.match(rb"stream\r?\n", chunk[k:]):
        s0 = k + (8 if chunk[k + 6:k + 7] == b"\r" else 7)
        e0 = chunk.rfind(b"endstream")
        raw = chunk[s0:e0 if e0 >= 0 else n]
        if raw.endswith(b"\r\n"):
            raw = raw[:-2]
        elif raw.endswith(b"\n") or raw.endswith(b"\r"):
            raw = raw[:-1]
        stream = decode_stream(raw, _val(d, b"/Filter"))
        if stream is None:
            return {"dict": d, "stream": None, "undecodable": True}
    return {"dict": d, "stream": stream}


def _val(d, key):
    m = re.search(re.escape(key) + rb"(\s*/[A-Za-z0-9]+|\s*\[[^\]]*\]|\s*\d{1,10}\s+\d{1,5}\s+R|\s*\(.*?\))", d, re.S)
    return m.group(1).strip() if m else None


def _num(d, key, default):
    m = re.search(re.escape(key) + rb"\s*([+-]?\d+\.?\d*)", d)
    return float(m.group(1)) if m else default


def deref(objs, v):
    """把 `N 0 R` 解析成对象；否则原样返回。"""
    if v is None:
        return None
    m = NUM_REF.fullmatch(v.strip())
    if m:
        return objs.get(int(m.group(1)), {})
    return {"dict": v, "stream": None}


# ------------------------------------------------------------------ 字体与编码

WIN_ANSI = {0x80: "\u20ac", 0x82: "\u201a", 0x83: "\u0192", 0x84: "\u201e", 0x85: "\u2026", 0x86: "\u2020",
            0x87: "\u2021", 0x88: "\u02c6", 0x89: "\u2030", 0x8a: "\u0160", 0x8b: "\u2039", 0x8c: "\u0152",
            0x8e: "\u017d", 0x91: "\u2018", 0x92: "\u2019", 0x93: "\u201c", 0x94: "\u201d", 0x95: "\u2022",
            0x96: "\u2013", 0x97: "\u2014", 0x98: "\u02dc", 0x99: "\u2122", 0x9a: "\u0161", 0x9b: "\u203a",
            0x9c: "\u0153", 0x9e: "\u017e", 0x9f: "\u0178"}
GLYPH = {"space": " ", "exclam": "!", "quotedbl": '"', "numbersign": "#", "dollar": "$", "percent": "%",
         "ampersand": "&", "quotesingle": "'", "parenleft": "(", "parenright": ")", "asterisk": "*", "plus": "+",
         "comma": ",", "hyphen": "-", "period": ".", "slash": "/", "colon": ":", "semicolon": ";", "less": "<",
         "equal": "=", "greater": ">", "question": "?", "at": "@", "bracketleft": "[", "backslash": "\\",
         "bracketright": "]", "asciicircum": "^", "underscore": "_", "grave": "`", "braceleft": "{", "bar": "|",
         "braceright": "}", "asciitilde": "~", "quoteleft": "\u2018", "quoteright": "\u2019", "quotesingle": "'",
         "quotedblleft": "\u201c", "quotedblright": "\u201d", "dagger": "\u2020", "daggerdbl": "\u2021",
         "bullet": "\u2022", "ellipsis": "\u2026", "periodcentered": "\u00b7", "perthousand": "\u2030",
         "guilsinglleft": "\u2039", "guilsinglright": "\u203a", "guillemotleft": "\u00ab", "guillemotright": "\u00bb",
         "endash": "\u2013", "emdash": "\u2014", "minus": "\u2212", "ff": "ff", "fi": "fi", "fl": "fl",
         "ffi": "ffi", "ffl": "ffl", "degree": "\u00b0", "plusminus": "\u00b1", "multiply": "\u00d7",
         "divide": "\u00f7", "copyright": "\u00a9", "section": "\u00a7", "paragraph": "\u00b6",
         "acute": "\u00b4", "circumflex": "\u02c6", "tilde": "\u02dc", "cent": "\u00a2", "sterling": "\u00a3",
         "yen": "\u00a5", "euro": "\u20ac", "trademark": "\u2122", "onehalf": "\u00bd", "onequarter": "\u00bc",
         "arrowleft": "\u2190", "arrowright": "\u2192", "arrowup": "\u2191", "arrowdown": "\u2193",
         "prime": "\u2032", "second": "\u2033", "infty": "\u221e", "radical": "\u221a", "notequal": "\u2260",
         "lessequal": "\u2264", "greaterequal": "\u2265", "approximatelyequal": "\u2248", "equivalence": "\u2261",
         "logicaland": "\u2227", "logicalor": "\u2228", "partialdiff": "\u2202", "nabla": "\u2207",
         "product": "\u220f", "summation": "\u2211", "integral": "\u222b", "mu": "\u00b5", "alpha": "\u03b1",
         "beta": "\u03b2", "gamma": "\u03b3", "delta": "\u03b4", "epsilon": "\u03b5", "theta": "\u03b8",
         "lambda": "\u03bb", "pi": "\u03c0", "sigma": "\u03c3", "tau": "\u03c4", "phi": "\u03c6", "omega": "\u03c9",
         "Delta": "\u0394", "Sigma": "\u03a3", "Omega": "\u03a9", "Lambda": "\u039b", "Gamma": "\u0393",
         "Theta": "\u0398", "Pi": "\u03a0", "Phi": "\u03a6", "Psi": "\u03a8", "Lslash": "\u0141", "lslash": "\u0142",
         "Oslash": "\u00d8", "oslash": "\u00f8", "OE": "\u0152", "oe": "\u0153", "AE": "\u00c6", "ae": "\u00e6",
         "Euro": "\u20ac", "dotlessi": "\u0131", "germandbls": "\u00df", "longand": "\u2227", "quotedbl": "\""}
GLYPH.pop("Psiii", None)
NAMES_DIGITS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                "seven": "7", "eight": "8", "nine": "9"}
for _c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ":
    GLYPH[_c] = _c
GLYPH.update(NAMES_DIGITS)


def glyph_name(name):
    """字形名 → 字符；不认识的返回 U+FFFD。"""
    n = name.split(b".")[0].decode("latin-1") if name else ""
    if n in GLYPH:
        return GLYPH[n]
    if len(n) == 1:
        return n
    if len(n) <= 2 and n.isalpha():                   # 两个字母的字形名不是已知字形：按字母原样返回
        return n
    if n.startswith("uni") and len(n) in (5, 7):
        try:
            return chr(int(n[3:], 16))
        except ValueError:
            pass
    return "\ufffd"


def parse_cmap(data):
    """ToUnicode CMap → {码: 字符}。"""
    cmap = {}
    for blk in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", blk):
            cmap[int(src, 16)] = _dst(dst)
    for blk in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for lo, hi, rest in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[.*?\]|<[0-9A-Fa-f]*>)", blk, re.S):
            lo_i, hi_i = int(lo, 16), int(hi, 16)
            if hi_i - lo_i > 65535:
                continue
            if rest.startswith(b"["):
                dsts = re.findall(rb"<([0-9A-Fa-f]*)>", rest)
                for k, d in enumerate(dsts):
                    cmap[lo_i + k] = _dst(d)
            else:
                base = _dst(rest[1:-1])
                for c in range(lo_i, hi_i + 1):
                    cmap[c] = base
    return cmap


def _dst(hexs):
    try:
        b = bytes.fromhex(hexs.decode())
    except ValueError:
        return "\ufffd"
    if len(b) >= 2 and b.startswith(b"\xfe\xff"):
        b = b[2:]
    if len(b) % 2 == 0 and len(b) >= 2:
        try:
            return b.decode("utf-16-be")
        except UnicodeDecodeError:
            pass
    if len(b) == 1:
        return WIN_ANSI.get(b[0], chr(b[0]) if b[0] < 128 else "\ufffd")
    return b.decode("latin-1", "replace") if b else ""


STANDARD_ENC = {12: b"fi", 13: b"fl", 14: b"ff", 15: b"ffi", 16: b"ffl", 17: b"ffl", 18: b"ffi", 39: b"quoteright",
                96: b"quoteleft", 123: b"braceleft", 124: b"bar", 125: b"braceright", 126: b"asciitilde",
                161: b"exclamdown", 162: b"cent", 163: b"sterling", 164: b"fraction", 165: b"yen", 166: b"florin",
                167: b"section", 168: b"currency", 169: b"quotesingle", 170: b"quotedblleft", 171: b"guillemotleft",
                172: b"guilsinglleft", 173: b"guilsinglright", 174: b"fi", 175: b"fl", 177: b"endash", 178: b"dagger",
                179: b"daggerdbl", 180: b"periodcentered", 182: b"paragraph", 183: b"bullet", 184: b"quotesinglbase",
                185: b"quotedblbase", 186: b"quotedblright", 187: b"guillemotright", 188: b"ellipsis",
                189: b"perthousand", 191: b"questiondown", 193: b"grave", 194: b"acute", 195: b"circumflex",
                196: b"tilde", 197: b"macron", 198: b"breve", 199: b"dotaccent", 200: b"dieresis", 202: b"ring",
                203: b"cedilla", 205: b"hungarumlaut", 206: b"ogonek", 207: b"caron", 208: b"emdash",
                209: b"plusminus", 210: b"twosuperior", 211: b"threesuperior", 212: b"acute", 213: b"mu",
                214: b"paragraph", 215: b"periodcentered", 216: b"cedilla", 217: b"onesuperior",
                218: b"ordmasculine", 219: b"guillemotright", 220: b"onequarter", 221: b"onehalf",
                222: b"threequarters", 223: b"questiondown", 224: b"Agrave", 225: b"Aacute", 226: b"Acircumflex",
                227: b"Atilde", 228: b"Adieresis", 229: b"Aring", 230: b"AE", 231: b"Ccedilla", 232: b"Egrave",
                233: b"Eacute", 234: b"Ecircumflex", 235: b"Edieresis", 236: b"Igrave", 237: b"Iacute",
                238: b"Icircumflex", 239: b"Idieresis", 240: b"Eth", 241: b"Ntilde", 242: b"Ograve",
                243: b"Oacute", 244: b"Ocircumflex", 245: b"Otilde", 246: b"Odieresis", 247: b"multiply",
                248: b"Oslash", 249: b"Ugrave", 250: b"Uacute", 251: b"Ucircumflex", 252: b"Udieresis",
                253: b"Yacute", 254: b"Thorn", 255: b"germandbls"}
def _embedded_encoding(objs, fdict):
    """Type1 字体程序（/FontFile）里的 `/Encoding ... dup <code> /<name> put` → {码: 字形名}。"""
    fdref = _val(fdict, b"/FontDescriptor")
    if fdref is None:
        return {}
    fd = deref(objs, fdref).get("dict") or b""
    for key in (b"/FontFile", b"/FontFile3", b"/FontFile2"):
        v = _val(fd, key)
        if v is None:
            continue
        st = deref(objs, v).get("stream")
        if st:
            m = dict((int(c), n) for c, n in re.findall(rb"dup\s+(\d+)\s+/([^\s/]+)\s+put", st))
            return m
    return {}


def load_font(objs, fref):
    """返回解码器 {'two': 是否二字节码, 'cmap': {}, 'diff': {码: 字形名}, 'base': 编码名, 'bold': bool}。"""
    f = deref(objs, fref) if fref is not None else {}
    d = f.get("dict") or b""
    two = bool(re.search(rb"/Subtype\s*/Type0", d)) and not re.search(rb"/Encoding\s*/Identity-V", d)
    desc = f
    if two:
        m = re.search(rb"/DescendantFonts\s*\[\s*(\d{1,10})\s+\d{1,5}\s+R", d)
        if m:
            desc = objs.get(int(m.group(1)), {})
    cmap = {}
    tu = _val(d, b"/ToUnicode")
    if tu is not None and re.match(rb"\d+\s+\d+\s+R", tu.strip()):
        t = deref(objs, tu)
        if t.get("stream"):
            cmap = parse_cmap(t["stream"]) or {}
    diff = {}
    enc = _val(d, b"/Encoding")
    if enc is not None:
        if re.match(rb"\d+\s+\d+\s+R", enc.strip()):
            enc = (deref(objs, enc).get("dict") or b"")
        dm = re.search(rb"/Differences\s*\[(.*?)\]", enc, re.S)
        if dm:
            code = 0
            for tok in re.findall(rb"/[^\s/\[\]<>]+|\d+", dm.group(1)):
                if tok.startswith(b"/"):
                    diff[code] = tok[1:]
                    code += 1
                else:
                    code = int(tok)
        elif re.search(rb"/(WinAnsi|MacRoman|Standard|PDFDoc)Encoding", enc):
            two = two
    base = _val(d, b"/BaseFont") or b""
    bold = bool(re.search(rb"Bold|Black|Demi|CMBX|,Bd|Semibold|BX", base))
    if not two and not cmap and not diff:            # 无 ToUnicode 的 Type1 字体（pdfTeX 常见）：读内嵌字体程序的编码表
        diff = _embedded_encoding(objs, d) or STANDARD_ENC
    if two and not cmap:                             # Type0 无 ToUnicode：多数为 CID 字体，按码位猜 Unicode
        cmap = None
    return {"two": two, "cmap": cmap, "diff": diff, "bold": bold,
            "name": (_val(d, b"/BaseFont") or b"").decode("latin-1", "replace")}


def decode_bytes(font, raw):
    two, cmap, diff = font["two"], font["cmap"], font["diff"]
    out = []
    if two:
        step = 2
    else:
        step = 1
    for i in range(0, len(raw) - step + 1, step):
        code = int.from_bytes(raw[i:i + step], "big")
        ch = None
        if cmap and code in cmap:
            ch = cmap[code]
        elif cmap is None and step == 2:
            ch = chr(code)                            # 猜：Identity-H 的 CID 恰为 Unicode（常见于 LaTeX 的 CJK 字体）
        elif code in diff:
            ch = glyph_name(diff[code])
        elif step == 1:
            ch = chr(code) if 32 <= code < 127 else WIN_ANSI.get(code, glyph_name(b""))
        if ch is None:
            ch = "\ufffd"
        out.append(ch)
    return "".join(out)


# ------------------------------------------------------------------ 内容流解析

PLAIN = {"two": False, "cmap": {}, "diff": {}, "bold": False}
TOK = re.compile(rb"[\s\x00]+|%[^\r\n]*|/[^\s/\[\]<>(){}%]*|[+-]?(?:\d+\.?\d*|\.\d+)|<<|>>|[\[\]{}]|[A-Za-z'\"*][A-Za-z0-9'\"*_]*")


def parse_string(data, i):
    """data[i] 是 '(' 或 '<'（非 '<<'）；返回 (字节串, 结束下标)。"""
    if data[i:i + 1] == b"(":
        depth, j, out = 1, i + 1, bytearray()
        while j < len(data) and depth:
            c = data[j]
            if c == 0x5c:
                j += 1
                if j >= len(data):
                    break
                e = data[j]
                if e in b"nrtbf":
                    out.append({0x6e: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}[e])
                    j += 1
                elif e in b"()\\":
                    out.append(e)
                    j += 1
                elif 0x30 <= e <= 0x37:
                    k, v = j, 0
                    while k < len(data) and k < j + 3 and 0x30 <= data[k] <= 0x37:
                        v = v * 8 + (data[k] - 0x30)
                        k += 1
                    out.append(v & 0xff)
                    j = k
                elif e in b"\r\n":
                    j += 1
                    if e == 13 and data[j:j + 1] == b"\n":
                        j += 1
                else:
                    out.append(e)
                    j += 1
                continue
            if c == 0x28:
                depth += 1
            elif c == 0x29:
                depth -= 1
                if not depth:
                    return bytes(out), j + 1
            out.append(c)
            j += 1
        return bytes(out), j
    j = data.find(b">", i)
    if j < 0:
        return b"", len(data)
    h = re.sub(rb"[^0-9A-Fa-f]", b"", data[i + 1:j])
    if len(h) % 2:
        h += b"0"
    try:
        return bytes.fromhex(h.decode()), j + 1
    except ValueError:
        return b"", j + 1


def mat_mul(a, b):
    return [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2],
            a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]]


def char_w(ch):
    """粗略的字宽（单位：字号）。用于估计字间是否有空格。"""
    if ch == " ":
        return 0.3
    if ch in "iljt.,:;'|!":
        return 0.3
    if ch in "mwMW":
        return 0.85
    if ch.isupper():
        return 0.65
    if ord(ch) > 0x2e80:                              # 中日韩
        return 1.0
    return 0.52


def run_content(data, fonts, height):
    """内容流 → 文本行 [(y_top, x, 文本, 字号, 是否粗体)]（坐标已转为左上角原点）。"""
    runs = []
    tm = tlm = [1, 0, 0, 1, 0, 0]
    ctm = [1, 0, 0, 1, 0, 0]
    stack = []
    font = None
    size = 10.0
    leading = 0.0
    pending_space = False
    ops = []
    arr_stack = []

    def show(s, dec):
        nonlocal tm, pending_space
        if not s:
            return
        x = tm[4] * ctm[0] + tm[5] * ctm[2] + ctm[4]
        y = tm[4] * ctm[1] + tm[5] * ctm[3] + ctm[5]
        w = sum(char_w(c) for c in s) * size * abs(tm[0])
        if pending_space:
            s = " " + s
            pending_space = False
        runs.append({"x": x, "y": y, "text": s, "size": size * abs(ctm[3] or 1), "w": w,
                     "bold": bool(dec and dec.get("bold"))})
        tm = tm[:4] + [tm[4] + w, tm[5]]

    i, n = 0, len(data)
    while i < n:                                      # 手写词法扫描：字符串不能交给正则（括号串可含任意字符）
        c = data[i]
        if c in b" \n\r\t\x00\x0c":
            i += 1
        elif c == 0x25:                               # % 注释
            j = data.find(b"\n", i)
            i = n if j < 0 else j + 1
        elif c == 0x28 or (c == 0x3c and data[i + 1:i + 2] != b"<"):   # 字符串
            v, i = parse_string(data, i)
            (arr_stack[-1] if arr_stack else ops).append(v)
        elif data.startswith(b"<<", i):
            i += 2
        elif data.startswith(b">>", i):
            i += 2
        else:
            m = TOK.match(data, i)
            if not m:
                i += 1
                continue
            t = m.group()
            i = m.end()
            c0 = t[:1]
            if c0 == b"/":
                (arr_stack[-1] if arr_stack else ops).append(t)
            elif c0 in b"+-.0123456789":
                try:
                    v = float(t)
                except ValueError:
                    v = 0.0
                (arr_stack[-1] if arr_stack else ops).append(v)
            elif t == b"[":
                arr_stack.append([])
            elif t == b"]":
                v = arr_stack.pop() if arr_stack else []
                (arr_stack[-1] if arr_stack else ops).append(v)
            elif t == b"{" or t == b"}":
                continue
            elif re.fullmatch(rb"[A-Za-z'\"*][A-Za-z0-9'\"*_]*", t):
                if arr_stack:                        # 数组未闭合就遇到运算符：容错
                    v = arr_stack.pop()
                    ops.extend(v if isinstance(v, list) else [v])
                op = t
                args = ops
                ops = []
                if op == b"BT":
                    tm = tlm = [1, 0, 0, 1, 0, 0]
                    leading = 0.0
                elif op == b"Tf" and len(args) >= 2 and isinstance(args[-2], bytes) and args[-2].startswith(b"/"):
                    font = fonts.get(args[-2][1:].decode("latin-1", "replace"))
                    try:
                        size = float(args[-1])
                    except (TypeError, ValueError):
                        pass
                elif op in (b"Td", b"TD") and len(args) >= 2:
                    try:
                        dx, dy = float(args[-2]), float(args[-1])
                    except (TypeError, ValueError):
                        dx = dy = 0.0
                    if op == b"TD":
                        leading = -dy
                    tlm = [tlm[0], tlm[1], tlm[2], tlm[3], tlm[4] + dx * tlm[0] + dy * tlm[2],
                           tlm[5] + dx * tlm[1] + dy * tlm[3]]
                    tm = list(tlm)
                elif op == b"Tm" and len(args) >= 6:
                    try:
                        tm = [float(x) for x in args[-6:]]
                        tlm = list(tm)
                    except (TypeError, ValueError):
                        pass
                elif op == b"TL" and args:
                    try:
                        leading = float(args[-1])
                    except (TypeError, ValueError):
                        pass
                elif op == b"T*":
                    tlm = [tlm[0], tlm[1], tlm[2], tlm[3], tlm[4] - leading * tlm[2], tlm[5] - leading * tlm[3]]
                    tm = list(tlm)
                elif op == b"Tj" and args:
                    if isinstance(args[-1], bytes):
                        show(decode_bytes(font or PLAIN, args[-1]), font)
                elif op in (b"'", b'"') and args:
                    tlm = [tlm[0], tlm[1], tlm[2], tlm[3], tlm[4] - leading * tlm[2], tlm[5] - leading * tlm[3]]
                    tm = list(tlm)
                    if isinstance(args[-1], bytes):
                        show(decode_bytes(font or PLAIN, args[-1]), font)
                elif op == b"TJ" and args and isinstance(args[-1], list):
                    for it in args[-1]:
                        if isinstance(it, bytes):
                            show(decode_bytes(font or PLAIN, it), font)
                        elif isinstance(it, float) and it < -200:
                            pending_space = True
                elif op == b"q":
                    stack.append(list(ctm))
                elif op == b"Q":
                    if stack:
                        ctm = stack.pop()
                elif op == b"cm" and len(args) >= 6:
                    try:
                        ctm = mat_mul([float(x) for x in args[-6:]], ctm)
                    except (TypeError, ValueError):
                        pass
    # 按行聚合：y 相近（容差 0.5 字号）的 run 归为一行，行内按 x 排序；相邻 run 间隙大于 0.22 字号补空格
    runs = [r for r in runs if r["text"].strip()]
    runs.sort(key=lambda r: (-r["y"], r["x"]))
    lines = []
    for r in runs:
        if lines and abs(lines[-1][0]["y"] - r["y"]) <= 0.5 * max(1.0, lines[-1][0]["size"]) and \
                min(lines[-1][-1]["size"], r["size"]) >= 0.8 * max(lines[-1][-1]["size"], r["size"]) and r["x"] >= lines[-1][-1]["x"] - 1:
            lines[-1].append(r)
        else:
            lines.append([r])
    out = []
    for ln in lines:
        ln.sort(key=lambda r: r["x"])
        text, prev = "", None
        for r in ln:
            if prev is not None:
                gap = r["x"] - (prev["x"] + prev["w"])
                if gap > 0.22 * max(r["size"], prev["size"]) and not text.endswith(" "):
                    text += " "
            text += r["text"]
            prev = r
        sz = max(r["size"] for r in ln)
        x0 = min(r["x"] for r in ln)
        x1 = max(r["x"] + r["w"] for r in ln)
        y = max(r["y"] for r in ln)
        out.append({"y_top": height - y, "x0": x0, "x1": x1, "text": text, "size": round(sz, 1),
                    "bold": round(sum(r["w"] for r in ln if r["bold"]) / max(1e-6, sum(r["w"] for r in ln)), 2)})
    return out


def group_blocks(lines):
    """行 → 段落块：行距明显变大、或字号变化（标题）、或缩进/上一行很短时另起一段。"""
    blocks = []
    for ln in lines:
        if blocks:
            prev = blocks[-1]
            last = prev["_lines"][-1]
            gap = ln["y_top"] - (last["y_top"] + last["size"])
            same_size = abs(ln["size"] - last["size"]) < 0.4
            short_prev = (last["x1"] - last["x0"]) < 0.78 * max(1.0, (ln["x1"] - ln["x0"]))
            indent = ln["x0"] - last["x0"] > 1.2
            if same_size and gap < 0.62 * last["size"] and not indent and not (short_prev and gap > 0.1 * last["size"]):
                prev["_lines"].append(ln)
                continue
        blocks.append({"_lines": [ln]})
    out = []
    for b in blocks:
        ls = b["_lines"]
        out.append({"bbox": [round(min(l["x0"] for l in ls), 1), round(ls[0]["y_top"] - ls[0]["size"] * 0.85, 1),
                             round(max(l["x1"] for l in ls), 1), round(ls[-1]["y_top"] + ls[-1]["size"] * 0.25, 1)],
                    "text": "\n".join(l["text"] for l in ls),
                    "size": max(l["size"] for l in ls), "bold": max(l["bold"] for l in ls)})
    return out


def extract_builtin(path):
    """纯标准库抽取。返回 ("builtin", pages)，pages 的结构与 PyMuPDF 后端一致。"""
    with open(path, "rb") as f:
        data = f.read()
    if b"%PDF" not in data[:1024]:
        raise RuntimeError("not a PDF file")
    if ENCRIPTED_MARK.search(data):
        raise Encrypted("PDF 已加密（/Encrypt），需要密码")
    objs = load_objects(data)
    if not objs:
        raise RuntimeError("no objects parsed")
    order = _page_order(objs)
    pages = []
    for pno, pref in enumerate(order):
        p = deref(objs, pref) if isinstance(pref, bytes) else pref
        pd = p.get("dict") or b""
        mb = re.search(rb"/MediaBox\s*\[\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s*\]", pd)
        if not mb:
            par = _inherited(objs, pd, b"/MediaBox")
            mb = par
        try:
            x0, y0, x1, y1 = [float(g) for g in mb.groups()]
        except (AttributeError, ValueError):
            x0 = y0 = 0.0
            x1, y1 = 612.0, 792.0
        w, h = abs(x1 - x0), abs(y1 - y0)
        content = b""
        cv = _val(pd, b"/Contents")
        refs = NUM_REF.findall(cv) if cv else []
        for rm in (NUM_REF.finditer(cv) if cv else []):
            c = objs.get(int(rm.group(1)))
            if c and c.get("stream"):
                content += c["stream"] + b"\n"
        fonts = {}
        res = _val(pd, b"/Resources")
        rd = deref(objs, res).get("dict") if res is not None else pd
        fv = _val(rd, b"/Font") if rd else None
        fd = deref(objs, fv).get("dict") if fv is not None else None
        if fd:
            for nm, ref in re.findall(rb"/([A-Za-z0-9_.+-]+)\s+(\d{1,10}\s+\d{1,5}\s+R)", fd):
                fonts[nm.decode("latin-1", "replace")] = load_font(objs, ref)
        lines = run_content(content, fonts, h) if content else []
        blocks = group_blocks(lines)
        if not blocks and content:
            blocks = [{"bbox": [], "text": "[本页有内容流但未能解码出文本（字体缺 ToUnicode）]", "size": None, "bold": None}]
        pages.append({"page": pno + 1, "width": round(w, 1), "height": round(h, 1), "blocks": blocks})
    return "builtin", pages


def _inherited(objs, pd, key):
    m = re.search(re.escape(key) + rb"\s*\[[^\]]*\]", pd)
    if m:
        return m
    pm = re.search(rb"/Parent\s+(\d{1,10})\s+\d{1,5}\s+R", pd)
    if pm:
        return _inherited(objs, objs.get(int(pm.group(1)), {}).get("dict") or b"", key)
    return None


def _page_order(objs):
    """按 /Pages → /Kids 的树状顺序取页面对象；找不到目录树时按对象号排序。"""
    def kids_of(d):
        m = re.search(rb"/Kids\s*\[(.*?)\]", d, re.S)
        return [int(x) for x in re.findall(rb"(\d{1,10})\s+\d{1,5}\s+R", m.group(1))] if m else []

    root = None
    for num, o in objs.items():
        d = o.get("dict") or b""
        if re.search(rb"/Type\s*/Catalog", d):
            pv = _val(d, b"/Pages")
            m = NUM_REF.match(pv.strip()) if pv else None
            if m:
                root = int(m.group(1))
            break
    order = []
    seen = set()

    def walk(num, depth=0):
        if num in seen or depth > 64:
            return
        seen.add(num)
        d = objs.get(num, {}).get("dict") or b""
        if re.search(rb"/Type\s*/Pages\b", d):
            for k in kids_of(d):
                walk(k, depth + 1)
        elif re.search(rb"/Type\s*/Page(?![A-Za-z])", d):
            order.append(num)

    if root is not None:
        walk(root)
    if not order:
        for num in sorted(objs):
            if re.search(rb"/Type\s*/Page(?![A-Za-z])", objs[num].get("dict") or b""):
                order.append(num)
    return [("%d 0 R" % n).encode() for n in order]
