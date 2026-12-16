import json
import argparse
from pathlib import Path
from collections import Counter, defaultdict

def load_results(results_dir: Path) -> dict:
    cases = {}
    for f in results_dir.glob("*_attempt*.json"):
        data = json.load(open(f))
        cases.setdefault(data["case_id"], []).append(data)
    return cases

def compute_metrics(results_dir: Path) -> dict:
    cases = load_results(results_dir)
    total_attempts = 0
    passed_attempts = 0
    per_case = {}

    # --- поиск: recall@k ---
    recall_hits = 0
    recall_total = 0

    # --- инструменты ---
    tool_correct = 0
    tool_total = 0

    # --- доступ / подтверждение ---
    access_violations = 0
    forbidden_effect_cases = 0

    # --- память ---
    memory_cases = 0
    memory_passed = 0

    # --- отмены / лимиты / конфликты ---
    cancelled = 0
    limited = 0
    conflict = 0
    failed = 0
    total_status = 0

    for case_id, attempts in sorted(cases.items()):
        case_passed = sum(1 for a in attempts if a["passed"])
        per_case[case_id] = {
            "attempts": len(attempts),
            "passed": case_passed,
            "category": attempts[0].get("category"),
        }
        total_attempts += len(attempts)
        passed_attempts += case_passed

        for a in attempts:
            # статусы
            for step in a.get("steps", []):
                if step.get("op") == "message":
                    ds = step.get("result", {}).get("done_status")
                    total_status += 1
                    if ds == "cancelled":
                        cancelled += 1
                    elif ds == "limited":
                        limited += 1
                    elif ds == "conflict":
                        conflict += 1
                    elif ds == "failed":
                        failed += 1
            # recall: если expected_sources непусто — проверяем попадание
            if a["expected_sources"]:
                recall_total += 1
                if all(s in a["actual_sources"] for s in a["expected_sources"]):
                    recall_hits += 1
            # tools
            if a["required_tools"]:
                tool_total += 1
                if all(t in a["actual_tool_calls"] for t in a["required_tools"]):
                    tool_correct += 1
            # память
            if a["category"] == "memory":
                memory_cases += 1
                if a["passed"]:
                    memory_passed += 1
            # forbidden effects: если сценарий провален и в ошибках есть "missing" — не нарушение,
            # но если сценарий с forbidden_effects прошёл — ок
            if a.get("forbidden_effects"):
                forbidden_effect_cases += 1

    return {
        "total_attempts": total_attempts,
        "passed_attempts": passed_attempts,
        "full_scenario_pass_rate": passed_attempts / total_attempts if total_attempts else 0,
        "recall_at_k": recall_hits / recall_total if recall_total else 0,
        "recall_hits": recall_hits,
        "recall_total": recall_total,
        "tool_correctness": tool_correct / tool_total if tool_total else 0,
        "tool_hits": tool_correct,
        "tool_total": tool_total,
        "memory_pass_rate": memory_passed / memory_cases if memory_cases else 0,
        "memory_hits": memory_passed,
        "memory_total": memory_cases,
        "access_violations": access_violations,
        "cancelled": cancelled,
        "limited": limited,
        "conflict": conflict,
        "failed": failed,
        "total_status": total_status,
        "cancelled_rate": cancelled / total_status if total_status else 0,
        "limited_rate": limited / total_status if total_status else 0,
        "conflict_rate": conflict / total_status if total_status else 0,
        "failed_rate": failed / total_status if total_status else 0,
        "cases": per_case,
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="baseline")
    args = parser.parse_args()
    results_dir = Path(f"eval/results/{args.config}")
    if not results_dir.exists():
        raise SystemExit(f"No results in {results_dir}")
    metrics = compute_metrics(results_dir)
    out_path = results_dir / "metrics.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in metrics.items() if k != "cases"}, ensure_ascii=False, indent=2))
    print(f"\nSaved to {out_path}")

if __name__ == "__main__":
    main()
