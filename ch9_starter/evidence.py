"""검색 및 조회 근거를 수집하고 안내 가능 여부를 판단한다."""
from dataclasses import dataclass, field
import json
import re

ID_PATTERN = re.compile(r"(?<![A-Za-z0-9])([UP][0-9]{4,})(?![A-Za-z0-9])", re.IGNORECASE)
REFERENCE = re.compile(r"\[([^\]\n]+?)\s+(\d+)쪽\]\s*(\d+\.\d+)")
ARTICLE = re.compile(r"(?<![\d.])(\d+\.\d+)(?![\d.])")


def identifiers(message):
    values = {match.upper() for match in ID_PATTERN.findall(message)}
    return ({v for v in values if v.startswith("U")},
            {v for v in values if v.startswith("P")})


def references(text):
    return {(m.group(1).strip(), int(m.group(2)), m.group(3)) for m in REFERENCE.finditer(text)}


def unpack_mcp(result):
    """MCP의 텍스트 블록 또는 JSON 값을 레코드 목록으로 변환한다."""
    if isinstance(result, str):
        return unpack_mcp(json.loads(result))
    if isinstance(result, dict):
        if result.get("type") == "text":
            return unpack_mcp(result["text"])
        return [result]
    if isinstance(result, list):
        return [record for item in result for record in unpack_mcp(item)]
    raise ValueError("MCP 결과 형식을 확인하세요.")


@dataclass
class Evidence:
    policies: list[str] = field(default_factory=list)
    accounts: dict[str, dict] = field(default_factory=dict)
    payments: dict[str, dict] = field(default_factory=dict)
    payment_lists: dict[str, list[dict]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    summary: str = ""

    def add_policy(self, text):
        if references(text):
            if text not in self.policies:
                self.policies.append(text)
        else:
            self.errors.append("정책 검색 결과에 조항과 출처가 없음")

    def add_record(self, kind, requested_id, records):
        if kind not in ("account", "payment"):
            raise ValueError("지원하지 않는 기록 종류")
        field_name = "user_id" if kind == "account" else "payment_id"
        if len(records) != 1 or records[0].get(field_name) != requested_id:
            self.errors.append(f"{field_name} 조회 결과 불일치")
            return
        target = self.accounts if kind == "account" else self.payments
        target[requested_id] = records[0]

    def refs(self):
        return set().union(*(references(text) for text in self.policies)) if self.policies else set()

    def facts(self):
        """담당 보고와 검증할 수 있는 원문·도구 결과를 구분해 작성 담당에게 전달한다."""
        sections = []
        if self.summary:
            sections.append("[문서·시스템 담당의 조사 요약. 아래 실제 정책 원문과 MCP 조회값으로 검증되지 않은 주장은 사용하지 마세요.]\n" + self.summary)
        sections.append("[정책 검색 원문]\n" + "\n\n".join(self.policies))
        for title, values in (("계정 조회", self.accounts), ("결제 조회", self.payments),
                              ("결제 목록 조회", self.payment_lists)):
            if values:
                sections.append(f"[{title}]\n" + json.dumps(values, ensure_ascii=False))
        return "\n\n".join(sections)


@dataclass(frozen=True)
class Gate:
    status: str
    reply: str = ""

    @property
    def ready(self):
        return self.status == "ready"


def check_identifiers(message, intent=None):
    users, payments = identifiers(message)
    if len(users) > 1 or len(payments) > 1:
        return Gate("needs_information", "확인할 사용자 ID와 결제번호를 각각 하나씩 알려 주세요.")
    if intent is not None:
        if intent == "account" and not users:
            return Gate("needs_information", "계정별 내용을 확인하려면 사용자 ID를 알려 주세요. 가상 ID는 /samples에서 볼 수 있습니다.")
        if intent == "payment" and not payments:
            return Gate("needs_information", "결제 기록을 확인하려면 결제번호를 알려 주세요. 가상 번호는 /samples에서 볼 수 있습니다.")
        if intent == "refund" and not (users and payments):
            return Gate("needs_information", "개별 환불 검토에는 사용자 ID와 결제번호가 모두 필요합니다. 가상 번호는 /samples에서 볼 수 있습니다.")
        return None
    if (users or payments) and not (users and payments) and "환불" in message:
        return Gate("needs_information", "환불 검토에 필요한 사용자 ID와 결제번호를 모두 알려 주세요.")
    if not users and not payments:
        policy_question = re.search(r"정책|규정|기준|절차|방법", message)
        personal_request = re.search(r"(?:내|제|저의)\s*(?:계정|결제|환불)|환불\s*(?:이\s*)?가능(?:한가|한지|할\s*수|\s*여부)|환불(?:을)?\s*(?:문의|신청|받고|해\s*주)", message)
        if not policy_question or personal_request:
            return Gate("needs_information", "기록 확인에 필요한 사용자 ID 또는 결제번호를 알려 주세요.")
    return None


def required_articles(message, evidence):
    required = set()
    # 결제 맥락은 문장 표현보다 실제 MCP 조회 결과를 우선한다.
    if evidence.payments or evidence.payment_lists:
        required.add("2.1")
        payment_records = list(evidence.payments.values())
        payment_records.extend(payment for rows in evidence.payment_lists.values() for payment in rows)
        for record in payment_records:
            if record.get("duplicate_reported"):
                required.add("2.2")
            if record.get("assessment") == "일반 환불 검토 조건 미충족":
                required.add("2.3")
        # 기록의 중복 표시가 켜져 있으면 질문에 키워드가 없어도 2.2를 강제한다.
        # 이용자가 이중 결제를 직접 제기한 경우에도 표시 상태와 무관하게 해당 절차를 확인한다.
        if re.search(r"중복|두\s*번\s*결제|이중\s*결제", message):
            required.add("2.2")
    if any(record.get("status") == "채팅 제한" for record in evidence.accounts.values()):
        required.add("1.1")
    if "소명" in message:
        required.add("1.2")
    if any(record.get("status") == "임시 보호" or record.get("abnormal_access")
           for record in evidence.accounts.values()):
        required.add("1.3")
    return required


def check_evidence(message, evidence, intent=None):
    preliminary = check_identifiers(message, intent)
    if preliminary:
        return preliminary
    users, payments = identifiers(message)
    for ids, records, label in ((users, evidence.accounts, "사용자 ID"),
                                (payments, evidence.payments, "결제번호")):
        for identifier in ids:
            record = records.get(identifier)
            if record is None:
                return Gate("review_required", "필요한 시스템 기록을 확인하지 못해 자동 안내를 중단했습니다. 고객지원에 구매 내역과 신청 사유를 전달해 담당자 확인을 요청해 주세요.")
            if "error" in record:
                return Gate("needs_information", f"{label}에 해당하는 기록을 찾지 못했습니다. 식별자를 다시 확인해 주세요.")
    if users and payments:
        user = next(iter(users))
        payment = evidence.payments[next(iter(payments))]
        if payment.get("user_id") != user:
            return Gate("needs_information", "사용자 ID와 결제번호의 계정이 일치하지 않습니다. 두 식별자를 다시 확인해 주세요. 환불 검토는 진행하지 않았습니다.")
    refs = {article for _, _, article in evidence.refs()}
    if not refs:
        return Gate("review_required", "관련 정책 근거를 확인하지 못해 자동 안내를 중단했습니다. 고객지원에 구매 내역과 신청 사유를 전달해 담당자 확인을 요청해 주세요.")
    required = required_articles(message, evidence)
    if not required.issubset(refs):
        return Gate("review_required", "문의에 필요한 정책 조항을 확인하지 못해 자동 안내를 중단했습니다. 고객지원에 구매 내역과 신청 사유를 전달해 담당자 확인을 요청해 주세요.")
    return Gate("ready")


def check_reply_citations(reply, refs):
    cited = set(ARTICLE.findall(reply))
    return bool(cited and cited.issubset({article for _, _, article in refs})
                and any(source in reply for source, _, _ in refs))
