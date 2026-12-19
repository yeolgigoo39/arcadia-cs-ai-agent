"""모델 호출 없이 가상 플레이어와 구매 예시를 보여준다."""
import mcp_server


def format_demo_cases():
    lines = ["=== 시연용 가상 계정 ===", "계정 선택  /login 닉네임", "로그아웃  /logout",
             "대화 초기화  /reset", "계정별 구매 정보는 로그인한 뒤 본인 문의에서만 조회됩니다.", ""]
    lines.extend("  " + name for name in mcp_server.NICKNAMES.values())
    lines.extend(["", "예시  /login 별빛기사", "예시  10월 14일 오후 7시 32분에 산 상자가 두 번 결제된 것 같아요. 너무 화나요.",
                  "예시  /login 서리마법사", "예시  마법석을 실수로 써버렸어요. 너무 속상한데 환불이 안 되나요?",
                  "예시  /login 은하수호자", "예시  제가 접속하지 않은 해외 로그인 기록이 보여요. 계정이 도용된 것 같아 불안합니다."])
    return "\n".join(lines)
