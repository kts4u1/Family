"""위키백과 위키텍스트를 화면에 보여줄 간단한 구조로 바꾼다.

parse_article(text) 이 돌려주는 것:
    {"name": "金海 金氏"처럼 문서가 밝힌 한자 이름 (없으면 ""),
     "box": {"관향": ..., "시조": ..., "중시조": ..., "집성촌": ...},   # 성씨 정보 상자
     "lead": "첫 문단",
     "sec": [{"h": "유래", "b": [블록, ...]}, ...],                    # 블록은 {"p": 글} 또는 {"ul": [글, ...]}
     "hr": [{"p": "경파(京派 ...)", "g": [["17세 · 67세", [["현", "鉉", 2], ...]], ...]}]}  # 항렬자표

항렬자 칸의 '口현(鉉)'은 이름 둘째 글자, '현口(鉉)'이나 '현(鉉)口'는 첫째 글자에 쓰는 항렬자라는 뜻이다.
자리 표시가 없으면 0(어느 자리인지 모름)으로 둔다.
"""

import html
import re

HANJA = "㐀-䶿一-鿿豈-﫿"
SLOT = "口○◯□ㅁ"
DROP_LINK = re.compile(r"^\s*:?\s*(파일|File|Image|그림|이미지|분류|Category)\s*:", re.I)
KEEP_LAST = {"lang", "llang", "한자", "nowrap", "작게", "small", "big", "글자", "문단", "음역", "ruby", "ruby-ja", "lang-zh", "lang-ko"}
SKIP_SECTIONS = re.compile(r"같이 보기|각주|외부 링크|참고 문헌|참고문헌|출처|주석|세계도|분파도|계보도|인구|각주와 참고")

SECTION_NAMES = [
    ("유래", re.compile(r"유래|기원|시조|연원|득성|가문의 기원")),
    ("역사", re.compile(r"역사|연혁|가계|가문")),
    ("본관", re.compile(r"^본관|관향|지명")),
    ("분파", re.compile(r"분파|파$|계파|파계|분적")),
    ("항렬", re.compile(r"항렬")),
    ("인물", re.compile(r"인물")),
    ("유적", re.compile(r"유적|사당|묘|서원|재실|문화재|집성촌|세거")),
]


def _template(m):
    body = m.group(1)
    parts = [p.strip() for p in body.split("|")]
    name = parts[0].strip().lower()
    if name in KEEP_LAST and len(parts) > 1:
        return parts[-1].split("=", 1)[-1] if "=" in parts[-1] and len(parts) > 2 else parts[-1]
    return ""


def _link(m):
    inner = m.group(1)
    if DROP_LINK.match(inner):
        return ""
    if "|" in inner:
        return inner.rsplit("|", 1)[1]
    return inner.split("#", 1)[0]


def prestrip(text):
    """줄을 나누기 전에 걷어낼 것: 주석, 각주, 그림 모음, 개체 대체 문자"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<ref[^>]*/>", "", text, flags=re.I)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.I | re.S)
    text = re.sub(r"<references[^>]*/>", "", text, flags=re.I)
    text = re.sub(r"<gallery[^>]*>.*?</gallery>", "", text, flags=re.I | re.S)
    # 닫는 대괄호가 하나 빠진 링크: [[이영진], → [[이영진]],
    text = re.sub(r"\[\[([^\[\]\n]*)\](?!\])", r"[[\1]]", text)
    return text.replace("\ufffc", "")


def drop_files(text):
    """[[파일:...]] 그림은 설명에 링크나 틀이 들어 있고 여러 줄일 수 있어 짝을 맞춰 통째로 뺀다"""
    out, i = [], 0
    rx = re.compile(r"\[\[\s*:?\s*(파일|File|Image|그림|이미지)\s*:", re.I)
    while True:
        m = rx.search(text, i)
        if not m:
            out.append(text[i:])
            break
        out.append(text[i:m.start()])
        depth, j = 0, m.start()
        while j < len(text):
            if text.startswith("[[", j):
                depth += 1
                j += 2
            elif text.startswith("]]", j):
                depth -= 1
                j += 2
                if depth == 0:
                    break
            else:
                j += 1
        i = j
    return "".join(out)


def drop_block_templates(text):
    """여러 줄에 걸친 틀(트리 차트, 인용 틀 등)은 통째로 뺀다. 한 줄짜리 틀은 clean()이 푼다."""
    out, i = [], 0
    while True:
        j = text.find("{{", i)
        if j < 0:
            out.append(text[i:])
            break
        e = _balanced(text, j)
        out.append(text[i:j])
        if "\n" not in text[j:e]:
            out.append(text[j:e])
        i = e
    return "".join(out)


def clean(s, keep_br=False):
    """위키 문법을 걷어낸 글. keep_br 이면 <br>을 줄바꿈으로 남긴다."""
    s = prestrip(s)
    # 대괄호가 하나 빠진 링크: [제목|보이는 글]]
    s = re.sub(r"(?<!\[)\[([^\[\]|]+)\|([^\[\]]+)\]\](?!\])", r"\2", s)
    for _ in range(10):
        s2 = re.sub(r"\{\{([^{}]*)\}\}", _template, s)
        if s2 == s:
            break
        s = s2
    for _ in range(10):
        s2 = re.sub(r"\[\[([^\[\]]*)\]\]", _link, s)
        if s2 == s:
            break
        s = s2
    s = re.sub(r"\[https?://[^\s\]]+\s*([^\]]*)\]", r"\1", s)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"<\s*/?\s*br\s*/?\s*>", "\n" if keep_br else " ", s, flags=re.I)  # </br> 처럼 잘못 쓴 것도
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\s*class=[\"']?[\w-]+[\"']?>", "", s)  # 반쯤 깨진 HTML 태그
    s = s.replace("'''", "").replace("''", "")
    s = re.sub(r"\[\[|\]\]|\{\{|\}\}+", "", s)  # 원문에서 짝이 안 맞아 끝까지 남은 괄호
    s = html.unescape(s).replace(" ", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\(\s*\)", "", s)
    return s.strip()


def _balanced(text, start):
    """text[start:] 가 '{{'로 시작할 때 짝이 맞는 '}}' 다음 위치"""
    depth, i = 0, start
    while i < len(text):
        if text.startswith("{{", i):
            depth += 1
            i += 2
        elif text.startswith("}}", i):
            depth -= 1
            i += 2
            if depth == 0:
                return i
        else:
            i += 1
    return len(text)


def _top_split(body, sep="|"):
    """틀·링크 안의 | 는 건너뛰고 맨 바깥 | 로 나눈다"""
    out, cur, depth = [], [], 0
    i = 0
    while i < len(body):
        two = body[i:i + 2]
        if two in ("{{", "[["):
            depth += 1
            cur.append(two)
            i += 2
            continue
        if two in ("}}", "]]"):
            depth -= 1
            cur.append(two)
            i += 2
            continue
        if body[i] == sep and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(body[i])
        i += 1
    out.append("".join(cur))
    return out


def infobox(text):
    m = re.search(r"\{\{\s*성씨\s*정보", text)
    if not m:
        return {}, text
    end = _balanced(text, m.start())
    body = text[m.start() + 2:end - 2]
    box = {}
    for part in _top_split(body)[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k in ("관향", "본관", "시조", "중시조", "집성촌", "성씨", "인물"):
            v = clean(v, keep_br=True)
            v = re.sub(r"\n+", " · " if k != "성씨" else " ", v).strip(" ·")
            if len(v) > 240:
                v = v[:240].rsplit(" ", 1)[0] + " …"
            if v:
                box["관향" if k == "본관" else k] = v
    return box, text[:m.start()] + text[end:]


def hanja_name(box, lead):
    """'金海 金氏' 같은 한자 이름. 성씨 정보 상자나 첫 문단 괄호에서 찾는다."""
    for s in (box.get("성씨", ""), lead[:200]):
        m = re.search(rf"([{HANJA}]+\s*[{HANJA}]*氏)", s)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()
    return ""


def _cells(line, sep):
    cells = []
    for c in line.split(sep):
        # 'align="left"|내용' 처럼 속성이 붙은 칸은 속성을 뗀다
        if "|" in c and not c.startswith("[[") and re.match(r'^[^|\[\]{}]*=[^|]*\|', c):
            c = c.split("|", 1)[1]
        cells.append(c)
    return cells


def table_rows(lines):
    """{| ... |} 줄들을 [(머리칸 여부, [칸 글...]), ...] 로"""
    rows, cur = [], None
    for ln in lines:
        s = ln.strip()
        if s.startswith("{|") or s.startswith("|}") or s.startswith("|+"):
            continue
        if s.startswith("|-"):
            if cur:
                rows.append(cur)
            cur = None
            continue
        if s.startswith("!"):
            cells = _cells(s[1:], "!!")
            cur = cur or [True, []]
            cur[1] += cells
        elif s.startswith("|"):
            cells = _cells(s[1:], "||")
            cur = cur or [False, []]
            cur[0] = False if cur[1] == [] else cur[0]
            cur[1] += cells
        elif cur and cur[1]:
            cur[1][-1] += "\n" + ln
    if cur:
        rows.append(cur)
    return [(h, [clean(c, keep_br=True) for c in cells]) for h, cells in rows]


ITEM = [
    re.compile(rf"([{SLOT}])?\s*([가-힣])\s*([{SLOT}])?\s*[(（]\s*([{HANJA}])\s*[)）]\s*([{SLOT}])?"),
    re.compile(rf"([{SLOT}])?\s*([{HANJA}])\s*([{SLOT}])?\s*[(（]\s*([가-힣])\s*[)）]\s*([{SLOT}])?"),
]


def gen_items(cell):
    out = []
    for k, rx in enumerate(ITEM):
        for m in rx.finditer(cell):
            before, a, mid, b, after = m.groups()
            ko, hj = (a, b) if k == 0 else (b, a)
            pos = 2 if before else 1 if (mid or after) else 0
            if [ko, hj] not in [x[:2] for x in out]:
                out.append([ko, hj, pos])
        if out:
            break
    return out


def hangryeol(body):
    """항렬 문단에서 파별 항렬자표를 뽑는다"""
    lines = body.split("\n")
    out, label, i = [], "", 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("{|"):
            j = i
            while j < len(lines) and not lines[j].strip().startswith("|}"):
                j += 1
            rows = table_rows(lines[i:j + 1])
            gens = _gens_from_rows(rows)
            marks = {it[2] for _, items in gens for it in items}
            if marks & {1, 2} and not {1, 2} <= marks:
                other = 1 if 2 in marks else 2
                for _, items in gens:
                    for it in items:
                        if it[2] == 0:
                            it[2] = other
            if gens:
                out.append({"p": label, "g": gens})
            i = j + 1
            continue
        hm = re.match(r"^(=+)\s*(.*?)\s*\1$", s)
        t = clean(hm.group(2) if hm else re.sub(r"^[*#:;]+", "", s))
        if t and not s.startswith("{{"):
            label = t[:80]
        i += 1
    return out


def _gens_from_rows(rows):
    gen_re = re.compile(r"\d+\s*세|\d+\s*代|\d+\s*대")
    gens = []

    def label(cell):
        return re.sub(r"\s*\n\s*", " · ", cell).strip().lstrip("!").replace("*", "").strip()

    # 가로표: 머리줄에 'N세'가 여럿, 아래 줄에 항렬자
    head = [r for r in rows if sum(bool(gen_re.search(c)) for c in r[1]) >= 2]
    if head:
        hcells = head[0][1]
        for _, cells in rows:
            if cells is hcells:
                continue
            for n, c in enumerate(cells):
                items = gen_items(c)
                if items and n < len(hcells):
                    gens.append([label(hcells[n]), items])
        return gens
    # 세로표: 줄마다 [N세, 항렬자, ...]
    for _, cells in rows:
        if len(cells) >= 2 and gen_re.search(cells[0]):
            items = [x for c in cells[1:] for x in gen_items(c)]
            if items:
                gens.append([label(cells[0]), items])
    return gens


def blocks(body, max_items=40, max_chars=2400):
    """문단 글을 [{p: 글} | {ul: [글]}] 로. 표는 칸을 이어 붙인 줄로 푼다."""
    out, para, used = [], [], 0

    def flush():
        nonlocal para
        if para:
            t = clean(" ".join(para))
            if t:
                out.append({"p": t})
        para = []

    for ln in body.split("\n"):
        s = ln.strip()
        if not s or s.startswith("{|") or s.startswith("|}") or s.startswith("|-") or s.startswith("|+"):
            flush()
            continue
        if s.startswith("!") or (s.startswith("|") and not s.startswith("||")):
            flush()
            cells = [clean(c) for c in _cells(s[1:], "!!" if s.startswith("!") else "||")]
            t = " · ".join(c for c in cells if c)
            if t:
                out.append({"p": t})
            continue
        if s[0] in "*#":
            flush()
            t = clean(s.lstrip("*#:; "))
            if t:
                if out and "ul" in out[-1]:
                    out[-1]["ul"].append(t)
                else:
                    out.append({"ul": [t]})
            continue
        if s.startswith("{{") and s.endswith("}}"):
            flush()
            continue
        m = re.match(r"^(={3,})\s*(.*?)\s*\1$", s)
        if m:
            flush()
            t = clean(m.group(2))
            if t:
                out.append({"h": t})
            continue
        para.append(s.lstrip(":; "))
    flush()
    # 너무 길면 자른다
    res, more = [], 0
    for b in out:
        if used >= max_chars:
            more += len(b.get("ul", [0]))
            continue
        if "h" in b:
            res.append(b)
            continue
        if "ul" in b:
            keep = b["ul"][:max_items]
            more += len(b["ul"]) - len(keep)
            used += sum(len(x) for x in keep)
            res.append({"ul": keep})
        else:
            p = b["p"]
            if used + len(p) > max_chars:
                p = p[: max(0, max_chars - used)].rsplit(" ", 1)[0] + " …"
            used += len(p)
            res.append({"p": p})
    if more:
        res.append({"more": more})
    while res and "h" in res[-1]:
        res.pop()
    return [b for b in res if b.get("p") or b.get("ul") or b.get("more") or b.get("h")]


def parse_article(text):
    box, rest = infobox(drop_files(prestrip(text)))
    rest = drop_block_templates(rest)
    m = re.search(r"^==[^=].*?==\s*$", rest, flags=re.M)
    lead_raw = rest[:m.start()] if m else rest
    lead = " ".join(b["p"] for b in blocks(lead_raw, max_chars=1200) if "p" in b)
    sec, hr = [], []
    parts = re.split(r"^==\s*([^=].*?)\s*==\s*$", rest, flags=re.M)
    for h, body in zip(parts[1::2], parts[2::2]):
        h = clean(h)
        if "항렬" in h:
            hr += hangryeol(body)
        if SKIP_SECTIONS.search(h):
            continue
        name = next((n for n, rx in SECTION_NAMES if rx.search(h)), None)
        if not name:
            continue
        if name == "항렬" and hr:
            continue
        b = blocks(body)
        if b:
            sec.append({"h": h, "b": b})
    return {"name": hanja_name(box, lead), "box": {k: v for k, v in box.items() if k not in ("성씨", "인물")},
            "people": box.get("인물", "").strip(" ,·"), "lead": lead, "sec": sec, "hr": hr}
