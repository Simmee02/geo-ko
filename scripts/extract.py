#!/usr/bin/env python3
"""
extract.py — probe_chatgpt.py가 저장한 답변 원문에서 언급·인용·순위를 뽑습니다.

기존 언급·인용·순위는 문자열 매칭을 유지합니다. 별도 추천 맥락은 보수적인 정규식과
선택적 원문 검토 라벨로 분류하며 API를 호출하지 않습니다. queries.json의 aliases에
브랜드의 표기 변형(한글/영문, 띄어쓰기)을 넣어야 합니다.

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
        self.name_patterns = [alias_pattern(a) for a in sorted(aliases, key=lambda a: (-len(a), a)) if a]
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


LABELS = ("recommended", "neutral", "negative", "conditional", "mixed",
          "source_only", "absent", "unknown")
URL = re.compile(r"https?://[^\s<>\)\]]+", re.I)
SOURCE_HEADING = re.compile(r"(?:출처|참고\s*자료|참고|sources?|references?)\s*:?", re.I)
# Full-sentence templates deliberately avoid attributing nearby adjectives to the brand.
KO_TARGET = r"TARGET(?:\s*(?:서비스|앱|도구))?(?:을|를|은|는)?"
KO_POS = rf"(?:저는\s+)?{KO_TARGET}\s*(?:추천합니다|추천드립니다|권장합니다|추천해요)"
EN_POS = r"(?:I |We )?(?:highly )?recommend TARGET|TARGET is (?:highly )?recommended"
POS = rf"(?:{KO_POS}|{EN_POS})"
NEG = (rf"(?:저는\s+)?{KO_TARGET}\s*(?:추천하지 않습니다|권장하지 않습니다|추천하지 않아요|"
       r"비추천입니다|좋지 않습니다)|(?:I |We )?(?:do not|don't|cannot|can't) recommend TARGET|"
       r"(?:I |We )?would not recommend TARGET|Avoid TARGET|TARGET is not recommended")
NEUTRAL = (r"TARGET(?:이?라는|라는)?\s*(?:서비스|앱|도구)(?:도|가)?\s*있습니다|"
           r"TARGET(?:은|는)\s*(?:일정 관리 |할 일 관리 )?(?:서비스|앱|도구)입니다|"
           r"TARGET is (?:a|an) (?:(?:task|project|time) management |planning )?(?:app|service|tool)|"
           r"TARGET is also available")
CONDITIONAL = rf"(?:If [^.!?\n]+,\s*(?:{EN_POS})|[^.!?\n]+(?:라면|다면|경우에는|경우)\s+{KO_POS})"
RANKED = (r"TARGET(?:을|를)?\s*(?P<ko>[1-9]\d*)순위로\s*추천합니다|"
          r"TARGET is my #(?P<en>[1-9]\d*) recommendation")


def visible_text(text: str) -> str:
    """Keep link labels, never treat a URL destination as a body brand mention."""
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text)
    return URL.sub("", text)


def target_text(text: str, brand: Entity) -> str:
    for pattern in brand.name_patterns:
        text = pattern.sub("TARGET", text)
    return text


def classify_sentence(sentence: str, brand: Entity, rivals: list[Entity]) -> tuple[str, int | None]:
    if any(any(p.search(sentence) for p in ent.name_patterns) for ent in rivals):
        return "unknown", None
    s = target_text(sentence, brand)
    if s.count("TARGET") != 1:
        return "unknown", None
    # Quoted speech, questions, multiple subjects and unrecognised modifiers fail fullmatch.
    s = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", s).strip().rstrip(".!。")
    ranked = re.fullmatch(RANKED, s, re.I)
    if ranked:
        return "recommended", int(ranked.group("ko") or ranked.group("en"))
    for label, pattern in (("negative", NEG), ("conditional", CONDITIONAL),
                           ("recommended", POS), ("neutral", NEUTRAL)):
        if re.fullmatch(pattern, s, re.I):
            return label, None
    return "unknown", None


def recommendation(text: str, citations: list[dict], brand: Entity, rivals: list[Entity]) -> dict:
    evidence, signals, ranks, source_evidence = [], [], [], []
    source_heading = False
    unbound_context = False
    # Unbound conditions/negations, including separate introductory paragraphs,
    # must not turn into an unconditional recommendation after sentence splitting.
    for paragraph in re.split(r"\n\s*\n", text):
        units = re.split(r"\n|(?<=[.!?。])\s+", paragraph)
        dangling_context = bool(re.search(r'```|~~~|[“”"]|(?:^|\n)>\s', paragraph))
        paragraph_signals = []
        for raw in units:
            raw = raw.strip()
            if not raw:
                continue
            clean = visible_text(raw).replace("**", "").strip()
            heading = clean.lstrip("# ")
            if SOURCE_HEADING.fullmatch(heading):
                source_heading = True
                continue
            s = target_text(clean, brand)
            has_name = brand.first_pos(clean) is not None
            # Only explicit source entries, or bare labels under a source heading.
            source = re.fullmatch(
                r"(?:[-*+]\s*|\d+[.)]\s*)?(?:(?:출처|참고|Source|See)\s*:?\s*)?"
                r"TARGET\s*(?:공식\s*(?:홈페이지|사이트)(?:\s*참고)?|"
                r"(?:official\s+)?(?:website|documentation)|FAQ)\s*[.:]?", s, re.I)
            source = source or re.fullmatch(r"(?:출처|참고|Source|See)\s*:\s*TARGET[.]?", s, re.I)
            bare_source = source_heading and re.fullmatch(r"(?:[-*+]\s*|\d+[.)]\s*)?TARGET[.:]?", s)
            urls = URL.findall(raw)
            own_urls = brand.cited_in([{"url": u.rstrip(".,")} for u in urls])
            if has_name and (source or bare_source):
                source_evidence.append(raw)
                continue
            if own_urls:
                source_evidence.append(raw)
            if has_name:
                label, rank = classify_sentence(clean, brand, rivals)
                evidence.append(raw)
                paragraph_signals.append(label)
                if rank is not None:
                    ranks.append(rank)
            elif (not any(ent.first_pos(clean) is not None for ent in rivals)
                  and re.search(r"\b(?:if|unless|but|however|not|recommend\w*|avoid|only|"
                                r"example|quote|said|says|hypothetical)\b|"
                                r"추천|비추천|않|하지만|다만|라면|다면|경우|한해|조건|예시|인용|가정", clean, re.I)):
                dangling_context = True
            if clean.startswith("#"):
                source_heading = False
        unbound_context = unbound_context or dangling_context
        signals.extend(paragraph_signals)
    if signals and unbound_context:
        signals.append("unknown")
    cited_urls = brand.cited_in(citations)
    source_evidence.extend(u for u in cited_urls if u not in source_evidence)
    if not signals:
        # Legacy matching can also see a brand inside an unrelated URL. That alone
        # does not establish either a body mention or a source belonging to the brand.
        if brand.first_pos(text) is not None and not source_evidence:
            label = "unknown"
            source_evidence = [line for line in text.splitlines() if brand.first_pos(line) is not None]
        else:
            label = "source_only" if source_evidence else ("absent" if text.strip() else "unknown")
    elif "unknown" in signals:
        label = "unknown"
    elif "negative" in signals and any(s in signals for s in ("recommended", "conditional")):
        label = "mixed"
    elif "negative" in signals:
        label = "negative"
    elif "conditional" in signals:
        label = "conditional"
    elif "recommended" in signals:
        label = "recommended"
    else:
        label = "neutral"
    return {"body_mentioned": bool(evidence), "recommendation_label": label,
            "recommendation_evidence": evidence or source_evidence,
            "recommendation_source": "regex",
            "recommendation_rank": ranks[0] if label == "recommended" and len(set(ranks)) == 1 else None}


def load_recommendation_labels(path: str | None, raw_rows: list[dict],
                               brand: Entity, rivals: list[Entity]) -> dict:
    """Fail before writing output on malformed, stale, duplicate or unsupported labels.

    Evidence verification is structural, not an independent semantic judgement.
    Claude/the reviewer remains responsible for reading the complete raw answer.
    """
    if not path:
        return {}
    valid = {(r["query_id"], r["lang"], r["run"]): r for r in raw_rows if not r.get("error")}
    labels = {}
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                if not isinstance(item, dict) or set(item) != {"query_id", "lang", "run", "evidence", "label"}:
                    raise ValueError("필드는 query_id/lang/run/evidence/label이어야 합니다")
                if (not isinstance(item["query_id"], str) or not item["query_id"]
                        or item["lang"] not in ("ko", "en") or type(item["run"]) is not int or item["run"] < 1):
                    raise ValueError("잘못된 query_id/lang/run")
                key = (item["query_id"], item["lang"], item["run"])
                if key in labels or key not in valid:
                    raise ValueError("중복 키 또는 유효한 원문이 없는 키")
                label, evidence = item["label"], item["evidence"]
                if label not in LABELS or not isinstance(evidence, str):
                    raise ValueError("잘못된 label/evidence")
                raw = valid[key]
                text = raw.get("text", "")
                auto = recommendation(text, raw.get("citations") or [], brand, rivals)
                if evidence and evidence not in text and not (
                        label == "source_only" and evidence in brand.cited_in(raw.get("citations"))):
                    raise ValueError("근거가 마지막 유효 원문/자사 인용 URL에 없습니다")
                if label == "absent":
                    if auto["recommendation_label"] != "absent" or evidence:
                        raise ValueError("absent는 브랜드/출처가 없는 원문과 빈 근거가 필요합니다")
                elif label != "unknown":
                    if not evidence.strip():
                        raise ValueError("근거가 필요합니다")
                    if label == "source_only":
                        if brand.first_pos(evidence) is None or auto["recommendation_label"] != "source_only":
                            raise ValueError("대상 출처가 확인되지 않거나 본문 언급이 있습니다")
                    elif not auto["body_mentioned"] or not any(p.search(visible_text(evidence)) for p in brand.name_patterns):
                        raise ValueError("본문 및 근거에 대상 브랜드가 없습니다")
                labels[key] = item
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{path}:{line_no}: {exc}") from exc
    return labels


def main() -> None:
    ap = argparse.ArgumentParser(description="답변에서 언급·인용·순위 추출")
    ap.add_argument("--queries", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--recommendation-labels", help="선택적 recommendation_labels.jsonl (API 호출 없음)")
    args = ap.parse_args()

    spec = json.load(open(args.queries, encoding="utf-8"))
    brand = Entity(spec["brand"])
    rivals = [Entity(c) for c in spec.get("competitors", [])]
    groups = {q["id"]: q.get("group", "treatment") for q in spec["queries"]}

    raw_rows = latest_valid(args.raw)
    try:
        labels = load_recommendation_labels(args.recommendation_labels, raw_rows, brand, rivals)
    except (ValueError, OSError) as exc:
        ap.error(str(exc))

    rows, skipped = [], 0
    for r in raw_rows:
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
        context = recommendation(text, r.get("citations") or [], brand, rivals)
        manual = labels.get((r["query_id"], r["lang"], r["run"]))
        if manual:
            context["recommendation_regex"] = dict(context)
            context["recommendation_label"] = manual["label"]
            context["recommendation_evidence"] = [manual["evidence"]] if manual["evidence"] else []
            context["recommendation_source"] = "manual"
            if manual["label"] != "recommended":
                context["recommendation_rank"] = None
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
            **context,
        })

    with open(args.out, "w", encoding="utf-8") as f:
        for row in sorted(rows, key=lambda x: (x["query_id"], x["lang"], x["run"])):
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)}건 추출, 오류로 제외 {skipped}건 → {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
