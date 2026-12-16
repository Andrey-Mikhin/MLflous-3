import os
import re
import json
import time
import asyncio
from openai import AsyncOpenAI
from app.tools import TOOL_SCHEMAS, execute_tool
from app.config import LLM_BASE_URL, LLM_API_KEY, MODEL_NAME, load_config
from app.memory import search_memory
from app.tracing import get_tracer

client = AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)

REASONING_RE = re.compile(r"<\|channel>.*?<channel\|>", re.DOTALL)

def load_system_prompt() -> str:
    with open("app/prompts/system.txt", encoding="utf-8") as f:
        return f.read()

def clean_text(text: str) -> str:
    return REASONING_RE.sub("", text).strip()

def _estimate_tokens(text: str) -> int:
    """Грубая оценка: 1 токен ≈ 4 символа для русского/английского."""
    return max(1, len(text) // 4)

def truncate_context(system_prompt: str, history: list[dict], user_message: str,
                     memory_facts: list[dict], max_tokens: int = 12000) -> tuple[str, list[dict], str]:
    """Усечение контекста при переполнении.
    Приоритет: system → user → memory → history (старые отбрасываются первыми).
    Возвращает (system_prompt, history, user_message) — усечённые.
    """
    base = _estimate_tokens(system_prompt) + _estimate_tokens(user_message)
    if base >= max_tokens:
        allowed = max_tokens - _estimate_tokens(user_message) - 100
        if allowed < 500:
            allowed = 500
        system_prompt = system_prompt[:allowed * 4]
        return system_prompt, [], user_message

    budget = max_tokens - base

    memory_text = ""
    if memory_facts:
        memory_text = "\n".join(f"- {m['content']}" for m in memory_facts)
        mem_tokens = _estimate_tokens(memory_text)
        if mem_tokens <= budget:
            budget -= mem_tokens
        else:
            allowed = max(0, budget - 50)
            memory_text = memory_text[:allowed * 4]
            budget = 0

    kept = []
    for msg in reversed(history):
        msg_tokens = _estimate_tokens(msg["content"])
        if msg_tokens <= budget:
            kept.insert(0, msg)
            budget -= msg_tokens
        else:
            break

    return system_prompt, kept, user_message


async def call_llm_with_retry(messages, tools, cfg, max_attempts: int = 3):
    """Вызов LLM с retry при 429/5xx/таймауте. Экспоненциальная задержка 1с→2с→4с."""
    import openai as _openai
    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            kwargs = dict(
                model=MODEL_NAME,
                messages=messages,
                temperature=cfg["model"]["temperature"],
                max_tokens=cfg["model"]["max_output_tokens"],
            )
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"
            return await client.chat.completions.create(**kwargs)
        except _openai.RateLimitError as e:
            last_err = f"429 rate limit: {e}"
        except _openai.APIStatusError as e:
            if 500 <= getattr(e, "status_code", 0) < 600:
                last_err = f"{e.status_code} server error: {e}"
            else:
                raise
        except (_openai.APIConnectionError, _openai.APITimeoutError, asyncio.TimeoutError) as e:
            last_err = f"timeout/connection: {e}"
        except Exception:
            raise
        if attempt < max_attempts:
            delay = 2 ** (attempt - 1)
            print(f"[retry] attempt {attempt} failed: {last_err}; sleep {delay}s", flush=True)
            await asyncio.sleep(delay)
    raise RuntimeError(f"LLM failed after {max_attempts} attempts: {last_err}")


async def run_agent(
    user_message: str,
    user_ctx: dict,
    conversation_history: list[dict] | None = None,
    confirmed_proposal_id: str | None = None,
    config: dict | None = None,
):
    tracer = get_tracer()
    cfg = config or load_config()
    limits = cfg["limits"]
    max_llm_calls = limits["max_llm_calls"]
    max_tool_calls = limits["max_tool_calls"]

    # ---- ПАМЯТЬ ----
    try:
        memory_facts = search_memory(user_ctx["user_id"], user_message, top_k=3)
    except Exception:
        memory_facts = []

    system_prompt = load_system_prompt()
    if memory_facts:
        memory_block = "\n\n[ПАМЯТЬ ПОЛЬЗОВАТЕЛЯ]\n" + "\n".join(
            f"- {m['content']}" for m in memory_facts
        ) + "\n[/ПАМЯТЬ]\nИспользуй эти факты, если они релевантны вопросу."
        system_prompt = system_prompt + memory_block

    # --- бюджет контекста ---
    max_input = limits.get("max_input_tokens", 12000)
    system_prompt, history, user_message = truncate_context(
        system_prompt, conversation_history or [], user_message, memory_facts, max_input
    )

    messages = [{"role": "system", "content": system_prompt}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": user_message})

    llm_calls = 0
    tool_calls_count = 0
    sources: list[dict] = []
    searched_queries: set[str] = set()
    start = time.time()
    total_tokens = 0

    while llm_calls < max_llm_calls:
        llm_calls += 1
        try:
            with tracer.start_as_current_span("llm.call") as span:
                span.set_attribute("llm.model", MODEL_NAME)
                span.set_attribute("llm.prompt_version", cfg.get("prompt_version", "unknown"))
                span.set_attribute("llm.temperature", cfg["model"]["temperature"])
                span.set_attribute("llm.max_tokens", cfg["model"]["max_output_tokens"])
                span.set_attribute("llm.call_index", llm_calls)
                # обезличенный снимок контекста (без секретов, только роли и усечённый текст)
                snapshot = [
                    {"role": m.get("role", "?"), "content": (m.get("content") or "")[:200]}
                    for m in messages
                ]
                span.set_attribute(
                    "llm.context_snapshot",
                    json.dumps(snapshot, ensure_ascii=False)[:1000],
                )
                _llm_t0 = time.time()
                resp = await call_llm_with_retry(messages, TOOL_SCHEMAS, cfg)
                span.set_attribute("llm.ttft_ms", int((time.time() - _llm_t0) * 1000))
                if resp.usage:
                    span.set_attribute("llm.input_tokens", resp.usage.prompt_tokens)
                    span.set_attribute("llm.output_tokens", resp.usage.completion_tokens)
                    span.set_attribute("llm.total_tokens", resp.usage.total_tokens)
                    total_tokens += resp.usage.total_tokens
                span.set_attribute("llm.has_tool_calls", bool(resp.choices[0].message.tool_calls))
        except Exception as e:
            yield {"type": "done", "status": "failed", "error": str(e),
                   "sources": sources, "tokens": total_tokens}
            return

        msg = resp.choices[0].message

        if msg.tool_calls:
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                    for tc in msg.tool_calls
                ],
            })
            for tc in msg.tool_calls:
                if tool_calls_count >= max_tool_calls:
                    yield {"type": "done", "status": "limited",
                           "error": "tool call limit reached",
                           "sources": sources, "tokens": total_tokens}
                    return
                tool_calls_count += 1
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}

                if name == "search_knowledge":
                    q = args.get("query", "").strip().lower()
                    if q in searched_queries:
                        yield {"type": "tool_result", "name": name,
                               "result": {"skipped": "duplicate query"}}
                        messages.append({
                            "role": "tool", "tool_call_id": tc.id,
                            "content": json.dumps({"skipped": "duplicate query"}),
                        })
                        continue
                    searched_queries.add(q)
                    yield {"type": "search_start"}

                yield {"type": "tool_call", "name": name, "args": args}
                with tracer.start_as_current_span(f"tool.{name}") as span:
                    span.set_attribute("tool.name", name)
                    span.set_attribute("tool.args", json.dumps(args, ensure_ascii=False)[:500])
                    result = await execute_tool(name, args, user_ctx, confirmed_proposal_id)
                    span.set_attribute("tool.result_size", len(json.dumps(result)))

                if name == "create_ticket" and "proposal_id" in result:
                    yield {"type": "proposal", **result}

                if name == "search_knowledge" and "chunks" in result:
                    for ch in result["chunks"]:
                        sources.append({
                            "document_id": ch["document_id"],
                            "version": ch["version"],
                            "score": ch["score"],
                            "suspicious": ch.get("suspicious", False),
                        })

                yield {"type": "tool_result", "name": name, "result": result}
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, ensure_ascii=False),
                })
            continue

        content = clean_text(msg.content or "")
        for word in content.split(" "):
            yield {"type": "token", "content": word + " "}
            await asyncio.sleep(0.01)
        yield {"type": "done", "status": "completed",
               "sources": sources, "tokens": total_tokens,
               "duration": time.time() - start}
        return

    yield {"type": "done", "status": "limited",
           "error": "llm call limit reached",
           "sources": sources, "tokens": total_tokens}
