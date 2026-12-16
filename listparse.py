# -*- coding: utf-8 -*-
"""हस्तलिखित/टाईप केलेल्या यादीची ओळ -> (नाव, प्रमाण, एकक) आणि वस्तूंशी fuzzy जुळवणी."""
import re
from difflib import SequenceMatcher

_DEV = str.maketrans("०१२३४५६७८९", "0123456789")

# प्रमाण शब्द (milli-units: 1000 = १)
_WORDS = {
    "अर्धा": 500, "अर्ध": 500, "अर्धी": 500, "अर्धे": 500, "पाव": 250, "पाऊण": 750, "सव्वा": 1250,
    "दीड": 1500, "अडीच": 2500, "सवा": 1250, "दिड": 1500,
    "एक": 1000, "दोन": 2000, "तीन": 3000, "चार": 4000, "पाच": 5000, "सहा": 6000, "सात": 7000,
    "आठ": 8000, "नऊ": 9000, "दहा": 10000, "अकरा": 11000, "बारा": 12000, "पंधरा": 15000,
    "वीस": 20000, "पंचवीस": 25000, "पन्नास": 50000,
    "साडेतीन": 3500, "साडेचार": 4500, "साडेपाच": 5500, "साडेसहा": 6500, "साडेसात": 7500,
    "साडेआठ": 8500, "साडेनऊ": 9500, "साडेदहा": 10500, "साडेदोन": 2500,
}
_UNITS = {
    "किलो": "किलो", "कि": "किलो", "की": "किलो", "केजी": "किलो", "kg": "किलो", "kgs": "किलो", "किग्रा": "किलो",
    "किलोग्रॅम": "किलो", "कि.ग्रॅ": "किलो", "kilo": "किलो",
    "ग्रॅम": "ग्रॅम", "ग्राम": "ग्रॅम", "ग्रॅ": "ग्रॅम", "gm": "ग्रॅम", "gms": "ग्रॅम", "g": "ग्रॅम", "gram": "ग्रॅम",
    "लिटर": "लिटर", "लि": "लिटर", "ली": "लिटर", "ltr": "लिटर", "l": "लिटर", "litre": "लिटर", "liter": "लिटर",
    "मिली": "मिली", "मिलि": "मिली", "ml": "मिली", "मि.ली": "मिली",
    "नग": "नग", "नंग": "नग", "pcs": "नग", "pc": "नग", "piece": "नग",
    "पॅकेट": "पॅकेट", "पाकीट": "पॅकेट", "पाकिट": "पॅकेट", "पाकिटे": "पॅकेट", "packet": "पॅकेट", "pkt": "पॅकेट", "पॅक": "पॅकेट",
    "डझन": "डझन", "दर्जन": "डझन", "dz": "डझन",
}
_FILLER = {"पाहिजे", "हवे", "हवी", "हवा", "द्या", "दे", "आणि", "व", "मिळेल", "please", "pls"}
_FRACTIONS = {"½": "0.5", "¼": "0.25", "¾": "0.75"}
_NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")
_NUMUNIT_RE = re.compile(r"^(\d+(?:\.\d+)?)([^\d.]+\.?)$")


def _num_to_milli(s):
    v = float(s)
    m = int(round(v * 1000))
    return m if 0 < m <= 100_000_000 else None


def _frac(whole, a, b):
    b = int(b)
    return str(round(whole + int(a) / b, 3)) if b else "%s/%s" % (a, b)


def normalize_line(text):
    t = (text or "").translate(_DEV)
    t = re.sub(r"(\d+)\s+(\d)\s*/\s*(\d)\b", lambda m: _frac(int(m.group(1)), m.group(2), m.group(3)), t)   # 1 1/2
    t = re.sub(r"\b(\d)\s*/\s*(\d)\b", lambda m: _frac(0, m.group(1), m.group(2)), t)                         # 1/2
    t = re.sub(r"(\d)\s*([½¼¾])", lambda m: str(int(m.group(1)) + float(_FRACTIONS[m.group(2)])), t)
    for k, v in _FRACTIONS.items():
        t = t.replace(k, v)
    t = re.sub(r"^\s*(?:\d{1,3}\s*[.)]|[-•*★✓✔→>])\s+", "", t)            # क्रमांक / bullet
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)                                  # 1,5 -> 1.5
    t = re.sub(r"[-–—:=|/]+", " ", t)
    t = re.sub(r"(?<=\d)(?=[^\d\s.])|(?<=[^\d\s.])(?=\d)", " ", t) if False else t
    t = re.sub(r"\s+", " ", t).strip()
    # साडे तीन / पावणे दोन / सव्वा दोन -> एकच शब्द
    t = re.sub(r"साडे\s+", "साडे", t)
    return t


def _word_qty(tokens, i):
    """tokens[i] पासून प्रमाण शब्द. (milli, कितवा टोकन संपला) किंवा None."""
    w = tokens[i]
    if w == "पावणे" and i + 1 < len(tokens):
        n = _WORDS.get(tokens[i + 1]) or (_num_to_milli(tokens[i + 1]) if _NUM_RE.match(tokens[i + 1]) else None)
        if n and n >= 2000:
            return n - 250, i + 2
    if w in ("सव्वा", "सवा") and i + 1 < len(tokens):
        n = _WORDS.get(tokens[i + 1]) or (_num_to_milli(tokens[i + 1]) if _NUM_RE.match(tokens[i + 1]) else None)
        if n and n >= 2000:
            return n + 250, i + 2
    if w in _WORDS:
        return _WORDS[w], i + 1
    return None


def parse_list_line(text):
    """-> {"raw","name","qty_milli"(None=सांगितले नाही),"unit"(None=सांगितले नाही)}"""
    raw = (text or "").strip()
    t = normalize_line(raw)
    toks = []
    for tok in t.split(" "):
        if not tok:
            continue
        m = _NUMUNIT_RE.match(tok)                       # 2किलो / 500ग्रॅम / 1kg
        if m and m.group(2).strip(".").lower() in _UNITS:
            toks += [m.group(1), m.group(2)]
        else:
            toks.append(tok)
    qty = unit = None
    out, i = [], 0
    while i < len(toks):
        tok = toks[i]
        low = tok.strip(".").lower()
        if qty is None:
            if _NUM_RE.match(tok):
                q = _num_to_milli(tok)
                if q:
                    qty, i = q, i + 1
                    if i < len(toks) and toks[i].strip(".").lower() in _UNITS:
                        unit, i = _UNITS[toks[i].strip(".").lower()], i + 1
                    continue
            wq = _word_qty(toks, i)
            # "एक" इ. शब्द नावाचा भाग असू शकतो; पुढे एकक असेल तरच प्रमाण मानतो (अर्धा/पाव/दीड… नेहमी)
            if wq:
                q, j = wq
                nxt = toks[j].strip(".").lower() if j < len(toks) else ""
                strong = tok in ("अर्धा", "अर्ध", "अर्धी", "अर्धे", "पाव", "पाऊण", "सव्वा", "सवा", "दीड", "दिड", "अडीच", "पावणे") or tok.startswith("साडे")
                if strong or nxt in _UNITS or (j >= len(toks) and out):
                    qty, i = q, j
                    if nxt in _UNITS:
                        unit, i = _UNITS[nxt], j + 1
                    continue
        if unit is None and low in _UNITS and (qty is not None or (not out)) :
            unit, i = _UNITS[low], i + 1                 # "किलो साखर"
            continue
        if tok in _FILLER:
            i += 1
            continue
        out.append(tok)
        i += 1
    name = " ".join(out).strip(" .,()")
    return {"raw": raw, "name": name, "qty_milli": qty, "unit": unit}


# ---------------- जुळवणी ----------------
def _canon(s):
    s = (s or "").lower().translate(_DEV)
    s = s.replace("ी", "ि").replace("ू", "ु").replace("ळ", "ल").replace("ण", "न").replace("ॉ", "ा").replace("़", "")
    s = s.replace("ं", "न्") if False else s
    return re.sub(r"[\s​‌‍\-–.,()/]+", "", s)


_SYN_RAW = {
    "शक्कर": "साखर", "चीनी": "साखर", "आटा": "गव्हाचे पीठ", "गहूपीठ": "गव्हाचे पीठ", "गव्हाचा आटा": "गव्हाचे पीठ",
    "डालडा": "वनस्पती तूप", "जिरं": "जिरे", "जीरे": "जिरे", "जीरा": "जिरे", "पोह": "पोहे", "धणे": "धने",
    "तिखट": "लाल तिखट", "मिरची पावडर": "लाल तिखट", "हळद": "हळद पावडर", "चणा डाळ": "हरभरा डाळ",
    "चना डाळ": "हरभरा डाळ", "तुरीची डाळ": "तूर डाळ", "तुवर डाळ": "तूर डाळ", "मूगडाळ": "मूग डाळ",
    "शेंगदाणे": "शेंगदाणे", "दाणे": "शेंगदाणे", "सोडा": "सोडा", "लसण": "लसूण", "बटाटे": "बटाटा", "कांदे": "कांदा",
    "टमाटर": "टोमॅटो", "टोमाटो": "टोमॅटो", "अंडे": "अंडी", "अंड": "अंडी", "दुध": "दूध", "चहापत्ती": "चहा पावडर",
    "चायपत्ती": "चहा पावडर", "चहा पत्ती": "चहा पावडर", "सुके खोबरे": "सुके खोबरे", "खोबरे": "सुके खोबरे",
    "रवा": "रवा", "सुजी": "रवा", "बेसन पीठ": "बेसन", "मैद्याचे पीठ": "मैदा",
}
_SYN = {_canon(k): v for k, v in _SYN_RAW.items()}


def _keys(name):
    ks = {_canon(name)}
    m = re.match(r"^(.*?)\s*\((.*?)\)\s*$", name or "")
    if m:
        ks.add(_canon(m.group(1)))
        ks.add(_canon(m.group(2)))
        ks.add(_canon(m.group(1) + m.group(2)))
    return {k for k in ks if k}


def build_index(products):
    """products: [(id, name)] -> [(id, keys)]"""
    return [(pid, name, _keys(name)) for pid, name in products]


def _score(q, key):
    if q == key:
        return 1.0
    lo, hi = sorted((len(q), len(key)))
    if key.startswith(q) or q.startswith(key):
        return 0.80 + 0.20 * lo / hi
    if q in key or key in q:
        return 0.70 + 0.25 * lo / hi
    return SequenceMatcher(None, q, key).ratio()


def match(name, index, k=5, min_score=0.5):
    """-> [(id, score)] उतरत्या क्रमाने."""
    q = _canon(name)
    if not q:
        return []
    alt = _SYN.get(q)
    qs = [q] + ([_canon(alt)] if alt else [])
    scored = []
    for pid, _n, keys in index:
        s = max(_score(x, key) for x in qs for key in keys)
        if alt and any(_canon(alt) == key for key in keys):
            s = max(s, 0.97)
        if s >= min_score:
            scored.append((pid, round(s, 3)))
    scored.sort(key=lambda x: -x[1])
    return scored[:k]


def auto_pick(cands):
    """स्पष्ट विजेता असेल तरच id, नाहीतर None (दुकानदार निवडेल)."""
    if not cands:
        return None
    top = cands[0][1]
    second = cands[1][1] if len(cands) > 1 else 0
    if top >= 0.99 and second < 0.99:
        return cands[0][0]
    return cands[0][0] if top >= 0.8 and top - second >= 0.08 else None


# ---------------- बोललेल्या यादीचे तुकडे ----------------
_SEP_RE = re.compile(r"[\n,;।|]+|\s(?:आणि|व|मग|नंतर|पुढे|तसेच)\s")
_STRONG = {"अर्धा", "अर्ध", "अर्धी", "अर्धे", "पाव", "पाऊण", "सव्वा", "सवा", "दीड", "दिड", "अडीच", "पावणे"}


def _toks(chunk):
    t = normalize_line(chunk)
    out = []
    for tok in t.split(" "):
        if not tok or tok in _FILLER:
            continue
        m = _NUMUNIT_RE.match(tok)
        if m and m.group(2).strip(".").lower() in _UNITS:
            out += [m.group(1), m.group(2)]
        else:
            out.append(tok)
    return out


def _is_num(tok):
    return bool(_NUM_RE.match(tok)) or tok in _WORDS or tok in _STRONG or tok.startswith("साडे")


def _is_unit(tok):
    return tok.strip(".").lower() in _UNITS


def _groups(toks):
    """टोकन -> [('N', [..]), ('U', [..]), ('W', [..])] ; प्रमाण = संख्या + (एकक)"""
    out, i = [], 0
    while i < len(toks):
        tk = toks[i]
        if _is_num(tk):
            g = [tk]
            if tk in ("पावणे", "सव्वा", "सवा") and i + 1 < len(toks) and _is_num(toks[i + 1]):
                i += 1
                g.append(toks[i])
            if i + 1 < len(toks) and _is_unit(toks[i + 1]):
                i += 1
                g.append(toks[i])
            out.append(("N", g))
        else:
            out.append(("W", [tk]))
        i += 1
    return out


def split_voice(text):
    """एका दमात बोललेली यादी -> ओळी. 'साखर दोन किलो तेल अर्धा लिटर' -> ['साखर दोन किलो', 'तेल अर्धा लिटर'].
    ओळीत दोनपेक्षा कमी प्रमाण असतील तर ओळ तशीच ठेवतो (टाईप केलेली यादी बिघडत नाही)."""
    lines = []
    for chunk in _SEP_RE.split(" " + (text or "") + " "):
        chunk = chunk.strip()
        if not chunk:
            continue
        gs = _groups(_toks(chunk))
        if sum(1 for k, _ in gs if k == "N") < 2:
            lines.append(chunk)
            continue
        qty_first = gs[0][0] == "N"
        seg, has_n, has_w = [], False, False
        def flush():
            nonlocal seg, has_n, has_w
            if seg:
                lines.append(" ".join(seg))
            seg, has_n, has_w = [], False, False
        for kind, g in gs:
            if kind == "N":
                if qty_first and has_n and has_w:
                    flush()
                seg += g
                has_n = True
                if not qty_first:
                    flush()
            else:
                seg += g
                has_w = True
        flush()
    return lines
