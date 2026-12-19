"""대화 맥락, 문의 분기와 가상 데이터 표시를 모델 호출 없이 시험한다."""
from contextlib import asynccontextmanager, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from langgraph.types import Command
import project
import mcp_server
from chat_session import ChatContext, resolve_request
from demo_cases import format_demo_cases
from evidence import Evidence, check_identifiers
from test_graph import TestLog, analyzer


class ChatContextTests(unittest.TestCase):
    def test_policy_followup_does_not_reuse_identifiers(self):
        context = ChatContext()
        context.remember("U1001 채팅 제한 사유와 소명 절차를 알려 주세요.", "고객지원에 제출합니다.", "approved_mock")
        request = resolve_request("채팅 제한 소명으론 어떻게 가면 돼?", context.history(), "policy", True)
        self.assertIn("소명 절차", request)
        self.assertNotIn("U1001", request)
        self.assertIsNone(check_identifiers(request, "policy"))

    def test_identifier_reply_and_correction(self):
        context = ChatContext()
        context.remember("U1002 P1003 결제 환불이 가능한가요?", "두 식별자를 확인해 주세요.", "needs_information")
        request = resolve_request("P1002입니다.", context.history(), "refund", True)
        self.assertIn("U1002", request)
        self.assertIn("P1002", request)
        self.assertNotIn("P1003", request)

    def test_nickname_survives_item_followup(self):
        context = ChatContext()
        context.remember("바람날개 스킨이요.", "구매일을 알려 주세요.", "needs_information",
                         "바람날개 스킨이요.\n관련 직전 문의: 바람궁수인데 환불하고 싶어요.")
        request = resolve_request("10월 16일이요.", context.history(), "refund", True)
        self.assertIn("바람궁수", request)
        self.assertIn("바람날개 스킨", request)

    def test_new_topic_and_reset(self):
        context = ChatContext()
        for i in range(5):
            context.remember(str(i), "답변", "approved_mock")
        self.assertEqual(len(context.history()), 3)
        self.assertEqual(resolve_request("U1003 상태를 알려 주세요.", context.history(), "account", False),
                         "U1003 상태를 알려 주세요.")
        context.reset()
        self.assertEqual(context.history(), [])
        context.select_player("별빛기사")
        context.remember("상자 환불", "결과", "needs_information")
        context.select_player("서리마법사")
        self.assertEqual(context.history(), [])
        context.reset()
        self.assertEqual(context.player_nickname, "서리마법사")
        context.logout()
        self.assertIsNone(context.player_nickname)


    def test_samples_are_virtual_and_current(self):
        samples = format_demo_cases()
        for identifier in ("달빛방랑자", "별빛기사", "서리마법사", "바람궁수", "은하수호자", "/login"):
            self.assertIn(identifier, samples)
        self.assertNotIn("U1002", samples)
        self.assertNotIn("별빛 소환 상자", samples)
        self.assertNotIn("203.0.113", samples)

    def test_individual_questions_need_specific_identifiers(self):
        self.assertIsNone(check_identifiers("채팅 제한 소명은 어떻게 하나요?", "policy"))
        self.assertEqual(check_identifiers("내 계정은 왜 제한됐나요?", "account").status, "needs_information")
        self.assertEqual(check_identifiers("환불이 가능한가요?", "refund").status, "needs_information")
        self.assertEqual(check_identifiers("결제 내역을 알려 주세요.", "payment").status, "needs_information")


class DemoOverrideLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_clears_demo_override_at_start_and_exit(self):
        async def fake_session(_args):
            self.assertFalse(mcp_server.DEMO_OVERRIDES.exists())
            mcp_server.set_demo_duplicate_override(True)
            self.assertTrue(mcp_server.DEMO_OVERRIDES.exists())

        mcp_server.set_demo_duplicate_override(True)
        try:
            with patch.object(project, "_run_chat_session", fake_session):
                await project.run_chat(SimpleNamespace(verbose=False, decision="approve"))
            self.assertFalse(mcp_server.DEMO_OVERRIDES.exists())
        finally:
            mcp_server.set_demo_duplicate_override(None)


class ChatGraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_search_retries_for_missing_article(self):
        evidence = Evidence()
        calls = []

        class PolicyTool:
            async def ainvoke(self, args, config=None):
                calls.append(args["query"])
                if len(calls) == 1:
                    evidence.add_policy("[cs_policy_manual 1쪽] 1.1 채팅 제한 기준: 기준입니다.")
                else:
                    evidence.add_policy("[cs_policy_manual 1쪽] 1.2 채팅 제한 소명: 고객지원에 제출합니다.")

        result = await project.research_policy_only("채팅 제한 소명 절차", evidence, PolicyTool(), TestLog())
        self.assertIs(result, evidence)
        self.assertEqual(len(calls), 2)
        self.assertIn("1.2", calls[1])

    async def test_policy_followup_searches_without_account(self):
        calls = []

        async def research(message):
            calls.append(message)
            evidence = Evidence()
            evidence.add_policy("[cs_policy_manual 1쪽] 1.2 채팅 제한 소명: 고객지원에 제출합니다.")
            return evidence

        async def writer(prompt):
            self.assertIn("직전 대화 참고", prompt)
            return "고객지원의 채팅 제한 소명 항목에 제출하세요. [cs_policy_manual 1쪽] 1.2"

        history = [{"question": "U1001 소명 절차를 알려 주세요.", "reply": "고객지원에 제출하세요.",
                    "status": "approved_mock", "request": "U1001 소명 절차를 알려 주세요."}]
        graph = project.build_graph(analyzer(intent="policy", use_context=True), research, writer, TestLog())
        cfg = {"configurable": {"thread_id": "policy"}}
        out = await graph.ainvoke({"message": "채팅 제한 소명으론 어떻게 가면 돼?", "history": history}, cfg)
        self.assertIn("__interrupt__", out)
        self.assertNotIn("U1001", calls[0])
        out = await graph.ainvoke(Command(resume="approve"), cfg)
        self.assertEqual(out["status"], "approved_mock")

    async def test_support_and_unclear_do_not_search(self):
        async def forbidden(_):
            raise AssertionError("이 분기에서는 조사하거나 작성하지 않습니다.")

        for intent, safety, expected in (("unclear", False, "needs_information"),
                                         ("outside", False, "out_of_scope"),
                                         ("unclear", True, "support_check")):
            graph = project.build_graph(analyzer(emotion="분노", intent=intent, safety_concern=safety),
                                        forbidden, forbidden, TestLog())
            out = await graph.ainvoke({"message": "결제가 안 돼서 힘들어요."},
                                      {"configurable": {"thread_id": expected}})
            self.assertEqual(out["status"], expected)
            self.assertTrue(out["reply"])

    async def test_chat_reuses_runtime_and_keeps_recent_answers(self):
        histories, connections = [], []

        @asynccontextmanager
        async def runtime(log):
            connections.append(True)
            log.emit("mcp_connected", tools=["get_account_status"])
            yield object()

        async def turn(graph, log, run_id, message, decision, history,
                       player_nickname=None, require_login=False):
            histories.append((history, player_nickname, require_login))
            log.emit("finish", status="approved_mock", reply="시험 답변", request=message)
            return "approved_mock"

        with TemporaryDirectory() as folder, patch.object(project.config, "ROOT", Path(folder)), \
             patch.object(project, "create_runtime", runtime), patch.object(project, "run_turn", turn), \
             patch("builtins.input", side_effect=["첫 질문", "/samples", "후속 질문", "/reset", "새 질문", "/exit"]), \
             redirect_stdout(StringIO()):
            await project.run_chat(SimpleNamespace(verbose=False, decision="approve"))
            self.assertEqual(len(connections), 1)
            self.assertEqual(histories[0], ([], None, True))
            self.assertEqual(histories[1][0][0]["reply"], "시험 답변")
            self.assertEqual(histories[2][0], [])
            self.assertEqual(len(list((Path(folder) / "results").glob("*.jsonl"))), 3)

    async def test_chat_login_and_logout_scope_session(self):
        selected = []

        async def login(nickname):
            return nickname if nickname == "별빛기사" else None

        @asynccontextmanager
        async def runtime(log):
            log.emit("mcp_connected", tools=["get_account_status"])
            yield object()

        async def turn(graph, log, run_id, message, decision, history,
                       player_nickname=None, require_login=False):
            selected.append((player_nickname, require_login))
            log.emit("finish", status="approved_mock", reply="확인했습니다.", request=message)
            return "approved_mock"

        with TemporaryDirectory() as folder, patch.object(project.config, "ROOT", Path(folder)), \
             patch.object(project, "resolve_demo_login", login), patch.object(project, "create_runtime", runtime), \
             patch.object(project, "run_turn", turn), \
             patch("builtins.input", side_effect=["/login 별빛기사", "상자 결제를 확인해 주세요.",
                                                   "/logout", "환불이 궁금해요.", "/exit"]), \
             redirect_stdout(StringIO()):
            await project.run_chat(SimpleNamespace(verbose=False, decision="approve"))
        self.assertEqual(selected, [("별빛기사", True), (None, True)])


if __name__ == "__main__":
    unittest.main()
