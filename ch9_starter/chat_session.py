"""최근 대화를 보관하고 현재 문의에 필요한 맥락만 연결한다."""
from dataclasses import dataclass, field
import re

from evidence import ID_PATTERN, identifiers

EXIT_COMMANDS = {"종료", "exit", "quit", "/exit"}
RESET_COMMANDS = {"초기화", "/reset"}
SAMPLE_COMMANDS = {"/samples", "예시"}
LOGOUT_COMMANDS = {"/logout", "/signout"}


def without_ids(text):
    return re.sub(r"[ \t]+", " ", ID_PATTERN.sub("", text)).strip()


def only_identifiers(text):
    if not any(identifiers(text)):
        return False
    remainder = ID_PATTERN.sub("", text)
    return not re.sub(r"입니다|이에요|예요|이고|랑|및|[\s,./:]+", "", remainder)


def resolve_request(message, history, intent, use_context):
    """식별자는 현재 입력과 연결된 이전 사용자 문의에서만 가져온다."""
    if intent == "policy":
        current = without_ids(message)
    else:
        current = message
    if not use_context or not history:
        return current

    previous = history[-1].get("request") or history[-1]["question"]
    if only_identifiers(message) and history[-1].get("status") == "needs_information":
        users, payments = identifiers(message)
        replacements = {"U": next(iter(users)) if len(users) == 1 else None,
                        "P": next(iter(payments)) if len(payments) == 1 else None}
        old_users, old_payments = identifiers(previous)
        updated = ID_PATTERN.sub(lambda m: replacements.get(m.group(1)[0].upper()) or m.group(1), previous)
        missing = sorted((users if not old_users else set()) | (payments if not old_payments else set()))
        return updated + (" " + " ".join(missing) if missing else "")

    context = without_ids(previous)[:500]
    if not context:
        context = without_ids(previous)[:500]
    request = current + "\n관련 직전 문의: " + context
    if intent in {"account", "payment", "refund"}:
        users, payments = identifiers(message)
        old_users, old_payments = identifiers(previous)
        inherited = sorted((old_users if not users else set()) | (old_payments if not payments else set()))
        if inherited:
            request += "\n직전 문의 식별자: " + " ".join(inherited)
    return request


@dataclass
class ChatContext:
    turns: list[dict] = field(default_factory=list)
    player_nickname: str | None = None

    def reset(self):
        self.turns.clear()

    def select_player(self, nickname):
        self.player_nickname = nickname
        self.turns.clear()

    def logout(self):
        self.player_nickname = None
        self.turns.clear()

    def history(self):
        return [dict(turn) for turn in self.turns]

    def remember(self, question, reply, status, request=None):
        self.turns.append({"question": question[:1000], "reply": reply[:1600],
                           "status": status, "request": (request or question)[:1600]})
        del self.turns[:-3]
