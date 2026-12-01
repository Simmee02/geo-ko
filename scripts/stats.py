#!/usr/bin/env python3
"""
stats.py — 추출 결과로 노출도 점수, 신뢰구간, 언어 격차, 전후 비교를 계산합니다.

노출도 점수 (0~100) = 100 × (언급률 0.40 + 인용률 0.30 + 순위점수 0.15 + 정확도 0.15)
  - 순위점수: 답변에 나온 브랜드 중 1번째면 1, k번째면 1/k, 언급 안 되면 0
  - 정확도: accuracy.jsonl(선택)이 있을 때만. 없으면 나머지 가중치를 0.85로 나눠 정규화
신뢰구간: 같은 질문의 반복 답변은 서로 비슷하므로, 질문 단위로 다시 뽑는 부트스트랩(95%)을 씁니다.

사용법:
  # 한 번의 측정 요약
  python3 stats.py summary --results runs/x/2026-12-01-baseline/results.jsonl \
      [--accuracy runs/x/2026-12-01-baseline/accuracy.jsonl] [--json-out summary.json]

  # 전후 비교 (실험군/대조군 이중차분)
  python3 stats.py compare --before runs/x/A/results.jsonl --after runs/x/B/results.jsonl \
      [--lang ko] [--json-out compare.json]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import defaultdict

WEIGHTS = {"mention": 0.40, "cite": 0.30, "rank": 0.15, "accuracy": 0.15}
BOOT = 2000
SEED = 20261201


def load(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def attach_accuracy(rows: list[dict], acc_path: str | None) -> bool:
    if not acc_path:
        return False
    labels = {(a["query_id"], a["lang"], a["run"]): a.get("accurate") for a in load(acc_path)}
    for r in rows:
        r["accurate"] = labels.get((r["query_id"], r["lang"], r["run"]))
    return True


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def metrics(rows: list[dict], use_acc: bool) -> dict:
    n = len(rows)
    if n == 0:
        return {"n": 0}
    mention = sum(r["mentioned"] for r in rows) / n
    cite = sum(r["cited"] for r in rows) / n
    rank = sum((1 / r["rank"]) if r["rank"] else 0 for r in rows) / n
    out = {"n": n, "mention_rate": mention, "citation_rate": cite, "rank_score": rank}
    w = dict(WEIGHTS)
    acc_vals = [r.get("accurate") for r in rows if r["mentioned"] and r.get("accurate") is not None]
    if use_acc and acc_vals:
        acc = sum(acc_vals) / len(acc_vals)
        out["accuracy"] = acc
        out["accuracy_n"] = len(acc_vals)
        score = w["mention"] * mention + w["cite"] * cite + w["rank"] * rank + w["accuracy"] * acc
    else:
        score = (w["mention"] * mention + w["cite"] * cite + w["rank"] * rank) / (1 - w["accuracy"])
    out["visibility"] = 100 * score
    return out


def by_query(rows: list[dict]) -> dict[str, list[dict]]:
    g = defaultdict(list)
    for r in rows:
        g[r["query_id"]].append(r)
    return g


def boot_ci(rows: list[dict], use_acc: bool, key: str) -> tuple[float, float]:
    groups = by_query(rows)
    ids = sorted(groups)
    if len(ids) < 2:
        return (float("nan"), float("nan"))
    rnd = random.Random(SEED)
    vals = []
    for _ in range(BOOT):
        sample = [r for qid in rnd.choices(ids, k=len(ids)) for r in groups[qid]]
        m = metrics(sample, use_acc)
        vals.append(m.get(key, 0.0))
    vals.sort()
    return (vals[int(0.025 * BOOT)], vals[int(0.975 * BOOT) - 1])


def describe(rows: list[dict], use_acc: bool) -> dict:
    m = metrics(rows, use_acc)
    if m["n"] == 0:
        return m
    m["visibility_ci95"] = boot_ci(rows, use_acc, "visibility")
    k = sum(r["mentioned"] for r in rows)
    m["mention_rate_wilson95"] = wilson(k, len(rows))
    return m


def summary(args) -> dict:
    rows = load(args.results)
    use_acc = attach_accuracy(rows, args.accuracy)
    out: dict = {"overall": describe(rows, use_acc), "by_lang": {}, "by_group": {}, "by_query": {}}
    for lang in sorted({r["lang"] for r in rows}):
        out["by_lang"][lang] = describe([r for r in rows if r["lang"] == lang], use_acc)
    for grp in sorted({r["group"] for r in rows}):
        sub = [r for r in rows if r["group"] == grp]
        out["by_group"][grp] = {lang: describe([r for r in sub if r["lang"] == lang], use_acc)
                                for lang in sorted({r["lang"] for r in sub})}
    if "ko" in out["by_lang"] and "en" in out["by_lang"]:
        out["language_gap"] = {
            "visibility_en_minus_ko": out["by_lang"]["en"]["visibility"] - out["by_lang"]["ko"]["visibility"],
            "mention_en_minus_ko": out["by_lang"]["en"]["mention_rate"] - out["by_lang"]["ko"]["mention_rate"],
        }
    for qid, qrows in sorted(by_query(rows).items()):
        out["by_query"][qid] = {lang: round(100 * sum(r["mentioned"] for r in qrows if r["lang"] == lang)
                                            / max(1, sum(1 for r in qrows if r["lang"] == lang)), 1)
                                for lang in sorted({r["lang"] for r in qrows})}
    comp = defaultdict(int)
    for r in rows:
        for c in r["competitors_mentioned"]:
            comp[c] += 1
    out["competitor_mentions"] = dict(sorted(comp.items(), key=lambda x: -x[1]))
    out["models_seen"] = sorted({str(r.get("model")) for r in rows})
    return out


def compare(args) -> dict:
    before = [r for r in load(args.before) if not args.lang or r["lang"] == args.lang]
    after = [r for r in load(args.after) if not args.lang or r["lang"] == args.lang]
    for r in before + after:
        r.setdefault("accurate", None)

    def vis(rows):
        return metrics(rows, False).get("visibility", 0.0) if rows else 0.0

    def ment(rows):
        return metrics(rows, False).get("mention_rate", 0.0) if rows else 0.0

    groups = sorted({r["group"] for r in before + after})
    res: dict = {"lang": args.lang or "all", "by_group": {},
                 "note": "정확도 라벨은 기간마다 기준이 달라질 수 있어 비교에서는 제외합니다."}
    gb = {g: by_query([r for r in before if r["group"] == g]) for g in groups}
    ga = {g: by_query([r for r in after if r["group"] == g]) for g in groups}

    for g in groups:
        b = [r for r in before if r["group"] == g]
        a = [r for r in after if r["group"] == g]
        res["by_group"][g] = {
            "before_visibility": vis(b), "after_visibility": vis(a), "delta_visibility": vis(a) - vis(b),
            "before_mention": ment(b), "after_mention": ment(a), "delta_mention": ment(a) - ment(b),
            "n_before": len(b), "n_after": len(a),
        }

    # 질문을 짝지어(같은 질문의 전/후) 다시 뽑는 부트스트랩
    rnd = random.Random(SEED)

    def paired_delta(g: str) -> float:
        ids = sorted(set(gb[g]) & set(ga[g]))
        pick = rnd.choices(ids, k=len(ids))
        b = [r for q in pick for r in gb[g][q]]
        a = [r for q in pick for r in ga[g][q]]
        return vis(a) - vis(b)

    for g in groups:
        if len(set(gb[g]) & set(ga[g])) >= 2:
            vals = sorted(paired_delta(g) for _ in range(BOOT))
            res["by_group"][g]["delta_visibility_ci95"] = (vals[int(0.025 * BOOT)], vals[int(0.975 * BOOT) - 1])

    if "treatment" in groups and "control" in groups:
        did = res["by_group"]["treatment"]["delta_visibility"] - res["by_group"]["control"]["delta_visibility"]
        ok = all(len(set(gb[g]) & set(ga[g])) >= 2 for g in ("treatment", "control"))
        res["diff_in_diff_visibility"] = did
        if ok:
            vals = sorted(paired_delta("treatment") - paired_delta("control") for _ in range(BOOT))
            lo, hi = vals[int(0.025 * BOOT)], vals[int(0.975 * BOOT) - 1]
            res["diff_in_diff_ci95"] = (lo, hi)
            res["verdict"] = ("실험군이 대조군보다 유의하게 올랐습니다" if lo > 0 else
                              "실험군이 대조군보다 유의하게 내려갔습니다" if hi < 0 else
                              "차이가 신뢰구간 안에 0을 포함합니다. 효과가 있다고 말하기 어렵습니다")
    small = [g for g in groups if len(set(gb[g]) & set(ga[g])) < 5]
    if small:
        res["small_sample_warning"] = (f"질문이 5개 미만인 그룹이 있습니다({', '.join(small)}). "
                                       "신뢰구간을 믿기 어렵습니다. 그룹당 질문 10개 이상을 권장합니다.")
    res["models_before"] = sorted({str(r.get("model")) for r in before})
    res["models_after"] = sorted({str(r.get("model")) for r in after})
    if res["models_before"] != res["models_after"]:
        res["warning"] = "전후 모델이 다릅니다. 변화의 원인을 콘텐츠 수정으로 단정하지 마세요."
    return res


def fmt(x, pct=False):
    if isinstance(x, (list, tuple)):
        return "[" + ", ".join(fmt(v, pct) for v in x) + "]"
    if isinstance(x, float):
        return f"{x * 100:.1f}%" if pct else f"{x:.1f}"
    return str(x)


def print_summary(s: dict) -> None:
    print("| 범위 | n | 노출도 (95% CI) | 언급률 | 인용률 | 순위점수 |")
    print("|---|---|---|---|---|---|")
    rows = [("전체", s["overall"])] + [(f"언어 {k}", v) for k, v in s["by_lang"].items()]
    for g, langs in s["by_group"].items():
        rows += [(f"{g} / {k}", v) for k, v in langs.items()]
    for name, m in rows:
        if m.get("n"):
            print(f"| {name} | {m['n']} | {fmt(m['visibility'])} {fmt(m['visibility_ci95'])} | "
                  f"{fmt(m['mention_rate'], True)} | {fmt(m['citation_rate'], True)} | {m['rank_score']:.2f} |")
    if "language_gap" in s:
        print(f"\n언어 격차(영어−한국어): 노출도 {fmt(s['language_gap']['visibility_en_minus_ko'])}점, "
              f"언급률 {fmt(s['language_gap']['mention_en_minus_ko'], True)}")


def print_compare(c: dict) -> None:
    print(f"언어: {c['lang']}")
    print("| 그룹 | 전 | 후 | 변화 (95% CI) |")
    print("|---|---|---|---|")
    for g, m in c["by_group"].items():
        print(f"| {g} | {fmt(m['before_visibility'])} | {fmt(m['after_visibility'])} | "
              f"{fmt(m['delta_visibility'])} {fmt(m.get('delta_visibility_ci95', ''))} |")
    if "diff_in_diff_visibility" in c:
        print(f"\n이중차분(실험군 변화 − 대조군 변화): {fmt(c['diff_in_diff_visibility'])}점 "
              f"{fmt(c.get('diff_in_diff_ci95', ''))}")
    if "verdict" in c:
        print(f"판정: {c['verdict']}")
    for k in ("warning", "small_sample_warning"):
        if k in c:
            print(f"주의: {c[k]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="노출도 통계")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("summary")
    s.add_argument("--results", required=True)
    s.add_argument("--accuracy")
    s.add_argument("--json-out")
    c = sub.add_parser("compare")
    c.add_argument("--before", required=True)
    c.add_argument("--after", required=True)
    c.add_argument("--lang", default="ko")
    c.add_argument("--json-out")
    args = ap.parse_args()

    if args.cmd == "summary":
        out = summary(args)
        print_summary(out)
    else:
        out = compare(args)
        print_compare(out)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(f"\nJSON 저장: {args.json_out}", file=sys.stderr)


if __name__ == "__main__":
    main()
