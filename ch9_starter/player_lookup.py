"""닉네임과 아이템으로 가상 기록을 찾아 기존 조사 흐름에 연결한다."""
from dataclasses import dataclass
import re
from datetime import datetime

from evidence import Gate, identifiers


def compact(text):
    return re.sub(r"\s+", "", text).casefold()


def date_hint(text):
    match = re.search(r"(\d{4})[-./년\s]+(\d{1,2})[-./월\s]+(\d{1,2})\s*일?", text)
    if match:
        return tuple(map(int, match.groups()))
    match = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", text)
    return (None, *map(int, match.groups())) if match else None


def time_hint(text):
    match = re.search(r"(오전|오후)\s*(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분?)?", text)
    if match:
        period, hour, minute = match.groups()
        hour, minute = int(hour), int(minute or 0)
        if not 1 <= hour <= 12 or minute > 59:
            return None
        hour = (hour % 12) + (12 if period == "오후" else 0)
        return hour, minute
    match = re.search(r"(?:T|\s)(\d{1,2}):(\d{2})", text)
    if not match:
        match = re.search(r"(?<!\d)(\d{1,2})\s*시\s*(\d{1,2})\s*분", text)
    if match:
        hour, minute = map(int, match.groups())
        return (hour, minute) if hour < 24 and minute < 60 else None
    return None


def matches_date(payment, hint):
    if not hint:
        return True
    try:
        year, month, day = map(int, payment["paid_at"][:10].split("-"))
    except (KeyError, ValueError):
        return False
    return (hint[0] is None or hint[0] == year) and hint[1:] == (month, day)


def matches_time(payment, hint):
    if not hint:
        return True
    try:
        paid = datetime.fromisoformat(payment["paid_at"])
    except (KeyError, ValueError, TypeError):
        return False
    return (paid.hour, paid.minute) == hint


def display_paid_at(value):
    try:
        paid = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return value or "날짜 확인 필요"
    period = "오전" if paid.hour < 12 else "오후"
    hour = paid.hour % 12 or 12
    return f"{paid.year}년 {paid.month}월 {paid.day}일 {period} {hour}시 {paid.minute:02d}분"


def options_text(payments):
    return ", ".join(f"{p.get('item_name', p.get('item', '아이템'))} ({display_paid_at(p.get('paid_at'))})"
                     for p in payments)


@dataclass(frozen=True)
class PlayerResolution:
    request: str
    gate: Gate | None = None


async def resolve_player_request(message, request, intent, lookup, session_nickname=None, require_login=False):
    """선택된 가상 계정 범위에서만 기록을 고른다. 같은 날의 중복 구매는 시각으로 구분한다."""
    users, payments = identifiers(request)
    if intent not in {"account", "payment", "refund"}:
        return PlayerResolution(request)
    if users and (intent == "account" or payments) and not session_nickname and not require_login:
        return PlayerResolution(request)
    if intent == "payment" and payments and not session_nickname and not require_login:
        return PlayerResolution(request)

    uid = next(iter(users)) if len(users) == 1 else None
    if require_login and not session_nickname:
        return PlayerResolution(request, Gate("needs_information", "개별 계정 확인을 시작하려면 먼저 /login 닉네임으로 가상 계정을 선택해 주세요."))

    if session_nickname:
        selected = await lookup("match_player_nickname", {"question": session_nickname})
        player = selected[0] if selected else {}
        if (player.get("nickname", "").casefold() != session_nickname.casefold()
                or not player.get("user_id")):
            return PlayerResolution(request, Gate("needs_information", "선택한 가상 계정을 확인할 수 없습니다. /login 닉네임으로 다시 선택해 주세요."))
        if uid and uid != player["user_id"]:
            return PlayerResolution(request, Gate("needs_information", "현재 선택한 가상 계정과 문의 대상이 다릅니다. /logout 후 계정을 바꿔 주세요."))
        mentioned = await lookup("match_player_nickname", {"question": message}) if not uid else []
        mentioned = mentioned[0] if mentioned else {}
        if mentioned.get("user_id") and mentioned["user_id"] != player["user_id"]:
            return PlayerResolution(request, Gate("needs_information", "현재 선택한 가상 계정과 문의 대상이 다릅니다. /logout 후 계정을 바꿔 주세요."))
        uid = player["user_id"]

    if not uid and not session_nickname:
        matches = await lookup("match_player_nickname", {"question": message})
        player = matches[0] if matches else {}
        if "user_id" not in player and request != message and "닉네임" not in message:
            matches = await lookup("match_player_nickname", {"question": request})
            player = matches[0] if matches else {}
        uid = player.get("user_id")
        if not uid:
            return PlayerResolution(request, Gate("needs_information", "게임 닉네임을 알려 주세요. 환불 문의라면 구매한 아이템 이름도 함께 알려 주세요."))

    if intent == "account":
        return PlayerResolution(request + "\n조회 연결: " + uid)

    records = await lookup("list_payments", {"user_id": uid})
    records = [p for p in records if p.get("user_id") == uid and "payment_id" in p]
    if not records:
        return PlayerResolution(request, Gate("needs_information", "해당 닉네임의 구매 기록을 찾지 못했습니다. 닉네임과 아이템 이름을 확인해 주세요."))

    def named_in(text):
        text = compact(text)
        return [p for p in records if any(compact(name) in text for name in
                (p.get("item_name", ""), p.get("item", "")) if name)]

    candidates = named_in(message)
    requested_payments = identifiers(message)[1]
    if requested_payments:
        candidates = [p for p in records if p.get("payment_id") in requested_payments]
    if not candidates and request != message and not re.search(r"다른|아니|정정", message):
        candidates = named_in(request)
    hint = date_hint(message) or date_hint(request)
    clock = time_hint(message) or time_hint(request)
    if hint:
        candidates = [p for p in (candidates or records) if matches_date(p, hint)]
    if clock:
        candidates = [p for p in (candidates or records) if matches_time(p, clock)]
    if len(candidates) != 1:
        choices = candidates if len(candidates) > 1 else records
        return PlayerResolution(request, Gate("needs_information", "어떤 구매 건인지 아이템 이름과 구매 날짜·시각을 알려 주세요. "
                                              + "확인된 구매 기록은 " + options_text(choices) + "입니다."))
    return PlayerResolution(request + "\n조회 연결: " + uid + " " + candidates[0]["payment_id"])
