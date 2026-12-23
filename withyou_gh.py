import json
import os
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

URL = "https://www.with-you.kr/?fs_area=&fs_hotel=45&frdate=&todate=&stx="
TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]
STATE_FILE = Path("seen.json")
KEYWORDS = []      # 예: ["그랜드하얏트", "연회서빙"]  (비우면 전부 알림)
MAX_SHOW = 30      # 한 번에 알림 메시지에 보여줄 최대 공고 수
RUN_SECONDS = 270  # 한 번 실행에서 확인을 반복할 시간(초)
INTERVAL_SEC = 30  # 확인 주기(초)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    "Accept-Language": "ko-KR,ko;q=0.9",
}

# 날짜 / 호텔+업무 내용 / 시급 / 마일리지 / 모집인원
ROW_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})(?:\s*\([월화수목금토일]\))?\s+"
    r"(.+?)\s+"
    r"([\d,]+\s*\([^)]*\))\s+"
    r"(\d+)\s+(\d+)\s*명"
)


def fetch_jobs():
    r = requests.get(URL, headers=HEADERS, timeout=30)
    print("HTTP", r.status_code, "길이", len(r.text))
    r.raise_for_status()
    r.encoding = r.apparent_encoding
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style"]):
        t.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    jobs = []
    for date, title, wage, mileage, count in ROW_RE.findall(text):
        jobs.append({
            "key": f"{date}|{title}",
            "date": date, "title": title,
            "wage": wage, "count": count,
        })
    if not jobs:
        print("페이지 앞부분:", text[:500])
    return jobs


def send(text):
    for i in range(0, len(text), 3800):
        requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            data={"chat_id": TG_CHAT_ID, "text": text[i:i + 3800],
                  "disable_web_page_preview": True},
            timeout=20,
        )


def matches(job):
    if not KEYWORDS:
        return True
    return any(k in job["title"] for k in KEYWORDS)


def format_jobs(jobs):
    lines = [f"🆕 새 공고 {len(jobs)}건", ""]
    for j in jobs[:MAX_SHOW]:
        lines += [f"📅 {j['date']}", f"   {j['title']}",
                  f"   💰 {j['wage']} / 👥 {j['count']}명", ""]
    if len(jobs) > MAX_SHOW:
        lines += [f"...외 {len(jobs) - MAX_SHOW}건", ""]
    lines.append(URL)
    return "\n".join(lines)


def check_once():
    jobs = fetch_jobs()
    if not jobs:
        print("파싱된 공고 0건 - 사이트 구조 확인 필요")
        return False
    print(f"공고 {len(jobs)}건 확인")

    current = {j["key"] for j in jobs}

    # 첫 실행: 알림 없이 현재 공고만 저장
    if not STATE_FILE.exists():
        STATE_FILE.write_text(json.dumps(sorted(current), ensure_ascii=False), encoding="utf-8")
        print(f"첫 실행: {len(current)}건 저장")
        return True

    seen = set(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    new = [j for j in jobs if j["key"] not in seen and matches(j)]
    if new:
        new.sort(key=lambda j: (j["date"], j["title"]))
        send(format_jobs(new))
        print(f"새 공고 {len(new)}건 알림 전송")
    else:
        print("새 공고 없음")

    if current - seen:
        STATE_FILE.write_text(json.dumps(sorted(seen | current), ensure_ascii=False), encoding="utf-8")
    return True


def main():
    end = time.time() + RUN_SECONDS
    ok_any = False
    while True:
        try:
            ok_any = check_once() or ok_any
        except Exception as e:
            print("에러:", e)
        if time.time() + INTERVAL_SEC >= end:
            break
        time.sleep(INTERVAL_SEC)
    if not ok_any:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
