"""닉네임과 아이템으로 구매 건을 고르는 흐름을 시험한다."""
import unittest

import mcp_server
from player_lookup import date_hint, time_hint, resolve_player_request


async def local_lookup(name, args):
    if name == "match_player_nickname":
        return [mcp_server.match_player_nickname(**args)]
    if name == "list_payments":
        return mcp_server.list_payments(**args)
    raise AssertionError(name)


class PlayerLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_nickname_and_item_find_purchase(self):
        question = "바람궁수인데 바람날개 스킨을 샀어요. 환불할 수 있나요?"
        result = await resolve_player_request(question, question, "refund", local_lookup)
        self.assertIsNone(result.gate)
        self.assertIn("U1004 P1004", result.request)

    async def test_missing_nickname_or_item_asks_in_korean(self):
        result = await resolve_player_request("환불하고 싶어요.", "환불하고 싶어요.", "refund", local_lookup)
        self.assertEqual(result.gate.status, "needs_information")
        self.assertIn("닉네임", result.gate.reply)
        result = await resolve_player_request("바람궁수인데 환불하고 싶어요.",
                                              "바람궁수인데 환불하고 싶어요.", "refund", local_lookup)
        self.assertIn("바람날개 스킨", result.gate.reply)
        self.assertNotIn("P1004", result.gate.reply)

    async def test_followup_and_account(self):
        result = await resolve_player_request("바람날개 스킨이요.", "바람날개 스킨이요.\n관련 직전 문의: 바람궁수 환불",
                                              "refund", local_lookup)
        self.assertIn("U1004 P1004", result.request)
        result = await resolve_player_request("달빛방랑자인데 채팅 제한 사유가 궁금해요.",
                                              "달빛방랑자인데 채팅 제한 사유가 궁금해요.", "account", local_lookup)
        self.assertIn("U1001", result.request)

    async def test_multiple_purchases_require_date(self):
        records = [{"user_id": "U1002", "payment_id": pid, "item_name": "별빛 소환 상자", "paid_at": day}
                   for pid, day in (("P1002", "2026-10-14T19:32:00"),
                                    ("P1010", "2026-10-14T19:34:00"))]

        async def lookup(name, args):
            if name == "match_player_nickname":
                return [{"user_id": "U1002", "nickname": "별빛기사"}]
            return records

        question = "별빛기사인데 별빛 소환 상자를 환불하고 싶어요."
        result = await resolve_player_request(question, question, "refund", lookup)
        self.assertIn("오후 7시 32분", result.gate.reply)
        self.assertIn("오후 7시 34분", result.gate.reply)
        result = await resolve_player_request("오후 7시 34분에 산 거요.", question + "\n오후 7시 34분에 산 거요.",
                                              "refund", lookup)
        self.assertIsNone(result.gate)
        self.assertIn("P1010", result.request)
        self.assertEqual(date_hint("2026-10-15"), (2026, 10, 15))
        self.assertEqual(time_hint("10월 14일 오후 7시 34분"), (19, 34))

    async def test_unknown_or_multiple_nicknames_do_not_guess(self):
        for question in ("유령인데 환불하고 싶어요.", "별빛기사와 바람궁수 환불 문의"):
            result = await resolve_player_request(question, question, "refund", local_lookup)
            self.assertEqual(result.gate.status, "needs_information")

    async def test_login_scopes_records_and_disambiguates_purchases(self):
        records = [mcp_server.payment_record(pid) for pid in ("P1002", "P1005")]

        async def lookup(name, args):
            if name == "match_player_nickname":
                return [mcp_server.match_player_nickname(**args)]
            return records

        question = "상자 결제가 두 번 된 것 같아요."
        result = await resolve_player_request(question, question, "refund", lookup,
                                              session_nickname="별빛기사", require_login=True)
        self.assertEqual(result.gate.status, "needs_information")
        self.assertIn("오후 7시 32분", result.gate.reply)
        self.assertIn("오후 7시 34분", result.gate.reply)
        result = await resolve_player_request("10월 14일 오후 7시 32분에 산 건이에요.",
                                              question + "\n10월 14일 오후 7시 32분에 산 건이에요.", "refund", lookup,
                                              session_nickname="별빛기사", require_login=True)
        self.assertIsNone(result.gate)
        self.assertIn("U1002 P1002", result.request)

    async def test_login_required_and_cross_account_request_blocked(self):
        result = await resolve_player_request("환불하고 싶어요.", "환불하고 싶어요.", "refund",
                                              local_lookup, require_login=True)
        self.assertEqual(result.gate.status, "needs_information")
        self.assertIn("/login", result.gate.reply)
        result = await resolve_player_request("서리마법사 환불을 확인해 주세요.",
                                              "서리마법사 환불을 확인해 주세요.", "refund",
                                              local_lookup, session_nickname="별빛기사", require_login=True)
        self.assertEqual(result.gate.status, "needs_information")
        self.assertIn("/logout", result.gate.reply)


if __name__ == "__main__":
    unittest.main()
