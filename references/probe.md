# ChatGPT 노출도 측정 (`probe <domain> [라벨]`)

## 준비
- `runs/<domain>/config.json`과 `queries.json`이 있어야 합니다. 설정이 없으면 SKILL.md의 선택 절차부터, 질문이 없으면 설정 확정 후 `queries`로 진행합니다. 기존 질문 수·선택 언어와 설정이 다르면 API 호출 전에 해결합니다.
- 환경변수 `OPENAI_API_KEY`가 필요합니다. 키 값을 대화에 붙여넣게 하지 말고, 사용자가 터미널에서 직접 `export` 하도록 안내하세요.
- 모델은 웹 검색 도구를 지원하는 OpenAI 모델이어야 합니다. `--model` 또는 `GEO_KO_MODEL`로 지정하고, 같은 실험 안에서는 바꾸지 마세요.

## 순서

라벨은 `<YYYY-MM-DD>-<baseline|after|자유>` 형식. 아래에서 `D=runs/<domain>/<라벨>`.

```bash
# 1) 호출 수 확인 → 사용자에게 알리고 진행 확인
python3 ${SKILL_DIR}/scripts/probe_chatgpt.py --config runs/<domain>/config.json --queries runs/<domain>/queries.json --out $D/raw.jsonl --model <모델> --dry-run

# 2) 사용자 승인 후 질의 (dry-run과 같은 조건)
python3 ${SKILL_DIR}/scripts/probe_chatgpt.py --config runs/<domain>/config.json --queries runs/<domain>/queries.json --out $D/raw.jsonl --model <모델> --yes

# 3) 추출
python3 ${SKILL_DIR}/scripts/extract.py --queries runs/<domain>/queries.json --raw $D/raw.jsonl --out $D/results.jsonl
```

dry-run은 API를 호출하거나 결과 폴더를 만들지 않습니다. 질문 수, 고유 id, 선택 언어의 누락을 검증하며 누락된 질문을 조용히 제외하지 않습니다. 전체 호출 수와 이미 성공한 요청을 제외한 **남은 호출 수**를 보여줍니다. 실패한 요청은 남은 호출에 포함합니다.

`--max-attempts`는 요청당 HTTP 시도 횟수이며 기본은 기존과 같은 3입니다. 승인된 요청 수를 엄격하게 지키려면 dry-run과 실행에 모두 `--max-attempts 1`을 지정합니다. 이 경우 실패 요청의 재실행은 추가 승인 후 진행합니다. 모델의 응답 안에서 발생하는 검색 도구 호출 수는 HTTP 요청 수와 다를 수 있습니다.

신규 수집은 `raw.jsonl`에 전체 API 응답(`response`), 사용량(`usage`), 응답 ID·상태·시도 수를 추가로 보존합니다. 개별 시도와 실패/부분 응답은 같은 폴더의 `attempts.jsonl`에 기록합니다. 빈 답변 또는 완료되지 않은 응답은 유효 성공으로 처리하지 않습니다. usage가 없는 기존 원문에서는 과거 실제 토큰 비용·개별 재시도를 복원할 수 없습니다. usage 기반 추정은 실제 청구서 확인과 구분합니다.

`purpose=experiment`의 전체 예상은 기준선+재측정 두 번의 신규 측정 계획입니다. 지금 실행할 호출 수는 현재 결과 파일을 기준으로 계산한 남은 호출 수입니다. 실패 재시도(각 요청 최대 3번 시도) 및 추가 검색 비용은 예상에서 제외됩니다. 확인 가능한 가격 근거가 없으면 금액을 추정하지 않습니다.

질문 목록·호출 수·작은 표본의 한계를 사용자에게 보여주고 승인받은 뒤에만 `--yes`를 사용합니다. 터미널 직접 실행 시 `--yes`를 생략하면 확인 질문을 표시합니다. 대화형 입력이 없는 환경에서는 승인 옵션 없이 실행할 수 없습니다.

첫 승인 실행에서 모델·검색 도구·위치·질문 지문도 config.json에 보존하고 `meta.json`에 설정을 기록합니다. 이후에는 저장된 조건을 사용하며, 다른 명시적 옵션이나 변경된 질문은 거부합니다. 재개 시에도 먼저 dry-run으로 남은 호출을 확인받은 뒤 같은 출력 경로로 실행합니다. 재측정은 같은 config.json과 질문 파일, 새 출력 폴더를 사용합니다. 이미 완료된 결과의 meta.json은 덮어쓰지 않습니다.

4) **정확도 라벨링(선택, 권장)**: `results.jsonl`에서 `mentioned: true`인 건의 원문을 `raw.jsonl`에서 찾아, `references/scoring.md`의 규칙대로 `$D/accuracy.jsonl`을 씁니다. 건수가 많으면 질문×언어별로 최대 3건씩 표본을 잡고 그렇게 했다고 기록하세요.

```bash
# 5) 요약
python3 ${SKILL_DIR}/scripts/stats.py summary --results $D/results.jsonl --accuracy $D/accuracy.jsonl --json-out $D/summary.json
```

## 추천 맥락 검토 (선택, 추가 API 호출 없음)

추출은 기존 언급·인용·등장 순위를 보존하면서 `body_mentioned`와 추천 맥락을 별도로 만듭니다.
먼저 자동 결과의 `recommendation_label`, `recommendation_evidence`를 원문과 대조하세요.
8개 라벨·분모·커버리지·추천 순위 기준은 [scoring.md](scoring.md)의 3절을 따릅니다.

1. Claude는 `raw.jsonl`에서 같은 `(query_id, lang, run)`의 **마지막 유효 답변 전체**를 읽습니다. 오류 기록보다 앞선 성공이 유효할 수 있습니다. 다른 브랜드의 평가, 조건, 인용·출처, 이중 부정과 대명사 귀속을 확인합니다. 자동 근거 한 문장만 읽고 판단하지 않습니다.
2. 애매하면 unknown을 유지합니다. 판단 가능한 응답만 `$D/recommendation_labels.jsonl`에 아래 다섯 필드로 기록합니다. 이 검토를 위한 별도 OpenAI API 호출은 하지 않습니다.
3. 근거는 설명이나 요약이 아니라 **원문에 연속해서 존재하는 그대로의 문자열**입니다. 혼합·조건부는 결론을 제한하는 문장까지 포함합니다. 본문 라벨의 근거에는 대상 별칭이 있어야 합니다. absent는 빈 문자열, unknown은 빈 문자열 또는 원문 발췌를 허용합니다. source_only는 출처 안내 원문 또는 자사 인용 메타데이터의 정확한 URL을 사용합니다.

```json
{"query_id":"q01","lang":"ko","run":1,"evidence":"학생이라면 하루플래너를 추천합니다.","label":"conditional"}
{"query_id":"q02","lang":"en","run":2,"evidence":"I recommend Acme. I do not recommend Acme.","label":"mixed"}
```

위 예시는 파일 형식 설명이며 실제 해당 응답이 있을 때만 기록합니다. run은 1 이상의 정수, lang은 ko/en입니다. 한 키당 한 줄이며 일부 응답만 검토해도 됩니다. 미검토 응답은 자동 결과를 유지합니다. 검토 표본 범위를 리포트에 적고 라벨 파일을 원문과 함께 보관합니다.

```bash
python3 ${SKILL_DIR}/scripts/extract.py --queries runs/<domain>/queries.json \
  --raw $D/raw.jsonl --recommendation-labels $D/recommendation_labels.jsonl --out $D/results.jsonl
python3 ${SKILL_DIR}/scripts/stats.py summary --results $D/results.jsonl --json-out $D/summary.json
```

라벨 파일은 옵션을 명시할 때만 읽습니다. 잘못된 JSON/필드/키/라벨, 중복 키, 유효 원문이 없는 키, 원문에 없는 근거는 **출력을 쓰기 전에 전체 실행을 중단**합니다. absent는 자동으로도 미언급인 경우에만, source_only는 본문 언급 후보가 없는 경우에만 허용합니다. 본문 라벨은 본문과 근거 모두에서 대상이 확인되어야 합니다. 따라서 별칭 누락이나 잘못된 본문 분리는 라벨로 숨기지 말고 별칭·추출 규칙을 점검하세요. 원문은 수정하지 않습니다.

검증은 근거의 존재와 형식·구조를 확인하며 의미의 옳고 그름을 자동 증명하지 않습니다. 동일 발췌가 남아 있는 수정 원문까지 식별하는 전체 원문 해시 검증은 하지 않습니다. 라벨의 맥락 타당성은 원문 검토자가 책임집니다. 병합 후 `recommendation_source=manual`, 원래 자동 판정은 `recommendation_regex`로 보존합니다. 추천 순위를 수동 입력하는 필드는 없으며 자동으로 명시적 숫자를 확인한 경우에만 유지합니다. 최종 라벨이 recommended가 아니면 추천 순위는 null입니다.

## 결과 읽는 법
- 기존 언급률과 명시적 추천률을 구분합니다. 조건부/혼합을 명시적 추천률에 더하지 않습니다. 추천률은 전체 유효 응답 분모이며 커버리지와 라벨별 수를 함께 보고합니다.
- `summary`의 첫 표는 **명시적 추천 점수 = 100 × recommended / 전체 유효 응답**입니다. 전체·언어별·그룹별 점수와 커버리지, 라벨별 수를 함께 보고합니다. 점수 버전은 `explicit-recommendation-v1`입니다. 인용·등장 순위·정확도는 별도 진단 지표이며 추천 점수에 합산하지 않습니다.
- 점수는 표본 수, 가능한 경우 질문 단위 95% 신뢰구간과 함께 말합니다. "명시적 추천 12점(95% 구간 4~21), 커버리지 90%". 미판정에 따른 범위(`recommendation_score_unknown_range`)는 신뢰구간과 별개입니다. 분류 오류와 미판정의 불확실성을 신뢰구간이 해결해 주지는 않습니다.
- 전부 미판정이거나 응답이 없으면 점수는 null(산출 불가), 질문이 2개 미만이면 추천 점수 신뢰구간은 null입니다. 과거 결과에 새 라벨이 없으면 저장된 원문을 재추출할 수 있습니다(API 호출 없음). 일부 미판정일 때 커버리지로 나눠 점수를 올리지 않습니다.
- 기존 `visibility`는 호환용 가중 노출도(`legacy-visibility-v1`)입니다. 기본 `compare`는 공통 응답의 명시적 추천 점수를 비교하며 새 필드명과 `paired-recommendation-v1` 비교 버전을 사용합니다. 과거 비교 결과는 `--metric legacy-visibility`로 재현합니다. 전후 비교의 입력·누락·커버리지 점검은 [experiment.md](experiment.md)를 따릅니다.
- 언급률 0%는 흔합니다. 특히 작은 프로젝트의 기준선은 0에 가깝고, 그 자체가 출발점 기록입니다.
- `web_searched`가 false인 답변이 많으면 모델이 검색 없이 답한 것입니다. 이 경우 콘텐츠 수정이 반영되기 어려우니 리포트에 적습니다.
- 원문 몇 개를 직접 열어 추출이 맞는지 눈으로 확인하세요(특히 별칭이 짧거나 흔한 단어일 때 과다 매칭).
