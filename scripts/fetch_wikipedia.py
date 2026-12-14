"""한국어 위키백과에서 성씨·본관 문서의 원문(위키텍스트)을 받아 data/raw/wikipedia.json 에 모은다.

- 본관 문서는 "김해 김씨"처럼 "<본관> <성>씨", 성씨 문서는 "김 (성씨)" 같은 제목으로 찾는다.
- 넘겨주기 문서는 따라가고, 없는 문서는 null 로 적어 다시 묻지 않는다.
- 본관 문서가 없으면 두음법칙으로 달리 쓰는 성(유↔류, 나↔라, 이↔리 등)으로 한 번 더 찾는다.
  통계 자료는 "문화 유씨", 위키백과는 "문화 류씨"처럼 쓰는 일이 있어서다.
- 위키백과 서버에 부담을 주지 않게 요청 사이를 띄우고, 429 응답이면 Retry-After 만큼 기다린다.
- 이미 받은 제목은 건너뛰므로 중간에 끊겨도 다시 실행하면 이어서 받는다.

위키백과 글은 CC BY-SA 4.0 이다. 화면에는 문서 제목, 링크, 받은 날짜를 함께 보여준다.

    python3 scripts/fetch_wikipedia.py
"""

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "wikipedia.json"
UA = "surname-clan-map/1.0 (static site builder; contact via repository)"
GAP = 1.5
REDIRECT = re.compile(r"^\s*#(?:넘겨주기|REDIRECT)\s*\[\[([^\]|#]+)", re.I)
DISAMBIG = re.compile(r"\{\{\s*(동음이의|disambig)", re.I)
# 두음법칙으로 달리 쓰는 성
ALT = {"유": "류", "류": "유", "나": "라", "라": "나", "노": "로", "로": "노", "이": "리", "리": "이",
       "임": "림", "림": "임", "양": "량", "량": "양", "염": "렴", "렴": "염", "여": "려", "려": "여",
       "육": "륙", "륙": "육", "용": "룡", "룡": "용"}


def alt_title(title):
    """'문화 유씨' → '문화 류씨'. 바꿀 수 없으면 None"""
    m = re.fullmatch(r"(\S+) (\S)씨", title)
    if not m or m.group(2) not in ALT:
        return None
    return f"{m.group(1)} {ALT[m.group(2)]}씨"


def raw(title):
    url = "https://ko.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")) + "?action=raw"
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (429, 503):
                wait = int(e.headers.get("Retry-After") or 20) + 2
                print(f"  {e.code}, {wait}초 기다림", flush=True)
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  연결 오류 {e}, 다시 시도", flush=True)
            time.sleep(10 * (attempt + 1))
    raise SystemExit(f"받지 못함: {title}")


def main():
    stats = json.loads((ROOT / "data" / "stats.json").read_text(encoding="utf-8"))
    ex = stats["exact"]
    want = [f"{c['c']} {c['k']}씨" for c in ex["clans"] if c["c"] != "기타"]
    want += [f"{s['k']} (성씨)" for s in ex["surnames"]]

    db = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"fetched": None, "pages": {}, "asked": {}}
    asked, pages = db["asked"], db["pages"]
    todo = [t for t in want if t not in asked]
    print(f"물어볼 제목 {len(todo)}개 (전체 {len(want)}개)", flush=True)

    def save():
        db["fetched"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        OUT.write_text(json.dumps(db, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")

    def follow(title):
        """제목 하나를 넘겨주기까지 따라가 받은 문서 제목(없으면 None)"""
        cur, seen = title, []
        while cur not in pages:
            text = raw(cur)
            time.sleep(GAP)
            if text is None:
                return None
            m = REDIRECT.match(text)
            if m and len(seen) < 3:
                seen.append(cur)
                cur = m.group(1).strip().replace("_", " ")
                continue
            pages[cur] = text
        return cur

    def resolve(title, found):
        """동음이의 문서면 '진주 강씨 (강이식)'처럼 같은 제목으로 시작하는 문서들을 받아 목록으로"""
        if not found or not DISAMBIG.search(pages[found]):
            return found
        links = re.findall(r"\[\[([^\]|#]+)", pages[found])
        surname = title.endswith(" (성씨)")
        bases = {title.replace(" (성씨)", ""), found.replace(" (동음이의)", "")}
        cands = []
        for ln in links:
            ln = ln.strip()
            if ln == found or ln in cands or ":" in ln:
                continue
            # 본관: '안동 김씨 (구)', '구 안동 김씨'처럼 본관 이름이 든 문서. 성씨: '왕 (한국 성씨)'처럼 '성씨'가 든 문서
            if surname and not (ln.startswith(tuple(bases)) and "성씨" in ln):
                continue
            if not surname and not any(b in ln for b in bases):
                continue
            cands.append(ln)
        got = []
        for c in cands[:6]:
            g = follow(c)
            # 넘겨주기 끝이 다시 동음이의 문서면 뺀다
            if g and g not in got and not DISAMBIG.search(pages[g]):
                got.append(g)
        return got or None

    # 예전에 받은 동음이의 문서도 다시 풀어 본다
    for title, found in list(asked.items()):
        if isinstance(found, str) and DISAMBIG.search(pages.get(found, "")):
            asked[title] = resolve(title, found)
            print(f"동음이의 {title} → {asked[title]}", flush=True)

    def with_alt(title):
        """없으면 두음법칙 표기로 한 번 더. 다른 표기로 물은 것도 asked 에 적어 다시 묻지 않는다."""
        found = asked.get(title)
        alt = alt_title(title)
        if found or not alt:
            return found
        if alt not in asked:
            asked[alt] = resolve(alt, follow(alt))
        return asked[alt]

    for n, title in enumerate(todo, 1):
        asked[title] = resolve(title, follow(title))
        asked[title] = with_alt(title)
        if n % 25 == 0 or n == len(todo):
            save()
            print(f"{n}/{len(todo)} · 문서 {len(pages)}개", flush=True)

    # 예전에 못 찾은 본관도 다른 표기로 찾아본다
    retry = [t for t in want if not asked.get(t) and alt_title(t)]
    for n, title in enumerate(retry, 1):
        asked[title] = with_alt(title)
        if asked[title]:
            print(f"다른 표기 {title} → {asked[title]}", flush=True)
        if n % 25 == 0:
            save()
    save()
    found = sum(1 for v in asked.values() if v)
    print(f"끝: 제목 {len(asked)}개 중 문서가 있는 것 {found}개", flush=True)


if __name__ == "__main__":
    sys.exit(main())
