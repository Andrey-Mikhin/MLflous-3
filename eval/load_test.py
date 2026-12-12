import asyncio
import json
import time
import statistics
import argparse
import httpx
from pathlib import Path

AGENT_URL = "http://localhost:8000"
TOKENS = {
    "alice": "alice-token-dev",
    "anton": "anton-token-dev",
    "olga": "olga-token-dev",
    "boris": "boris-token-dev",
}

# Фиксированная смесь запросов
QUERIES = [
    ("alice", "Можно загрузить файл 800 МиБ на Team?"),
    ("alice", "Есть ли сейчас проблема с загрузкой у нас?"),
    ("alice", "Подготовь обращение: загрузка очень медленная, нужна помощь."),
]

async def one_request(client: httpx.AsyncClient, user_id: str, message: str) -> dict:
    headers = {"Authorization": f"Bearer {TOKENS[user_id]}", "Content-Type": "application/json"}
    body = {"message": message}
    t0 = time.time()
    ttft = None
    tokens = 0
    status = "failed"
    try:
        async with client.stream("POST", f"{AGENT_URL}/chat/stream", headers=headers, json=body, timeout=120) as r:
            if r.status_code != 200:
                return {"status": f"http_{r.status_code}", "ttft": None, "duration": time.time() - t0, "tokens": 0}
            event_type = None
            async for line in r.aiter_lines():
                if line.startswith("event:"):
                    event_type = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[len("data:"):].strip())
                    if event_type == "token" and data.get("content", "").strip():
                        if ttft is None:
                            ttft = time.time() - t0
                        tokens += 1
                    elif event_type == "done":
                        status = data.get("status", "completed")
    except Exception as e:
        return {"status": f"error: {e}", "ttft": None, "duration": time.time() - t0, "tokens": 0}
    return {"status": status, "ttft": ttft, "duration": time.time() - t0, "tokens": tokens}

async def run_level(concurrency: int, total: int, warmup: int = 5) -> dict:
    client = httpx.AsyncClient()
    # прогрев
    for i in range(warmup):
        u, m = QUERIES[i % len(QUERIES)]
        await one_request(client, u, m)
    # основной прогон
    results = []
    sem = asyncio.Semaphore(concurrency)

    async def worker(i):
        async with sem:
            u, m = QUERIES[i % len(QUERIES)]
            return await one_request(client, u, m)

    t_start = time.time()
    results = await asyncio.gather(*[worker(i) for i in range(total)])
    wall = time.time() - t_start
    await client.aclose()

    ok = [r for r in results if r["status"] == "completed"]
    ttfts = [r["ttft"] for r in ok if r["ttft"] is not None]
    durs = [r["duration"] for r in results]

    def pct(xs, p):
        if not xs: return None
        xs = sorted(xs)
        k = int(round((p / 100) * (len(xs) - 1)))
        return xs[k]

    return {
        "concurrency": concurrency,
        "total": total,
        "success": len(ok),
        "errors": total - len(ok),
        "success_rate": len(ok) / total if total else 0,
        "ttft_p50": pct(ttfts, 50),
        "ttft_p95": pct(ttfts, 95),
        "duration_p50": pct(durs, 50),
        "duration_p95": pct(durs, 95),
        "throughput_rps": total / wall if wall else 0,
        "wall_seconds": wall,
    }

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--levels", default="1,4,8")
    parser.add_argument("--total", type=int, default=30)
    args = parser.parse_args()

    all_results = []
    for level in [int(x) for x in args.levels.split(",")]:
        print(f"\n=== concurrency={level} ({args.total} requests) ===")
        res = await run_level(level, args.total)
        all_results.append(res)
        print(json.dumps(res, ensure_ascii=False, indent=2))

    out = Path("eval/results/load_test.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved to {out}")

if __name__ == "__main__":
    asyncio.run(main())
