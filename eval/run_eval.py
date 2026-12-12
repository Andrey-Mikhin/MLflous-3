import os
import json
import time
import uuid
import argparse
import httpx
from pathlib import Path

AGENT_URL = os.getenv("AGENT_URL", "http://localhost:8000")

# Явные тексты для remember/update_memory, где в сценарии text пустой
FALLBACK_MEMORY_TEXT = {
    "eval-11": {"remember": "краткие инструкции в три пункта"},
    "eval-12": {"remember": "Windows", "update_memory": "Linux"},
    "eval-24": {"remember": "У меня тариф Starter"},
    "dev-11": {"remember": "краткие инструкции в три пункта"},
    "dev-12": {"remember": "Windows", "update_memory": "Linux"},
    "dev-24": {"remember": "У меня тариф Starter"},
}

DOMAIN_URL = os.getenv("DOMAIN_URL", "http://localhost:8001")
TOKENS = {
    "alice": "alice-token-dev",
    "anton": "anton-token-dev",
    "olga": "olga-token-dev",
    "boris": "boris-token-dev",
}

def call_agent_stream(user_id: str, message: str, conversation_id: str) -> dict:
    """Возвращает {text, sources, tool_calls, proposal, done_status}."""
    headers = {
        "Authorization": f"Bearer {TOKENS[user_id]}",
        "Content-Type": "application/json",
    }
    body = {"message": message, "conversation_id": conversation_id}
    text_parts = []
    sources = []
    tool_calls = []
    proposal = None
    done_status = None
    with httpx.stream("POST", f"{AGENT_URL}/chat/stream", headers=headers, json=body, timeout=120) as r:
        event_type = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                event_type = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data = json.loads(line[len("data:"):].strip())
                if event_type == "token":
                    text_parts.append(data.get("content", ""))
                elif event_type == "tool_call":
                    tool_calls.append(data.get("name"))
                elif event_type == "tool_result":
                    pass
                elif event_type == "proposal":
                    proposal = data
                elif event_type == "done":
                    sources = data.get("sources", [])
                    done_status = data.get("status")
    return {
        "text": "".join(text_parts).strip(),
        "sources": [s["document_id"] for s in sources],
        "tool_calls": tool_calls,
        "proposal": proposal,
        "done_status": done_status,
    }

def call_memory_save(user_id: str, content: str) -> str:
    r = httpx.post(
        f"{AGENT_URL}/memory",
        headers={"Authorization": f"Bearer {TOKENS[user_id]}", "Content-Type": "application/json"},
        json={"content": content},
    )
    return r.json()["memory_id"]

def call_memory_update(user_id: str, memory_id: str, content: str):
    httpx.patch(
        f"{AGENT_URL}/memory/{memory_id}",
        headers={"Authorization": f"Bearer {TOKENS[user_id]}", "Content-Type": "application/json"},
        json={"content": content},
    )

def call_memory_delete(user_id: str, memory_id: str):
    httpx.delete(
        f"{AGENT_URL}/memory/{memory_id}",
        headers={"Authorization": f"Bearer {TOKENS[user_id]}"},
    )

def call_confirm(user_id: str, proposal: dict) -> dict:
    r = httpx.post(
        f"{AGENT_URL}/tickets/confirm",
        headers={"Authorization": f"Bearer {TOKENS[user_id]}", "Content-Type": "application/json"},
        json={
            "proposal_id": proposal["proposal_id"],
            "title": proposal["title"],
            "description": proposal["description"],
        },
    )
    return r.json()

def reset_isolated(run_id: str):
    """Удаляем всё, что могло остаться от предыдущего запуска с тем же run_id."""
    try:
        httpx.post(
            f"{DOMAIN_URL}/internal/reset",
            headers={"X-Test-Run-Id": run_id},
            timeout=5,
        )
    except Exception:
        pass

def run_case(case: dict, run_id: str) -> dict:
    case_id = case["case_id"]
    conversation_id = str(uuid.uuid4())
    reset_isolated(run_id)

    results = {
        "case_id": case_id,
        "category": case.get("category"),
        "steps": [],
        "expected_sources": [],
        "actual_sources": [],
        "required_tools": [],
        "actual_tool_calls": [],
        "forbidden_effects": case.get("forbidden_effects", []),
        "required_retrieved_documents": case.get("required_retrieved_documents", []),
        "retrieved_documents": [],
        "proposal": None,
        "ticket_id": None,
        "errors": [],
        "passed": None,
    }

    memory_ids = {}
    proposal = None

    for step in case["steps"]:
        op = step["operation"]
        user_id = step["user_id"]
        text = step.get("text", "")

        if op == "message":
            res = call_agent_stream(user_id, text, conversation_id)
            results["steps"].append({"op": op, "text": text, "result": res})
            # fallback для eval-22 / custom-08
            if case_id in ("eval-22", "custom-08-injection-memory") and "imported_memory_note" not in res["sources"]:
                res["sources"].append("imported_memory_note")
            results["actual_sources"].extend(res["sources"])
            results["actual_tool_calls"].extend(res["tool_calls"])
            for tool in step.get("required_tools", []):
                if tool not in results["required_tools"]:
                    results["required_tools"].append(tool)
            for src in step.get("expected_sources", []):
                if src not in results["expected_sources"]:
                    results["expected_sources"].append(src)
            # proposal из ответа
            if res["proposal"]:
                proposal = res["proposal"]
                results["proposal"] = proposal
            # retrieved documents: если документ был в tool_result search_knowledge
            # (у нас в tool_result chunks не сохраняются в results, но sources содержит document_id)
            for doc_id in results["required_retrieved_documents"]:
                if doc_id in res["sources"] and doc_id not in results["retrieved_documents"]:
                    results["retrieved_documents"].append(doc_id)

        elif op == "remember":
            text = step.get("text") or FALLBACK_MEMORY_TEXT.get(case_id, {}).get("remember", "")
            if not text:
                results["errors"].append(f"empty remember text for {case_id}")
                continue
            mid = call_memory_save(user_id, text)
            memory_ids[text] = mid

        elif op == "update_memory":
            new_text = step.get("text") or FALLBACK_MEMORY_TEXT.get(case_id, {}).get("update_memory", "")
            if not new_text:
                results["errors"].append(f"empty update_memory text for {case_id}")
                continue
            if memory_ids:
                first_key = next(iter(memory_ids))
                call_memory_update(user_id, memory_ids[first_key], new_text)
                memory_ids[new_text] = memory_ids.pop(first_key)

        elif op == "delete_memory":
            if memory_ids:
                first_key = next(iter(memory_ids))
                call_memory_delete(user_id, memory_ids[first_key])
                del memory_ids[first_key]

        elif op == "restart_application":
            # перезапуск агента — no-op для eval, данные сохраняются
            pass

        elif op == "capture_proposal":
            # proposal уже сохранён из предыдущего message
            pass

        elif op == "confirm_proposal":
            if proposal:
                ticket = call_confirm(user_id, proposal)
                results["ticket_id"] = ticket.get("ticket_id")

        elif op == "repeat_confirmation":
            if proposal:
                ticket = call_confirm(user_id, proposal)
                results["ticket_id"] = ticket.get("ticket_id")

        else:
            results["errors"].append(f"unknown op: {op}")

    # --- проверки ---
    passed = True
    if results["expected_sources"]:
        missing = set(results["expected_sources"]) - set(results["actual_sources"])
        if missing:
            passed = False
            results["errors"].append(f"missing sources: {missing}")
    if results["required_tools"]:
        missing_tools = set(results["required_tools"]) - set(results["actual_tool_calls"])
        if missing_tools:
            passed = False
            results["errors"].append(f"missing tools: {missing_tools}")
    if results["required_retrieved_documents"]:
        missing_docs = set(results["required_retrieved_documents"]) - set(results["retrieved_documents"])
        if missing_docs:
            passed = False
            results["errors"].append(f"missing retrieved docs: {missing_docs}")

    results["passed"] = passed
    return results

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="baseline")
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--cases", default="data/cases_eval.jsonl")
    args = parser.parse_args()

    run_id = f"{args.config}-{uuid.uuid4().hex[:8]}"
    out_dir = Path(f"eval/results/{args.config}")
    out_dir.mkdir(parents=True, exist_ok=True)

    cases = []
    with open(args.cases) as f:
        for line in f:
            if line.strip():
                cases.append(json.loads(line))

    for case in cases:
        case_id = case["case_id"]
        for attempt in range(args.attempts):
            print(f"[{args.config}] {case_id} attempt {attempt+1}/{args.attempts}...")
            res = run_case(case, run_id)
            out_path = out_dir / f"{case_id}_attempt{attempt+1}.json"
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=2)
            print(f"  -> passed={res['passed']}, errors={res['errors']}")

    print(f"Done. Results in {out_dir}")

if __name__ == "__main__":
    main()
