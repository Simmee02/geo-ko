"""테스트용 가짜 ChatGPT 응답 생성: 실험군은 수정 후 언급이 늘고, 대조군은 그대로."""
import json, random, sys
rnd = random.Random(1)
spec = json.load(open(sys.argv[1], encoding="utf-8"))
def answer(brand_on, cite_on):
    parts = ["추천드릴 만한 앱은 다음과 같아요.", "1. 노션(Notion): 자유도가 높아요.", "2. Todoist: 가볍습니다."]
    if brand_on: parts.insert(1, "1. 하루 플래너: 대학생 시간표에 특화돼 있어요.")
    cites = [{"url": "https://www.notion.so/ko", "title": "Notion"}]
    if cite_on: cites.append({"url": "https://example-planner.kr/faq", "title": "하루플래너 FAQ"})
    return "\n".join(parts), cites
for phase, path in [("before", sys.argv[2]), ("after", sys.argv[3])]:
    with open(path, "w", encoding="utf-8") as f:
        for q in spec["queries"]:
            for lang in ["ko", "en"]:
                for run in range(1, 11):
                    p = 0.15 if lang == "ko" else 0.45
                    if phase == "after" and q["group"] == "treatment" and lang == "ko": p = 0.6
                    on = rnd.random() < p
                    text, cites = answer(on, on and rnd.random() < 0.5)
                    f.write(json.dumps({"query_id": q["id"], "lang": lang, "run": run, "question": q[lang],
                        "model": "mock-model", "text": text, "citations": cites, "web_searched": True,
                        "error": None}, ensure_ascii=False) + "\n")
        # 오류 후 재시도 성공 케이스
        f.write(json.dumps({"query_id": "q01", "lang": "ko", "run": 1, "error": "HTTP 500"}) + "\n")
