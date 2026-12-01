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

`purpose=experiment`의 전체 예상은 기준선+재측정 두 번의 신규 측정 계획입니다. 지금 실행할 호출 수는 현재 결과 파일을 기준으로 계산한 남은 호출 수입니다. 실패 재시도(각 요청 최대 3번 시도) 및 추가 검색 비용은 예상에서 제외됩니다. 확인 가능한 가격 근거가 없으면 금액을 추정하지 않습니다.

질문 목록·호출 수·작은 표본의 한계를 사용자에게 보여주고 승인받은 뒤에만 `--yes`를 사용합니다. 터미널 직접 실행 시 `--yes`를 생략하면 확인 질문을 표시합니다. 대화형 입력이 없는 환경에서는 승인 옵션 없이 실행할 수 없습니다.

첫 승인 실행에서 모델·검색 도구·위치·질문 지문도 config.json에 보존하고 `meta.json`에 설정을 기록합니다. 이후에는 저장된 조건을 사용하며, 다른 명시적 옵션이나 변경된 질문은 거부합니다. 재개 시에도 먼저 dry-run으로 남은 호출을 확인받은 뒤 같은 출력 경로로 실행합니다. 재측정은 같은 config.json과 질문 파일, 새 출력 폴더를 사용합니다. 이미 완료된 결과의 meta.json은 덮어쓰지 않습니다.

4) **정확도 라벨링(선택, 권장)**: `results.jsonl`에서 `mentioned: true`인 건의 원문을 `raw.jsonl`에서 찾아, `references/scoring.md`의 규칙대로 `$D/accuracy.jsonl`을 씁니다. 건수가 많으면 질문×언어별로 최대 3건씩 표본을 잡고 그렇게 했다고 기록하세요.

```bash
# 5) 요약
python3 ${SKILL_DIR}/scripts/stats.py summary --results $D/results.jsonl --accuracy $D/accuracy.jsonl --json-out $D/summary.json
```

## 결과 읽는 법
- 노출도는 신뢰구간과 함께 말합니다. "노출도 12점(95% 구간 4~21)".
- 언급률 0%는 흔합니다. 특히 작은 프로젝트의 기준선은 0에 가깝고, 그 자체가 출발점 기록입니다.
- `web_searched`가 false인 답변이 많으면 모델이 검색 없이 답한 것입니다. 이 경우 콘텐츠 수정이 반영되기 어려우니 리포트에 적습니다.
- 원문 몇 개를 직접 열어 추출이 맞는지 눈으로 확인하세요(특히 별칭이 짧거나 흔한 단어일 때 과다 매칭).
