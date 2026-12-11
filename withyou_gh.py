import json
import os
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup

URL = "https://www.with-you.kr/?fs_area=&fs_hotel=45&frdate=&todate=&stx="
TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]
STATE_FILE = Path("seen.json")
KEYWORDS = []      # 예: ["그랜드하얏트", "연회서빙"] (비우면 전체 공고 대상)
MAX_SHOW = 30      # 한 번의 텔레그램 메시지에 표시할 최대 공고 수

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
        "Mobile/15E148 Safari/604.1"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
}

# 예시 패턴: 날짜 / 공고명 / 시급(괄호 포함) / 마일리지 / 모집인원
# 실제 페이지 텍스트 구조가 다르면 이 정규식을 사이트 출력에 맞게 수정해야 합니다.
ROW_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})(?:\s*\([월화수목금토일]\))?\s+"
    r"(.+?)\s+"
    r"([\d,]+\s*\([^)]*\))\s+"
    r"(\d+)\s+(\d+)\s*명"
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
    for date, title, wage, mileage, count in ROW_RE.findall(text):
        jobs.append({
            "key": f"{date}|{title.strip()}",
            "date": date.strip(),
            "title": title.strip(),
            "wage": wage.strip(),
            "mileage": mileage.strip(),
            "count": count.strip(),
        })

    if not jobs:
        print("페이지 텍스트 일부:", text[:800])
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
            f"   💰 {job['wage']} / 👥 {job['count']}명",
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
        print("파싱된 공고 0건 - 페이지 텍스트 일부와 ROW_RE 패턴 확인 필요")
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
