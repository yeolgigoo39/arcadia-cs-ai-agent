"""게임 계정과 결제 가상 기록을 제공하는 MCP 서버.
요청 접수는 직접 시험용 모사이며 실제 결제 처리는 하지 않는다.
"""
from datetime import date
import json
from pathlib import Path
import re
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("arcadia-cs", log_level="WARNING")
TODAY = date(2026, 10, 17)  # 재현 가능한 가상 기준일
REFUND_DAYS = 7
USERS = {
    "U1001": {"status": "채팅 제한", "reason_code": "CHAT_RULE", "remaining_days": 2},
    "U1002": {"status": "정상", "reason_code": None, "remaining_days": 0},
    "U1003": {"status": "정상", "reason_code": None, "remaining_days": 0},
    "U1004": {"status": "정상", "reason_code": None, "remaining_days": 0},
    "U1005": {"status": "임시 보호", "reason_code": "OVERSEAS_LOGIN", "remaining_days": 0,
              "abnormal_access": {"time": "2026-10-17 02:14", "region": "해외 지역",
                                  "ip_masked": "203.0.113.xxx"}},
}
NICKNAMES = {"U1001": "달빛방랑자", "U1002": "별빛기사", "U1003": "서리마법사",
             "U1004": "바람궁수", "U1005": "은하수호자"}
PAYMENTS = {
    "P1002": {"user_id": "U1002", "item": "별빛 소환 상자", "paid_at": "2026-10-14T19:32:00", "used": False, "usage_status": "미개봉", "duplicate_reported": True},
    "P1003": {"user_id": "U1003", "item": "서리 마법석", "paid_at": "2026-10-12", "used": True, "usage_status": "사용 완료", "duplicate_reported": False},
    "P1004": {"user_id": "U1004", "item": "바람날개 스킨", "paid_at": "2026-10-16", "used": False, "usage_status": "미장착", "duplicate_reported": False},
    "P1005": {"user_id": "U1002", "item": "별빛 소환 상자", "paid_at": "2026-10-14T19:34:00", "used": False, "usage_status": "미개봉", "duplicate_reported": False},
}
REQUESTS = []
DEMO_OVERRIDES = Path(__file__).resolve().parent / "results" / "demo_overrides.json"


def set_demo_duplicate_override(value: bool | None):
    """시연용 별빛 상자 구매 기록의 중복 신고 표시를 바꾼다."""
    DEMO_OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    if value is None:
        DEMO_OVERRIDES.unlink(missing_ok=True)
        return
    DEMO_OVERRIDES.write_text(json.dumps({"P1002": {"duplicate_reported": bool(value)}}, indent=2),
                              encoding="utf-8")


def active_payment(payment_id: str) -> dict:
    record = dict(PAYMENTS[payment_id])
    try:
        overrides = json.loads(DEMO_OVERRIDES.read_text(encoding="utf-8"))
        record.update(overrides.get(payment_id, {}))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        pass
    return record


def compact_name(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def refund_check(paid_at: str, used: bool, duplicate_reported: bool) -> dict:
    """가상 정책 2.1의 일반 조건과 2.2의 별도 검토 조건을 구분한다."""
    days = (TODAY - date.fromisoformat(paid_at[:10])).days
    within_window = 0 <= days <= REFUND_DAYS if days >= 0 else None
    general_condition_met = (within_window and not used) if within_window is not None else None
    if days < 0:
        result = "기록 확인 필요"
    elif duplicate_reported:
        result = "중복 결제 별도 검토"
    elif days <= REFUND_DAYS and not used:
        result = "일반 환불 검토 조건 충족"
    else:
        result = "일반 환불 검토 조건 미충족"
    return {"days_since_payment": days, "assessment": result,
            "review_conditions": {"window_days": REFUND_DAYS, "within_window": within_window,
                                  "item_unused": not used,
                                  "general_condition_met": general_condition_met}}


@mcp.tool()
def get_account_status(user_id: str) -> dict:
    """가상 사용자 ID의 운영 상태와 채팅 제한 소명 정보를 조회한다."""
    key = user_id.strip().upper()
    if key not in USERS:
        return {"error": "사용자 기록 없음", "user_id": key}
    return {"user_id": key, "nickname": NICKNAMES.get(key, ""), **USERS[key], "as_of": TODAY.isoformat()}


@mcp.tool()
def match_player_nickname(question: str) -> dict:
    """가상 문의에 적힌 닉네임을 찾아 계정 조회용 식별자를 반환한다."""
    text = compact_name(question)
    matches = [(uid, name) for uid, name in NICKNAMES.items() if compact_name(name) in text]
    if len(matches) != 1:
        return {"error": "닉네임을 찾지 못했습니다." if not matches else "닉네임을 하나만 알려 주세요."}
    uid, name = matches[0]
    return {"user_id": uid, "nickname": name}


def payment_record(payment_id: str) -> dict:
    key = payment_id.strip().upper()
    if key not in PAYMENTS:
        return {"error": "결제 기록 없음", "payment_id": key}
    p = active_payment(key)
    return {"payment_id": key, **p, "item_name": p["item"], "as_of": TODAY.isoformat(),
            **refund_check(p["paid_at"], p["used"], p["duplicate_reported"])}


@mcp.tool()
def get_payment_history(payment_id: str) -> dict:
    """가상 결제번호로 결제일, 사용 여부와 환불 검토 조건을 조회한다."""
    return payment_record(payment_id)


@mcp.tool()
def list_payments(user_id: str) -> list[dict]:
    """가상 사용자 ID에 연결된 결제 기록을 조회한다."""
    key = user_id.strip().upper()
    if key not in USERS:
        return [{"error": "사용자 기록 없음", "user_id": key}]
    return [payment_record(pid) for pid, p in PAYMENTS.items() if p["user_id"] == key]


def refund_rules(payment_id: str, reason: str) -> dict:
    """가상 요청을 검토 대기로 기록한다. 실제 환불은 수행하지 않는다."""
    payment = payment_record(payment_id)
    if "error" in payment:
        return {"accepted": False, **payment}
    if not reason.strip():
        return {"accepted": False, "note": "신청 사유가 필요합니다."}
    if payment["assessment"] not in ("일반 환불 검토 조건 충족", "중복 결제 별도 검토"):
        return {"accepted": False, "note": "일반 환불 검토 조건을 충족하지 않습니다."}
    ticket = f"RF-{len(REQUESTS) + 1:04d}"
    REQUESTS.append({"ticket": ticket, "payment_id": payment["payment_id"], "reason": reason})
    return {"accepted": True, "ticket": ticket, "status": "검토 대기(가상)"}


@mcp.tool()
def request_refund(payment_id: str, reason: str) -> dict:
    """시험용 가상 검토 요청을 기록한다. 조사 담당은 이 도구를 사용하지 않는다."""
    return refund_rules(payment_id, reason)


if __name__ == "__main__":
    mcp.run(transport="stdio")

