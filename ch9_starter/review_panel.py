"""수집한 정책과 시스템 기록을 시연용 콘솔에 표시한다."""
import re
import shutil
import unicodedata
from datetime import datetime

from evidence import REFERENCE, required_articles


def friendly_payment_time(value):
    try:
        paid = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return value or "확인 안 됨"
    period = "오전" if paid.hour < 12 else "오후"
    hour = paid.hour % 12 or 12
    return f"{paid.year}년 {paid.month}월 {paid.day}일 {period} {hour}시 {paid.minute:02d}분"


def policy_sections(policies):
    sections = {}
    for policy in policies:
        matches = list(REFERENCE.finditer(policy))
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(policy)
            key = (match.group(1).strip(), int(match.group(2)), match.group(3))
            body = policy[match.end():end]
            # PDF 줄 끝에서 나뉜 한글 음절을 붙여 표시한다.
            body = re.sub(r"(?<=[가-힣])\r?\n(?=[가-힣])", "", body)
            body = re.sub(r"\s+", " ", body).strip()
            sections.setdefault(key, body)
    return sections


def format_review_panel(message, evidence, gate):
    lines = ["===== 아르카디아 정책 판단 근거 ====="]
    if not gate.ready:
        label = {"needs_information": "추가 정보 필요", "review_required": "검토 보류",
                 "handoff": "담당자 검토 이관 모사"}.get(gate.status, gate.status)
        lines.extend(["검토 상태  " + label, gate.reply, "===================================="])
        return "\n".join(lines)

    lines.append("자료 검토  필요한 근거 확인")
    for uid, account in sorted(evidence.accounts.items()):
        lines.append(f"계정 {account.get('nickname') or '조회된 계정'}  상태 {account.get('status', '확인 안 됨')}")
        if account.get("reason_code"):
            reason = {"CHAT_RULE": "운영규칙에 어긋나는 반복 채팅"}.get(account["reason_code"], "상세 사유 확인 필요")
            lines.append(f"  제한 사유 {reason}")
        if account.get("remaining_days", 0):
            lines.append(f"  남은 제한 기간 {account['remaining_days']}일")
        access = account.get("abnormal_access")
        if access:
            lines.append(f"  비정상 접속 기록 {access.get('time', '시각 확인 안 됨')}  위치 {access.get('region', '확인 안 됨')}")
            if access.get("ip_masked"):
                lines.append(f"  가상 접속 주소 {access['ip_masked']}")
    for pid, payment in sorted(evidence.payments.items()):
        lines.append(f"구매 항목 {payment.get('item_name') or payment.get('item', '확인 안 됨')}")
        lines.append(f"  결제 시각 {friendly_payment_time(payment.get('paid_at'))}  조회 기준일 {payment.get('as_of', '확인 안 됨')}")
        days = payment.get("days_since_payment")
        if isinstance(days, int):
            lines.append(f"  결제 후 {days}일 경과" if days >= 0 else "  결제일 기록 확인 필요")
        if payment.get("usage_status"):
            lines.append("  상품 상태 " + str(payment["usage_status"]))
        elif isinstance(payment.get("used"), bool):
            lines.append("  아이템 사용 여부 " + ("사용" if payment["used"] else "미사용"))
        if isinstance(payment.get("duplicate_reported"), bool):
            lines.append("  중복 신고 " + ("있음" if payment["duplicate_reported"] else "없음"))
        conditions = payment.get("review_conditions") or {}
        if isinstance(conditions.get("window_days"), int):
            lines.append(f"  일반 검토 기한 {conditions['window_days']}일")
        if conditions.get("general_condition_met") is not None:
            lines.append("  일반 환불 검토 조건 " + ("충족" if conditions["general_condition_met"] else "미충족"))
        if payment.get("assessment"):
            lines.append("  검토 결과  " + str(payment["assessment"]))

    sections = policy_sections(evidence.policies)
    required = required_articles(message, evidence)
    lines.append("정책 원문과 출처")
    for (source, page, article), body in sorted(sections.items()):
        if not required or article in required:
            lines.append(f"  [{source} {page}쪽] {article} {body}")
    lines.append("====================================")
    return "\n".join(lines)


def display_width(text):
    return sum(0 if unicodedata.combining(char) else
               2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in text)


def wrap_console_line(text, width, indent="", continuation=None):
    """한글의 터미널 표시 폭을 고려해 한 줄을 줄바꿈한다."""
    continuation = indent if continuation is None else continuation
    remaining, prefix, lines = text.strip(), indent, []
    while remaining:
        room = max(1, width - display_width(prefix))
        if display_width(remaining) <= room:
            lines.append(prefix + remaining)
            break
        used, cut = 0, 0
        for index, char in enumerate(remaining):
            size = display_width(char)
            if used + size > room and cut:
                break
            used += size
            cut = index + 1
            if used >= room:
                break
        space = remaining.rfind(" ", 0, cut + 1)
        if space > 0:
            cut = space
        lines.append(prefix + remaining[:cut].rstrip())
        remaining, prefix = remaining[cut:].lstrip(), continuation
    return "\n".join(lines)


def console_width():
    return max(32, min(96, shutil.get_terminal_size((100, 24)).columns - 2))


def friendly_text(text):
    """콘솔에만 내부 표기를 풀어 표시한다. 저장된 근거와 응답 원문은 유지한다."""
    text = text.replace("cs_policy_manual", "아르카디아 운영정책").replace("CHAT_RULE", "운영규칙 위반")
    text = re.sub(r"\s*\(\s*(?:used|duplicate_reported)\s*[:=]\s*(?:true|false)\s*\)", "", text, flags=re.I)
    values = {("used", "true"): "아이템 사용", ("used", "false"): "아이템 미사용",
              ("duplicate_reported", "true"): "중복 신고 있음", ("duplicate_reported", "false"): "중복 신고 없음"}
    text = re.sub(r"\b(used|duplicate_reported)\s*[:=]\s*(true|false)\b",
                  lambda m: values[(m.group(1).lower(), m.group(2).lower())], text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9])U\d{4,}(?![A-Za-z0-9])", "해당 계정", text, flags=re.I)
    return re.sub(r"(?<![A-Za-z0-9])P\d{4,}(?![A-Za-z0-9])", "해당 결제", text, flags=re.I)


def format_console_reply(reply, width):
    """모델 원문은 보존하고 콘솔에서만 Markdown 표식을 정리한다."""
    lines = []
    for raw in friendly_text(reply).splitlines():
        line = re.sub(r"^\s*#{1,6}\s*", "", raw).replace("**", "").replace("`", "").strip()
        if not line:
            if lines and lines[-1]:
                lines.append("")
            continue
        bullet = re.match(r"^[*+-]\s+(.+)", line)
        if bullet:
            lines.append(wrap_console_line(bullet.group(1), width, "  - ", "    "))
        else:
            lines.append(wrap_console_line(line, width))
    return "\n".join(lines).strip()


def format_console_panel(text, width=None):
    """저장된 근거 원문을 시연용으로 정리한다."""
    width = console_width() if width is None else width
    panel, separator, draft = text.partition("\n\n안내문 초안\n")
    lines = ["[아르카디아 정책 판단 근거]"]
    for raw in panel.splitlines():
        line = raw.strip()
        if not line or line.startswith(("=====", "====")):
            continue
        if line == "정책 원문과 출처":
            lines.extend(["", "[관련 정책]"])
            continue
        match = re.match(r"^\[([^\]]+)\]\s+(\d+\.\d+)\s+(.+)$", line)
        if match:
            title, colon, body = match.group(3).partition(":")
            lines.append(wrap_console_line(f"{match.group(2)} {title}  [{match.group(1)}]", width, "  ", "    "))
            if colon and body.strip():
                lines.append(wrap_console_line(body, width, "    "))
        elif raw.startswith("  "):
            lines.append(wrap_console_line(line, width, "  - ", "    "))
        else:
            lines.append(wrap_console_line(line, width))
    if separator:
        lines.extend(["", "[안내문 초안]", format_console_reply(draft, width)])
    return friendly_text("\n".join(lines))
