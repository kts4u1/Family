#!/usr/bin/env python3
"""통계청(국가데이터처) SGIS 성씨분포 CSV와 시군구 경계를 앱용 JSON으로 바꾼다.

입력 (data/raw/)
  sgis_surname_2015.csv  성씨, 성씨분포시군구명, 인구수(구간)
  sgis_clan_2015.csv     성씨, 본관, 성씨분포시군구명, 인구수(구간)
  kostat_municipalities_2013_simple.geojson  통계청 센서스용 시군구 경계(2013)
  kosis_DT_1IN15SB_2015.csv  KOSIS 성씨ㆍ본관별 인구(전국·시도, 정확한 숫자). 없으면 건너뛴다.

출력 (data/)
  stats.json  시군구 목록, 성씨·본관별 시군구 인구 구간, 전국·시도별 정확한 인구
  map.json    시군구 경계를 미리 투영한 SVG 경로

실행: python3 scripts/build_data.py
"""
import csv
import io
import json
import math
import re
import unicodedata
from pathlib import Path

import origin
import wiki_text

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data"

# 원자료의 인구 구간 → 0~5 단계
BUCKETS = [
    ("10 미만", "10명 미만"),
    ("10 이상 ~ 100 미만", "10~100명"),
    ("100 이상 ~ 1000 미만", "100~1,000명"),
    ("1,000 이상 ~ 10,000 미만", "1,000~1만 명"),
    ("10,000 이상 ~ 100,000 미만", "1만~10만 명"),
    ("100,000 이상 ~ 1,000,000 미만", "10만~100만 명"),
]
BUCKET_CODE = {raw: str(i) for i, (raw, _) in enumerate(BUCKETS)}

# 경계 코드 앞 두 자리 → 2015년 자료의 시도 이름
SIDO = {
    "11": "서울특별시", "21": "부산광역시", "22": "대구광역시", "23": "인천광역시",
    "24": "광주광역시", "25": "대전광역시", "26": "울산광역시", "29": "세종특별자치시",
    "31": "경기도", "32": "강원도", "33": "충청북도", "34": "충청남도",
    "35": "전라북도", "36": "전라남도", "37": "경상북도", "38": "경상남도",
    "39": "제주특별자치도",
}

# 2014년 청주시·청원군 통합으로 2013년 경계에는 2015년의 청주시 4개 구가 없다.
# 옛 청주시 2개 구와 청원군 경계를 묶어 '청주시' 한 덩어리로 그린다.
CHEONGJU_SHAPES = {"33011", "33012", "33310"}
CHEONGJU_REGIONS = ["청주시 상당구", "청주시 서원구", "청주시 청원구", "청주시 흥덕구"]


def read_csv(name):
    with open(RAW / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# KOSIS 파일의 시도 이름(현재 이름) → 2015년 자료의 시도 이름
SIDO_ALIAS = {"강원특별자치도": "강원도", "전북특별자치도": "전라북도"}
# '김(金)', '황보(皇甫)', '설(?)' 처럼 한글 성 + 괄호 속 한자. 본관은 괄호 안이 한글이라 걸리지 않는다.
SURNAME_RE = re.compile(r"([가-힣]{1,2})\(([\u3400-\u9fff\uf900-\ufaff]{1,2}|\?)\)")


def nfc(s):
    # 원자료에 섞인 호환용 한자(예: U+F9E1 李)를 표준 한자(U+674E 李)로 맞춘다
    return unicodedata.normalize("NFC", s.strip())


def split_surname(label):
    """'김(金)' → ('김', '金')"""
    m = re.fullmatch(r"(.+)\((.+)\)", nfc(label))
    return (m.group(1), m.group(2)) if m else (nfc(label), "")


def read_kosis(sido_names):
    """KOSIS 성씨ㆍ본관별 인구 CSV(코드 없이 받은 것)를 읽는다.

    첫 두 열은 '성씨, 본관별', '행정구역별'이고, 값은 머리글에 '2015'가 들어간 열이다
    (받는 설정에 따라 '항목', '단위' 열이 끼기도 한다). 2레벨까지 받으면 본관 행이 자기 성씨 행 바로 뒤에 온다.
    인원이 적은 칸은 KOSIS가 공개하지 않는다. 행이 아예 없거나 값이 'X'로 나오는데, 둘 다 None으로 둔다.
    """
    path = RAW / "kosis_DT_1IN15SB_2015.csv"
    if not path.exists():
        return None
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    rows = list(csv.reader(io.StringIO(text)))
    header, rows = rows[0], [r for r in rows[1:] if r]
    vcol = max(i for i, h in enumerate(header) if "2015" in h)
    cols = ["전국"] + sido_names
    # 같은 이름이 여러 성씨 아래 본관으로 나올 수 있어, 이름이 바뀌거나 '전국' 행이 오면 새 항목으로 본다
    order, vec = [], {}
    last = None
    for row in rows:
        label, region, value = nfc(row[0]), SIDO_ALIAS.get(row[1].strip(), row[1].strip()), row[vcol].strip()
        if region not in cols:
            raise SystemExit(f"모르는 행정구역: {region}")
        if label != last or region == "전국":
            order.append(label)
            vec[len(order) - 1] = [None] * len(cols)
            last = label
        if value.isdigit():
            vec[len(order) - 1][cols.index(region)] = int(value)
        elif value not in ("X", "-", ""):
            raise SystemExit(f"모르는 값: {label} {region} {value}")

    total = vec[order.index("계")]
    surnames, clans, other = [], [], None
    parent = None
    named_sum = 0
    for i, label in enumerate(order):
        if label == "계":
            continue
        m = SURNAME_RE.fullmatch(label)
        if m:
            parent = {"k": m.group(1), "h": m.group(2), "n": vec[i]}
            surnames.append(parent)
            named_sum += vec[i][0] or 0
        elif label == "기타" and i == len(order) - 1 and named_sum + (vec[i][0] or 0) == total[0]:
            other = vec[i]
        elif parent is not None:
            clans.append({"k": parent["k"], "h": parent["h"], "c": label, "n": vec[i]})
        else:
            raise SystemExit(f"성씨 앞에 나온 행: {label}")
    if sum(s["n"][0] for s in surnames) + (other[0] if other else 0) != total[0]:
        raise SystemExit("KOSIS 성씨 인구 합계가 전체와 맞지 않음")
    # 본관(기타 포함)을 더하면 성씨 전국 인구가 되어야 한다
    for s in surnames:
        mine = [c["n"][0] for c in clans if c["k"] == s["k"] and c["h"] == s["h"]]
        if mine and None not in mine and sum(mine) != s["n"][0]:
            raise SystemExit(f"{s['k']}({s['h']}) 본관 합계 {sum(mine)} ≠ 성씨 인구 {s['n'][0]}")
    return {
        "source": {
            "name": "KOSIS 성씨ㆍ본관별 인구 - 시군구 (DT_1IN15SB), 2015 인구주택총조사",
            "url": "https://kosis.kr/statHtml/statHtml.do?orgId=101&tblId=DT_1IN15SB",
        },
        "cols": cols,
        "total": total,
        "other": other,
        "surnames": sorted(surnames, key=lambda s: (s["k"], s["h"])),
        "clans": clans,
    }


def map_name(code, name):
    """경계 이름을 2015년 자료의 '시도 시군구' 형태로 맞춘다. '수원시장안구' → '수원시 장안구'"""
    m = re.fullmatch(r"(.+시)(.+구)", name)
    if m and code[:2] not in ("11", "21", "22", "23", "24", "25", "26"):
        name = f"{m.group(1)} {m.group(2)}"
    return f"{SIDO[code[:2]]} {name}"


def write_data(name, obj):
    """data/<name>.json 과, 파일을 더블클릭해 열 때 쓰는 data/<name>.js 를 함께 쓴다.
    브라우저는 file:// 에서 fetch 로 JSON 을 읽지 못하지만 <script src> 는 읽는다."""
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    (OUT / f"{name}.json").write_text(text, encoding="utf-8")
    js = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    (OUT / f"{name}.js").write_text(
        "// scripts/build_data.py 가 만든 파일이에요. 직접 고치지 마세요.\n"
        f"(window.SURNAME_MAP_DATA = window.SURNAME_MAP_DATA || {{}}).{name} = {js};\n",
        encoding="utf-8",
    )


def build_info(ex, regions):
    """위키백과 원문(data/raw/wikipedia.json)에서 성씨·본관 설명을 뽑아 성씨별 파일 data/info/<n>.js 로 쓴다.
    화면은 고른 성씨의 파일만 불러온다. stats.json 에는 어떤 성씨가 몇 번 파일인지만 적는다."""
    src = RAW / "wikipedia.json"
    info_dir = OUT / "info"
    if not src.exists():
        return None
    db = json.loads(src.read_text(encoding="utf-8"))
    asked, pages = db["asked"], db["pages"]
    parsed = {}

    def article(title):
        if title not in parsed:
            a = wiki_text.parse_article(pages[title])
            a["t"] = title
            # 본관이 있는 곳을 지도의 시군구에 잇는다
            a["o"] = origin.find(a["box"].get("관향") or origin.from_lead(a["lead"]), regions)
            parsed[title] = a
        return parsed[title]

    by_k = {}
    for s in ex["surnames"]:
        by_k.setdefault(s["k"], set()).add(s["h"])
    files, kept, skipped = {}, 0, []
    info_dir.mkdir(exist_ok=True)
    for old in info_dir.glob("*"):
        old.unlink()
    for n, s in enumerate(ex["surnames"]):
        k, h = s["k"], s["h"]
        chunk = {"a": {}, "c": {}, "s": ""}

        def accept(title):
            """같은 한글 성에 한자가 여럿이면(강 姜·康 등) 문서가 밝힌 성 한자가 맞을 때만 쓴다"""
            a = article(title)
            if len(by_k[k]) == 1:
                return True
            m = re.search(r"([\u3400-\u9fff]{1,2})氏", nfc(a["name"]))
            # '昌原 仇氏 → 具氏'처럼 한자가 바뀐 본관은 첫 문단에 '具氏'가 나온다
            return bool(m and m.group(1).endswith(nfc(h))) or nfc(h) + "氏" in nfc(a["lead"][:200])

        def pick(found):
            """asked 값(제목, 동음이의면 제목 목록) 중 이 한자에 맞는 문서들"""
            return [t for t in ([found] if isinstance(found, str) else found or []) if accept(t)]

        for c in ex["clans"]:
            if c["k"] != k or c["h"] != h or c["c"] == "기타":
                continue
            found = asked.get(f"{c['c']} {k}씨")
            titles = pick(found)
            if titles:
                # 안동 김씨(구·신)처럼 위키백과가 여러 갈래로 나눈 본관은 제목 목록으로 둔다
                chunk["c"][c["c"]] = titles[0] if len(titles) == 1 else titles
                for title in titles:
                    chunk["a"][title] = article(title)
            elif found:
                skipped.append(f"{c['c']} {k}씨({h})")
        found = asked.get(f"{k} (성씨)")
        for st in ([found] if isinstance(found, str) else found or []):
            a = article(st)
            if len(by_k[k]) == 1 or nfc(h) in nfc(a["name"] + a["lead"][:200]):
                chunk["s"] = st
                chunk["a"][st] = a
                break
        if not chunk["a"]:
            continue
        files[f"{k}|{h}"] = n
        kept += len(chunk["c"])
        text = json.dumps(chunk, ensure_ascii=False, separators=(",", ":"))
        js = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        (info_dir / f"{n}.js").write_text(
            "// scripts/build_data.py 가 위키백과(CC BY-SA 4.0) 문서에서 만든 파일이에요.\n"
            f"((window.SURNAME_MAP_DATA = window.SURNAME_MAP_DATA || {{}}).info = window.SURNAME_MAP_DATA.info || {{}})[{n}] = {js};\n",
            encoding="utf-8",
        )
    size = sum(f.stat().st_size for f in info_dir.glob("*.js")) / 1024
    print(f"위키백과 설명: 본관 {kept}개, 성씨 파일 {len(files)}개, {size:.0f} KB (한자가 달라 뺀 문서 {len(skipped)}개: {', '.join(skipped)})")
    if skipped:
        print("  뺀 문서:", ", ".join(skipped[:20]))
    return {"fetched": db.get("fetched"), "files": files}


def build():
    surname_rows = read_csv("sgis_surname_2015.csv")
    clan_rows = read_csv("sgis_clan_2015.csv")
    geo = json.loads((RAW / "kostat_municipalities_2013_simple.geojson").read_text(encoding="utf-8"))

    # 시군구 순서: 경계 코드 순, 청주시는 4개 구를 이어서
    features = sorted(geo["features"], key=lambda f: f["properties"]["code"])
    regions, shapes = [], []
    cheongju_group = None
    for f in features:
        code = f["properties"]["code"]
        if code in CHEONGJU_SHAPES:
            if cheongju_group is None:
                start = len(regions)
                regions += [f"충청북도 {n}" for n in CHEONGJU_REGIONS]
                cheongju_group = {"r": list(range(start, start + 4)), "geoms": [], "code": code, "t": "청주시"}
                shapes.append(cheongju_group)
            cheongju_group["geoms"].append(f["geometry"])
            continue
        name = map_name(code, f["properties"]["name"])
        shapes.append({"r": [len(regions)], "geoms": [f["geometry"]], "code": code, "t": name.split(" ")[-1]})
        regions.append(name)

    index = {name: i for i, name in enumerate(regions)}
    data_regions = {r["성씨분포시군구명"] for r in surname_rows} | {r["성씨분포시군구명"] for r in clan_rows}
    missing = sorted(data_regions - set(index))
    unused = sorted(set(index) - data_regions)
    if missing or unused:
        raise SystemExit(f"시군구 이름이 맞지 않음\n자료에만: {missing}\n경계에만: {unused}")

    def series(rows, key):
        out = {}
        for r in rows:
            k = key(r)
            d = out.setdefault(k, ["-"] * len(regions))
            raw = r["인구수"].strip()
            if raw not in BUCKET_CODE:
                raise SystemExit(f"모르는 인구 구간: {raw}")
            d[index[r["성씨분포시군구명"]]] = BUCKET_CODE[raw]
        return out

    surnames = []
    for label, d in series(surname_rows, lambda r: r["성씨"]).items():
        ko, hanja = split_surname(label)
        surnames.append({"k": ko, "h": hanja, "d": "".join(d)})
    surnames.sort(key=lambda s: (s["k"], s["h"]))

    clans = []
    for (label, clan), d in series(clan_rows, lambda r: (r["성씨"], r["본관"].strip())).items():
        ko, hanja = split_surname(label)
        clans.append({"k": ko, "h": hanja, "c": nfc(clan), "d": "".join(d)})
    clans.sort(key=lambda c: (c["k"], c["h"], c["c"]))

    stats = {
        "source": {
            "name": "국가데이터처(옛 통계청) SGIS 성씨분포 — 2015 인구주택총조사",
            "url": "https://www.data.go.kr/data/15143908/fileData.do",
            "license": "공공데이터포털 이용허락범위 제한 없음",
            "year": 2015,
        },
        "buckets": [label for _, label in BUCKETS],
        "regions": regions,
        "surnames": surnames,
        "clans": clans,
        "exact": read_kosis(list(SIDO.values())),
    }
    ex = stats["exact"]
    if ex:
        have = {(s["k"], s["h"]) for s in ex["surnames"]}
        lost = [(s["k"], s["h"]) for s in surnames if (s["k"], s["h"]) not in have]
        if lost:
            raise SystemExit(f"SGIS 성씨가 KOSIS에 없음: {lost}")
        # SGIS 본관 이름 '진주(진양)'은 KOSIS의 '진주'와 '진양'을 합친 것이다.
        # '안동(구)', '남양(당홍계)'처럼 괄호 안이 KOSIS 본관이 아니면 괄호 앞 이름만 잇는다.
        kc = {}
        for c in ex["clans"]:
            kc.setdefault((c["k"], c["h"]), set()).add(c["c"])
        for c in clans:
            m = re.fullmatch(r"(.+?)\((.+)\)", c["c"])
            parts = [m.group(1), m.group(2)] if m else [c["c"]]
            c["x"] = [p for p in parts if p in kc.get((c["k"], c["h"]), set())]
            if not c["x"] or c["x"][0] != parts[0]:
                raise SystemExit(f"SGIS 본관을 KOSIS에서 못 찾음: {c['k']}({c['h']}) {c['c']}")
    if ex:
        stats["info"] = build_info(ex, regions)
    write_data("stats", stats)

    # 먼 섬은 작은 상자(삽입도)에 넣어 본토 가까이 옮긴다. 울릉도와 백령도가 지도를 좌우로
    # 넓혀 본토가 작게 보이기 때문이다. 위도는 그대로 두고 경도만 옮긴다.
    #  - 울릉군: 동해안 가까이. 독도는 너무 작아 단순화한 경계 자료에서 빠졌으므로 작은 점으로 그려 울릉군에 넣는다.
    #  - 옹진군 백령도·대청도·소청도(동경 124.8도 서쪽): 강화도 서쪽 가까이
    ULLEUNG_DLON, BAENG_DLON = -1.15, 1.2
    DOKDO_AT = (129.97, 37.45)  # 삽입도 안의 독도 자리(실제는 동경 131.87도, 북위 37.24도)
    kx36 = math.cos(math.radians(36))

    def moved(geom, dlon, keep=lambda poly: True):
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        return [[[[c[0] + dlon, c[1]] for c in ring] for ring in poly] if keep(poly) else poly for poly in polys]

    def far_west(poly):
        return max(c[0] for c in poly[0]) < 124.8

    insets = []
    for s in shapes:
        if s["code"] == "37430":  # 울릉군
            polys = [poly for g in s["geoms"] for poly in moved(g, ULLEUNG_DLON)]
            r = 0.013
            dokdo = [[DOKDO_AT[0] + r * math.cos(a) / kx36, DOKDO_AT[1] + r * math.sin(a)]
                     for a in (i * math.pi / 6 for i in range(12))]
            polys.append([dokdo + dokdo[:1]])
            s["geoms"] = [{"type": "MultiPolygon", "coordinates": polys}]
            xs = [c[0] for poly in polys for c in poly[0]]
            ys = [c[1] for poly in polys for c in poly[0]]
            ux = sum(c[0] for c in polys[0][0]) / len(polys[0][0])
            box = (min(xs) - 0.05, 37.35, max(xs) + 0.1, max(ys) + 0.04)
            insets.append({"s": list(SIDO).index("37"), "box": box,
                           "t": [("울릉도·독도", box[2], box[1], "end", False), ("독도", DOKDO_AT[0], DOKDO_AT[1] - 0.015, "", True)]})
        elif s["code"] == "23320":  # 옹진군
            orig = [poly for g in s["geoms"] for poly in moved(g, 0)]
            far = [moved({"type": "Polygon", "coordinates": poly}, BAENG_DLON)[0] for poly in orig if far_west(poly)]
            polys = far + [poly for poly in orig if not far_west(poly)]
            s["geoms"] = [{"type": "MultiPolygon", "coordinates": polys}]
            xs = [c[0] for poly in far for c in poly[0]]
            ys = [c[1] for poly in far for c in poly[0]]
            box = (min(xs) - 0.05, min(ys) - 0.035, max(xs) + 0.05, max(ys) + 0.035)
            insets.append({"s": list(SIDO).index("23"), "box": box,
                           "t": [("백령도", (box[0] + box[2]) / 2, box[1], "", False)]})

    # 등거리 원통 투영(위도 36도 기준) 후 너비 1000으로 맞춘다
    pts = [
        c
        for s in shapes
        for g in s["geoms"]
        for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])
        for ring in poly
        for c in ring
    ] + [(ins["box"][i], ins["box"][j]) for ins in insets for i in (0, 2) for j in (1, 3)]
    # 가장자리 상자 선이 잘리지 않게 사방에 조금 여유를 둔다
    lon0, lon1 = min(p[0] for p in pts) - 0.03, max(p[0] for p in pts) + 0.03
    lat0, lat1 = min(p[1] for p in pts) - 0.03, max(p[1] for p in pts) + 0.03
    kx = math.cos(math.radians(36))
    scale = 1000 / ((lon1 - lon0) * kx)
    width, height = 1000, round((lat1 - lat0) * scale)

    def proj(c):
        return ((c[0] - lon0) * kx * scale, (lat1 - c[1]) * scale)

    def r1(v):
        return round(v, 1)

    def ring_path(ring):
        out, last = [], None
        for c in ring:
            p = tuple(r1(v) for v in proj(c))
            if p != last:
                out.append(f"{p[0]:g} {p[1]:g}")
                last = p
        return "M" + " ".join(out) + "Z" if len(out) > 2 else ""

    def polys_of(s):
        """모양 하나의 다각형들을 투영 좌표로: [[바깥 고리, 구멍...], ...]"""
        return [
            [[proj(c) for c in ring] for ring in poly]
            for g in s["geoms"]
            for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])
        ]

    def area_centroid(ring):
        a = cx = cy = 0.0
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            f = x0 * y1 - x1 * y0
            a += f
            cx += (x0 + x1) * f
            cy += (y0 + y1) * f
        if abs(a) < 1e-9:
            return 0.0, ring[0][0], ring[0][1]
        return abs(a) / 2, cx / (3 * a), cy / (3 * a)

    def spans(polys, y):
        """가로줄 y가 다각형 안을 지나는 구간들. 맞닿은 구간(이웃 시군구)은 하나로 잇는다."""
        out = []
        for poly in polys:
            xs = sorted(
                x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                for ring in poly
                for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1])
                if (y0 <= y < y1) or (y1 <= y < y0)
            )
            out += [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]
        out.sort()
        merged = []
        for a, b in out:
            if merged and a - merged[-1][1] < 0.5:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        return merged

    def label_point(polys):
        """지명 자리: 넓이 무게중심 높이에서 가장 넓게 안쪽을 지나는 구간의 가운데"""
        parts = [(area_centroid(poly[0]), poly) for poly in polys]
        total = sum(a for (a, _, _), _ in parts) or 1
        cy = sum(a * y for (a, _, y), _ in parts) / total
        sp = spans(polys, cy)
        if sp:
            a, b = max(sp, key=lambda s: s[1] - s[0])
            return [r1((a + b) / 2), r1(cy)]
        (_, x, y), _ = max(parts, key=lambda p: p[0][0])
        return [r1(x), r1(y)]

    def bbox(polys):
        xs = [x for poly in polys for ring in poly for x, _ in ring]
        ys = [y for poly in polys for ring in poly for _, y in ring]
        return [r1(min(xs)), r1(min(ys)), r1(max(xs)), r1(max(ys))]

    sido_codes = list(SIDO)
    map_shapes, sido_polys = [], [[] for _ in sido_codes]
    for s in shapes:
        polys = polys_of(s)
        si = sido_codes.index(s["code"][:2])
        sido_polys[si] += polys
        d = "".join(
            ring_path(ring)
            for g in s["geoms"]
            for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])
            for ring in poly
        )
        # 섬이 많은 시군구는 가장 큰 땅덩이에 이름을 단다
        biggest = max(polys, key=lambda poly: area_centroid(poly[0])[0])
        map_shapes.append({"r": s["r"], "s": si, "t": s["t"], "l": label_point([biggest]), "b": bbox(polys), "d": d})

    short = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원",
             "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
    sido = []
    for si, code in enumerate(sido_codes):
        polys = sido_polys[si]
        # 시도 이름은 큰 땅덩이(본토)만 놓고 자리를 잡는다. 먼 섬 때문에 바다 한가운데로 가지 않게.
        big = max(area_centroid(poly[0])[0] for poly in polys)
        main = [poly for poly in polys if area_centroid(poly[0])[0] >= big * 0.02]
        sido.append({"n": SIDO[code], "t": short[si], "l": label_point(main), "b": bbox(polys)})

    # 선분마다 그 선분을 쓰는 시군구들의 시도 번호. 같은 시도 두 곳이 쓰면 [i, i], 바닷가는 [i]
    owner = {}
    for s in shapes:
        si = sido_codes.index(s["code"][:2])
        for g in s["geoms"]:
            for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]):
                for ring in poly:
                    for a, b in zip(ring, ring[1:]):
                        k = tuple(sorted((tuple(a), tuple(b))))
                        owner.setdefault(k, []).append(si)

    def chain(segs):
        """선분들을 이어진 꺾은선으로 묶어 SVG 경로로"""
        adj = {}
        for i, (a, b) in enumerate(segs):
            adj.setdefault(a, []).append(i)
            adj.setdefault(b, []).append(i)
        used, lines = set(), []

        def walk(start, out):
            cur = start
            while True:
                nxt = [j for j in adj[cur] if j not in used]
                if not nxt:
                    return
                used.add(nxt[0])
                a, b = segs[nxt[0]]
                cur = b if a == cur else a
                out.append(cur)

        for i, (a, b) in enumerate(segs):
            if i in used:
                continue
            used.add(i)
            fwd, back = [a, b], []
            walk(b, fwd)
            walk(a, back)
            lines.append(back[::-1] + fwd)
        out = []
        for line in lines:
            pts, last = [], None
            for c in line:
                q = tuple(r1(v) for v in proj(c))
                if q != last:
                    pts.append("{:g} {:g}".format(*q))
                    last = q
            if len(pts) > 1:
                out.append("M" + " ".join(pts))
        return "".join(out)

    # 시도 경계선: 서로 다른 시도의 두 시군구가 함께 쓰는 선분
    border = chain([k for k, v in owner.items() if len(v) == 2 and v[0] != v[1]])
    # 시도 바깥선: 그 시도만 쓰는 바닷가 선분과 다른 시도와 맞닿은 선분 (시도 보기에서 강조할 때 씀)
    for si, sd in enumerate(sido):
        sd["o"] = chain([k for k, v in owner.items() if si in v and (len(v) == 1 or v[0] != v[1])])

    # 삽입도 상자와 섬 이름. 이름은 그 점 바로 아래에 단다(a가 end면 오른쪽 끝을 맞춤).
    # 전국 지도에서는 z가 거짓인 이름을, 그 시도를 크게 볼 때는 z가 참인 이름(독도)을 단다.
    for ins in insets:
        x0, y0 = proj((ins["box"][0], ins["box"][3]))
        x1, y1 = proj((ins["box"][2], ins["box"][1]))
        ins["b"] = [r1(x0), r1(y0), r1(x1), r1(y1)]
        ins["t"] = [{"t": name, "l": [r1(v) for v in proj((lon, lat))], "a": a, "z": z} for name, lon, lat, a, z in ins["t"]]
        del ins["box"]

    mp = {
        "source": "통계청 센서스용 행정구역경계 2013 (southkorea-maps 단순화본)",
        "insets": insets,
        "w": width,
        "h": height,
        "shapes": map_shapes,
        "sido": sido,
        "border": border,
    }
    write_data("map", mp)

    print(f"시군구 {len(regions)}곳, 성씨 {len(surnames)}개, 본관 {len(clans)}개, 지도 {width}x{height}")
    if ex:
        print(f"KOSIS 정확한 인구: 성씨 {len(ex['surnames'])}개, 본관 {len(ex['clans'])}개, 전체 {ex['total'][0]:,}명")
    for name in ("stats.json", "map.json", "stats.js", "map.js"):
        print(f"  data/{name}: {(OUT / name).stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    build()
