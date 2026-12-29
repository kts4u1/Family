"""위키백과 '관향' 글(예: "경상남도 김해시")을 지도의 시군구에 잇는다.

find(text, regions) 이 돌려주는 것:
    [{"n": "경상남도 김해시", "r": [시군구 번호, ...]}, ...]   지도에 있는 곳
    [{"n": "황해남도 신천군", "x": "nk"}]                    지금의 북한 지역
    [{"n": "산둥성 취푸시", "x": "cn"}]                      중국
    []                                                      어디인지 알 수 없음

지도와 인구는 2015년 이름이라, 그 뒤 바뀐 시도 이름과 옮겨 간 군위군을 2015년 이름으로 되돌린다.
"""

import re

SIDO_2015 = {
    "강원특별자치도": "강원도", "전북특별자치도": "전라북도", "제주도": "제주특별자치도", "제주": "제주특별자치도",
    "세종시": "세종특별자치시", "서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시",
    "광주광역시": "광주광역시", "대전": "대전광역시", "울산": "울산광역시",
}
NK = re.compile(r"황해|평안|함경|자강도|양강도|량강도|평양|개성|개풍|장풍|조선민주주의|강원(?:특별자치)?도 (?:통천|평강|이천|회양|안변|김화|고산|원산|문천|법동|세포|창도|판교)")
CN = re.compile(r"중국|중화|[가-힣]+성(?:\s|$)|소주시|태원|광동성|하남성|허난성|산시성|산둥|절강성|사천성")


def _one(text, regions, sidos):
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"^(?:대한민국|한국)\s+", "", text.strip())
    tk = text.split()
    if not tk:
        return None
    if NK.search(text):
        return {"n": text, "x": "nk"}
    # 광주광역시와 전라남도가 합친 이름은 시군구로 가른다
    merged = tk[0] == "전남광주통합특별시"
    sido = SIDO_2015.get(tk[0], tk[0])
    rest = tk[1:]
    if merged:
        sido = "전라남도" if rest else "광주광역시"
    if rest and rest[0] == "군위군":
        sido = "경상북도"
    known = sido in sidos
    if not known and CN.search(text):
        return {"n": text, "x": "cn"}
    if sido == "세종특별자치시":
        rest = []
    if known and not rest:
        return {"n": sido, "r": [i for i, r in enumerate(regions) if r.split()[0] == sido]}
    names = rest if known else tk
    # 시·군·구 이름을 긴 것부터(포항시 북구 → 포항시) 맞춰 본다
    for depth in (2, 1):
        if len(names) >= depth:
            key = " ".join(names[:depth])
            hit = [i for i, r in enumerate(regions) if r.split()[0] == sido and (r.split(" ", 1)[1] + " ").startswith(key + " ")]
            if hit:
                return {"n": f"{sido} {key}", "r": hit}
    # 원문의 시도가 틀렸거나 빠졌으면(전라남도 남원시 등) 전국에 하나뿐인 시군일 때만 쓴다
    if names and re.search(r"[시군]$", names[0]):
        hit = [i for i, r in enumerate(regions) if (r.split(" ", 1)[-1] + " ").startswith(names[0] + " ")]
        if hit and len({regions[i].split()[0] for i in hit}) == 1:
            return {"n": f"{regions[hit[0]].split()[0]} {names[0]}", "r": hit}
    # 군이 시로 바뀐 곳(양산군 → 양산시), 읍만 적은 곳(성주읍 → 성주군)
    if known and names and names[0][-1] in "군읍":
        key = names[0][:-1] + ("시" if names[0][-1] == "군" else "군")
        hit = [i for i, r in enumerate(regions) if r.split()[0] == sido and (r.split(" ", 1)[1] + " ").startswith(key + " ")]
        if hit:
            return {"n": f"{sido} {key}", "r": hit}
    return None


def find(text, regions):
    sidos = {r.split()[0] for r in regions}
    out = []
    for part in re.split(r"\s*·\s*", text or ""):
        o = _one(part, regions, sidos)
        if o and o not in out:
            out.append(o)
    # 지도에 있는 곳이 하나라도 있으면 그곳만
    return [o for o in out if "r" in o][:3] or out[:1]


def from_lead(lead):
    """정보 상자에 관향이 없을 때 '경상북도 경주시를 본관으로 하는'에서 땅 이름을 뽑는다"""
    m = re.search(r"((?:[가-힣]+(?:도|시)\s+)?[가-힣]+[시군](?:\s[가-힣]+[구읍면동])?)(?:\s*\([^)]*\))?[을를]\s*(?:본관|관향)", lead[:300])
    return m.group(1) if m else ""
