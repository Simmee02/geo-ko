#!/usr/bin/env python3
"""
extract.py — probe_chatgpt.py가 저장한 답변 원문에서 언급·인용·순위를 뽑습니다.

LLM이 아니라 문자열 매칭으로 판단합니다. 그래서 같은 입력이면 항상 같은 결과가 나오고,
답변에 없던 브랜드를 지어내는 일이 없습니다. 대신 queries.json의 aliases에
브랜드의 표기 변형(한글/영문, 띄어쓰기)을 빠짐없이 넣어야 합니다.

사용법:
  python3 extract.py --queries runs/example.com/queries.json \
      --raw runs/example.com/2026-12-01-baseline/raw.jsonl \
      --out runs/example.com/2026-12-01-baseline/results.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from urllib.parse import urlparse


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def alias_pattern(alias: str) -> re.Pattern:
    """영문 별칭은 단어 경계로, 한글 별칭은 띄어쓰기를 무시하고 찾는다."""
    if re.fullmatch(r"[A-Za-z0-9 .\-_]+", alias):
        core = r"\s*".join(re.escape(p) for p in alias.split())
        return re.compile(rf"(?<![A-Za-z0-9]){core}(?![A-Za-z0-9])", re.IGNORECASE)
    core = r"\s*".join(re.escape(ch) for ch in alias.replace(" ", ""))
    return re.compile(core, re.IGNORECASE)


class Entity:
    def __init__(self, spec: dict):
        self.name = spec["name"]
        aliases = {spec["name"], *spec.get("aliases", [])}
        self.domains = [d.lower().removeprefix("www.") for d in spec.get("domains", [])]
        self.patterns = [alias_pattern(a) for a in aliases if a] + [
            re.compile(re.escape(d), re.IGNORECASE) for d in self.domains
        ]

    def first_pos(self, text: str) -> int | None:
        hits = [m.start() for p in self.patterns for m in [p.search(text)] if m]
        return min(hits) if hits else None

    def cited_in(self, citations: list[dict]) -> list[str]:
        out = []
        for c in citations or []:
            host = (urlparse(c.get("url") or "").hostname or "").lower().removeprefix("www.")
            if any(host == d or host.endswith("." + d) for d in self.domains):
                out.append(c["url"])
        return out


def latest_valid(raw_path: str) -> list[dict]:
    """같은 (query_id, lang, run)이 여러 번 있으면 오류 없는 마지막 기록만 쓴다."""
    best: dict[tuple, dict] = {}
    with open(raw_path, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            key = (r["query_id"], r["lang"], r["run"])
            if r.get("error") and key in best and not best[key].get("error"):
                continue
            best[key] = r
    return list(best.values())


def main() -> None:
    ap = argparse.ArgumentParser(description="답변에서 언급·인용·순위 추출")
    ap.add_argument("--queries", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    spec = json.load(open(args.queries, encoding="utf-8"))
    brand = Entity(spec["brand"])
    rivals = [Entity(c) for c in spec.get("competitors", [])]
    groups = {q["id"]: q.get("group", "treatment") for q in spec["queries"]}

    rows, skipped = [], 0
    for r in latest_valid(args.raw):
        if r.get("error"):
            skipped += 1
            continue
        text = r.get("text", "")
        positions = []
        for ent in [brand, *rivals]:
            p = ent.first_pos(text)
            if p is not None:
                positions.append((p, ent.name))
        positions.sort()
        order = [n for _, n in positions]
        brand_rank = order.index(brand.name) + 1 if brand.name in order else None
        cited_urls = brand.cited_in(r.get("citations"))
        rows.append({
            "query_id": r["query_id"],
            "lang": r["lang"],
            "run": r["run"],
            "group": groups.get(r["query_id"], "treatment"),
            "mentioned": brand_rank is not None,
            "cited": bool(cited_urls),
            "cited_urls": cited_urls,
            "rank": brand_rank,
            "brands_in_answer": len(order),
            "competitors_mentioned": [n for n in order if n != brand.name],
            "n_citations": len(r.get("citations") or []),
            "web_searched": r.get("web_searched"),
            "model": r.get("model_reported") or r.get("model"),
        })

    with open(args.out, "w", encoding="utf-8") as f:
        for row in sorted(rows, key=lambda x: (x["query_id"], x["lang"], x["run"])):
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)}건 추출, 오류로 제외 {skipped}건 → {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
