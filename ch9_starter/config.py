"""아르카디아 온라인 가상 고객지원 설정."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
SERVICE = "아르카디아 온라인 고객지원 센터"
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
USE_VERTEX_AI = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "true").strip().lower() == "true"


def google_model_options():
    """생성 모델과 임베딩 모델에 같은 연결 설정을 전달한다."""
    options = {"vertexai": USE_VERTEX_AI}
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if key:
        options["google_api_key"] = key
    project = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
    if USE_VERTEX_AI and project:
        options["project"] = project
        options["location"] = os.getenv("GOOGLE_CLOUD_LOCATION", "global").strip() or "global"
    return options
DOC_FILE = ROOT / "data" / "cs_policy_manual.pdf"
TOP_K = 3

POLICY_ROLE = "게임 운영 및 결제 정책 문서 담당"
SYSTEM_ROLE = "가상 계정 및 결제 기록 조회 담당"
POLICY_WHEN = "소명 또는 환불 안내에 정책 근거가 필요할 때"
SYSTEM_WHEN = "선택된 가상 계정이나 결제 기록을 조회할 때"
HANDOFF_RULE = "소비자원 신고, 분쟁조정, 소송, 변호사 등 외부 분쟁 절차를 명시적으로 언급하면 담당자 검토로 이관"
EMOTIONS = ["분노", "불안", "슬픔", "만족", "중립"]
STYLE_RULES = {
    "분노": "응답은 ‘많이 불편하고 답답하셨겠습니다.’처럼 짧은 공감 한 문장으로 시작한다. 공감 문장에는 결제 사실·책임·환불 여부를 섞거나 과장된 표현을 쓰지 않는다. 다음 문장부터 확인된 사실과 필요한 절차를 차분히 안내한다. 공감 표현은 사실이나 환불 자격을 바꾸지 않는다.",
    "불안": "걱정되는 상황을 짧게 인정하고 확인된 내용과 다음 절차를 설명한다.",
    "슬픔": "표현된 속상함을 인정하고 가능한 절차를 안내한다.",
    "만족": "감사 표현에 간결하게 응답한다.",
    "중립": "감정을 단정하지 않고 사실과 절차를 간결하게 안내한다.",
}
UNCERTAIN_STYLE = "감정을 단정하지 않고 확인된 사실 중심으로 안내한다."
ANGER_ACKNOWLEDGMENT = "많이 불편하고 답답하셨겠습니다. 확인된 사실과 필요한 절차를 안내해 드리겠습니다."
WRITER_RULES = [
    "확인된 조회 결과와 검색된 조항만 사용하고 출처와 조항 번호를 표시한다.",
    "고객에게는 닉네임과 구매 상품 이름으로 안내한다. 내부 계정·결제번호, 영문 필드명과 true·false 값은 쓰지 않는다.",
    "이미 찾은 구매 건은 아이템과 결제일로 지칭한다. 고객에게 내부 번호를 다시 요구하지 않는다.",
    "안내문은 결론, 핵심 사실, 관련 조항의 짧은 뜻, 이용자가 할 일을 간결하게 안내한다. 정책 문장을 그대로 복사하거나 조항 전문을 답변에 붙이지 않는다.",
    "신고 표시는 중복 청구 확정을 뜻하지 않는다. 조회된 날짜와 사용 여부를 자연스러운 한국어로 설명한다.",
    "상품별 상태가 있으면 그대로 설명한다. 상자는 개봉 여부, 스킨은 장착 여부, 소모 아이템은 사용 여부 등 조회된 상품 상태를 우선하고 영문 필드명을 답변에 쓰지 않는다.",
    "가상 계정, 구매 내역, 정보 부족은 내부 번호를 묻지 말고 화면에 안내된 로그인이나 상품 확인 절차로 연결한다.",
    "정책 출처를 찾지 못했으면 모호한 ‘잠시 후 다시 문의’만 남기지 않는다. 고객지원에서 담당자 확인을 요청하도록 안내하고 접수가 실제로 이루어졌다고 말하지 않는다.",
    "환불, 제한 해제, 지급이 완료되었다고 말하지 않는다.",
    "실제로 접수하거나 발송하지 않았다면 진행 또는 후속 안내를 약속하지 않고 사용자가 할 수 있는 절차를 안내한다.",
    "가상 정책의 조건은 감정에 따라 변경하지 않는다.",
    "감정이 분노로 분류되면 첫 문장을 짧은 공감 한 문장으로 쓴다. ‘많이 불편하고 답답하셨겠습니다.’ 정도로 직접 인정하고, 결제 사실·책임·환불 여부는 이 문장에 섞지 않는다. ‘깊이 공감’ 같은 과장 표현이나 긴 감정 추측은 쓰지 않는다. 절차 안내만으로 공감 표현을 대신하지 않는다.",
    "현재 질문의 핵심에 먼저 답하고 직접 관련된 조항만 안내한다. 요청하지 않은 외부 분쟁 이관 등은 덧붙이지 않는다.",
    "고객에게 가상 기준일 표현을 그대로 쓰지 않는다. 필요하면 조회일을 자연스러운 날짜로 안내한다.",
    "조직 관계나 접수 화면 경로를 질문받았는데 문서에 없으면 확인할 수 없다고 밝힌다. 고객지원 접수 창구와 별도 부서 여부를 구분한다.",
    "교육용 가상 정책임을 고려하고 실제 법률 판단을 단정하지 않는다.",
]
GRAPH_LIMIT = 20
AGENT_LIMIT = 12


def validate_settings():
    if not EMOTIONS or len(set(EMOTIONS)) != len(EMOTIONS):
        raise ValueError("감정 목록은 비어 있거나 중복될 수 없습니다.")
    if set(EMOTIONS) != set(STYLE_RULES):
        raise ValueError("감정 목록과 응대 지침을 일치시키세요.")
    if any(not isinstance(value, str) or not value.strip() for value in STYLE_RULES.values()):
        raise ValueError("모든 감정에 응대 지침이 필요합니다.")


validate_settings()
CASES = {
    "anxious": "방금 산 바람날개 스킨 환불돼요? 이 상황이 불안해요.",
    "appeal": "채팅이 막혔어요. 왜 제한됐고 어떻게 소명하나요?",
    "used": "마법석을 실수로 써버렸어요. 너무 속상한데 환불이 안 되나요?",
    "missing": "결제 환불을 문의하고 싶어요.",
    "handoff": "별빛기사인데 별빛 소환 상자 문제로 소비자원에 신고하고 변호사와 상의하겠습니다.",
    "angry_duplicate": "10월 14일 오후 7시 32분에 산 별빛 소환 상자가 두 번 결제된 것 같아요. 너무 화나고 억울합니다.",
    "sad_used": "서리 마법석을 실수로 써버렸어요. 너무 속상한데 환불도 안 될까요?",
    "uncertain_emotion": "계정 상태가 걱정돼요. 제가 화가 난 건지 놀란 건지 잘 모르겠고 어떻게 해야 할지 모르겠어요.",
    "security": "제가 접속하지 않은 해외 로그인 기록이 보여요. 계정이 도용된 것 같아 불안합니다.",
    "satisfied": "계정 제한 소명 방법을 확인하니 이제 조금 안심이 돼요. 자세히 설명해 줘서 정말 고맙습니다.",
}

