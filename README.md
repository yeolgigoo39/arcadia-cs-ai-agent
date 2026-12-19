# 아르카디아 온라인 고객지원 인지감성 에이전트

LangGraph, RAG, MCP를 연결해 가상 게임 고객지원 문의를 처리하는 기말 프로젝트입니다. 정책 문서에서 근거를 찾고, 가상 계정·구매 기록을 조회하며, 감정을 응대 방식에 반영합니다. 승인과 이관은 시연용 모사이며 실제 환불이나 계정 변경은 실행하지 않습니다.

## 주요 기능

- **RAG 정책 검색:** 운영정책 PDF에서 관련 조항과 출처를 찾습니다.
- **MCP 시스템 조회:** 로그인한 가상 닉네임의 계정과 구매 기록을 확인합니다.
- **감정 반영:** 분노·불안·슬픔·만족·중립을 응대 문체에 반영하되 정책 판단은 바꾸지 않습니다.
- **근거 검토:** 정책 출처, 계정·구매 정보, 필수 조항이 맞는지 확인하고 부족하면 보류합니다.
- **승인·이관 모사:** 사람이 초안을 검토하는 과정과 담당자 확인 상태를 시연합니다.

아르카디아, 정책, 닉네임, 계정, 결제 및 접속 기록은 모두 교육용 가상 자료입니다. 로그인 선택은 실제 본인 인증이 아닙니다. 다른 게임에 적용하려면 해당 게임의 정책·인증·시스템 API에 맞게 수정해야 합니다.

## 실행

Python 3.12 환경에서 다음을 실행합니다.

```powershell
cd ch9_starter
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`.env`에 사용할 Gemini/Google Cloud 연결 설정을 로컬에서 입력한 뒤 실행합니다. 실제 키가 들어 있는 `.env` 파일은 저장소에 올리지 마세요.

```powershell
python project.py --decision interactive
```

대화에서 `/samples`로 시연 닉네임을 확인하고, `/login 닉네임`으로 가상 계정을 선택합니다. 자세한 설정·시나리오·주의사항은 [`ch9_starter/README.md`](ch9_starter/README.md)를 참고하세요.

## 코드와 검증 자료

- 프로젝트 코드와 테스트: [`ch9_starter/`](ch9_starter/)
- 정책 원본: [`ch9_starter/data/cs_policy_manual.md`](ch9_starter/data/cs_policy_manual.md)
- 시연 대본: [`ch9_starter/시연영상_대본.md`](ch9_starter/시연영상_대본.md)
- 로컬 회귀시험은 `ch9_starter/test_*.py` 파일을 실행합니다.

모델 실행은 API 사용량과 대기 시간이 발생할 수 있습니다. 실행한 모델과 데이터 조건을 확인하고, 저장된 로그와 정책 원문을 구분해 평가해 주세요.
