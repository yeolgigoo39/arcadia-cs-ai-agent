"""시연 콘솔과 상세 기록의 분리를 시험한다."""
from contextlib import redirect_stdout
from io import StringIO
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from project import Log
from console_logging import configure_library_logging
from review_panel import display_width, format_console_panel, format_console_reply, friendly_text, wrap_console_line


PANEL = """===== 아르카디아 정책 판단 근거 =====
자료 검토  필요한 근거 확인
계정 U1002  상태 정상
  아이템 사용 여부 미사용
정책 원문과 출처
  [cs_policy_manual 1쪽] 2.1 일반 환불 검토: 7일 이내인 경우 검토합니다.
====================================

안내문 초안
**조회 결과**
* **계정**: `U1002`입니다.
"""


class ConsoleTests(unittest.TestCase):
    def test_library_info_is_quiet_and_warnings_remain_enabled(self):
        configure_library_logging()
        for name in ("httpx", "google_genai.models", "mcp.server.lowlevel.server"):
            logger = logging.getLogger(name)
            self.assertFalse(logger.isEnabledFor(logging.INFO))
            self.assertTrue(logger.isEnabledFor(logging.WARNING))

    def test_markdown_and_policy_are_readable(self):
        result = format_console_panel(PANEL, 60)
        self.assertIn("[관련 정책]", result)
        self.assertIn("2.1 일반 환불 검토  [아르카디아 운영정책 1쪽]", result)
        self.assertIn("[안내문 초안]", result)
        self.assertNotIn("**", result)
        self.assertNotIn("`", result)
        self.assertTrue(all(display_width(line) <= 60 for line in result.splitlines()))

    def test_korean_wrapping(self):
        result = wrap_console_line("한글 문장이 길어집니다. " * 10, 32, "  - ", "    ")
        self.assertTrue(all(display_width(line) <= 32 for line in result.splitlines()))
        self.assertEqual(format_console_reply("## 제목\n* `내용`", 40), "제목\n  - 내용")

    def test_internal_fields_are_not_displayed(self):
        text = friendly_text("U1002 P1002 아이템 미사용(used: false), duplicate_reported: true [cs_policy_manual 1쪽]")
        for raw in ("U1002", "P1002", "used", "duplicate_reported", "true", "false", "cs_policy_manual"):
            self.assertNotIn(raw, text)
        self.assertIn("중복 신고 있음", text)

    def test_default_console_keeps_json_in_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            output = StringIO()
            with redirect_stdout(output):
                log = Log(path)
                log.emit("tool_end", name="search_policy", result="긴 결과")
                log.emit("review_panel", text=PANEL)
                log.emit("direct_reply", text="**확인 중입니다**\n* 안내 내용")
                log.emit("finish", status="approved_mock", reply="초안")
            self.assertNotIn('"event"', output.getvalue())
            self.assertNotIn("긴 결과", output.getvalue())
            self.assertNotIn("**", output.getvalue())
            self.assertIn("[안내]", output.getvalue())
            self.assertIn("안내문 승인 모사 완료", output.getvalue())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8").splitlines()[0])["result"], "긴 결과")

    def test_verbose_outputs_json(self):
        output = StringIO()
        with redirect_stdout(output):
            Log(verbose=True).emit("tool_end", name="search_policy", result="결과")
        self.assertEqual(json.loads(output.getvalue())["event"], "tool_end")


if __name__ == "__main__":
    unittest.main()
