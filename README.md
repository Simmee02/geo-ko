# geo-ko

**ChatGPT가 내 사이트를 추천하는지 점수로 보여주는 Claude 스킬**

GEO(Generative Engine Optimization)는 AI 답변에 내 브랜드가 언급·인용되도록 콘텐츠를 다듬는 일입니다. 기존 오픈소스 GEO 도구는 대부분 두 가지 한계가 있습니다.

1. **AI에게 실제로 묻지 않는다.** "AI 노출 점수(AI visibility score)"라고 해도 페이지 신호로 추정한 값인 경우가 많습니다. 그래서 고친 만큼 점수가 오르는 게 당연하고, 실제 AI 답변이 바뀌었는지는 알 수 없습니다.
2. **영어 기준이다.** 예를 들어 인기 GEO 스킬의 인용 가능성 채점기에 **같은 내용의 문단**을 넣으면 영어판은 54점, 한국어판은 30점이 나왔습니다. 띄어쓰기로 단어를 세고 영어 문장 패턴을 찾기 때문입니다.

geo-ko는 이렇게 다르게 접근합니다.

| | |
|---|---|
| **점수 두 개** | 준비도(내가 할 수 있는 것)와 노출도(AI visibility, ChatGPT가 실제로 하는 것)를 따로 잽니다 |
| **실제로 묻기** | 같은 질문을 반복해서 묻고, 답변 원문을 전부 저장합니다 |
| **한국어 기준** | 한국어 정의 문장, 한국어 수치 표현, 한국 사용자 말투의 질문 |
| **언어 격차** | 같은 질문을 한국어·영어로 물어 차이를 잽니다 |
| **정직한 전후 비교** | 실험군/대조군 + 신뢰구간. 효과가 없으면 없다고 말합니다 |

## 설치

```bash
git clone https://github.com/<you>/geo-ko.git ~/.claude/skills/geo-ko
pip install -r ~/.claude/skills/geo-ko/requirements.txt
```

노출도 측정에는 OpenAI API 키가 필요합니다. 준비도 점검만 할 거면 없어도 됩니다.

```bash
export OPENAI_API_KEY=sk-...
export GEO_KO_MODEL=<웹 검색을 지원하는 OpenAI 모델>
```

## 실행 순서

Claude Code를 열고 아래 순서대로 말하면 됩니다. 결과는 현재 폴더의 `runs/<도메인>/`에 쌓입니다.

| 단계 | 이렇게 말하기 | 하는 일 | 결과 파일 |
|---|---|---|---|
| 1 | `geo-ko audit https://내사이트.kr` | 페이지와 robots.txt를 점검해 준비도 점수 계산 | `readiness-<날짜>.json` |
| 2 | `geo-ko queries https://내사이트.kr` | 사이트를 읽고 사실 시트와 한국어 질문 20개(+영어판) 생성. 확인 후 다음 단계로 | `facts.md`, `queries.json` |
| 3 | `geo-ko probe 내사이트.kr baseline` | 질문마다 ChatGPT에 10번씩 물어 노출도 점수 계산. 실행 전 호출 수를 먼저 알려줌 | `<날짜>-baseline/` |
| 4 | `geo-ko experiment 내사이트.kr` | 기준선 결과로 콘텐츠 수정안 제안 → 반영 후 2~4주 뒤 재측정 → 전후 비교 | `<날짜>-after/`, `compare-ko.json` |
| 5 | `geo-ko report 내사이트.kr` | 모든 결과를 합친 리포트 | `GEO-KO-REPORT.md` |

준비도만 궁금하면 1번만, 현재 노출 상태까지 보려면 1~3번, 개선 효과까지 확인하려면 전부 진행하면 됩니다.

### 스크립트만 따로 실행하기

Claude 없이 터미널에서 직접 돌릴 수도 있습니다.

```bash
# 준비도 점검
python3 scripts/readiness_ko.py https://내사이트.kr --out runs/내사이트.kr/readiness.json

# ChatGPT 질의 (--dry-run으로 호출 수 먼저 확인)
python3 scripts/probe_chatgpt.py --queries runs/내사이트.kr/queries.json \
    --out runs/내사이트.kr/baseline/raw.jsonl --runs 10 --dry-run

# 답변에서 언급·인용·순위 추출
python3 scripts/extract.py --queries runs/내사이트.kr/queries.json \
    --raw runs/내사이트.kr/baseline/raw.jsonl --out runs/내사이트.kr/baseline/results.jsonl

# 노출도 요약 / 전후 비교
python3 scripts/stats.py summary --results runs/내사이트.kr/baseline/results.jsonl
python3 scripts/stats.py compare --before runs/내사이트.kr/baseline/results.jsonl \
    --after runs/내사이트.kr/after/results.jsonl --lang ko
```

질문 파일 형식은 [`examples/queries.example.json`](examples/queries.example.json)을 참고하세요.

## 폴더 구조

```
geo-ko/
├── SKILL.md                  # 스킬 본체: 명령 안내와 원칙
├── references/               # 단계별 상세 지침 (Claude가 필요할 때 읽음)
│   ├── scoring.md            #   준비도·노출도 채점 기준과 한계
│   ├── queries.md            #   사실 시트와 질문 세트 만드는 법
│   ├── probe.md              #   ChatGPT 노출도 측정 절차
│   └── experiment.md         #   전후 실험 절차와 해석
├── scripts/
│   ├── readiness_ko.py       # 준비도 점검 (한국어 휴리스틱)
│   ├── probe_chatgpt.py      # ChatGPT 반복 질의, 답변 원문 저장
│   ├── extract.py            # 언급·인용·순위 추출 (문자열 매칭)
│   └── stats.py              # 노출도 점수, 신뢰구간, 언어 격차, 전후 비교
├── examples/
│   └── queries.example.json  # 질문 파일 예시
├── tests/                    # 코드 수정 후 확인용: python3 -m unittest discover tests
└── requirements.txt
```

측정 결과는 이렇게 저장됩니다.

```
runs/<도메인>/
├── facts.md                  # 사실 시트 (설명 정확도 판단 기준)
├── queries.json              # 질문 세트, 브랜드·경쟁사 별칭, 실험군/대조군
├── readiness-<날짜>.json      # 준비도 점검 결과
└── <날짜>-<라벨>/             # 측정 1회분
    ├── raw.jsonl             #   ChatGPT 답변 원문 (수정하지 않음)
    ├── results.jsonl         #   추출 결과
    ├── accuracy.jsonl        #   설명 정확도 라벨 (선택)
    └── summary.json          #   노출도 요약
```

## 점수

**준비도 (100)**: 접근성 20 · 정체성 명확성 20 · 인용하기 좋은 근거 20 · 구조 15 · 비교 맥락 10 · 외부 신호 10 · 최신성 5.
76점은 스크립트가 계산하고, 24점은 기준표에 따라 Claude가 근거와 함께 판단합니다.

**노출도 (100)** = 언급률 40% + 인용률 30% + 순위 15% + 설명 정확도 15%. 신뢰구간과 함께 보고합니다.

자세한 기준: [`references/scoring.md`](references/scoring.md)

## 한계

- 가중치는 설계 선택이며 통제 실험으로 정한 값이 아닙니다. 이 스킬로 데이터를 모아 검증하는 것이 목표입니다.
- OpenAI API 답변은 ChatGPT 앱 답변과 다를 수 있습니다.
- 전후 차이에는 모델 변경, 검색 인덱스 변화 등 다른 요인이 섞입니다. 대조군 비교로 일부만 걸러낼 수 있습니다.
- 현재 측정 엔진은 ChatGPT 하나입니다.

## 라이선스

MIT. 구조와 일부 점검 방식은 [geo-seo-claude](https://github.com/zubair-trabzada/geo-seo-claude)를 참고했습니다.
