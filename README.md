# geo-ko

**ChatGPT의 명시적 추천 비중을 점수로, 언급·인용과 추천 맥락을 함께 보여주는 Claude 스킬**

GEO(Generative Engine Optimization)는 AI 답변에 내 브랜드가 언급·인용되도록 콘텐츠를 다듬는 일입니다. 기존 오픈소스 GEO 도구는 대부분 두 가지 한계가 있습니다.

1. **AI에게 실제로 묻지 않는다.** "AI 노출 점수(AI visibility score)"라고 해도 페이지 신호로 추정한 값인 경우가 많습니다. 그래서 고친 만큼 점수가 오르는 게 당연하고, 실제 AI 답변이 바뀌었는지는 알 수 없습니다.
2. **영어 기준이다.** 예를 들어 인기 GEO 스킬의 인용 가능성 채점기에 **같은 내용의 문단**을 넣으면 영어판은 54점, 한국어판은 30점이 나왔습니다. 띄어쓰기로 단어를 세고 영어 문장 패턴을 찾기 때문입니다.

geo-ko는 이렇게 다르게 접근합니다.

| | |
|---|---|
| **준비도와 결과 분리** | 사이트 준비도와 실제 답변의 명시적 추천 점수·언급률·인용률을 따로 잽니다 |
| **실제로 묻기** | 같은 질문을 반복해서 묻고, 답변 원문을 전부 저장합니다 |
| **측정 범위 선택** | Quick·Standard·Research·Custom, 언어와 목적을 질문 생성 전에 선택해 호출 규모를 조절합니다 |
| **언급과 추천 구분** | 본문 언급과 추천 맥락을 별도로 추출하고, 명확하지 않으면 미판정으로 남깁니다 |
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
| 2 | `geo-ko queries https://내사이트.kr` | 모드·언어·목적 선택 → 설정 저장 → 사실 시트와 선택한 수의 질문 생성 | `config.json`, `facts.md`, `queries.json` |
| 3 | `geo-ko probe 내사이트.kr baseline` | 질문 목록과 dry-run 실제 호출 수 확인 → 사용자 승인 → 저장된 횟수만큼 반복 질의 | `<날짜>-baseline/` |
| 4 | `geo-ko experiment 내사이트.kr` | 기준선 결과로 콘텐츠 수정안 제안 → 반영 후 2~4주 뒤 재측정 → 전후 비교 | `<날짜>-after/`, `compare-ko.json` |
| 5 | `geo-ko report 내사이트.kr` | 모든 결과를 합친 리포트 | `GEO-KO-REPORT.md` |

준비도만 궁금하면 1번만, 현재 노출 상태까지 보려면 1~3번, 개선 효과까지 확인하려면 전부 진행하면 됩니다.

### 측정 설정

| 모드 | 질문 수 × 반복 | 한국어만 / 영어만 | 한국어+영어 |
|---|---:|---:|---:|
| Quick — 간단 진단 | 5 × 3 | 15회 | 30회 |
| Standard — 일반 진단 (기본) | 10 × 5 | 50회 | 100회 |
| Research — 정밀 진단 | 20 × 10 | 200회 | 400회 |
| Custom — 직접 설정 | 양의 정수로 직접 입력 | 질문 수 × 반복 | 질문 수 × 반복 × 2 |

표는 **측정 1회** 기준입니다. 언어는 `ko`/`en`을 복수 선택할 수 있고, 목적은 현재 노출도 진단(`baseline`) 또는 콘텐츠 수정 전후 비교(`experiment`)입니다. 전후 비교 전체 예상은 표의 2배입니다. 실패 재시도 및 추가 검색 비용은 제외합니다. 기본 추천은 Standard·한국어/영어·현재 진단이며 사용자 선택 후 저장합니다.

Claude는 질문 생성 **전**에 `AskUserQuestion`이 지원되면 선택형으로, 없으면 번호 선택으로 설정을 받습니다. 기존 설정이 있으면 재측정에도 그대로 사용합니다. 질문 목록을 확인하고 dry-run으로 전체·남은 호출 수를 보여준 뒤 별도로 실행 승인을 받습니다. Quick 같은 작은 표본은 탐색용이며 의도·언어별 분석과 신뢰구간 해석에 한계가 있습니다.

### 스크립트만 따로 실행하기

Claude 없이 터미널에서 직접 돌릴 수도 있습니다.

```bash
# 준비도 점검
python3 scripts/readiness_ko.py https://내사이트.kr --out runs/내사이트.kr/readiness.json

# 질문 생성 전에 설정 저장 (API 호출 없음)
python3 scripts/probe_chatgpt.py --configure --config runs/내사이트.kr/config.json \
    --mode standard --langs ko,en --purpose baseline

# 저장된 설정에 맞게 queries.json 생성 후 호출 수 확인
python3 scripts/probe_chatgpt.py --queries runs/내사이트.kr/queries.json \
    --out runs/내사이트.kr/baseline/raw.jsonl --dry-run

# 위 결과 확인·승인 후 실행 (config.json은 질문 파일 옆에서 자동으로 읽음)
python3 scripts/probe_chatgpt.py --queries runs/내사이트.kr/queries.json \
    --out runs/내사이트.kr/baseline/raw.jsonl --yes

# 답변에서 언급·인용·순위 추출
python3 scripts/extract.py --queries runs/내사이트.kr/queries.json \
    --raw runs/내사이트.kr/baseline/raw.jsonl --out runs/내사이트.kr/baseline/results.jsonl

# 노출도 요약 / 전후 비교
python3 scripts/stats.py summary --results runs/내사이트.kr/baseline/results.jsonl
python3 scripts/stats.py compare --before runs/내사이트.kr/baseline/results.jsonl \
    --after runs/내사이트.kr/after/results.jsonl --lang ko
```

직접 설정은 `--mode custom --question-count 8 --runs 4`처럼 지정합니다. 별도 설정 경로는 `--config`로 지정할 수 있습니다. 저장된 설정과 다른 옵션은 거부하며, 조건을 바꾸려면 별도 측정 폴더에서 새 기준선을 시작합니다. 첫 실행에서 모델과 검색 조건도 저장하므로 재측정은 같은 설정 파일과 질문 파일, 새 출력 폴더를 사용합니다.

질문 파일 형식은 [`examples/queries.example.json`](examples/queries.example.json)을 참고하세요. 이 파일은 질문 4개의 형식 예제입니다. 그대로 시험하려면 별도 폴더에서 Custom 질문 4개로 설정해야 하며, Standard는 질문 10개가 필요합니다. 기존 질문 파일만 있는 경우에도 먼저 설정을 선택하고 질문 수·언어를 맞춰야 합니다.

준비도 측정은 브라우저 JavaScript를 실행하지 않는 원본 HTML 정적 분석입니다. 원본 본문에 텍스트가 부족해도 CSR 가능성과 실제 콘텐츠 부재를 구분하지 못하므로, 결과 JSON의 `page.static_content_diagnostic`을 확인하세요. HTTP 오류 페이지는 본문을 채점하지 않고 `measurement_status: "http_error"` 및 `score_status: "not_scored"`로 기록합니다. 페이지 요청 실패는 `measurement_status: "failed"`로 저장하고 종료 코드 2를 반환합니다.

`crawlers.robots_status`는 `available`, `missing`(HTTP 404/410), `unavailable`(네트워크 오류·타임아웃·403·5xx 등), `html_response`(HTTP 200의 HTML/SPA 응답), `not_provided`(오프라인 분석에서 파일 미제공)를 구분합니다. 파일 부재만 규칙이 없는 상태로 처리하고, 확인 불가·HTML 응답·오프라인 미제공은 크롤러 허용 점수를 주지 않습니다. 판정 근거와 RFC 설명은 [준비도 점수 기준](references/scoring.md#판정-범위와-실패-처리)을 참고하세요. HTTP 200 및 noindex 지시어 미발견은 실제 검색 색인 여부를 보증하지 않으며, meta robots와 `X-Robots-Tag`의 noindex를 확인합니다.

### 브랜드 언급과 추천 구분

기존 `mentioned/cited/rank`는 유지합니다. `rank`는 브랜드 첫 등장 순서이며 추천 순위가 아닙니다. 주 점수와 기본 전후 비교는 명시적 추천 비중을 사용하고, 기존 가중 노출도와 옛 비교는 과거 호환용으로 구분해 보존합니다.

`extract.py`는 별도 `body_mentioned`, `recommendation_label`, 원문 근거 배열 `recommendation_evidence`, 판정 출처 `recommendation_source`, 확인 가능한 `recommendation_rank`를 출력합니다. 한국어/영어의 명확한 문장만 정규식으로 분류하고 애매한 문장은 `unknown`입니다.

| 라벨 | 뜻 |
|---|---|
| recommended | 명시적 추천 |
| neutral | 중립적 소개 |
| negative | 부정적 평가·비추천 |
| conditional | 조건부 추천 |
| mixed | 추천과 부정 평가 혼합 |
| source_only | 출처 안내·자사 인용만 존재 |
| absent | 미언급 |
| unknown | 미판정 |

**명시적 추천률 = recommended 수 / 전체 유효 응답 수**입니다. 조건부·혼합은 분자에 포함하지 않습니다. `stats.py summary`는 전체·언어·그룹별 추천률, 라벨별 수, 판정 커버리지(unknown 이외 비율)를 함께 출력합니다. 새 필드가 없는 과거 결과는 unknown으로 집계합니다. 빈 표본의 비율은 null입니다.

필요하면 Claude가 저장된 원문 전체를 읽고 `query_id/lang/run/evidence/label`로 구성된 `recommendation_labels.jsonl`을 작성한 뒤 다음처럼 병합합니다. 파일 작성·근거 검증 기준은 [추천 맥락 검토](references/probe.md#추천-맥락-검토-선택-추가-api-호출-없음)를 참고하세요. 검증 실패 시 기존 출력은 보존됩니다.

```bash
python3 scripts/extract.py --queries runs/내사이트.kr/queries.json \
    --raw runs/내사이트.kr/baseline/raw.jsonl \
    --recommendation-labels runs/내사이트.kr/baseline/recommendation_labels.jsonl \
    --out runs/내사이트.kr/baseline/results.jsonl
python3 scripts/stats.py summary --results runs/내사이트.kr/baseline/results.jsonl
```

분류·라벨 병합·재집계는 **추가 OpenAI API 호출 없이** 실행합니다. 수동 판단의 원문 근거와 원래 자동 판정을 보존합니다. 정규식은 다른 브랜드 귀속, 복잡한 조건·인용·대명사 등을 놓칠 수 있고, 근거 검증은 의미의 정확성을 보장하지 않습니다. 상세 정의는 [점수 기준 3절](references/scoring.md#3-브랜드-언급과-추천-맥락-별도-진단-지표)을 참고하세요.

오프라인 검증: 필요한 패키지가 설치된 Python에서 `python3 -m unittest discover -s tests -v`. 테스트는 저장된 HTML·모의 답변과 API 대역을 사용하며 실제 API를 호출하지 않습니다.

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
├── config.json               # 측정 설정 (재측정 시 유지)
├── facts.md                  # 사실 시트 (설명 정확도 판단 기준)
├── queries.json              # 질문 세트, 브랜드·경쟁사 별칭, 실험군/대조군
├── readiness-<날짜>.json      # 준비도 점검 결과
└── <날짜>-<라벨>/             # 측정 1회분
    ├── raw.jsonl             #   ChatGPT 답변 원문 (수정하지 않음)
    ├── results.jsonl         #   추출 결과
    ├── accuracy.jsonl        #   설명 정확도 라벨 (선택)
    ├── recommendation_labels.jsonl # 추천 맥락 검토 라벨 (선택)
    └── summary.json          #   노출도 요약
```

## 점수

**준비도 (100)**: 접근성 20 · 정체성 명확성 20 · 인용하기 좋은 근거 20 · 구조 15 · 비교 맥락 10 · 외부 신호 10 · 최신성 5.
76점은 스크립트가 계산하고, 24점은 기준표에 따라 Claude가 근거와 함께 판단합니다.

**명시적 추천 점수 (0~100)** = `100 × recommended 수 / 전체 유효 응답 수`. `stats.py summary`의 기본 점수이며 버전은 `explicit-recommendation-v1`입니다. 조건부·혼합·부정·출처만·미판정에는 추천 점수를 주지 않습니다. 인용·등장 순위·정확도는 별도 지표로 제시합니다.

미판정도 분모에 포함하며 점수와 **판정 커버리지**를 함께 봅니다. 전부 미판정이거나 응답이 없으면 점수는 `null`(산출 불가)입니다. 예를 들어 10건 중 추천 2건, 부정 1건, 미판정 7건이면 20점·커버리지 30%입니다. 미판정 결과에 따른 범위는 20~90점이며, 이것은 신뢰구간이 아닙니다. 질문 단위 부트스트랩 95% 구간은 별도로 표시하고, 질문이 2개 미만이면 산출하지 않습니다.

**기존 가중 노출도** = 언급률 40% + 인용률 30% + 등장 순위 15% + 설명 정확도 15%. `visibility` 필드는 이 과거 산식을 유지하지만 주 점수로 쓰지 않습니다. 정확도 라벨이 없을 때의 기존 재정규화도 유지합니다.

추천 라벨이 없는 과거 데이터는 저장된 원문을 재추출하면 추가 API 호출 없이 새 점수를 계산할 수 있습니다.

### 전후 비교

`stats.py compare`는 기본으로 **명시적 추천 점수**를 비교합니다. 전후에 같은 `(query_id, lang, run)`이 있는 응답만 사용하고, 점수 차이·95% 구간을 같은 공통 표본에서 계산합니다. 신뢰구간은 질문을 묶어 전후를 함께 재표집합니다. 따라서 모든 응답을 집계한 `summary`와 비교용 점수가 다를 수 있습니다.

- 한쪽에만 있는 응답·오류 응답은 제외 현황과 키 목록을 남깁니다. 중복 키나 질문의 그룹 변경은 오류로 중단합니다.
- 그룹별 전후 점수·커버리지·미판정 범위와 실험군−대조군 이중차분을 제공합니다. 공통 표본이 없거나 한쪽이 전부 미판정이면 변화는 `null`입니다. 대조군이 없으면 이중차분은 산출하지 않습니다.
- 공통 질문 2개 미만은 구간 산출 불가, 2~4개는 탐색용 구간만 제공합니다. 미판정·누락·모델 정보 누락/변경/혼합이 있으면 증가·감소 판정을 보류합니다. 판정 보류 사유를 리포트에 함께 표시합니다.
- 기본 `--lang ko`, 영어는 `--lang en`, 두 언어 합산은 `--lang all`입니다. 합산에서도 같은 질문의 번역본은 하나의 질문 묶음으로 처리합니다.

결과에는 `score_version=explicit-recommendation-v1`, `comparison_version=paired-recommendation-v1`을 표시하고, 새 수치에는 `delta_recommendation_score`, `diff_in_diff_recommendation_score` 등의 이름을 사용합니다. 과거 출력 재현이 필요하면 같은 비교 명령에 **`--metric legacy-visibility`**를 추가하세요. 기존 필드·수치는 유지되지만 통계 보완은 기본 추천 비교에만 적용됩니다.

이중차분도 인과효과를 보장하지 않습니다. 결과 파일 양쪽에 모두 빠진 요청이나 같은 id의 질문 문구 변경은 자동으로 알아내지 못합니다. 상세 기준은 [전후 실험 절차](references/experiment.md)를 참고하세요.

자세한 기준: [`references/scoring.md`](references/scoring.md)

## 한계

- 준비도와 기존 가중 노출도의 가중치는 설계 선택입니다. 기본 추천 점수도 전체 GEO 품질을 평가하는 검증된 척도는 아니며, 수집한 답변에서 확인된 추천 비중입니다.
- 추천 점수는 분류 커버리지에 영향을 받습니다. 미판정이 많은 점수나 서로 다른 판정 범위의 점수를 확정적인 성과 차이로 해석하지 않습니다.
- OpenAI API 답변은 ChatGPT 앱 답변과 다를 수 있습니다.
- 전후 차이에는 모델 변경, 검색 인덱스 변화 등 다른 요인이 섞입니다. 대조군 비교로 일부만 걸러낼 수 있습니다.
- 현재 측정 엔진은 ChatGPT 하나입니다.

## 라이선스

MIT. 구조와 일부 점검 방식은 [geo-seo-claude](https://github.com/zubair-trabzada/geo-seo-claude)를 참고했습니다.
