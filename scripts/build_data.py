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
                cheongju_group = {"r": list(range(start, start + 4)), "geoms": []}
                shapes.append(cheongju_group)
            cheongju_group["geoms"].append(f["geometry"])
            continue
        shapes.append({"r": [len(regions)], "geoms": [f["geometry"]]})
        regions.append(map_name(code, f["properties"]["name"]))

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
    (OUT / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # 등거리 원통 투영(위도 36도 기준) 후 너비 1000으로 맞춘다
    pts = [
        c
        for s in shapes
        for g in s["geoms"]
        for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])
        for ring in poly
        for c in ring
    ]
    lon0, lon1 = min(p[0] for p in pts), max(p[0] for p in pts)
    lat0, lat1 = min(p[1] for p in pts), max(p[1] for p in pts)
    kx = math.cos(math.radians(36))
    scale = 1000 / ((lon1 - lon0) * kx)
    width, height = 1000, round((lat1 - lat0) * scale)

    def ring_path(ring):
        out, last = [], None
        for lon, lat in ring:
            p = (round((lon - lon0) * kx * scale, 1), round((lat1 - lat) * scale, 1))
            if p != last:
                out.append(f"{p[0]:g} {p[1]:g}")
                last = p
        return "M" + " ".join(out) + "Z" if len(out) > 2 else ""

    map_shapes = []
    for s in shapes:
        d = "".join(
            ring_path(ring)
            for g in s["geoms"]
            for poly in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])
            for ring in poly
        )
        map_shapes.append({"r": s["r"], "d": d})

    mp = {
        "source": "통계청 센서스용 행정구역경계 2013 (southkorea-maps 단순화본)",
        "w": width,
        "h": height,
        "shapes": map_shapes,
    }
    (OUT / "map.json").write_text(json.dumps(mp, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print(f"시군구 {len(regions)}곳, 성씨 {len(surnames)}개, 본관 {len(clans)}개, 지도 {width}x{height}")
    if ex:
        print(f"KOSIS 정확한 인구: 성씨 {len(ex['surnames'])}개, 본관 {len(ex['clans'])}개, 전체 {ex['total'][0]:,}명")
    for name in ("stats.json", "map.json"):
        print(f"  data/{name}: {(OUT / name).stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    build()
