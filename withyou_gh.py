import json
import os
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup

URL = "https://www.with-you.kr/day.php?fs_area=&fs_hotel=45&frdate=&todate=&stx="
TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]
STATE_FILE = Path("seen.json")
KEYWORDS = []      # 예: ["홀서빙", "조리부"] (비우면 전체 공고 대상)
MAX_SHOW = 30      # 한 번의 텔레그램 메시지에 표시할 최대 공고 수

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
        "Mobile/15E148 Safari/604.1"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
}

# 실제 텍스트 구조:
# 날짜(YYYY-MM-DD) + 공고내용 + 인원(N명) + 호텔명 + 시급(14000원) + 마일리지(500P)
ROW_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})\s+"
    r"(.+?)\s+"
    r"(\d+)\s*명\s+"
    r"(.+?)\s+"
    r"([\d,]+원)\s+"
    r"(\d+P)"
)


def fetch_jobs():
    resp = requests.get(URL, headers=HEADERS, timeout=30)
    print(f"HTTP {resp.status_code}, 길이 {len(resp.text)}")
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()

    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    jobs = []
    for date, detail, count, hotel, wage, mileage in ROW_RE.findall(text):
        date = date.strip()
        detail = detail.strip()
        hotel = hotel.strip()
        count = count.strip()
        wage = wage.strip()
        mileage = mileage.strip()
        title = f"{hotel} - {detail}" if hotel else detail
        jobs.append({
            "key": f"{date}|{title}|{wage}|{count}",
            "date": date,
            "title": title,
            "wage": wage,
            "mileage": mileage,
            "count": count,
        })

    if not jobs:
        print("페이지 텍스트 뒷부분:", text[1000:4500])
    return jobs


def send_telegram(message: str):
    for i in range(0, len(message), 3800):
        chunk = message[i:i + 3800]
        res = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            data={
                "chat_id": TG_CHAT_ID,
                "text": chunk,
                "disable_web_page_preview": True,
            },
            timeout=20,
        )
        res.raise_for_status()


def matches_keywords(job: dict) -> bool:
    if not KEYWORDS:
        return True
    return any(kw in job["title"] for kw in KEYWORDS)


def format_jobs(jobs: list[dict]) -> str:
    lines = [f"🆕 새 공고 {len(jobs)}건", ""]
    for job in jobs[:MAX_SHOW]:
        lines.extend([
            f"📅 {job['date']}",
            f"   {job['title']}",
            f"   💰 {job['wage']} ({job['mileage']}) / 👥 {job['count']}명",
            "",
        ])
    if len(jobs) > MAX_SHOW:
        lines.extend([f"...외 {len(jobs) - MAX_SHOW}건", ""])
    lines.append(URL)
    return "\n".join(lines)


def load_seen() -> set[str]:
    if not STATE_FILE.exists():
        return set()
    data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return set(data) if isinstance(data, list) else set()


def save_seen(seen: set[str]):
    STATE_FILE.write_text(
        json.dumps(sorted(seen), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main():
    jobs = fetch_jobs()
    if not jobs:
        print("파싱된 공고 0건 - 페이지 텍스트 뒷부분과 ROW_RE 패턴 확인 필요")
        raise SystemExit(1)

    print(f"파싱된 공고 {len(jobs)}건")
    current_keys = {j["key"] for j in jobs}

    if not STATE_FILE.exists():
        save_seen(current_keys)
        print(f"최초 실행: 기존 공고 {len(current_keys)}건을 seen.json에 저장했습니다.")
        return

    seen = load_seen()
    new_jobs = [j for j in jobs if j["key"] not in seen and matches_keywords(j)]

    if new_jobs:
        new_jobs.sort(key=lambda j: (j["date"], j["title"]))
        send_telegram(format_jobs(new_jobs))
        print(f"새 공고 {len(new_jobs)}건 텔레그램 발송 완료")
    else:
        print("새 공고 없음")

    if current_keys - seen:
        save_seen(seen | current_keys)
        print("seen.json 업데이트 완료")


if __name__ == "__main__":
    main()
