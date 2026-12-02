#!/usr/bin/env python3
"""
probe_chatgpt.py — 질문 세트를 ChatGPT(OpenAI Responses API + 웹 검색)에 반복해서 묻고
답변 원문과 인용 URL을 jsonl로 저장합니다. 분석은 하지 않습니다(extract.py가 담당).

사용법:
  # 질문 생성 전에 선택한 설정 저장
  python3 probe_chatgpt.py --configure --config runs/example.com/config.json \
      --mode standard --langs ko,en --purpose baseline

  export OPENAI_API_KEY=...
  python3 probe_chatgpt.py --queries runs/example.com/queries.json \
      --out runs/example.com/2026-12-01-baseline/raw.jsonl --dry-run

  # dry-run 결과 확인·승인 후 실행
  python3 probe_chatgpt.py --queries ... --out ... --yes

주의:
- API 답변은 ChatGPT 앱 답변과 다를 수 있습니다. 앱에서 몇 개를 직접 확인해 대조하세요.
- 전후 비교를 할 때는 --model, --tool, --runs, 질문 문구를 똑같이 유지하세요.
  사용한 설정은 같은 폴더의 meta.json에 기록됩니다.
- 이미 저장된 (query_id, lang, run) 조합은 건너뛰므로 중간에 끊겨도 다시 실행하면 이어집니다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    print("필요한 패키지가 없습니다: pip install -r requirements.txt", file=sys.stderr)
    sys.exit(1)

API_URL = "https://api.openai.com/v1/responses"
PRESETS = {"quick": (5, 3), "standard": (10, 5), "research": (20, 10)}


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("1 이상의 정수를 입력하세요.")
    return number


def parse_langs(value: str) -> list[str]:
    langs = [lang.strip() for lang in value.split(",")]
    if not langs or any(lang not in ("ko", "en") for lang in langs):
        raise argparse.ArgumentTypeError("언어는 ko, en 또는 ko,en으로 지정하세요.")
    if len(set(langs)) != len(langs):
        raise argparse.ArgumentTypeError("언어를 중복 선택할 수 없습니다.")
    return sorted(langs, key=("ko", "en").index)


def validate_config(config: dict) -> None:
    if not isinstance(config, dict):
        raise ValueError("config.json은 JSON 객체여야 합니다.")
    mode = config.get("mode")
    if mode not in (*PRESETS, "custom"):
        raise ValueError("측정 모드는 quick, standard, research, custom 중 하나여야 합니다.")
    for key in ("question_count", "runs"):
        if type(config.get(key)) is not int or config[key] < 1:
            raise ValueError(f"{key}는 1 이상의 정수여야 합니다.")
    if mode in PRESETS and (config["question_count"], config["runs"]) != PRESETS[mode]:
        raise ValueError(f"{mode}의 질문 수·반복 횟수가 프리셋과 다릅니다. 직접 설정은 custom을 쓰세요.")
    langs = config.get("langs")
    if (not isinstance(langs, list) or not langs
            or any(lang not in ("ko", "en") for lang in langs)
            or len(set(langs)) != len(langs)):
        raise ValueError("langs는 중복 없는 ko/en 목록이어야 합니다.")
    if config.get("purpose") not in ("baseline", "experiment"):
        raise ValueError("측정 목적은 baseline 또는 experiment여야 합니다.")


def resolve_config(args, path: Path) -> dict:
    """저장된 설정을 우선 사용하며 실행 옵션으로 조용히 덮어쓰지 않는다."""
    exists = path.exists()
    config = json.loads(path.read_text(encoding="utf-8")) if exists else {}
    if exists:
        validate_config(config)
        for key in ("mode", "question_count", "runs", "langs", "purpose"):
            value = getattr(args, key)
            matches = (set(value) == set(config[key]) if key == "langs" and value is not None
                       else value == config[key])
            if value is not None and not matches:
                raise ValueError(f"{key}가 저장된 설정과 다릅니다. 재측정은 기존 설정을 유지하세요. "
                                 "새 측정은 별도 폴더의 config.json으로 시작하세요.")
        return config
    if not args.configure:
        raise ValueError("config.json이 없습니다. 질문 생성 전에 --configure --config <경로>로 설정하세요.")
    mode = args.mode or "standard"
    if mode == "custom":
        if args.question_count is None or args.runs is None:
            raise ValueError("custom은 --question-count와 --runs가 모두 필요합니다.")
        count, runs = args.question_count, args.runs
    else:
        count, runs = PRESETS[mode]
        if ((args.question_count is not None and args.question_count != count)
                or (args.runs is not None and args.runs != runs)):
            raise ValueError("프리셋의 질문 수·반복 횟수 변경은 --mode custom으로 설정하세요.")
    config = {"mode": mode, "question_count": count, "runs": runs,
              "langs": args.langs or ["ko", "en"], "purpose": args.purpose or "baseline"}
    validate_config(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return config


def build_jobs(spec: dict, config: dict) -> list[tuple]:
    if not isinstance(spec, dict):
        raise ValueError("queries.json은 JSON 객체여야 합니다.")
    queries = spec.get("queries")
    if not isinstance(queries, list) or len(queries) != config["question_count"]:
        raise ValueError(f"질문 세트는 설정과 같은 {config['question_count']}개여야 합니다. "
                         "질문을 자동으로 자르거나 설정을 바꾸지 않습니다.")
    ids = set()
    jobs = []
    for q in queries:
        if not isinstance(q, dict) or not isinstance(q.get("id"), str) or not q["id"].strip():
            raise ValueError("모든 질문에 비어 있지 않은 문자열 id가 필요합니다.")
        if q["id"] in ids:
            raise ValueError(f"중복 질문 id: {q['id']}")
        ids.add(q["id"])
        for lang in config["langs"]:
            if not isinstance(q.get(lang), str) or not q[lang].strip():
                raise ValueError(f"{q['id']}에 선택한 언어 {lang}의 질문이 없습니다.")
            jobs.extend((q["id"], lang, q[lang], run) for run in range(1, config["runs"] + 1))
    return jobs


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
    ap.add_argument("--queries", help="queries.json 경로")
    ap.add_argument("--out", help="raw.jsonl 저장 경로")
    ap.add_argument("--config", help="설정 경로 (기본: queries.json과 같은 폴더의 config.json)")
    ap.add_argument("--configure", action="store_true", help="질문 생성 전에 설정 저장, API 호출 없음")
    ap.add_argument("--mode", choices=[*PRESETS, "custom"], help="최초 기본값 standard")
    ap.add_argument("--question-count", type=positive_int, help="언어별 번역을 합쳐 세지 않는 질문 수")
    ap.add_argument("--runs", type=positive_int, help="질문당 반복 횟수 (저장된 설정 사용)")
    ap.add_argument("--langs", type=parse_langs, help="ko, en 또는 ko,en (최초 기본값 ko,en)")
    ap.add_argument("--purpose", choices=["baseline", "experiment"], help="최초 기본값 baseline")
    ap.add_argument("--model",
                    help="웹 검색을 지원하는 OpenAI 모델 이름 (환경변수 GEO_KO_MODEL로도 지정)")
    ap.add_argument("--tool", help="웹 검색 도구 타입 이름 (최초 기본값 web_search)")
    ap.add_argument("--location", help="웹 검색 위치 힌트 국가 코드 (최초 KR, 빈 값이면 미지정)")
    ap.add_argument("--sleep", type=float, default=1.0, help="호출 사이 대기(초)")
    ap.add_argument("--max-attempts", type=positive_int, default=3,
                    help="요청당 최대 시도 수. 1이면 자동 재시도 없음 (기본 3)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="dry-run 결과를 본 사용자가 승인한 경우에만 사용")
    args = ap.parse_args()
    if args.configure and (not args.config or args.dry_run or args.yes):
        ap.error("--configure에는 --config가 필요하며 --dry-run/--yes와 함께 쓸 수 없습니다.")
    if not args.configure and (not args.queries or not args.out):
        ap.error("측정에는 --queries와 --out이 필요합니다.")
    if args.sleep < 0:
        ap.error("--sleep은 0 이상이어야 합니다.")
    config_path = Path(args.config) if args.config else Path(args.queries).with_name("config.json")
    try:
        config = resolve_config(args, config_path)
        if args.configure:
            print(json.dumps(config, ensure_ascii=False, indent=2))
            return
        spec = json.loads(Path(args.queries).read_text(encoding="utf-8"))
        jobs = build_jobs(spec, config)
        for key, fallback in (("model", os.environ.get("GEO_KO_MODEL")),
                              ("tool", "web_search"), ("location", "KR")):
            explicit = getattr(args, key)
            if key in config and explicit is not None and explicit != config[key]:
                raise ValueError(f"{key}가 저장된 측정 조건과 다릅니다.")
            setattr(args, key, config.get(key, explicit if explicit is not None else fallback))
        # 원문에서 생략되는 그룹/의도 변경도 재측정 조건 변경으로 취급한다.
        signature = hashlib.sha256(json.dumps(spec["queries"], ensure_ascii=False,
                                             sort_keys=True).encode("utf-8")).hexdigest()
        if config.get("queries_sha256", signature) != signature:
            raise ValueError("질문 세트가 기존 측정과 다릅니다. 같은 질문으로 재측정하세요.")
        meta_path = Path(args.out).with_name("meta.json")
        if meta_path.exists():
            previous = json.loads(meta_path.read_text(encoding="utf-8"))
            conditions = {**config, "model": args.model, "tool": args.tool,
                          "location": args.location, "queries_sha256": signature}
            for key in ("mode", "question_count", "runs", "langs", "purpose", "model",
                        "tool", "location", "queries_sha256"):
                if key in previous and previous[key] != conditions[key]:
                    raise ValueError(f"기존 결과의 {key} 조건과 다릅니다. 기존 설정을 사용하거나 새 출력 폴더를 선택하세요.")
    except (ValueError, OSError) as exc:
        ap.error(str(exc))

    langs, args.runs = config["langs"], config["runs"]
    done = load_done(args.out)
    todo = [j for j in jobs if (j[0], j[1], j[3]) not in done]

    print(f"전체 {len(jobs)}회 중 남은 호출 {len(todo)}회 (모델 {args.model}, 도구 {args.tool})", file=sys.stderr)
    phases = 2 if config["purpose"] == "experiment" else 1
    print(f"{config['mode']}: 질문 {config['question_count']}개 × {args.runs}회 × {len(langs)}개 언어; "
          f"측정 1회 {len(jobs)}회, 목적 전체 예상 {len(jobs) * phases}회 ({phases}회 측정)", file=sys.stderr)
    print("실패 재시도 및 추가 검색 비용은 제외됩니다. 비용은 모델·토큰·검색 사용량에 따라 달라집니다.", file=sys.stderr)
    print(f"요청당 최대 {args.max_attempts}회 시도; 이번 실행 최대 HTTP 요청 {len(todo) * args.max_attempts}회", file=sys.stderr)
    print("반복 수는 독립적인 질문 수를 늘리지 않습니다. 작은 표본의 신뢰구간과 언어·의도별 분석은 제한됩니다.", file=sys.stderr)
    if args.dry_run:
        return
    if not todo:
        return
    if not args.model:
        print("--model 또는 GEO_KO_MODEL 환경변수로 모델을 지정하세요.", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("OPENAI_API_KEY 환경변수가 필요합니다.", file=sys.stderr)
        sys.exit(1)

    if not args.yes:
        if not sys.stdin.isatty():
            ap.error("API는 호출하지 않았습니다. --dry-run 결과를 사용자에게 보여주고 승인 후 --yes로 실행하세요.")
        try:
            approved = input("위 호출 수를 확인했습니다. API 호출을 진행할까요? [y/N] ").strip().lower()
        except EOFError:
            approved = ""
        if approved not in ("y", "yes"):
            print("취소했습니다. API는 호출하지 않았습니다.", file=sys.stderr)
            return

    updated_config = {**config, "model": args.model, "tool": args.tool, "location": args.location,
                      "queries_sha256": signature}
    if updated_config != config:
        config_path.write_text(json.dumps(updated_config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    config = updated_config
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    if not meta_path.exists():
        meta_path.write_text(json.dumps({**config, "config_file": str(config_path),
                                        "queries_file": args.queries,
                                        "started_at": datetime.now(timezone.utc).isoformat()},
                                       ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    errors = 0
    with open(args.out, "a", encoding="utf-8") as out, \
            open(Path(args.out).with_name("attempts.jsonl"), "a", encoding="utf-8") as attempts:
        for i, (qid, lang, question, run) in enumerate(todo, 1):
            rec = {"query_id": qid, "lang": lang, "run": run, "question": question,
                   "model": args.model, "ts": datetime.now(timezone.utc).isoformat()}
            for attempt in range(args.max_attempts):
                audit = {"query_id": qid, "lang": lang, "run": run, "attempt": attempt + 1,
                         "ts": datetime.now(timezone.utc).isoformat()}
                try:
                    data = call_once(api_key, args.model, args.tool, question, args.location or None)
                    audit["response"] = data
                    text, cites, searched = parse_response(data)
                    if data.get("status") not in (None, "completed") or not text:
                        raise RuntimeError(f"Unusable response: status={data.get('status')}, empty_text={not bool(text)}")
                    rec.update({"text": text, "citations": cites, "web_searched": searched,
                                "model_reported": data.get("model"), "error": None,
                                "response_id": data.get("id"), "response_status": data.get("status"),
                                "usage": data.get("usage"), "response": data,
                                "attempt_count": attempt + 1})
                    audit["error"] = None
                    break
                except Exception as e:  # noqa: BLE001
                    rec["error"] = str(e).replace(api_key, "[REDACTED]")
                    rec["attempt_count"] = attempt + 1
                    audit["error"] = rec["error"]
                    if attempt + 1 < args.max_attempts:
                        time.sleep(2 ** attempt * 2)
                finally:
                    attempts.write(json.dumps(audit, ensure_ascii=False) + "\n")
                    attempts.flush()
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
