#!/usr/bin/env python3
"""
probe_chatgpt.py — 질문 세트를 ChatGPT(OpenAI Responses API + 웹 검색)에 반복해서 묻고
답변 원문과 인용 URL을 jsonl로 저장합니다. 분석은 하지 않습니다(extract.py가 담당).

사용법:
  export OPENAI_API_KEY=...
  python3 probe_chatgpt.py --queries runs/example.com/queries.json \
      --out runs/example.com/2026-12-01-baseline/raw.jsonl --runs 10 --langs ko,en

  # 비용·시간 미리 보기
  python3 probe_chatgpt.py --queries ... --out ... --dry-run

주의:
- API 답변은 ChatGPT 앱 답변과 다를 수 있습니다. 앱에서 몇 개를 직접 확인해 대조하세요.
- 전후 비교를 할 때는 --model, --tool, --runs, 질문 문구를 똑같이 유지하세요.
  사용한 설정은 같은 폴더의 meta.json에 기록됩니다.
- 이미 저장된 (query_id, lang, run) 조합은 건너뛰므로 중간에 끊겨도 다시 실행하면 이어집니다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

try:
    import requests
except ImportError:
    print("필요한 패키지가 없습니다: pip install -r requirements.txt", file=sys.stderr)
    sys.exit(1)

API_URL = "https://api.openai.com/v1/responses"

def call_once(api_key: str, model: str, tool: str, question: str, location: str | None,
              timeout: int = 120) -> dict:
    tool_cfg: dict = {"type": tool}
    if location:
        tool_cfg["user_location"] = {"type": "approximate", "country": location}
    body = {"model": model, "input": question, "tools": [tool_cfg]}
    r = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def parse_response(data: dict) -> tuple[str, list[dict], bool]:
    """Responses API 출력에서 답변 텍스트, 인용(url_citation), 웹검색 사용 여부를 꺼낸다."""
    texts, citations, searched = [], [], False
    for item in data.get("output", []) or []:
        typ = item.get("type", "")
        if "web_search" in typ:
            searched = True
        if typ != "message":
            continue
        for part in item.get("content", []) or []:
            if part.get("type") != "output_text":
                continue
            texts.append(part.get("text", ""))
            for ann in part.get("annotations", []) or []:
                if ann.get("type") == "url_citation":
                    citations.append({"url": ann.get("url"), "title": ann.get("title")})
    seen, uniq = set(), []
    for c in citations:
        if c["url"] and c["url"] not in seen:
            seen.add(c["url"])
            uniq.append(c)
    return "\n".join(texts).strip(), uniq, searched


def load_done(path: str) -> set[tuple]:
    done = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not r.get("error"):
                    done.add((r["query_id"], r["lang"], r["run"]))
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description="ChatGPT 반복 질의")
    ap.add_argument("--queries", required=True, help="queries.json 경로")
    ap.add_argument("--out", required=True, help="raw.jsonl 저장 경로")
    ap.add_argument("--runs", type=int, default=10, help="질문당 반복 횟수 (기본 10)")
    ap.add_argument("--langs", default="ko,en", help="ko,en 또는 ko")
    ap.add_argument("--model", default=os.environ.get("GEO_KO_MODEL"),
                    help="웹 검색을 지원하는 OpenAI 모델 이름 (환경변수 GEO_KO_MODEL로도 지정)")
    ap.add_argument("--tool", default="web_search", help="웹 검색 도구 타입 이름")
    ap.add_argument("--location", default="KR", help="웹 검색 위치 힌트 국가 코드 (빈 값이면 미지정)")
    ap.add_argument("--sleep", type=float, default=1.0, help="호출 사이 대기(초)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    with open(args.queries, encoding="utf-8") as f:
        spec = json.load(f)
    langs = [l.strip() for l in args.langs.split(",") if l.strip()]
    jobs = [(q["id"], lang, q[lang], run)
            for q in spec["queries"] for lang in langs if q.get(lang)
            for run in range(1, args.runs + 1)]

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    done = load_done(args.out)
    todo = [j for j in jobs if (j[0], j[1], j[3]) not in done]

    print(f"전체 {len(jobs)}회 중 남은 호출 {len(todo)}회 (모델 {args.model}, 도구 {args.tool})", file=sys.stderr)
    if args.dry_run:
        return
    if not args.model:
        print("--model 또는 GEO_KO_MODEL 환경변수로 모델을 지정하세요.", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("OPENAI_API_KEY 환경변수가 필요합니다.", file=sys.stderr)
        sys.exit(1)

    meta_path = os.path.join(os.path.dirname(args.out) or ".", "meta.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump({"model": args.model, "tool": args.tool, "location": args.location,
                   "runs": args.runs, "langs": langs, "queries_file": args.queries,
                   "started_at": datetime.now(timezone.utc).isoformat()}, f, ensure_ascii=False, indent=2)

    errors = 0
    with open(args.out, "a", encoding="utf-8") as out:
        for i, (qid, lang, question, run) in enumerate(todo, 1):
            rec = {"query_id": qid, "lang": lang, "run": run, "question": question,
                   "model": args.model, "ts": datetime.now(timezone.utc).isoformat()}
            for attempt in range(3):
                try:
                    data = call_once(api_key, args.model, args.tool, question, args.location or None)
                    text, cites, searched = parse_response(data)
                    rec.update({"text": text, "citations": cites, "web_searched": searched,
                                "model_reported": data.get("model"), "error": None})
                    break
                except Exception as e:  # noqa: BLE001
                    rec["error"] = str(e)
                    time.sleep(2 ** attempt * 2)
            if rec.get("error"):
                errors += 1
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            if i % 10 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} 완료 (오류 {errors})", file=sys.stderr)
            time.sleep(args.sleep)

    if errors:
        print(f"오류 {errors}건. 같은 명령을 다시 실행하면 실패한 것만 재시도합니다.", file=sys.stderr)


if __name__ == "__main__":
    main()
