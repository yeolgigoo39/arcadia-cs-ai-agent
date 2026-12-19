"""별도 MCP 서버에 연결해 가상 계정·결제 조회와 검토 요청을 확인한다."""
import asyncio
import json

import mcp_server
from project import open_mcp_tools


def unpack(result):
    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        return json.loads(result)
    for block in result:
        if isinstance(block, dict) and block.get("type") == "text":
            return json.loads(block["text"])
    raise ValueError("MCP 도구 결과 형식을 확인하세요.")


async def main():
    mcp_server.set_demo_duplicate_override(None)
    async with open_mcp_tools() as available:
        tools = {t.name: t for t in available}
        assert set(tools) == {
            "get_account_status", "get_payment_history", "list_payments", "request_refund", "match_player_nickname"
        }
        named = unpack(await tools["match_player_nickname"].ainvoke({"question": "바람궁수인데 스킨을 샀어요."}))
        assert named == {"user_id": "U1004", "nickname": "바람궁수"}
        account = unpack(await tools["get_account_status"].ainvoke({"user_id": "U1001"}))
        assert account["status"] == "채팅 제한"
        secure = unpack(await tools["get_account_status"].ainvoke({"user_id": "U1005"}))
        assert secure["status"] == "임시 보호"
        assert secure["abnormal_access"]["ip_masked"] == "203.0.113.xxx"
        payment = unpack(await tools["get_payment_history"].ainvoke({"payment_id": "P1002"}))
        assert payment["days_since_payment"] == 3
        assert payment["usage_status"] == "미개봉"
        assert payment["assessment"] == "중복 결제 별도 검토"
        assert payment["review_conditions"] == {
            "window_days": 7, "within_window": True, "item_unused": True,
            "general_condition_met": True
        }
        missing = unpack(await tools["get_payment_history"].ainvoke({"payment_id": "P9999"}))
        assert "error" in missing
        listed = await tools["list_payments"].ainvoke({"user_id": "U1002"})
        assert "P1002" in str(listed) and "P1005" in str(listed)
        assert mcp_server.payment_record("P1002")["item"] == mcp_server.payment_record("P1002")["item_name"]
        assert mcp_server.payment_record("P1005")["item"] == "별빛 소환 상자"
        assert mcp_server.payment_record("P1003")["usage_status"] == "사용 완료"
        assert mcp_server.payment_record("P1004")["usage_status"] == "미장착"
        mcp_server.set_demo_duplicate_override(False)
        assert mcp_server.payment_record("P1002")["assessment"] == "일반 환불 검토 조건 충족"
        assert mcp_server.payment_record("P1005")["duplicate_reported"] is False
        mcp_server.set_demo_duplicate_override(None)
        assert mcp_server.payment_record("P1002")["assessment"] == "중복 결제 별도 검토"
        rejected = unpack(await tools["request_refund"].ainvoke({
            "payment_id": "P1003", "reason": "가상 요청"
        }))
        assert rejected["accepted"] is False
        empty_reason = unpack(await tools["request_refund"].ainvoke({
            "payment_id": "P1002", "reason": " "
        }))
        assert empty_reason["accepted"] is False
        pending = unpack(await tools["request_refund"].ainvoke({
            "payment_id": "P1002", "reason": "가상 중복 결제 문의"
        }))
        assert pending["accepted"] is True and pending["status"] == "검토 대기(가상)"
    print("MCP 가상 기록 조회와 요청 모사 확인 완료")

    # 날짜와 사용 여부의 경계는 서버 규칙 함수를 직접 시험한다.
    from mcp_server import refund_check
    cases = [
        ("2026-10-10", False, False, "일반 환불 검토 조건 충족"),
        ("2026-10-09", False, False, "일반 환불 검토 조건 미충족"),
        ("2026-10-18", False, False, "기록 확인 필요"),
        ("2026-10-16", True, False, "일반 환불 검토 조건 미충족"),
        ("2026-10-14", False, True, "중복 결제 별도 검토"),
    ]
    for paid_at, used, duplicate, expected in cases:
        assert refund_check(paid_at, used, duplicate)["assessment"] == expected
    print(f"서버 규칙 경계값 {len(cases)}건 확인 완료")


if __name__ == "__main__":
    asyncio.run(main())

