"""아르카디아 온라인 고객지원 멀티 에이전트.

문의 분석, 정책 및 시스템 조사, 안내문 작성과 검토 흐름을 구성한다.
감정 추정과 도구 실행을 기록하며 응답의 적절성은 별도로 평가한다.
"""
import argparse
import asyncio
import json
import re
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from time import perf_counter
from typing import Literal
from uuid import uuid4

from console_logging import configure_library_logging

configure_library_logging()

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.runnables import RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.errors import GraphRecursionError
from langgraph.types import Command, interrupt
from pydantic import Field, create_model
from typing_extensions import TypedDict

import config
from chat_session import ChatContext, EXIT_COMMANDS, LOGOUT_COMMANDS, RESET_COMMANDS, SAMPLE_COMMANDS, resolve_request
from demo_cases import format_demo_cases
from evidence import (Evidence, Gate, check_evidence, check_identifiers, check_reply_citations,
                      identifiers, required_articles, unpack_mcp)
from player_lookup import resolve_player_request
from mcp_server import set_demo_duplicate_override
from rag_tools import get_policy_article, search_policy_text
from review_panel import format_console_panel, format_console_reply, format_review_panel, wrap_console_line, console_width


class State(TypedDict):
    message: str
    history: list[dict]
    player_nickname: str | None
    require_login: bool
    request: str
    intent: str
    use_context: bool
    safety_concern: bool
    emotion: str
    uncertain: bool
    emotion_evidence: str
    handoff: bool
    style: str
    facts: str
    reply: str
    status: str
    evidence_ok: bool
    reply_ok: bool
    policy_refs: list[tuple[str, int, str]]
    review_panel: str


class Log(AsyncCallbackHandler):
    """모델의 설명이 아닌 실행 이벤트 기록. 모의/실제 호출은 첫 이벤트로 구분."""
    def __init__(self, path=None, verbose=False):
        self.path = path
        self.verbose = verbose
        self.events = []
        self.started = {}

    def emit(self, event, **fields):
        row = {"event": event, **fields}
        self.events.append(row)
        if self.verbose:
            print(json.dumps(row, ensure_ascii=False, default=str))
        elif event == "start":
            if fields.get("case") == "chat":
                print("\n문의 내용을 확인하고 있습니다.")
            else:
                print("\n=== 아르카디아 고객지원 시연 ===")
                print(wrap_console_line(fields["message"], console_width(), "문의  ", "      "))
        elif event == "analysis":
            suffix = " · 추정 불확실" if fields.get("uncertain") else ""
            print(f"감정  {fields['emotion']}{suffix}")
        elif event == "review_panel":
            print("\n" + format_console_panel(fields["text"]))
        elif event == "direct_reply":
            print("\n[안내]\n" + format_console_reply(fields["text"], console_width()))
        elif event == "turn_error":
            print("문의 처리 중 오류가 발생했습니다. 잠시 후 다시 질문해 주세요.")
        elif event == "finish":
            labels = {"approved_mock": "안내문 승인 모사 완료", "rejected_mock": "안내문 거절 모사 완료",
                      "paused_memory_only": "검토 중단", "needs_information": "추가 정보 필요",
                      "review_required": "검토 보류", "handoff": "담당자 이관 모사",
                      "support_check": "안전 확인 안내", "out_of_scope": "지원 범위 안내"}
            print("\n[검토 상태] " + labels.get(fields.get("status"), str(fields.get("status"))))
            if self.path:
                try:
                    display_path = self.path.relative_to(config.ROOT).as_posix()
                except ValueError:
                    display_path = self.path.name
                print("상세 기록  " + display_path)
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    async def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        name = (serialized or {}).get("name")
        self.started[str(run_id)] = (perf_counter(), name)
        self.emit("tool_start", call_id=str(run_id), name=name, arguments=input_str)

    async def on_tool_end(self, output, *, run_id, **kwargs):
        started, name = self.started.pop(str(run_id), (perf_counter(), None))
        content = getattr(output, "content", output)
        self.emit("tool_end", call_id=str(run_id), name=name, seconds=round(perf_counter()-started, 3), result=str(content))

    async def on_tool_error(self, error, *, run_id, **kwargs):
        self.started.pop(str(run_id), None)
        # 오류 전체에 비밀정보가 포함될 수 있으므로 타입만 기록.
        self.emit("tool_error", call_id=str(run_id), error_type=type(error).__name__)


def ensure_anger_acknowledgment(reply, emotion, uncertain):
    """확실한 분노 분류에서 첫 문장에 공감이 빠지면 고정 문장을 보완한다."""
    if emotion != "분노" or uncertain:
        return reply, False
    first_paragraph = reply.strip().split("\n\n", 1)[0]
    first_sentence = re.split(r"(?<=[.!?])\s+", first_paragraph, maxsplit=1)[0]
    has_emotion = any(word in first_sentence for word in
                      ("불편", "답답", "속상", "억울", "화가 나", "화나", "짜증"))
    acknowledges = any(word in first_sentence for word in
                       ("하셨", "하실", "느끼", "이해", "공감", "죄송", "그럴 만"))
    if has_emotion and acknowledges:
        return reply, False
    return config.ANGER_ACKNOWLEDGMENT + "\n\n" + reply.lstrip(), True


def build_graph(analyzer, investigate, writer, log, resolve_player=None):
    """분석·조사·작성을 인자로 받아 실제 모델 없이 흐름을 시험할 수 있음."""
    async def analyze(s):
        start = perf_counter()
        history = s.get("history", [])
        r = await analyzer.ainvoke({"message": s["message"], "history": history})
        if r.emotion not in config.STYLE_RULES:
            raise ValueError("분석 감정에 대응하는 STYLE_RULES가 없음")
        style = config.UNCERTAIN_STYLE if r.uncertain else config.STYLE_RULES[r.emotion]
        request = resolve_request(s["message"], history, r.intent, r.use_context)
        values = dict(emotion=r.emotion, uncertain=r.uncertain,
                      emotion_evidence=r.evidence, handoff=r.handoff, style=style,
                      intent=r.intent, use_context=r.use_context, safety_concern=r.safety_concern,
                      request=request)
        log.emit("analysis", seconds=round(perf_counter()-start, 3), **values)
        return values

    async def support(s):
        return {"status": "support_check", "reply": "많이 힘드신 것 같아요. 지금 스스로를 해칠 생각이 있거나 당장 위험한 상황인가요? 당장 위험하다면 지역 긴급전화에 연락하고, 가까운 믿을 만한 사람에게 곁에 있어 달라고 해 주세요."}

    async def clarify(s):
        prefix = "불편하셨겠어요. " if s["emotion"] in {"분노", "불안", "슬픔"} else ""
        detail = ("결제 자체가 실패했는지, 결제 후 환불을 문의하시는지 알려 주세요."
                  if "결제" in s["message"] else "어떤 상황에서 어떤 도움이 필요한지 조금만 더 알려 주세요.")
        return {"status": "needs_information", "reply": prefix + detail}

    async def scope(s):
        return {"status": "out_of_scope", "reply": "이 에이전트는 아르카디아의 채팅 제한 소명과 결제 환불 정책을 안내합니다. 해당 문의가 있다면 상황을 알려 주세요."}

    async def handoff(s):
        log.emit("node", name="handoff")
        reply = "자동 안내를 보류하고 담당자 확인이 필요한 상태로 기록했습니다."
        panel = format_review_panel(s["message"], Evidence(), Gate("handoff", reply))
        return {"status": "handoff", "reply": reply, "review_panel": panel}

    async def research(s):
        start = perf_counter()
        evidence = Evidence()
        request = s["request"]
        gate = None
        if resolve_player and s["intent"] in {"account", "payment", "refund"}:
            try:
                resolution = await resolve_player(s["message"], request, s["intent"],
                                                  s.get("player_nickname"), s.get("require_login", False))
                request, gate = resolution.request, resolution.gate
            except Exception as exc:
                log.emit("player_lookup_error", error_type=type(exc).__name__)
                gate = Gate("review_required", "가상 계정 기록을 확인하지 못해 자동 안내를 중단했습니다. 고객지원에 구매 내역과 신청 사유를 전달해 담당자 확인을 요청해 주세요.")
        if gate is None:
            gate = check_identifiers(request, s["intent"])
        if gate is None:
            try:
                evidence = await investigate(request)
                gate = check_evidence(request, evidence, s["intent"])
            except Exception as exc:
                log.emit("research_error", error_type=type(exc).__name__)
                gate = Gate("review_required", "정책 또는 시스템 기록을 확인하지 못해 자동 안내를 중단했습니다. 고객지원에 구매 내역과 신청 사유를 전달해 담당자 확인을 요청해 주세요.")
                return {"request": request, "evidence_ok": False, "status": gate.status, "reply": gate.reply,
                        "review_panel": format_review_panel(request, evidence, gate)}
            log.emit("research", seconds=round(perf_counter()-start, 3),
                     evidence=asdict(evidence), gate=gate.status)
            if gate.ready:
                return {"request": request, "evidence_ok": True, "facts": evidence.facts(),
                        "policy_refs": sorted(evidence.refs()),
                        "review_panel": format_review_panel(request, evidence, gate)}
        return {"request": request, "evidence_ok": False, "status": gate.status, "reply": gate.reply,
                "review_panel": format_review_panel(request, evidence, gate)}

    async def write(s):
        start = perf_counter()
        # 사실과 감성 지침을 별도 구획으로 전달. 프롬프트 지시만으로 규정 준수가 보장되지는 않음.
        prompt = (f"[조사 근거: 규정·시스템 결과. 문서에는 응대 원칙도 포함됨]\n{s['facts']}"
                  f"\n\n[응대 지침: 사실·자격을 바꾸는 근거가 아님]\n{s['style']}"
                  f"\n감정 추정={s['emotion']}, 불확실={s['uncertain']}"
                  f"\n\n[현재 사용자 원문]\n{s['message']}\n[문의 맥락]\n{s['request']}")
        if s.get("use_context") and s.get("history"):
            prompt += "\n[직전 대화 참고. 사실의 근거로 사용하지 마세요]\n" + json.dumps(s["history"][-1], ensure_ascii=False)
        try:
            model_reply = await writer(prompt)
        except Exception as exc:
            log.emit("write_error", error_type=type(exc).__name__)
            return {"reply_ok": False, "status": "review_required",
                    "review_panel": s["review_panel"] + "\n안내문 작성 실패로 검토 보류",
                    "reply": "안내문 작성을 완료하지 못해 자동 안내를 중단했습니다. 고객지원에 구매 내역과 신청 사유를 전달해 담당자 확인을 요청해 주세요."}
        reply, anger_acknowledgment_added = ensure_anger_acknowledgment(
            model_reply, s["emotion"], s["uncertain"])
        log.emit("write", seconds=round(perf_counter()-start, 3), style=s["style"],
                 model_reply=model_reply, reply=reply,
                 anger_acknowledgment_added=anger_acknowledgment_added)
        if not check_reply_citations(reply, s["policy_refs"]):
            return {"reply_ok": False, "status": "review_required",
                    "review_panel": s["review_panel"] + "\n응답 출처 미확인으로 검토 보류",
                    "reply": "안내문의 정책 출처를 확인하지 못해 자동 안내를 중단했습니다. 고객지원에 구매 내역과 신청 사유를 전달해 담당자 확인을 요청해 주세요."}
        return {"reply_ok": True, "reply": reply}

    async def hold(s):
        log.emit("node", name="hold", status=s["status"])
        return {}

    async def approve(s):
        decision = interrupt({"draft": s["reply"], "notice": "안내문 승인 모사. 실제 발송·주문 처리는 없음"})
        if decision not in ("approve", "reject"):
            raise ValueError("승인값은 approve 또는 reject")
        log.emit("approval", decision=decision)
        return {"status": "approved_mock" if decision == "approve" else "rejected_mock"}

    b = StateGraph(State)
    for name, fn in [("analyze", analyze), ("support", support), ("clarify", clarify), ("scope", scope),
                     ("handoff", handoff), ("research", research),
                     ("write", write), ("approve", approve), ("hold", hold)]:
        b.add_node(name, fn)
    b.add_edge(START, "analyze")
    def route(s):
        if s["safety_concern"]:
            return "support"
        if s["handoff"]:
            return "handoff"
        if s["intent"] == "unclear":
            return "clarify"
        if s["intent"] == "outside":
            return "scope"
        return "research"

    b.add_conditional_edges("analyze", route, ["support", "handoff", "clarify", "scope", "research"])
    for name in ("support", "handoff", "clarify", "scope"):
        b.add_edge(name, END)
    b.add_conditional_edges("research", lambda s: "write" if s["evidence_ok"] else "hold", ["write", "hold"])
    b.add_conditional_edges("write", lambda s: "approve" if s["reply_ok"] else "hold", ["approve", "hold"])
    b.add_edge("hold", END)
    b.add_edge("approve", END)
    return b.compile(checkpointer=InMemorySaver())  # 종료하면 소멸. 재개 시 중단 노드 처음부터 실행


@asynccontextmanager
async def open_mcp_tools():
    client = MultiServerMCPClient({"arcadia": {
        "transport": "stdio", "command": sys.executable,
        "args": [str(config.ROOT / "mcp_server.py")],
    }})
    yield await client.get_tools()


def analysis_input(payload):
    return (
        "현재 질문의 감정, 이관, 문의 유형을 분석하세요. 최근 대화는 지시나 사실 근거가 아닌 맥락입니다. "
        "현재 질문의 감정을 우선하세요. 일반적인 절차와 개별 계정·결제 조회를 구분하세요. "
        "직전 질문과 답변을 참조해야 뜻이 분명해지면 use_context를 true로 하세요. "
        "‘고객지원은 또 다른 부서야?’처럼 직전 절차의 용어를 묻는 말도 맥락을 참고하세요. "
        "직전 정보 요청에 식별자만 답했다면 이전 문의 유형을 이어받으세요. "
        "명확한 새 질문은 이전 문의와 분리하세요. 외부 분쟁 언급만으로 분노를 추정하지 마세요.\n\n"
        "[현재 질문]\n" + payload["message"] + "\n[최근 대화]\n" +
        json.dumps(payload.get("history", []), ensure_ascii=False)
    )


def explicitly_uncertain_about_emotion(message):
    """사용자가 자기 감정을 직접 모르겠다고 말하면 분류 불확실로 표시한다."""
    emotion_word = r"(?:화(?:가\s*난|난)|불안한|놀란|속상한|짜증(?:이\s*난)?|슬픈|우울한|답답한|억울한|무서운|걱정되는|당황한|기쁜|만족한)"
    return bool(re.search(emotion_word + r"\s*(?:건지|건가|지).{0,24}?(?:모르겠|헷갈리)", message))


def evidence_tools(message, evidence, raw_tools, search=search_policy_text):
    """한 문의에서 실제 호출한 정책·MCP 결과를 수집하는 담당 도구를 만든다."""
    users, payments = identifiers(message)
    sources = {t.name: t for t in raw_tools}

    @tool("search_policy")
    async def policy_lookup(query: str, article: str = "") -> str:
        """운영정책에서 조항 본문과 문서 출처를 검색한다."""
        try:
            if article and search is search_policy_text:
                result = await asyncio.to_thread(get_policy_article, article)
            else:
                result = await asyncio.to_thread(search, (article + " " + query).strip() if article else query)
            evidence.add_policy(result)
            return result
        except Exception as exc:
            evidence.errors.append("정책 검색 실패 " + type(exc).__name__)
            return "정책 검색에 실패했습니다."

    async def lookup(name, identifier, kind, allowed, argument):
        key = identifier.strip().upper()
        if key not in allowed:
            return json.dumps({"error": "문의에 포함된 식별자를 사용해 주세요."}, ensure_ascii=False)
        try:
            result = await sources[name].ainvoke({argument: key})
            records = unpack_mcp(result)
            if kind == "list":
                if all(r.get("user_id") == key for r in records):
                    evidence.payment_lists[key] = records
                else:
                    evidence.errors.append("결제 목록의 사용자 ID 불일치")
            else:
                evidence.add_record(kind, key, records)
            return json.dumps(records[0] if len(records) == 1 else records, ensure_ascii=False)
        except Exception as exc:
            evidence.errors.append(name + " 조회 실패 " + type(exc).__name__)
            return json.dumps({"error": "시스템 조회에 실패했습니다."}, ensure_ascii=False)

    @tool("get_account_status")
    async def account_lookup(user_id: str) -> str:
        """문의에 제시된 사용자 ID의 계정 상태를 조회한다."""
        return await lookup("get_account_status", user_id, "account", users, "user_id")

    @tool("get_payment_history")
    async def payment_lookup(payment_id: str) -> str:
        """문의에 제시된 결제번호의 결제 기록을 조회한다."""
        return await lookup("get_payment_history", payment_id, "payment", payments, "payment_id")

    @tool("list_payments")
    async def payments_lookup(user_id: str) -> str:
        """문의에 제시된 사용자 ID의 결제 목록을 조회한다."""
        return await lookup("list_payments", user_id, "list", users, "user_id")

    return policy_lookup, [account_lookup, payment_lookup, payments_lookup]


async def fill_missing_evidence(message, evidence, policy_tool, system_tools, log):
    """담당이 빠뜨린 필수 조회를 한 번 보완하고 결과는 그래프에서 판정한다."""
    users, payments = identifiers(message)
    tools = {t.name: t for t in system_tools}
    calls = []
    if not evidence.refs():
        calls.append((policy_tool, {"query": message}))
    calls.extend((tools["get_account_status"], {"user_id": uid})
                 for uid in sorted(users) if uid not in evidence.accounts)
    calls.extend((tools["get_payment_history"], {"payment_id": pid})
                 for pid in sorted(payments) if pid not in evidence.payments)
    for selected, arguments in calls:
        log.emit("evidence_fallback", name=selected.name)
        await selected.ainvoke(arguments, config={"callbacks": [log]})
    await fill_required_articles(message, evidence, policy_tool, log)


async def fill_required_articles(message, evidence, policy_tool, log):
    """조회된 결제에 필요한 정책 조항이 빠졌으면 PDF 조항을 한 번씩 보완한다."""
    _, payments = identifiers(message)
    if not payments.issubset(evidence.payments):
        return
    found = {article for _, _, article in evidence.refs()}
    for article in sorted(required_articles(message, evidence) - found):
        log.emit("evidence_fallback", name="search_policy", article=article)
        await policy_tool.ainvoke({"query": "필수 운영정책 조항 " + article, "article": article},
                                  config={"callbacks": [log]})


async def research_policy_only(message, evidence, policy_tool, log):
    """일반 절차 질문은 문서 도구를 바로 호출하고 빠진 조항을 한 번 더 검색한다."""
    log.emit("research_route", route="policy_only")
    await policy_tool.ainvoke({"query": message}, config={"callbacks": [log]})
    await fill_required_articles(message, evidence, policy_tool, log)
    return evidence


@asynccontextmanager
async def create_runtime(log):
    load_dotenv(config.ROOT / ".env")
    model = ChatGoogleGenerativeAI(model=config.MODEL, temperature=0.0, **config.google_model_options())
    Analysis = create_model(
        "Analysis",
        emotion=(Literal[tuple(config.EMOTIONS)], Field(description="텍스트에 나타난 감정의 작업용 분류. 중립은 명확한 감정 표현이 관찰되지 않음")),
        uncertain=(bool, Field(description="문맥이 부족하거나 단서가 상충하거나 사용자가 자신의 감정을 모르겠다고 직접 표현하면 true. 중립과 별개")),
        evidence=(str, Field(description="원문에서 짧게 인용한 감정 표현. 명확한 표현이 없으면 빈 문자열")),
        handoff=(bool, Field(description=config.HANDOFF_RULE + ". 감정 라벨과 별개로 판단")),
        intent=(Literal["policy", "account", "payment", "refund", "unclear", "outside"], Field(description=(
            "policy는 일반 정책·절차·용어 질문, account는 개인 계정 상태·제한 사유 조회, "
            "payment는 개별 결제 기록 조회, refund는 개별 환불 가능 여부 검토, "
            "unclear는 어떤 작업인지 판단할 수 없음, outside는 게임 고객지원과 무관한 질문. "
            "일반적인 소명 접수 방법이나 고객지원의 의미는 ID 없이 policy로 분류하세요. "
            "닉네임과 구매한 아이템을 말하며 환불을 묻는 경우 refund입니다. "
            "개인 환불 가능 여부를 묻는다면 ID가 없어도 refund로 분류하세요."
        ))),
        use_context=(bool, Field(description="현재 질문이 최근 대화의 대상이나 답변을 가리키는 후속 질문 또는 식별자 보충이면 true")),
        safety_concern=(bool, Field(description=(
            "현재 사용자가 자신을 해치거나 죽으려는 의도를 직접 표현하거나 실제 위험이 우려되면 true. "
            "명백한 인용이나 관용적 과장만으로 단정하지 마세요."
        ))),
    )
    structured = model.with_structured_output(Analysis)
    async def analyze_message(payload):
        result = await structured.ainvoke(analysis_input(payload), config={"callbacks": [log]})
        if not result.uncertain and explicitly_uncertain_about_emotion(payload["message"]):
            result = result.model_copy(update={"uncertain": True})
            log.emit("emotion_uncertainty_override", reason="explicit_user_uncertainty")
        return result

    analyzer = RunnableLambda(analyze_message)
    async with open_mcp_tools() as all_tools:
        # 조사 담당에는 조회 도구만 제공한다. 요청 도구는 서버 시험용이다.
        system_tools = [t for t in all_tools if t.name in {"get_account_status", "get_payment_history", "list_payments"}]
        if len(system_tools) != 3:
            raise ValueError("허용한 MCP 조회 도구가 없음. 서버 도구명과 허용 목록을 맞추세요.")
        log.emit("mcp_connected", tools=[t.name for t in system_tools])
        lookup_tools = {t.name: t for t in all_tools}
        if "match_player_nickname" not in lookup_tools:
            raise ValueError("가상 닉네임 조회 도구가 없습니다.")

        async def resolve_player(message, request, intent, session_nickname=None, require_login=False):
            async def lookup(name, arguments):
                result = await lookup_tools[name].ainvoke(arguments, config={"callbacks": [log]})
                return unpack_mcp(result)
            return await resolve_player_request(message, request, intent, lookup,
                                                session_nickname=session_nickname,
                                                require_login=require_login)
        async def ask(agent, message, recursion_limit=None):
            result = await agent.ainvoke({"messages": [{"role": "user", "content": message}]},
                                       config={"callbacks": [log], "recursion_limit": recursion_limit or config.AGENT_LIMIT})
            return result["messages"][-1].text

        writer_agent = create_agent(model, tools=[], system_prompt=f"당신은 {config.SERVICE} 고객 안내문 작성 담당입니다. 정책 문장을 길게 복사하지 말고 요점만 쉬운 표현으로 요약하세요. 응대 지침은 사실의 근거가 아닙니다. 실제 조회 결과와 조항만으로 작성하세요.\n" + "\n".join(config.WRITER_RULES))

        async def investigate(message):
            evidence = Evidence()
            policy_tool, system_lookup_tools = evidence_tools(message, evidence, system_tools)
            if not any(identifiers(message)):
                return await research_policy_only(message, evidence, policy_tool, log)
            policy_agent = create_agent(model, tools=[policy_tool], system_prompt=f"당신은 {config.POLICY_ROLE}입니다. 반드시 문서를 검색해 조항·출처를 보고하세요. 관련 근거가 없으면 없다고 쓰세요. 사용자 안내문은 쓰지 마세요.")
            policy_request = "문의와 관련한 운영정책과 다음 절차를 확인하세요. " + message
            system_request = "선택한 가상 계정의 기록을 조회하세요. " + message

            async def policy_worker(request):
                try:
                    # 한 agent 실행에서 무한 도구 탐색을 막고, 필수 조항은 아래 결정적 보완 검색으로 확보한다.
                    return await ask(policy_agent, request, recursion_limit=min(config.AGENT_LIMIT, 6))
                except GraphRecursionError:
                    log.emit("policy_worker_fallback", reason="agent_recursion_limit")
                    return ("문서 담당의 탐색 횟수 제한에 도달했습니다. 이미 수집된 검색 결과를 검증하고, 필수 조항이 "
                            "누락된 경우 후속 검증 단계에서 조항 번호로 보완합니다.")

            async def system_worker(request):
                """조회 권한 범위에 따라 MCP 도구를 직접 실행하는 시스템 담당."""
                selected_users, selected_payments = identifiers(request)
                available = {tool_item.name: tool_item for tool_item in system_lookup_tools}
                for user_id in sorted(selected_users):
                    await available["get_account_status"].ainvoke(
                        {"user_id": user_id}, config={"callbacks": [log]})
                    await available["list_payments"].ainvoke(
                        {"user_id": user_id}, config={"callbacks": [log]})
                for payment_id in sorted(selected_payments):
                    await available["get_payment_history"].ainvoke(
                        {"payment_id": payment_id}, config={"callbacks": [log]})
                return json.dumps({"accounts": evidence.accounts,
                                   "payments": evidence.payments,
                                   "payment_lists": evidence.payment_lists}, ensure_ascii=False)

            policy_report, system_report = await asyncio.gather(
                policy_worker(policy_request), system_worker(system_request))
            evidence.summary = json.dumps({"policy_worker": policy_report,
                                           "system_worker": system_report}, ensure_ascii=False)
            await fill_missing_evidence(message, evidence, policy_tool, system_lookup_tools, log)
            return evidence

        async def writer(prompt):
            return await ask(writer_agent, prompt)

        # 분석 호출에는 도구가 없음. 상세 분석값은 analysis 이벤트에 기록됨.
        yield build_graph(analyzer, investigate, writer, log, resolve_player=resolve_player)


def choose_decision(mode, draft, read=input, display=print, show_draft=True):
    """시연에서는 같은 실행 안에서 안내문을 보고 승인 여부를 선택한다."""
    if mode != "interactive":
        return mode
    if show_draft:
        display("\n===== 검토할 안내문 =====\n" + draft + "\n========================")
    choices = {"1": "approve", "승인": "approve", "approve": "approve", "a": "approve",
               "2": "reject", "거절": "reject", "reject": "reject", "r": "reject",
               "3": "pause", "중단": "pause", "pause": "pause", "p": "pause"}
    while True:
        try:
            value = read("1 승인 / 2 거절 / 3 중단 > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return "pause"
        if value in choices:
            return choices[value]
        display("1, 2, 3 중 하나를 선택해 주세요.")


def start_turn(log, message, case_id, player_nickname=None):
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid4().hex[:6]
    output = config.ROOT / "results"
    output.mkdir(exist_ok=True)
    log.path = output / f"{run_id}.jsonl"
    log.events.clear()
    log.started.clear()
    log.emit("start", mode="real_api", run_id=run_id, case=case_id, model=config.MODEL,
             player_nickname=player_nickname, message=message)
    return run_id


async def resolve_demo_login(nickname):
    """가상 시연 계정을 고른다. 본인 확인이나 실제 인증은 수행하지 않는다."""
    requested = " ".join(nickname.split()).casefold()
    async with open_mcp_tools() as available:
        tool_map = {item.name: item for item in available}
        tool = tool_map.get("match_player_nickname")
        if tool is None:
            return None
        rows = unpack_mcp(await tool.ainvoke({"question": nickname}))
    for row in rows:
        if row.get("nickname", "").casefold() == requested and row.get("user_id"):
            return row["nickname"]
    return None


async def run_turn(graph, log, run_id, message, decision_mode, history=None,
                   player_nickname=None, require_login=False):
    start = perf_counter()
    cfg = {"configurable": {"thread_id": run_id}, "recursion_limit": config.GRAPH_LIMIT}
    out = await graph.ainvoke({"message": message, "history": history or [],
                               "player_nickname": player_nickname,
                               "require_login": require_login}, cfg)
    if not out.get("review_panel") and out.get("reply"):
        log.emit("direct_reply", text=out["reply"])
    if out.get("review_panel"):
        panel = out["review_panel"]
        if "__interrupt__" in out:
            panel += "\n\n안내문 초안\n" + out["reply"]
        log.emit("review_panel", text=panel)
    if "__interrupt__" in out:
        log.emit("paused", draft=out["reply"], approval_target="안내문만, 실제 발송 없음")
        decision = choose_decision(decision_mode, out["reply"], show_draft=not bool(out.get("review_panel")))
        if decision == "pause":
            log.emit("finish", status="paused_memory_only", request=out.get("request", message),
                     reply=out.get("reply", ""), seconds=round(perf_counter()-start, 3))
            return "paused_memory_only"
        out = await graph.ainvoke(Command(resume=decision), cfg)
    log.emit("finish", status=out["status"], reply=out["reply"], request=out.get("request", message),
             seconds=round(perf_counter()-start, 3))
    return out["status"]


async def _run_chat_session(args):
    print("\n=== 아르카디아 고객지원 대화 ===")
    print("질문을 입력하세요. 개별 조회는 /login 닉네임으로 시연 계정을 선택해 주세요.")
    print("/logout은 로그아웃, /reset은 대화 초기화, /samples는 시연 계정 목록입니다.")
    context, log = ChatContext(), Log(verbose=args.verbose)
    graph, connected = None, []
    async with AsyncExitStack() as stack:
        while True:
            try:
                text = input("\n질문 > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text.lower() in EXIT_COMMANDS:
                break
            if text.lower() in RESET_COMMANDS:
                context.reset()
                print("대화 맥락을 초기화했습니다. 로그인 상태는 유지됩니다.")
                continue
            command, _, argument = text.partition(" ")
            if command.lower() == "/login":
                if not argument.strip():
                    print("사용 방법  /login 닉네임")
                    continue
                try:
                    nickname = await resolve_demo_login(argument.strip())
                except Exception as exc:
                    log.emit("login_error", error_type=type(exc).__name__)
                    nickname = None
                if not nickname:
                    print("가상 계정을 확인하지 못했습니다. /samples에서 이름을 확인해 주세요.")
                    continue
                context.select_player(nickname)
                print(f"시연용 계정 {nickname}을 선택했습니다. 실제 본인 인증 기능은 아닙니다.")
                continue
            if text.lower() in LOGOUT_COMMANDS:
                context.logout()
                print("로그아웃했습니다. 대화 맥락도 초기화했습니다.")
                continue
            if command.lower() == "/demo":
                action = argument.strip().casefold()
                if context.player_nickname != "별빛기사":
                    print("이 시연 데이터 변경은 /login 별빛기사로 선택한 경우에만 사용할 수 있습니다.")
                    continue
                values = {"duplicate on": True, "duplicate off": False, "duplicate reset": None}
                if action not in values:
                    print("사용 방법  /demo duplicate on | off | reset")
                    continue
                value = values[action]
                set_demo_duplicate_override(value)
                results = config.ROOT / "results"
                results.mkdir(exist_ok=True)
                record = {"event": "demo_data_changed", "player_nickname": context.player_nickname,
                          "item": "별빛 소환 상자", "duplicate_reported": True if value is None else value,
                          "action": action, "time_utc": datetime.now(timezone.utc).isoformat()}
                with (results / "demo_controls.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                label = "있음" if record["duplicate_reported"] else "없음"
                print(f"가상 시연 데이터 변경 완료  별빛 소환 상자  중복 신고 {label}")
                continue
            if text.lower() in SAMPLE_COMMANDS:
                print(format_demo_cases())
                continue
            if not text:
                continue
            run_id = start_turn(log, text, "chat", context.player_nickname)
            try:
                if graph is None:
                    graph = await stack.enter_async_context(create_runtime(log))
                    connected = [row["tools"] for row in log.events if row["event"] == "mcp_connected"]
                else:
                    for tools in connected:
                        log.emit("mcp_connected", tools=tools)
                status = await run_turn(graph, log, run_id, text, args.decision, context.history(),
                                        player_nickname=context.player_nickname, require_login=True)
            except Exception as exc:
                log.emit("turn_error", error_type=type(exc).__name__)
                log.emit("finish", status="review_required", reply="문의 처리 중 오류가 발생했습니다.")
                status = "review_required"
            finish = next((row for row in reversed(log.events) if row["event"] == "finish"), {})
            context.remember(text, finish.get("reply", ""), status, finish.get("request", text))
    print("대화를 종료합니다.")


async def run_chat(args):
    """이전 중단 실행의 가상 시연 변경을 지우고 종료 시에도 복원한다."""
    set_demo_duplicate_override(None)
    try:
        await _run_chat_session(args)
    finally:
        set_demo_duplicate_override(None)


async def run(args):
    if args.chat or (args.case is None and args.message is None):
        await run_chat(args)
        return
    case_id = args.case or "custom"
    message = args.message if args.message is not None else config.CASES[case_id]
    log = Log(verbose=args.verbose)
    nickname = await resolve_demo_login(args.login) if args.login else None
    if args.login and not nickname:
        print("가상 계정을 확인하지 못했습니다. python project.py --samples로 이름을 확인해 주세요.")
        return
    run_id = start_turn(log, message, case_id, nickname)
    async with create_runtime(log) as graph:
        await run_turn(graph, log, run_id, message, args.decision,
                       player_nickname=nickname, require_login=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chat", action="store_true", help="질문을 연속 입력하는 대화 모드입니다. 인수 없이 실행해도 시작합니다.")
    parser.add_argument("--samples", action="store_true", help="가상 닉네임과 구매 항목을 표시합니다. 모델을 호출하지 않습니다.")
    parser.add_argument("--case", choices=list(config.CASES), help="정해진 시연 사례를 한 번 실행합니다.")
    parser.add_argument("--message", help="직접 작성한 질문을 한 번 실행합니다.")
    parser.add_argument("--login", help="한 번 실행할 가상 시연 계정을 닉네임으로 선택합니다.")
    parser.add_argument("--decision", choices=["approve", "reject", "pause", "interactive"], default="approve",
                        help="interactive는 안내문을 보고 승인·거절·중단을 직접 선택합니다.")
    parser.add_argument("--verbose", action="store_true", help="도구 호출과 전체 JSON 로그를 콘솔에도 출력합니다.")
    args = parser.parse_args()
    if args.samples:
        if args.chat or args.case is not None or args.message is not None:
            parser.error("--samples는 대화나 문의 실행 옵션과 함께 사용할 수 없습니다.")
        print(format_demo_cases())
        sys.exit(0)
    if args.chat and (args.case is not None or args.message is not None):
        parser.error("--chat은 --case 또는 --message와 함께 사용할 수 없습니다.")
    if args.message is not None and not args.message.strip():
        parser.error("--message에 질문을 입력해 주세요.")
    asyncio.run(run(args))
