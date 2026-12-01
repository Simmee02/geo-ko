---
name: geo-ko
description: >
  한국어 GEO(생성형 AI 검색 최적화) 측정 스킬. 사이트의 준비도 점수와 ChatGPT 실제 노출도(AI visibility) 점수를
  따로 재고, 한국어·영어 언어 격차와 콘텐츠 수정 전후 변화(대조군 비교)를 보여준다.
  "GEO", "AI 검색 최적화", "ChatGPT에 내 사이트 나와?", "AI 노출", "AI 가시성", "AI visibility", "geo-ko" 같은 요청이나
  한국어 사이트 URL과 함께 AI 노출 점검을 요청할 때 사용.
---

# geo-ko: 한국어 GEO 측정 스킬

이 스킬은 두 가지를 **따로** 잽니다.

| 점수 | 질문 | 어떻게 |
|---|---|---|
| **준비도** (0~100) | 사이트가 AI에 인용될 준비가 됐나 (원인) | 페이지·robots.txt를 스크립트로 점검 + 기준표 판단 |
| **노출도** (AI visibility, 0~100) | ChatGPT가 실제로 언급·인용하나 (결과) | 같은 질문을 반복해서 묻고 답변 원문을 분석 |

준비도는 고치면 바로 오르지만 노출도는 늦게, 들쭉날쭉하게 움직입니다. 둘을 섞지 말고 따로 보고하세요.

## 명령

| 요청 | 할 일 | 참고 문서 |
|---|---|---|
| `audit <url>` | 준비도 점수 | `references/scoring.md` |
| `queries <url>` | 사실 시트 + 질문 세트 생성 | `references/queries.md` |
| `probe <domain> [라벨]` | ChatGPT 반복 질의 → 노출도 점수 | `references/probe.md` |
| `experiment <domain>` | 기준선 → 수정 → 재측정 → 전후 비교 | `references/experiment.md` |
| `report <domain>` | 위 결과를 합친 리포트 | 아래 "리포트" |

명령 없이 URL만 받으면 `audit`부터 하고, 노출도 측정(`queries` → `probe`)을 이어서 할지 물어보세요. `probe`는 API 비용이 들기 때문에 먼저 호출 수를 알려주고 확인을 받습니다.

## 폴더 구조

모든 결과는 사용자의 현재 작업 폴더 아래에 저장합니다.

```
runs/<domain>/
├── facts.md                     # 사실 시트 (정확도 판단 기준)
├── queries.json                 # 질문 세트 + 브랜드/경쟁사 별칭 + 실험군/대조군
├── readiness-<YYYY-MM-DD>.json  # audit 결과
└── <YYYY-MM-DD>-<라벨>/          # probe 1회분 (예: 2026-12-01-baseline)
    ├── meta.json   raw.jsonl   results.jsonl   accuracy.jsonl   summary.json
```

## 스크립트

`${SKILL_DIR}`은 이 SKILL.md가 있는 폴더입니다(예: `~/.claude/skills/geo-ko`). 처음 쓸 때 `pip install -r ${SKILL_DIR}/requirements.txt`.

| 스크립트 | 역할 | 결정적? |
|---|---|---|
| `readiness_ko.py <url> --out ...` | 크롤러 허용, JS 없는 본문, 정의 문장, 수치, 구조, 최신성 | 예 |
| `probe_chatgpt.py --queries ... --out .../raw.jsonl` | OpenAI Responses API + 웹 검색, 원문·인용 URL 저장 | 아니오 (AI 답변) |
| `extract.py --queries ... --raw ... --out ...` | 언급·인용·순위를 문자열 매칭으로 추출 | 예 |
| `stats.py summary / compare` | 노출도 점수, 부트스트랩 신뢰구간, 언어 격차, 이중차분 | 예 (고정 시드) |

## 원칙

1. **숫자는 스크립트가 낸다.** 점수를 머릿속으로 계산하거나 반올림해서 바꾸지 말 것. LLM 판단이 들어가는 항목(준비도의 판단 항목, 정확도 라벨)은 근거 문장과 함께 기록한다.
2. **원문을 남긴다.** `raw.jsonl`은 지우거나 고치지 않는다. 결과를 의심하는 사람이 다시 계산할 수 있어야 한다.
3. **불확실성을 같이 보여준다.** 노출도는 항상 신뢰구간과 함께, 표본 수(n)와 함께 보고한다.
4. **인과를 단정하지 않는다.** 전후 차이는 모델 변경, 검색 인덱스 변화, 시점 영향도 섞인다. 대조군 비교 결과와 `stats.py`의 경고 문구를 그대로 전달한다.
5. **API ≠ 앱.** API 답변은 ChatGPT 앱과 다를 수 있다. 리포트에 이 한계를 적고, 가능하면 질문 몇 개는 사용자가 앱에서 직접 확인하도록 안내한다.

## 리포트 (`report`)

`runs/<domain>/GEO-KO-REPORT.md`에 아래 순서로 씁니다.

1. 한눈에 보기: 준비도 점수, 노출도 점수(한국어/영어, 신뢰구간), 언어 격차
2. 준비도 항목별 표: 점수, 근거, 고칠 점
3. 노출도: 질문별 언급률 표, 자주 같이 언급된 경쟁사, 인용된 내 페이지 URL
4. (있으면) 전후 비교: 그룹별 변화, 이중차분, 판정 문구, 경고
5. 다음에 할 일: 우선순위 3~5개
6. 측정 조건과 한계: 모델, 날짜, 반복 횟수, API≠앱, 가중치는 고정값이 아니라 설계 선택이라는 점
