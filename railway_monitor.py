from datetime import datetime
import json
import os
from pathlib import Path
import re
import time
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import requests

URL = "https://www.with-you.kr/day.php?fs_area=&fs_hotel=45&frdate=&todate=&stx="
TG_TOKEN = os.environ["TG_TOKEN"].strip()
TG_CHAT_ID = str(os.environ["TG_CHAT_ID"]).strip()
STATE_FILE = Path(os.environ.get("STATE_FILE", "seen_railway.json"))
POLL_INTERVAL_SEC = int(os.environ.get("INTERVAL_SEC", "20"))
TEST_NOTIFY = os.environ.get("TEST_NOTIFY", "").strip() == "1"
KST = ZoneInfo("Asia/Seoul")

TARGET_KEYWORD = "에볼루션(뷔페) 홀서빙"
MAX_SHOW = 30

# 연결 타임아웃 5초, 읽기 타임아웃 20초
REQUEST_TIMEOUT = (5, 20)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
        "Mobile/15E148 Safari/604.1"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "close",  # 끊어진 재사용 소켓으로 인한 RemoteDisconnected 방지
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


def log(msg: str) -> None:
    print(msg, flush=True)


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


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


def fetch_jobs(session: requests.Session) -> list[dict]:
    resp = session.get(URL, headers=HEADERS, timeout=REQUEST_TIMEOUT)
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
        jobs.append(
            {
                "key": f"{date}|{display_line}",
                "date": date,
                "detail": detail,
                "display_line": display_line,
            }
        )
    return jobs


def load_seen() -> set[str]:
    if not STATE_FILE.exists():
        return set()
    data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return set(data) if isinstance(data, list) else set()


def save_seen(seen: set[str]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(sorted(seen), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(STATE_FILE)


def send_telegram(session: requests.Session, message: str) -> None:
    for i in range(0, len(message), 3800):
        chunk = message[i : i + 3800]
        res = session.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            data={
                "chat_id": TG_CHAT_ID,
                "text": chunk,
                "disable_web_page_preview": True,
            },
            timeout=(5, 10),
        )
        log(f"[{now_kst()}] [TG] status={res.status_code} body={res.text[:300]}")
        res.raise_for_status()


def format_jobs(jobs: list[dict], detected_at: str) -> str:
    lines = [
        f"🆕 새 공고 {len(jobs)}건",
        f"🕒 발견 시각(KST): {detected_at}",
        "",
    ]
    for job in jobs[:MAX_SHOW]:
        lines.extend([f"📅 {job['date']}", f"   {job['display_line']}", ""])
    if len(jobs) > MAX_SHOW:
        lines.extend([f"...외 {len(jobs) - MAX_SHOW}건", ""])
    lines.append(URL)
    return "\n".join(lines)


def send_test_notification(session: requests.Session) -> None:
    detected_at = now_kst()
    sample_jobs = [
        {
            "date": detected_at[:10],
            "display_line": f"호텔 45 - {TARGET_KEYWORD}/09:00~15:00/2명",
        }
    ]
    msg = format_jobs(sample_jobs, detected_at).replace(
        "🆕 새 공고 1건",
        "🧪 [테스트] 새 공고 1건",
        1,
    )
    send_telegram(session, msg)
    log(f"[{detected_at}] 테스트 알림 발송 완료")


def check_once(session: requests.Session) -> None:
    jobs = fetch_jobs(session)
    if not jobs:
        log(f"[{now_kst()}] 파싱 0건 (기준선 유지)")
        return

    current_keys = {j["key"] for j in jobs}
    if not STATE_FILE.exists():
        save_seen(current_keys)
        log(f"[{now_kst()}] 최초 기준선 저장: {len(current_keys)}건")
        return

    seen = load_seen()
    new_jobs = [
        j
        for j in jobs
        if j["key"] not in seen and TARGET_KEYWORD in j["detail"]
    ]
    if new_jobs:
        detected_at = now_kst()
        new_jobs.sort(key=lambda j: (j["date"], j["display_line"]))
        send_telegram(session, format_jobs(new_jobs, detected_at))
        log(f"[{detected_at}] 새 공고 {len(new_jobs)}건 발송")

    merged = seen | current_keys
    if merged != seen:
        save_seen(merged)


def main() -> None:
    fail_count = 0
    backoff = 0
    log(f"[{now_kst()}] 서버 모드 시작 (주기 {POLL_INTERVAL_SEC}초)")
    session = requests.Session()

    if TEST_NOTIFY:
        try:
            send_test_notification(session)
        except Exception as e:
            log(f"[{now_kst()}] 테스트 알림 실패: {e}")

    while True:
        try:
            check_once(session)
            fail_count = 0
            backoff = 0
        except Exception as e:
            fail_count += 1
            backoff = min(backoff * 2 + 5 if backoff else 5, 60)
            log(f"[{now_kst()}] 오류({backoff}초 후 재시도): {e}")

            # 오류 발생 시 기존 세션을 닫고 새로 생성하여 꼬인 소켓 초기화
            try:
                session.close()
            except Exception:
                pass
            session = requests.Session()

            if fail_count == 30:
                try:
                    send_telegram(
                        session,
                        f"⚠️ 사이트 조회 30회 연속 실패 ({now_kst()} KST)",
                    )
                except Exception:
                    pass
            time.sleep(backoff)
            continue
        time.sleep(POLL_INTERVAL_SEC)


if __name__ == "__main__":
    main()
