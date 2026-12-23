import json
import os
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

URL = "https://www.with-you.kr/day.php?fs_area=&fs_hotel=45&frdate=&todate=&stx="
TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = str(os.environ["TG_CHAT_ID"])
STATE_FILE = Path("seen.json")

TARGET_KEYWORD = "에볼루션(뷔페) 홀서빙"
MAX_SHOW = 30
POLL_INTERVAL = 2

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
        "Mobile/15E148 Safari/604.1"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
}

ROW_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})\s+"
    r"(.+?)\s+"
    r"(\d+)\s*명\s+"
    r"(.+?)\s+"
    r"([\d,]+원)\s+"
    r"(\d+P)"
)

TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s*~\s*\d{1,2}:\d{2}\b")


def extract_work_time(detail: str) -> str:
    match = TIME_RE.search(detail)
    if match:
        return re.sub(r"\s+", "", match.group(0))
    parts = [p.strip() for p in detail.split("/") if p.strip()]
    return parts[1] if len(parts) > 1 else "시간미기재"


def extract_role_name(detail: str) -> str:
    before_time = TIME_RE.split(detail)[0].strip(" /|-")
    if before_time:
        return re.sub(r"\s+", " ", before_time)
    first_part = detail.split("/")[0].strip()
    return re.sub(r"\s+", " ", first_part) if first_part else TARGET_KEYWORD


def fetch_jobs() -> list[dict]:
    resp = requests.get(URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()

    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    jobs = []
    for date, detail, count, hotel, _wage, _mileage in ROW_RE.findall(text):
        date = date.strip()
        detail = detail.strip()
        hotel = hotel.strip()
        count_str = f"{count.strip()}명"
        work_time = extract_work_time(detail)
        role_name = extract_role_name(detail)
        display_line = f"{hotel} - {role_name}/{work_time}/{count_str}"

        jobs.append({
            "key": f"{date}|{display_line}",
            "date": date,
            "detail": detail,
            "display_line": display_line,
        })
    return jobs


def matches_target(job: dict) -> bool:
    return TARGET_KEYWORD in job["detail"]


def format_jobs(jobs: list[dict]) -> str:
    lines = [f"🆕 새 공고 {len(jobs)}건", ""]
    for job in jobs[:MAX_SHOW]:
        lines.extend([
            f"📅 {job['date']}",
            f"   {job['display_line']}",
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


def save_seen(seen: set[str]) -> None:
    STATE_FILE.write_text(
        json.dumps(sorted(seen), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def send_telegram(chat_id: str, message: str) -> None:
    for i in range(0, len(message), 3800):
        chunk = message[i:i + 3800]
        res = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            data={
                "chat_id": chat_id,
                "text": chunk,
                "disable_web_page_preview": True,
            },
            timeout=15,
        )
        res.raise_for_status()


def check_new_jobs_reply(chat_id: str) -> None:
    jobs = fetch_jobs()
    if not jobs:
        send_telegram(chat_id, "공고 목록을 불러오지 못했거나 파싱된 공고가 0건입니다.")
        return

    current_keys = {j["key"] for j in jobs}

    if not STATE_FILE.exists():
        save_seen(current_keys)
        send_telegram(chat_id, f"기존 공고 {len(current_keys)}건을 기준선으로 저장했습니다.")
        return

    seen = load_seen()
    new_jobs = [j for j in jobs if j["key"] not in seen and matches_target(j)]

    if new_jobs:
        new_jobs.sort(key=lambda j: (j["date"], j["display_line"]))
        send_telegram(chat_id, format_jobs(new_jobs))
    else:
        send_telegram(chat_id, "새로운 공고가 없습니다.")

    merged = seen | current_keys
    if merged != seen:
        save_seen(merged)


def run_loop() -> None:
    offset = None
    print("텔레그램 /check 명령 대기 시작...")
    while True:
        try:
            params = {"timeout": 30}
            if offset is not None:
                params["offset"] = offset
            res = requests.get(
                f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates",
                params=params,
                timeout=40,
            )
            res.raise_for_status()
            data = res.json()

            for item in data.get("result", []):
                offset = item["update_id"] + 1
                msg = item.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", ""))
                text = (msg.get("text") or "").strip()

                if chat_id != TG_CHAT_ID:
                    continue

                if text.startswith("/check"):
                    check_new_jobs_reply(chat_id)
        except Exception as e:
            print("폴링 오류:", e)
            time.sleep(5)
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    run_loop()
