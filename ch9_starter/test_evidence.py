"""정책·시스템 근거 검증과 시연 승인 선택을 API 없이 시험한다."""
import asyncio
import json
import unittest

from evidence import (Evidence, check_evidence, check_reply_citations, identifiers, required_articles,
                      unpack_mcp)
from project import choose_decision, evidence_tools, fill_missing_evidence, fill_required_articles
from test_graph import MESSAGE, TestLog, sample_evidence


class EvidenceTests(unittest.TestCase):
    def test_identifiers_with_korean_suffix(self):
        self.assertEqual(identifiers("u1002님 p1002건"), ({"U1002"}, {"P1002"}))

    def test_valid_records(self):
        self.assertTrue(check_evidence(MESSAGE, sample_evidence()).ready)

    def test_mismatch(self):
        evidence = sample_evidence()
        evidence.payments["P1002"]["user_id"] = "U1003"
        self.assertEqual(check_evidence(MESSAGE, evidence).status, "needs_information")

    def test_missing_records(self):
        for field in ("accounts", "payments"):
            evidence = sample_evidence()
            getattr(evidence, field).clear()
            self.assertEqual(check_evidence(MESSAGE, evidence).status, "review_required")
            self.assertIn("담당자 확인", check_evidence(MESSAGE, evidence).reply)

    def test_unknown_record(self):
        evidence = sample_evidence()
        evidence.payments["P1002"] = {"payment_id": "P1002", "error": "결제 기록 없음"}
        self.assertEqual(check_evidence(MESSAGE, evidence).status, "needs_information")

    def test_missing_policy_and_required_article(self):
        evidence = sample_evidence()
        evidence.policies.clear()
        self.assertEqual(check_evidence(MESSAGE, evidence).status, "review_required")
        evidence.add_policy("[cs_policy_manual 1쪽] 2.1 일반 환불 검토")
        evidence.payments["P1002"]["duplicate_reported"] = True
        self.assertEqual(check_evidence(MESSAGE, evidence).status, "review_required")

    def test_used_payment_needs_article_23(self):
        evidence = sample_evidence()
        evidence.policies = ["[cs_policy_manual 1쪽] 2.1 일반 환불 검토"]
        evidence.payments["P1002"]["assessment"] = "일반 환불 검토 조건 미충족"
        self.assertEqual(check_evidence(MESSAGE, evidence).status, "review_required")

    def test_missing_and_multiple_identifiers(self):
        self.assertEqual(check_evidence("결제 환불을 문의하고 싶어요.", Evidence()).status,
                         "needs_information")
        self.assertEqual(check_evidence("U1002 U1003 P1002 환불", Evidence()).status,
                         "needs_information")
        self.assertEqual(check_evidence("U1002 환불이 가능한가요?", Evidence()).status,
                         "needs_information")
        self.assertEqual(check_evidence("P1002 환불 신청을 하고 싶어요.", Evidence()).status,
                         "needs_information")
        self.assertEqual(check_evidence("U1002 환불 가능한가요?", Evidence()).status,
                         "needs_information")
        self.assertEqual(check_evidence("환불 가능한지 절차도 알려 주세요.", Evidence()).status,
                         "needs_information")

    def test_general_policy_question(self):
        evidence = Evidence()
        evidence.add_policy("[cs_policy_manual 1쪽] 2.1 일반 환불 검토")
        self.assertTrue(check_evidence("환불 정책을 알려 주세요.", evidence).ready)

    def test_security_account_requires_policy_13(self):
        message = "U1005 제가 접속하지 않은 해외 로그인 기록이 있어 해킹이 걱정됩니다."
        evidence = Evidence()
        evidence.accounts["U1005"] = {"user_id": "U1005", "status": "임시 보호"}
        evidence.add_policy("[cs_policy_manual 1쪽] 1.3 비정상 접속과 계정 보호")
        self.assertTrue(check_evidence(message, evidence).ready)
        evidence.policies.clear()
        evidence.add_policy("[cs_policy_manual 1쪽] 1.1 채팅 제한 기준")
        self.assertEqual(check_evidence(message, evidence).status, "review_required")

    def test_required_articles_follow_mcp_records_not_keywords(self):
        duplicate = sample_evidence()
        duplicate.payments["P1002"]["duplicate_reported"] = True
        message = "두 번 결제된 것 같아요. 정말 화나요."
        self.assertIn("2.2", required_articles(message, duplicate))
        self.assertIn("2.1", required_articles(message, duplicate))

        protected = Evidence()
        protected.accounts["U1005"] = {
            "user_id": "U1005", "status": "임시 보호",
            "abnormal_access": {"time": "2026-10-17 02:14"},
        }
        self.assertIn("1.3", required_articles("해외 로그인이 보여요.", protected))

        listed = Evidence()
        listed.payment_lists["U1002"] = [{
            "payment_id": "P1003", "duplicate_reported": False,
            "assessment": "일반 환불 검토 조건 미충족",
        }]
        self.assertIn("2.3", required_articles("아이템을 이미 썼어요.", listed))

    def test_citations(self):
        refs = sample_evidence().refs()
        self.assertTrue(check_reply_citations("[cs_policy_manual 1쪽] 2.1", refs))
        self.assertFalse(check_reply_citations("[cs_policy_manual 1쪽] 9.9", refs))
        self.assertFalse(check_reply_citations("2.1 일반 검토", refs))

    def test_mcp_payload(self):
        payload = [{"type": "text", "text": json.dumps({"user_id": "U1002"})}]
        self.assertEqual(unpack_mcp(payload), [{"user_id": "U1002"}])

    def test_interactive_choices(self):
        for value, expected in (("1", "approve"), ("2", "reject"), ("3", "pause")):
            entries = iter(["잘못된 입력", value])
            self.assertEqual(choose_decision("interactive", "안내문", lambda _: next(entries),
                                             lambda _: None), expected)
        self.assertEqual(choose_decision("reject", "안내문"), "reject")


class ToolCollectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_required_article_is_loaded_from_pdf(self):
        evidence = sample_evidence()
        evidence.policies = ["[cs_policy_manual 1쪽] 2.1 일반 환불 검토"]
        evidence.payments["P1002"]["duplicate_reported"] = True
        policy, _ = evidence_tools(MESSAGE, evidence, [])
        await fill_required_articles(MESSAGE, evidence, policy, TestLog())
        self.assertIn("2.2", {article for _, _, article in evidence.refs()})
        self.assertIn("중복 결제", " ".join(evidence.policies))

    async def test_records_are_collected_from_tools(self):
        class FakeTool:
            def __init__(self, name, value):
                self.name, self.value = name, value

            async def ainvoke(self, arguments):
                return [{"type": "text", "text": json.dumps(self.value)}]

        evidence = Evidence()
        tools = [FakeTool("get_account_status", {"user_id": "U1002", "status": "정상"}),
                 FakeTool("get_payment_history", {"payment_id": "P1002", "user_id": "U1002",
                                                  "duplicate_reported": False})]
        policy, system = evidence_tools(MESSAGE, evidence, tools,
                                        lambda _: "[cs_policy_manual 1쪽] 2.1 일반 환불 검토")
        await policy.ainvoke({"query": "환불"})
        await system[0].ainvoke({"user_id": "U1002"})
        await system[1].ainvoke({"payment_id": "P1002"})
        self.assertTrue(check_evidence(MESSAGE, evidence).ready)
        await system[1].ainvoke({"payment_id": "P1003"})
        self.assertNotIn("P1003", evidence.payments)

    async def test_failed_search_does_not_create_evidence(self):
        def failed(_):
            raise RuntimeError("모의 오류")

        evidence = Evidence()
        policy, _ = evidence_tools(MESSAGE, evidence, [], failed)
        result = await policy.ainvoke({"query": "환불"})
        self.assertIn("실패", result)
        self.assertFalse(evidence.policies)
        self.assertTrue(evidence.errors)

    async def test_fallback_collects_skipped_tools(self):
        class FakeTool:
            def __init__(self, name, value):
                self.name, self.value = name, value

            async def ainvoke(self, arguments):
                return [{"type": "text", "text": json.dumps(self.value)}]

        evidence = Evidence()
        tools = [FakeTool("get_account_status", {"user_id": "U1002"}),
                 FakeTool("get_payment_history", {"payment_id": "P1002", "user_id": "U1002"})]
        policy, system = evidence_tools(MESSAGE, evidence, tools,
                                        lambda _: "[cs_policy_manual 1쪽] 2.1 일반 환불 검토")
        log = TestLog()
        await fill_missing_evidence(MESSAGE, evidence, policy, system, log)
        self.assertTrue(check_evidence(MESSAGE, evidence).ready)
        self.assertEqual(sum(e["event"] == "evidence_fallback" for e in log.events), 3)


if __name__ == "__main__":
    unittest.main()
