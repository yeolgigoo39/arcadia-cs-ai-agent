# 아르카디아 온라인 인지감성 멀티 에이전트

게임 고객지원 문의에 가상 운영정책과 계정 및 결제 기록을 연결하는 프로젝트다.

## 1. 시스템 구성

설정, 서버, 검색, 통합 모듈의 역할을 정리했다.

| 파일 | 역할 |
|---|---|
| `config.py` | 역할, 정책 경로, 감정별 응대 지침, 예문 |
| `mcp_server.py` | 가상 계정 및 결제 기록, 검토 조건 계산 |
| `rag_tools.py` | 정책 PDF 조항 분할, 임베딩 검색, 출처 |
| `evidence.py` | 정책·시스템 근거, 식별자 일치와 응답 출처 검증 |
| `review_panel.py` | 실제 조회값과 정책 원문을 콘솔에 표시 |
| `chat_session.py` | 연속 질문의 직전 맥락과 식별자 처리 |
| `player_lookup.py` | 닉네임과 아이템으로 구매 건을 찾고 여러 건이면 추가 질문 |
| `project.py` | 분석, 병렬 문서·시스템 조사, 작성, 승인과 이관 |
| `data/cs_policy_manual.pdf` | 가상 게임 운영 및 환불 정책 |
| `data/cs_policy_manual.md` | 정책 편집 원본. 빌드 스크립트가 이 파일에서 PDF를 생성 |
| `test_graph.py` | 모의 응답을 이용한 그래프 경로 확인 |
| `test_evidence.py` | 근거 누락, 식별자 불일치와 승인 선택 시험 |
| `test_review_panel.py` | 정책 근거 표시와 로컬 MCP 연동 시험 |
| `test_console_output.py` | 시연 화면과 상세 로그 출력 시험 |
| `test_chat_session.py` | 직접 입력과 연속 질문 시험 |
| `test_player_lookup.py` | 닉네임, 아이템과 구매일 확인 시험 |
| `test_server.py` | MCP 조회와 가상 요청 확인 |
| `AI와_수정하기.md` | AI 활용 및 구현 기록과 검토 항목 |
| `구조도.md` | 코드와 그래프의 대응 |

감정과 불확실성으로 응대 지침을 선택한다. 정책과 시스템 조회 결과는 작성 단계에 별도로 전달한다. 분노가 확실히 분류됐는데 첫 문장에 공감이 없으면 짧은 인정 문장을 보완하며, 로그에 모델 원문·최종 초안·보완 여부를 기록한다. 감정 문구는 정책 조건과 조회 사실을 바꾸지 않는다.

## 2. 실행 준비

Python 3.12 환경에서 이 폴더를 열고 실행한다.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Google Cloud Gemini 플랫폼 연결은 로컬 `.env`의 `GOOGLE_GENAI_USE_VERTEXAI=true`로 선택한다. 기존 키는 `GEMINI_API_KEY`에 둔다. 프로젝트를 지정하는 연결에서는 `GOOGLE_CLOUD_PROJECT`와 `GOOGLE_CLOUD_LOCATION`을 함께 입력한다. 프로젝트 ID 없이 사용하는 Express 방식에서는 해당 항목을 비워 둔다.

생성 모델은 `GEMINI_MODEL`, 검색 임베딩 모델은 `GEMINI_EMBED_MODEL`로 선택한다. 키와 실제 개인정보는 제출 파일에 포함하지 않는다.

## 3. 먼저 키 없이 확인

```powershell
python test_server.py
python test_graph.py
python test_evidence.py
python test_review_panel.py
python test_console_output.py
python test_chat_session.py
python test_player_lookup.py
```

서버 시험은 실제 MCP 연결과 가상 데이터를 사용한다. 그래프 시험은 정해진 모의 분석 및 작성 응답을 사용한다.

## 4. 실제 모델과 대화

```powershell
python project.py
```

`질문 >`에 원하는 문의를 입력한다. 질문 전체를 따옴표로 감쌀 필요는 없다. 개별 문의에는 로그인한 게임 닉네임을, 환불 문의에는 구매한 아이템 이름을 알려 준다. 같은 날 같은 아이템을 여러 번 구매한 기록이 있으면 구매 시각을 확인한다. 일반 정책과 절차는 닉네임 없이 질문한다. 최근 질문과 답변 최대 3턴을 후속 맥락으로 전달하며, 참조 여부는 모델이 판단한다. `/reset`은 맥락을 초기화하고 `/exit`는 종료한다. 질문마다 모델 호출 비용과 응답 시간이 발생할 수 있다.

시연용 가상 계정 이름은 대화 중 `/samples` 또는 `python project.py --samples`로 확인한다. 이 명령은 계정 이름만 표시하고 계정별 기록은 공개하지 않는다. 개별 계정 조회 전에는 `/login 닉네임`으로 시연 계정을 선택해야 한다. 일반 정책 질문에는 로그인이 필요 없다. 가상 시스템의 정보는 `mcp_server.py`의 `USERS`, `NICKNAMES`, `PAYMENTS`에 있다. 내부 번호를 입력할 필요는 없다.

닉네임 조회는 교육용 가상 데이터에 한정된다. 이 프로토타입은 실제 이용자 신원을 확인하거나 환불을 실행하지 않는다. 동일한 아이템을 같은 날 여러 번 구매한 경우 구매 시각을 추가로 확인한다.

| 닉네임 | 구매 항목 | 시연 내용 |
|---|---|---|
| 달빛방랑자 | 없음 | 채팅 제한과 소명 절차 |
| 별빛기사 | 별빛 소환 상자 2건 | 같은 날 2분 간격으로 구매한 기록을 시각으로 구분한다. 한 건에 중복 신고가 있어 별도 검토한다. |
| 서리마법사 | 서리 마법석 | 사용 완료, 일반 환불 조건 미충족 |
| 바람궁수 | 바람날개 스킨 | 미장착, 일반 환불 검토 조건 충족 |
| 은하수호자 | 없음 | 해외 접속 기록, 임시 보호 및 계정 소명 안내 |

대화 예시

```text
질문 > /login 달빛방랑자
질문 > 채팅이 막혔어요. 왜 제한됐고 어떻게 소명하나요?
질문 > 채팅 제한 소명으론 어떻게 가면 돼?
질문 > 고객지원은 또 다른 부서야?
```

운영정책에는 소명 항목과 제출 자료가 나와 있다. 실제 화면의 메뉴 경로나 고객지원의 조직 구조는 문서에 명시되어 있지 않다. 모르는 내용을 안내하지 않도록 응답 지침을 적용한다. 명확한 자해 위험 표현이 감지되면 일반 정책 안내를 멈추고 안전 확인 안내를 한다. 감지와 맥락 판단은 모델에 의존하므로 모든 표현을 판별하지는 못한다.

정해진 사례 또는 직접 작성한 질문을 한 번만 실행할 수도 있다.

```powershell
python project.py --login 바람궁수 --message "방금 산 바람날개 스킨 환불돼요?"
python project.py --case anxious --login 바람궁수
python project.py --case angry_duplicate --login 별빛기사
python project.py --case sad_used --login 서리마법사
python project.py --case security --login 은하수호자
python project.py --case uncertain_emotion --login 은하수호자
python project.py --case satisfied --login 달빛방랑자
python project.py --case appeal --login 달빛방랑자
python project.py --case used --login 서리마법사
python project.py --case missing
python project.py --case handoff --login 별빛기사
python project.py --message "채팅 제한 사유와 소명 절차를 알려 주세요." --login 달빛방랑자
```

기본 승인값은 `approve`다. `--decision reject`로 거절 모사를, `--decision pause`로 중단 상태를 확인할 수 있다. 중단 상태는 프로세스 종료 시 사라진다. 모델 호출과 임베딩에는 비용이 발생할 수 있다.

개인 계정에 대한 단회 문의는 `--login 닉네임`을 함께 지정한다. 대화형 실행에서는 `/login 닉네임`으로 선택하고 `/logout`으로 로그아웃한다. 계정 선택이 바뀌면 이전 대화는 초기화된다. 이 시연용 선택은 비밀번호나 본인 확인을 요구하지 않으므로 실제 인증 기능이 아니다. 실서비스에서는 인증된 계정 세션에만 MCP 조회를 연결해야 한다.

`--decision interactive`는 작성한 안내문을 보여주고 승인, 거절, 중단을 직접 선택하게 한다. 승인과 거절은 안내문 검토 모사에만 적용된다.

기본 실행은 감정, 정책 근거, 안내문과 검토 상태를 읽기 쉬운 형태로 출력한다. 전체 도구 호출은 `results/`의 JSONL에 저장된다. 콘솔에도 원본 JSON을 보려면 `--verbose`를 추가한다.

HTTP 요청 성공, 모델의 AFC 진행 등 외부 라이브러리 정보 로그는 기본 콘솔에서 줄였다. 경고와 오류는 계속 표시된다.

실행 후 정책 판단 근거 화면에 조회된 계정·결제 조건, 서버 검토 결과와 관련 정책 원문 및 출처가 표시된다. 식별자가 불일치하거나 근거가 부족하면 상세 기록을 표시하지 않고 추가 확인 또는 검토 보류를 안내한다.

같은 문의에 감정 표현만 추가해 비교한다. 시스템 정보 변경 데모에서는 대화 중 `/demo duplicate off`로 별빛기사 구매 기록의 중복 신고 표시를 바꾸고 같은 문의를 다시 실행한다. 비교 후 `/demo duplicate reset`으로 기본값에 복원한다.

대화형 실행에서는 `/login 별빛기사` 후 `/demo duplicate off`로 가상 중복 신고 표시를 바꾸고, 같은 흐름에서 해당 상품의 10월 14일 오후 7시 32분 구매 건을 다시 확인한다. `/demo duplicate reset`으로 기본 표시를 복원한다. 변경과 복원은 `results/demo_controls.jsonl`에 남고, 조회 도구는 다음 호출부터 변경된 기록을 읽는다. 대화 시작 시 이전 실행의 변경 파일을 지우며 `/exit`이나 입력 종료 시에도 기본값으로 복원한다. 실제 서버 기록은 수정하지 않는다.

같은 상품을 여러 번 구매한 가상 사례는 별빛 소환 상자 두 건이다. 두 기록은 10월 14일 오후 7시 32분과 7시 34분으로, 시각이 모호한 질문에는 구매 시각을 선택하도록 안내한다. 한 건은 중복 신고가 있고 다른 건은 없으므로 확인한 구매 시각에 따라 판단이 달라진다. 구매 상태는 상품에 맞춰 상자 `미개봉`, 마법석 `사용 완료`, 스킨 `미장착`으로 표시한다. 검토 계산용 `used` 값은 서버 내부의 간단한 조건 필드다.

해외 접속 기록 시나리오는 은하수호자의 가상 계정에 임시 보호 상태와 마스킹한 예시 접속 주소를 연결한다. 실제 IP 주소가 아니며, 접속 기록만으로 계정 도용을 확정하지 않는다.

중복 신고가 있는 구매 건과 정보가 부족한 문의는 아래와 같이 시연한다.

```powershell
python project.py --login 별빛기사 --message "별빛 소환 상자 환불을 문의하고 싶어요."
python project.py --case missing
```

## 5. 로그 읽기와 실행 범위

실행 기록은 `results/`의 JSONL 파일에 저장된다. `analysis`, `tool_start`, `tool_end`, `review_panel`, `write`, `approval`, `finish` 이벤트를 확인한다. 문서 담당의 검색과 시스템 담당의 MCP 조회가 실제 호출됐는지 도구 이벤트에서 확인한다.

## 6. 기능 경계

- 정책과 계정 및 결제 데이터는 교육용 가상 자료다.
- 안내문 승인은 환불이나 채팅 제한 해제를 처리하지 않는다.
- 외부 분쟁 이관은 담당자 검토 상태를 표시하는 모사다.
- `request_refund`는 서버 직접 시험용이며 조사 담당에게 제공하지 않는다.
- 감정 추정과 응답 품질은 실제 사례에서 확인해야 한다.
- 소스코드: [GitHub 저장소](https://github.com/yeolgigoo39/arcadia-cs-ai-agent)
- 데모 영상: [YouTube 시연](https://youtu.be/a7utOl-dFSc)

## 7. 구현 절차

1. `config.py`에서 역할, 정책, 응대 지침을 정한다.
2. 가상 서버 기록과 검토 조건을 바꾼다.
3. 정책 PDF를 조항 번호에 맞춰 작성한다.
4. 그래프와 시험 파일의 도구 이름을 맞춘다.
5. 실제 실행 결과로 보고서와 데모 영상을 정리한다.

