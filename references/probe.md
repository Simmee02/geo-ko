# ChatGPT 노출도 측정 (`probe <domain> [라벨]`)

## 준비
- `runs/<domain>/queries.json`이 있어야 합니다. 없으면 `queries`부터.
- 환경변수 `OPENAI_API_KEY`가 필요합니다. 키 값을 대화에 붙여넣게 하지 말고, 사용자가 터미널에서 직접 `export` 하도록 안내하세요.
- 모델은 웹 검색 도구를 지원하는 OpenAI 모델이어야 합니다. `--model` 또는 `GEO_KO_MODEL`로 지정하고, 같은 실험 안에서는 바꾸지 마세요.

## 순서

라벨은 `<YYYY-MM-DD>-<baseline|after|자유>` 형식. 아래에서 `D=runs/<domain>/<라벨>`.

```bash
# 1) 호출 수 확인 → 사용자에게 알리고 진행 확인
python3 ${SKILL_DIR}/scripts/probe_chatgpt.py --queries runs/<domain>/queries.json --out $D/raw.jsonl --runs 10 --langs ko,en --dry-run

# 2) 질의 (중간에 끊기면 같은 명령으로 이어서 실행)
python3 ${SKILL_DIR}/scripts/probe_chatgpt.py --queries runs/<domain>/queries.json --out $D/raw.jsonl --runs 10 --langs ko,en --model <모델>

# 3) 추출
python3 ${SKILL_DIR}/scripts/extract.py --queries runs/<domain>/queries.json --raw $D/raw.jsonl --out $D/results.jsonl
```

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
