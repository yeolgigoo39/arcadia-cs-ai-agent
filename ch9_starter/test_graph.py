"""모의 분석과 작성 응답으로 그래프 분기와 검토를 시험한다."""
import asyncio
from types import SimpleNamespace

from langchain_core.runnables import RunnableLambda
from langgraph.types import Command

import config
from evidence import Evidence
from project import (Log, build_graph, ensure_anger_acknowledgment,
                     explicitly_uncertain_about_emotion)


class TestLog(Log):
    def emit(self, event, **fields):
        self.events.append({"event": event, **fields})


MESSAGE = "U1002 P1002 결제 환불이 가능한지 알려 주세요."


def sample_evidence():
    evidence = Evidence()
    evidence.add_policy("[cs_policy_manual 1쪽] 2.1 일반 환불 검토\n"
                        "[cs_policy_manual 1쪽] 2.2 중복 결제 문의\n"
                        "[cs_policy_manual 1쪽] 2.3 일반 조건 미충족")
    evidence.accounts["U1002"] = {"user_id": "U1002", "status": "정상"}
    evidence.payments["P1002"] = {"payment_id": "P1002", "user_id": "U1002",
                                  "duplicate_reported": False, "assessment": "일반 환불 검토 조건 충족"}
    return evidence


def analyzer(emotion="중립", uncertain=False, handoff=False, intent="refund", use_context=False, safety_concern=False):
    return RunnableLambda(lambda _: SimpleNamespace(emotion=emotion, uncertain=uncertain,
                          evidence="모의 단서", handoff=handoff, intent=intent,
                          use_context=use_context, safety_concern=safety_concern))


async def main():
    assert explicitly_uncertain_about_emotion("제가 화가 난 건지 놀란 건지 잘 모르겠어요.")
    assert not explicitly_uncertain_about_emotion("이 상황이 불안해요.")
    for message in ("환불이 되는지 모르겠어요.", "소명은 어떻게 하는지 모르겠어요.",
                    "이게 중복 결제인지 모르겠어요.", "환불이 되는지 모르겠어요. 너무 화나요."):
        assert not explicitly_uncertain_about_emotion(message), message
    tests = 0
    guarded, added = ensure_anger_acknowledgment(
        "환불 검토를 위해 구매 내역을 확인하겠습니다. [cs_policy_manual 1쪽] 2.1",
        "분노", False)
    assert added and guarded.startswith(config.ANGER_ACKNOWLEDGMENT)
    tests += 1
    guarded, added = ensure_anger_acknowledgment(
        "많이 답답하셨겠습니다. 구매 내역을 확인하겠습니다. [cs_policy_manual 1쪽] 2.1",
        "분노", False)
    assert not added and guarded.startswith("많이 답답하셨겠습니다.")
    tests += 1
    guarded, added = ensure_anger_acknowledgment(
        "안내문 [cs_policy_manual 1쪽] 2.1", "분노", True)
    assert not added and guarded == "안내문 [cs_policy_manual 1쪽] 2.1"
    tests += 1

    for emotion, uncertain in [("중립", False), ("불안", False),
                               ("분노", False), ("분노", True)]:
        for decision in ["approve", "reject"]:
            captured = []

            async def research(_):
                return sample_evidence()

            async def writer(prompt):
                captured.append(prompt)
                return "모의 안내문 [cs_policy_manual 1쪽] 2.1"

            log = TestLog()
            graph = build_graph(analyzer(emotion, uncertain), research, writer, log)
            cfg = {"configurable": {"thread_id": f"{emotion}-{decision}"}, "recursion_limit": 20}
            out = await graph.ainvoke({"message": MESSAGE}, cfg)
            assert "__interrupt__" in out
            style = config.UNCERTAIN_STYLE if uncertain else config.STYLE_RULES[emotion]
            assert out["style"] == style and out["facts"] in captured[0]
            end = await graph.ainvoke(Command(resume=decision), cfg)
            assert end["status"] == ("approved_mock" if decision == "approve" else "rejected_mock")
            if emotion == "분노" and not uncertain:
                assert end["reply"].startswith(config.ANGER_ACKNOWLEDGMENT)
                write_event = next(row for row in log.events if row["event"] == "write")
                assert write_event["anger_acknowledgment_added"] is True
            tests += 1

    async def forbidden(_):
        raise AssertionError("보류 또는 이관에서 작성하면 안 됩니다.")

    graph = build_graph(analyzer(handoff=True), forbidden, forbidden, TestLog())
    out = await graph.ainvoke({"message": MESSAGE}, {"configurable": {"thread_id": "handoff"}})
    assert out["status"] == "handoff"
    tests += 1

    for name, evidence, expected in [
        ("mismatch", sample_evidence(), "needs_information"),
        ("missing", Evidence(), "review_required"),
    ]:
        if name == "mismatch":
            evidence.payments["P1002"]["user_id"] = "U1003"

        async def research(_, result=evidence):
            return result

        graph = build_graph(analyzer(), research, forbidden, TestLog())
        out = await graph.ainvoke({"message": MESSAGE}, {"configurable": {"thread_id": name}})
        assert out["status"] == expected and "__interrupt__" not in out
        tests += 1

    async def research(_):
        return sample_evidence()

    async def unsupported(_):
        return "근거에 없는 조항 [cs_policy_manual 1쪽] 9.9"

    graph = build_graph(analyzer(), research, unsupported, TestLog())
    out = await graph.ainvoke({"message": MESSAGE}, {"configurable": {"thread_id": "citation"}})
    assert out["status"] == "review_required" and "__interrupt__" not in out
    tests += 1
    print(f"PASS {tests}건: 감정 전달·분노 공감 보완, 승인·거절·이관, 근거와 응답 보류. 실제 API 검증 아님.")


if __name__ == "__main__":
    asyncio.run(main())
