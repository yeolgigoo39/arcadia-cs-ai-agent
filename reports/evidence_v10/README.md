# 실행 증거 v10

이 폴더는 보고서의 실제 모델 실행과 로컬 시험을 재확인하기 위한 기록이다. 문의와 계정·구매 내역은 전부 아르카디아 교육용 가상 데이터다.

## 주요 파일

- verification.json: 7개 실제 Gemini 사례와 시스템 기록 변경 전후를 PDF 정책 및 현재 MCP 원본에 대조한 결과.
- emotion_*_final2.jsonl: 최종 상품 상태 필드를 적용한 중립·불안·분노·슬픔 문의의 분석, 도구 호출, 근거, 응답, 승인 모사 기록.
- emotion_security_final.jsonl, emotion_satisfied.jsonl, emotion_uncertain_retry.jsonl: 해외 접속, 만족 표현, 감정 불확실 사례의 기록.
- emotion_sad_used.jsonl, emotion_uncertain.jsonl: 첫 시도에서 확인된 반복 도구 호출·감정 불확실 표시 문제.
- emotion_sad_used_final2.jsonl, emotion_uncertain_retry.jsonl: 각 문제를 고친 뒤의 실제 재실행 기록.
- duplicate_on_final.jsonl, duplicate_off_final.jsonl, duplicate_toggle_console_final.txt: 같은 질문에서 가상 중복 신고 값만 바꾼 대화형 실행.
- local_tests.json와 test_*.py.log: 모델 호출 없이 실행한 7개 로컬 시험 결과 및 출력.
- *.txt: 실제 실행에서 사용자가 보는 한국어 콘솔 화면. 출력 가독성 검증에 사용했다.

## 검증 요약

- 정책 PDF 본문과 페이지 대조: 34/34 일치
- MCP 계정·결제 레코드 대조: 17/17 일치
- 중립·불안 비교: 감정 라벨은 달라지고, 검토 상태·검색 조항·계정·구매 기록은 동일
- 가상 중복 신고 변경: 같은 질문의 MCP 검토 결과와 응답이 바뀌고, 결제일·상품 상태는 유지
- 로컬 시험: 7/7 통과

승인 선택은 재현을 위해 approve로 고정했다. approved_mock은 초안 검토 선택을 기록한 것이며 환불·발송·계정 보호를 실행하지 않았다. 사례별 실행 횟수는 제한적이므로 감정 분류의 정확도나 일반화 성능을 뜻하지 않는다.

재대조는 프로젝트 루트에서 python reports/verify_evidence_v10.py, 로컬 시험은 python reports/run_report_tests.py로 실행한다. 새 실제 모델 실행은 Gemini API 사용량과 대기 시간이 발생한다.
