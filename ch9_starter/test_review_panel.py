"""정책 PDF와 가상 MCP 기록으로 콘솔 표시를 시험한다."""
import unittest

from langgraph.types import Command
from langchain_core.runnables import RunnableLambda
from types import SimpleNamespace

import config
import mcp_server
from evidence import Evidence, Gate, check_evidence
from project import build_graph, evidence_tools, fill_missing_evidence, open_mcp_tools
from rag_tools import PyMuPDFLoader, split_articles
from review_panel import format_review_panel
from test_graph import MESSAGE, TestLog, analyzer


def policy_text(_):
    docs = split_articles(PyMuPDFLoader(str(config.DOC_FILE)).load())
    return "\n\n".join(
        f"[cs_policy_manual {d.metadata['page'] + 1}쪽] {d.page_content}"
        for d in docs)


class PanelTests(unittest.TestCase):
    def test_duplicate_payment_and_policy_source(self):
        evidence = Evidence()
        evidence.add_policy(policy_text("환불"))
        evidence.accounts["U1002"] = mcp_server.get_account_status("U1002")
        evidence.payments["P1002"] = mcp_server.get_payment_history("P1002")
        panel = format_review_panel(MESSAGE, evidence, check_evidence(MESSAGE, evidence))
        for text in ("결제 후 3일", "상품 상태 미개봉", "중복 신고 있음", "일반 환불 검토 조건 충족",
                     "중복 결제 별도 검토", "[cs_policy_manual 1쪽] 2.1", "2.2 중복 결제 문의",
                     "일반 환불 검토 조건", "환불 확정을", "요청합니다."):
            self.assertIn(text, panel)
        self.assertNotIn("2.3 일반 조건 미충족", panel)

    def test_mismatch_hides_record_details(self):
        evidence = Evidence()
        evidence.add_policy(policy_text("환불"))
        evidence.accounts["U1002"] = mcp_server.get_account_status("U1002")
        evidence.payments["P1003"] = mcp_server.get_payment_history("P1003")
        message = "U1002 P1003 환불이 가능한지 알려 주세요."
        panel = format_review_panel(message, evidence, check_evidence(message, evidence))
        self.assertIn("추가 정보 필요", panel)
        self.assertNotIn("별빛 재화", panel)
        self.assertNotIn("결제 후", panel)

    def test_security_case_shows_masked_access_and_policy(self):
        evidence = Evidence()
        evidence.add_policy(policy_text("비정상 접속"))
        evidence.accounts["U1005"] = mcp_server.get_account_status("U1005")
        message = "U1005 해외 로그인 기록이 보여요. 해킹이 걱정돼요."
        self.assertTrue(check_evidence(message, evidence).ready)
        panel = format_review_panel(message, evidence, check_evidence(message, evidence))
        self.assertIn("임시 보호", panel)
        self.assertIn("해외 지역", panel)
        self.assertIn("203.0.113.xxx", panel)
        self.assertIn("1.3 비정상 접속과 계정 보호", panel)

    def test_future_date_is_not_reported_as_eligible(self):
        conditions = mcp_server.refund_check("2026-10-18", False, False)["review_conditions"]
        self.assertIsNone(conditions["within_window"])
        self.assertIsNone(conditions["general_condition_met"])


class PanelIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_graph_with_local_mcp_and_pdf(self):
        async with open_mcp_tools() as tools:
            async def research(message):
                evidence = Evidence()
                policy, system = evidence_tools(message, evidence, tools, search=policy_text)
                await fill_missing_evidence(message, evidence, policy, system, TestLog())
                return evidence

            async def writer(_):
                return "[cs_policy_manual 1쪽] 2.2 중복 결제는 별도 검토가 필요합니다."

            graph = build_graph(analyzer(), research, writer, TestLog())
            cfg = {"configurable": {"thread_id": "panel-local"}}
            result = await graph.ainvoke({"message": MESSAGE}, cfg)
            self.assertIn("__interrupt__", result)
            self.assertIn("중복 신고 있음", result["review_panel"])
            self.assertIn("2.2 중복 결제 문의", result["review_panel"])
            result = await graph.ainvoke(Command(resume="approve"), cfg)
            self.assertEqual(result["status"], "approved_mock")


if __name__ == "__main__":
    unittest.main()
