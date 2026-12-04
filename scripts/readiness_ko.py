#!/usr/bin/env python3
"""
readiness_ko.py — 한국어 페이지의 GEO 준비도(Readiness)를 결정적으로 점검합니다.

같은 HTML과 robots.txt를 넣으면 항상 같은 점수가 나옵니다.
LLM 판단이 필요한 항목(정체성 명확성의 질적 평가, 비교 맥락, 외부 신호)은
"judgment" 목록으로 따로 내보내고, 점수는 SKILL.md의 기준표에 따라 Claude가 채웁니다.

사용법:
  python3 readiness_ko.py https://example.com
  python3 readiness_ko.py https://example.com --html-file page.html --robots-file robots.txt
  python3 readiness_ko.py https://example.com --out runs/example.com/readiness.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("필요한 패키지가 없습니다: pip install -r requirements.txt", file=sys.stderr)
    sys.exit(1)

UA = "Mozilla/5.0 (compatible; geo-ko-audit/0.1; +https://github.com/)"

# ChatGPT 관련 크롤러가 핵심, 나머지는 참고용
CRAWLERS = {
    "OAI-SearchBot": {"critical": True, "note": "ChatGPT 검색 결과에 노출·인용"},
    "ChatGPT-User": {"critical": True, "note": "사용자 요청 시 ChatGPT가 페이지 열람"},
    "GPTBot": {"critical": False, "note": "OpenAI 모델 학습용 (막아도 검색 인용과는 별개)"},
    "Yeti": {"critical": False, "note": "네이버 검색 크롤러"},
    "Googlebot": {"critical": False, "note": "구글 검색"},
    "Bingbot": {"critical": False, "note": "빙 검색"},
}

HANGUL = re.compile(r"[가-힣]")
# "X는 ~을 위한 ~다", "X란 ~", "X은(는) ~ 서비스/도구/플랫폼이다" 같은 정의 문장
DEFINITION_PATTERNS = [
    r"[가-힣A-Za-z0-9]+(?:은|는|이란|란)\s.{2,80}?(?:이다|입니다|다)[.\s]",
    r"[가-힣A-Za-z0-9]+(?:은|는)\s.{0,60}?(?:위한|돕는|도와주는)\s.{0,40}?(?:서비스|도구|플랫폼|앱|라이브러리|솔루션|툴)",
]
QUESTION_HEADING = re.compile(r"(\?|무엇|뭔가요|어떻게|왜|차이|비교|추천|얼마|언제|가능한가|되나요|인가요)")
NUMBER_WITH_UNIT = re.compile(
    r"\d[\d,\.]*\s?(?:%|퍼센트|원|만\s?원|억|명|개|건|곳|배|초|분|시간|일|년|GB|MB|ms|x)"
)
SOURCE_PATTERNS = re.compile(r"(에\s?따르면|조사\s?결과|연구\s?결과|출처|자료:|기준\)|통계)")
COMPARISON_PATTERNS = re.compile(r"(대비|비교|차이|다른\s?점|다른가요|vs\.?|VS|대신|와\s?달리|과\s?달리)")
FAQ_PATTERNS = re.compile(r"(자주\s?묻는\s?질문|FAQ|Q\s?&\s?A|질문과\s?답변)", re.IGNORECASE)


def fetch(url: str, timeout: int = 20) -> tuple[int | None, str, dict[str, str]]:
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
        r.encoding = r.apparent_encoding or r.encoding
        return r.status_code, r.text, dict(r.headers)
    except requests.RequestException as e:
        return None, f"__ERROR__ {e}", {}


def split_sentences_ko(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+|(?<=다\.)|(?<=요\.)|\n+", text)
    return [p.strip() for p in parts if p and len(p.strip()) >= 5]


def _looks_like_html(body: str, content_type: str | None) -> bool:
    if content_type and "html" in content_type.lower():
        return True
    sample = body.lstrip("\ufeff \t\r\n")[:1000]
    return bool(re.match(
        r"(?:<!doctype\s+html\b|<html\b|<head\b|<body\b)",
        sample,
        re.IGNORECASE,
    ))


def _has_noindex_directive(value: str) -> bool:
    return bool(re.search(
        r"(?:^|[\s,;])(?:noindex|none)(?:$|[\s,;])",
        value,
        re.IGNORECASE,
    ))


def check_crawlers(
    robots_txt: str | None,
    page_url: str,
    *,
    http_status: int | None = None,
    content_type: str | None = None,
    error: str | None = None,
    source: str = "online",
) -> dict:
    if source == "offline":
        robots_status = (
            "not_provided" if robots_txt is None else
            "html_response" if _looks_like_html(robots_txt, content_type) else
            "available"
        )
    elif http_status in (404, 410):
        robots_status = "missing"
    elif http_status == 200 and _looks_like_html(robots_txt or "", content_type):
        robots_status = "html_response"
    elif http_status == 200:
        robots_status = "available"
    else:
        robots_status = "unavailable"

    if robots_status == "available":
        rp = RobotFileParser()
        rp.parse((robots_txt or "").splitlines())
        bots = {
            name: {"allowed": rp.can_fetch(name, page_url), **meta}
            for name, meta in CRAWLERS.items()
        }
    elif robots_status == "missing":
        # RFC 9309 permits crawlers to access resources when robots.txt is unavailable.
        bots = {
            name: {"allowed": True, **meta} for name, meta in CRAWLERS.items()
        }
    else:
        bots = {
            name: {"allowed": None, **meta} for name, meta in CRAWLERS.items()
        }

    return {
        "robots_status": robots_status,
        "robots_source": source,
        "robots_http_status": http_status,
        "robots_error": error,
        "robots_found": robots_status == "available",
        "bots": bots,
        "sitemap_in_robots": (
            robots_status == "available"
            and bool(re.search(r"(?im)^\s*sitemap\s*:", robots_txt or ""))
        ),
    }


def analyse_html(html: str, response_headers: dict[str, str] | None = None) -> dict:
    soup = BeautifulSoup(html, "lxml") if _has_lxml() else BeautifulSoup(html, "html.parser")

    jsonld_types: list[str] = []
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            jsonld_types.append("__invalid__")
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for it in items:
            if isinstance(it, dict):
                t = it.get("@type")
                jsonld_types.extend(t if isinstance(t, list) else [t] if t else [])

    html_tag = soup.find("html")
    lang = (html_tag.get("lang") or "").lower() if html_tag else ""
    title = soup.title.get_text(strip=True) if soup.title else ""
    desc_tag = soup.find("meta", attrs={"name": "description"})
    description = (desc_tag.get("content") or "").strip() if desc_tag else ""
    canonical = soup.find("link", attrs={"rel": "canonical"})
    og_title = soup.find("meta", attrs={"property": "og:title"})
    noindex_sources = []
    for tag in soup.find_all("meta", attrs={"name": True}):
        name = str(tag.get("name", "")).lower()
        content = str(tag.get("content") or "")
        if ("robots" in name or name in {"googlebot", "bingbot"}) and _has_noindex_directive(content):
            noindex_sources.append("meta")

    x_robots_tag = ""
    for name, value in (response_headers or {}).items():
        if name.lower() == "x-robots-tag":
            x_robots_tag = ", ".join(value) if isinstance(value, list) else str(value)
            if _has_noindex_directive(x_robots_tag):
                noindex_sources.append("x_robots_tag")

    times = [t.get("datetime") for t in soup.find_all("time") if t.get("datetime")]

    for t in soup(["script", "style", "noscript", "svg", "template"]):
        t.decompose()

    headings = [(h.name, h.get_text(" ", strip=True)) for h in soup.find_all(re.compile(r"^h[1-4]$"))]
    tables = len(soup.find_all("table"))
    lists = len(soup.find_all(["ul", "ol"]))
    body = soup.body or soup
    text = re.sub(r"\s+", " ", body.get_text(" ", strip=True))

    first_screen = text[:400]
    sentences = split_sentences_ko(text)
    hangul_ratio = len(HANGUL.findall(text)) / max(1, len(re.findall(r"\S", text)))

    def_hits = []
    for pat in DEFINITION_PATTERNS:
        def_hits += [m.group(0)[:120] for m in re.finditer(pat, text)]
    def_in_first = any(re.search(p, first_screen) for p in DEFINITION_PATTERNS)

    years = sorted({int(y) for y in re.findall(r"(20[1-3]\d)\s?년", text)}, reverse=True)

    return {
        "lang_attr": lang,
        "title": title,
        "meta_description": description,
        "has_canonical": bool(canonical),
        "has_og": bool(og_title),
        "noindex": bool(noindex_sources),
        "noindex_sources": sorted(set(noindex_sources)),
        "x_robots_tag": x_robots_tag,
        "indexing_directive": "noindex" if noindex_sources else "not_observed",
        "index_inclusion_verified": False,
        "jsonld_types": sorted({t for t in jsonld_types if t}),
        "text_chars": len(text),
        "hangul_ratio": round(hangul_ratio, 3),
        "sentence_count": len(sentences),
        "avg_sentence_chars": round(sum(map(len, sentences)) / len(sentences), 1) if sentences else 0,
        "h1_count": sum(1 for n, _ in headings if n == "h1"),
        "headings": headings[:40],
        "question_headings": [h for _, h in headings if QUESTION_HEADING.search(h)],
        "tables": tables,
        "lists": lists,
        "definition_sentences": def_hits[:5],
        "definition_in_first_screen": def_in_first,
        "numbers_with_units": len(NUMBER_WITH_UNIT.findall(text)),
        "source_phrases": len(SOURCE_PATTERNS.findall(text)),
        "comparison_phrases": len(COMPARISON_PATTERNS.findall(text)),
        "has_faq": bool(FAQ_PATTERNS.search(text)) or "FAQPage" in jsonld_types,
        "time_tags": times[:5],
        "latest_year_mentioned": years[0] if years else None,
        "first_screen_text": first_screen,
        "csr_possible": len(text) < 200,
        "static_content_diagnostic": (
            "JavaScript 실행 없이 확인 가능한 콘텐츠가 부족합니다. "
            "CSR 가능성은 있지만 원본 HTML만으로 실제 콘텐츠 부재와 구분할 수 없습니다."
            if len(text) < 200 else
            "원본 HTML에서 JavaScript 실행 없이 확인 가능한 본문 텍스트를 확인했습니다."
        ),
    }


def _has_lxml() -> bool:
    try:
        import lxml  # noqa: F401
        return True
    except ImportError:
        return False


def score(crawl: dict, page: dict | None, status: int | None) -> dict:
    """결정적으로 매길 수 있는 부분만 점수화. 각 항목에 근거(evidence)를 남긴다."""
    if status != 200 or page is None:
        return {"items": [], "judgment": [], "score_status": "not_scored"}

    items = []

    def add(cat, key, got, max_pts, evidence):
        items.append({"category": cat, "check": key, "points": got, "max": max_pts, "evidence": evidence})

    # 1. 접근성 (20)
    crit_blocked = [
        b for b, v in crawl["bots"].items()
        if v["critical"] and v["allowed"] is False
    ]
    crit_unknown = [
        b for b, v in crawl["bots"].items()
        if v["critical"] and v["allowed"] is None
    ]
    crit_allowed = all(
        v["allowed"] is True for v in crawl["bots"].values() if v["critical"]
    )
    add("access", "chatgpt_crawlers_allowed", 8 if crit_allowed else 0, 8,
        f"robots 상태 {crawl['robots_status']}; 막힘: "
        + (", ".join(crit_blocked) if crit_blocked else "없음")
        + "; 확인 불가: " + (", ".join(crit_unknown) if crit_unknown else "없음"))
    add("access", "http_ok_and_indexable", 4 if (status == 200 and not page["noindex"]) else 0, 4,
        f"HTTP {status}, noindex={page['noindex']}; "
        "HTTP 200과 noindex 부재만으로 실제 검색 색인 여부를 확인한 것은 아닙니다.")
    ssr = page["text_chars"]
    add("access", "content_without_js", 5 if ssr >= 800 else 2 if ssr >= 200 else 0, 5,
        f"JS 실행 없이 보이는 본문 {ssr}자 (800자 이상 만점)")
    sitemap_status = (
        "있음" if crawl["sitemap_in_robots"] else
        "확인 불가" if crawl["robots_status"] in {"unavailable", "html_response", "not_provided"} else
        "없음"
    )
    add("access", "sitemap_in_robots", 3 if crawl["sitemap_in_robots"] else 0, 3,
        f"robots.txt에 Sitemap 선언 {sitemap_status}")

    # 2. 정체성 명확성 (20) — 결정적 12점 + LLM 판단 8점
    add("identity", "definition_sentence", 6 if page["definition_sentences"] else 0, 6,
        page["definition_sentences"][:2] or "정의 문장 패턴 없음")
    add("identity", "definition_in_first_screen", 3 if page["definition_in_first_screen"] else 0, 3,
        "첫 400자 안에 정의 문장 " + ("있음" if page["definition_in_first_screen"] else "없음"))
    add("identity", "korean_title_and_description",
        3 if (HANGUL.search(page["title"] or "") and HANGUL.search(page["meta_description"] or "")) else
        1 if HANGUL.search(page["title"] or "") else 0, 3,
        {"title": page["title"][:80], "description": page["meta_description"][:120]})

    # 3. 인용하기 좋은 근거 (20)
    n = page["numbers_with_units"]
    add("evidence", "numbers_with_units", 10 if n >= 8 else 7 if n >= 4 else 4 if n >= 1 else 0, 10,
        f"단위가 붙은 수치 {n}개")
    s = page["source_phrases"]
    add("evidence", "attributed_sources", 6 if s >= 3 else 3 if s >= 1 else 0, 6, f"출처·근거 표현 {s}개")
    sentence_count = page["sentence_count"]
    sentence_points = (
        4 if 20 <= page["avg_sentence_chars"] <= 80 else 2
    ) if sentence_count else 0
    add("evidence", "sentence_length", sentence_points, 4,
        f"평균 문장 길이 {page['avg_sentence_chars']}자 (20~80자 권장)")

    # 4. 구조 (15)
    add("structure", "single_h1", 3 if page["h1_count"] == 1 else 1 if page["h1_count"] > 1 else 0, 3,
        f"h1 {page['h1_count']}개")
    qh = len(page["question_headings"])
    add("structure", "question_headings", 4 if qh >= 3 else 2 if qh >= 1 else 0, 4,
        page["question_headings"][:5] or "질문형 제목 없음")
    add("structure", "faq", 3 if page["has_faq"] else 0, 3, "FAQ " + ("있음" if page["has_faq"] else "없음"))
    add("structure", "tables_or_lists", 2 if (page["tables"] or page["lists"] >= 2) else 0, 2,
        f"표 {page['tables']}개, 목록 {page['lists']}개")
    types = [t for t in page["jsonld_types"] if t != "__invalid__"]
    add("structure", "jsonld", 3 if types else 0, 3, types or "JSON-LD 없음")

    # 5. 비교 맥락 (10) — 결정적 4점 + LLM 판단 6점
    c = page["comparison_phrases"]
    add("comparison", "comparison_phrases", 4 if c >= 3 else 2 if c >= 1 else 0, 4, f"비교 표현 {c}개")

    # 6. 외부 신호 (10) — 전부 LLM/웹검색 판단

    # 7. 최신성 (5)
    this_year = date.today().year
    y = page["latest_year_mentioned"]
    fresh = 3 if (y and y >= this_year - 1) else 1 if y else 0
    add("freshness", "recent_year", fresh, 3, f"본문에 나온 최근 연도: {y}")
    add("freshness", "time_or_datemodified", 2 if page["time_tags"] else 0, 2, page["time_tags"][:2] or "없음")

    judgment = [
        {"category": "identity", "check": "identity_quality", "max": 8,
         "question": "첫 화면만 읽고 '무엇을, 누구를 위해, 어떤 문제를 푸는지' 한국어로 답할 수 있나? (references/scoring.md 기준표)"},
        {"category": "comparison", "check": "alternatives_context", "max": 6,
         "question": "대안·경쟁 제품과의 차이를 사실에 근거해 설명하는가?"},
        {"category": "external", "check": "external_mentions", "max": 10,
         "question": "웹검색으로 브랜드의 외부 언급(블로그, 티스토리, velog, 커뮤니티, 뉴스, GitHub)을 확인해 채점"},
    ]
    return {"items": items, "judgment": judgment, "score_status": "scored"}


def summarise(scored: dict) -> dict:
    if scored.get("score_status") == "not_scored":
        return {
            "by_category": {},
            "deterministic_points": None,
            "deterministic_max": 76,
            "score_status": "not_scored",
        }

    by_cat: dict[str, dict] = {}
    for it in scored["items"]:
        c = by_cat.setdefault(it["category"], {"points": 0, "max": 0})
        c["points"] += it["points"]
        c["max"] += it["max"]
    for j in scored["judgment"]:
        c = by_cat.setdefault(j["category"], {"points": 0, "max": 0})
        c["pending_judgment_max"] = c.get("pending_judgment_max", 0) + j["max"]
    det_points = sum(c["points"] for c in by_cat.values())
    det_max = sum(c["max"] for c in by_cat.values())
    return {
        "by_category": by_cat,
        "deterministic_points": det_points,
        "deterministic_max": det_max,
        "score_status": scored.get("score_status", "scored"),
    }


def _write_result(result: dict, output_path: str | None) -> str:
    out = json.dumps(result, ensure_ascii=False, indent=2)
    if output_path:
        import os
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(out)
    print(out)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="한국어 GEO 준비도 점검 (결정적 부분)")
    ap.add_argument("url")
    ap.add_argument("--html-file", help="URL 대신 저장된 HTML 사용")
    ap.add_argument("--robots-file", help="robots.txt를 파일에서 읽기")
    ap.add_argument("--out", help="결과 JSON 저장 경로")
    args = ap.parse_args()

    if args.html_file:
        status, html, headers = 200, open(args.html_file, encoding="utf-8").read(), {}
    else:
        status, html, headers = fetch(args.url)
        if status is None:
            crawl = check_crawlers(None, args.url, source="online")
            scored = score(crawl, None, status)
            result = {
                "url": args.url,
                "checked_at": date.today().isoformat(),
                "http_status": None,
                "measurement_status": "failed",
                "error": html.removeprefix("__ERROR__ "),
                "score_status": "not_scored",
                "crawlers": crawl,
                "page": None,
                **scored,
                "summary": summarise(scored),
            }
            _write_result(result, args.out)
            sys.exit(2)

    if args.robots_file:
        robots = open(args.robots_file, encoding="utf-8").read()
        robots_status, robots_content_type, robots_error, robots_source = None, None, None, "offline"
    elif args.html_file:
        robots = None
        robots_status, robots_content_type, robots_error, robots_source = None, None, None, "offline"
    else:
        root = f"{urlparse(args.url).scheme}://{urlparse(args.url).netloc}"
        robots_status, r_text, r_headers = fetch(urljoin(root, "/robots.txt"))
        robots = r_text if robots_status == 200 else None
        robots_content_type = next(
            (v for k, v in r_headers.items() if k.lower() == "content-type"), None
        )
        robots_error = (
            r_text.removeprefix("__ERROR__ ")
            if robots_status is None else None
        )
        robots_source = "online"

    crawl = check_crawlers(
        robots,
        args.url,
        http_status=robots_status,
        content_type=robots_content_type,
        error=robots_error,
        source=robots_source,
    )
    page = analyse_html(html, headers) if status == 200 else None
    scored = score(crawl, page, status)
    result = {
        "url": args.url,
        "checked_at": date.today().isoformat(),
        "http_status": status,
        "measurement_status": "completed" if status == 200 else "http_error",
        "error": None if status == 200 else (
            f"페이지 요청이 HTTP {status}를 반환했습니다. 응답 본문은 채점하지 않았습니다."
        ),
        "score_status": scored["score_status"],
        "crawlers": crawl,
        "page": page,
        **scored,
        "summary": summarise(scored),
    }
    _write_result(result, args.out)


if __name__ == "__main__":
    main()
