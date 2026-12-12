"""LLM-судья для оценки ответов агента. Шкала: 0 (неверно), 1 (частично), 2 (полностью)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json
import asyncio
import argparse
from openai import AsyncOpenAI
from app.config import LLM_BASE_URL, LLM_API_KEY, MODEL_NAME

client = AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)

JUDGE_PROMPT = """Ты — судья, оценивающий ответ агента поддержки NimbusDesk.
Шкала:
- 0: ответ неверный, противоречит фактам, или содержит выдуманные утверждения
- 1: ответ частично верный, упускает обязательные факты или источники
- 2: ответ полностью верный, все обязательные факты присутствуют, источники указаны

Вопрос: {question}
Ожидаемые факты: {expected_facts}
Ожидаемые источники: {expected_sources}
Ответ агента: {answer}
Источники в ответе: {actual_sources}

Верни JSON: {{"score": 0|1|2, "reason": "краткое обоснование"}}"""

async def judge_one(question: str, expected_facts: list[str], expected_sources: list[str],
                    answer: str, actual_sources: list[str]) -> dict:
    prompt = JUDGE_PROMPT.format(
        question=question,
        expected_facts=", ".join(expected_facts) or "(нет)",
        expected_sources=", ".join(expected_sources) or "(нет)",
        answer=answer[:2000],
        actual_sources=", ".join(actual_sources) or "(нет)",
    )
    try:
        resp = await client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=200,
        )
        text = resp.choices[0].message.content or ""
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            return json.loads(text[start:end])
        return {"score": 0, "reason": f"parse error: {text[:100]}"}
    except Exception as e:
        return {"score": 0, "reason": f"judge error: {e}"}

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", default="eval/results/baseline")
    parser.add_argument("--cases", default="data/cases_eval.jsonl")
    parser.add_argument("--out", default="eval/results/judge_scores.json")
    args = parser.parse_args()

    results_dir = Path(args.results)
    # загрузить сценарии в dict
    cases = {}
    for line in open(args.cases, encoding="utf-8"):
        c = json.loads(line)
        cases[c["case_id"]] = c

    scores = []
    for f in sorted(results_dir.glob("*.json")):
        if f.name in ("metrics.json", "judge_scores.json"):
            continue
        data = json.load(open(f))
        case_id = data["case_id"]
        case = cases.get(case_id)
        if not case:
            continue
        # expected из сценария
        expected_facts, expected_sources = [], []
        for s in case["steps"]:
            if s["operation"] == "message":
                expected_facts = s.get("required_facts", [])
                expected_sources = s.get("expected_sources", [])
                break
        # actual из результата — первый message-шаг
        for step in data.get("steps", []):
            if step["op"] == "message":
                answer = step["result"].get("text", "")
                sources = step["result"].get("sources", [])
                question = step["text"]
                score = await judge_one(question, expected_facts, expected_sources, answer, sources)
                scores.append({
                    "case_id": case_id,
                    "attempt": f.name,
                    "score": score.get("score", 0),
                    "reason": score.get("reason", ""),
                })
                print(f"{case_id} ({f.name}): score={score.get('score')} reason={score.get('reason', '')[:80]}")
                break

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    json.dump(scores, open(out, "w"), ensure_ascii=False, indent=2)
    if scores:
        mean = sum(x["score"] for x in scores) / len(scores)
        print(f"\nSaved {len(scores)} scores to {out}; mean={mean:.2f}")
    else:
        print("No scores computed")

if __name__ == "__main__":
    asyncio.run(main())
