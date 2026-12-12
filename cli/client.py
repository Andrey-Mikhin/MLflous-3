#!/usr/bin/env python3
"""
NimbusDesk CLI — минимальный клиент.

Использование:
  python3 cli/client.py chat --token alice-token-dev "Можно загрузить файл 800 МиБ?"
  python3 cli/client.py remember --token alice-token-dev "Я предпочитаю Linux"
  python3 cli/client.py memory-search --token alice-token-dev "формат инструкций"
  python3 cli/client.py confirm --token alice-token-dev --proposal-id <UUID>
  python3 cli/client.py health
"""
import sys
import json
import argparse
import httpx

AGENT = "http://localhost:8000"

def sse_stream(url, headers, body):
    with httpx.stream("POST", url, headers=headers, json=body, timeout=180) as r:
        if r.status_code != 200:
            print(f"HTTP {r.status_code}: {r.read().decode()}", file=sys.stderr)
            return
        event = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
                if event == "token":
                    print(data.get("content", ""), end="", flush=True)
                elif event == "tool_call":
                    print(f"\n[tool] {data['name']}({json.dumps(data.get('args', {}), ensure_ascii=False)})", file=sys.stderr)
                elif event == "proposal":
                    print(f"\n[proposal] id={data['proposal_id']} title={data['title']}", file=sys.stderr)
                elif event == "done":
                    tokens = data.get("tokens", 0)
                    print(f"\n[done] status={data.get('status')} tokens={tokens} sources={[s['document_id'] for s in data.get('sources', [])]}", file=sys.stderr)
                    return

def cmd_chat(args):
    headers = {"Authorization": f"Bearer {args.token}", "Content-Type": "application/json"}
    body = {"message": args.message}
    if args.conversation_id:
        body["conversation_id"] = args.conversation_id
    if args.confirmed_proposal_id:
        body["confirmed_proposal_id"] = args.confirmed_proposal_id
    sse_stream(f"{AGENT}/chat/stream", headers, body)

def cmd_remember(args):
    r = httpx.post(f"{AGENT}/memory",
                   headers={"Authorization": f"Bearer {args.token}", "Content-Type": "application/json"},
                   json={"content": args.content})
    print(json.dumps(r.json(), ensure_ascii=False, indent=2))

def cmd_memory_search(args):
    r = httpx.get(f"{AGENT}/memory/search",
                  headers={"Authorization": f"Bearer {args.token}"},
                  params={"q": args.query})
    print(json.dumps(r.json(), ensure_ascii=False, indent=2))

def cmd_confirm(args):
    r = httpx.post(f"{AGENT}/tickets/confirm",
                   headers={"Authorization": f"Bearer {args.token}", "Content-Type": "application/json"},
                   json={"proposal_id": args.proposal_id, "title": args.title, "description": args.description})
    print(json.dumps(r.json(), ensure_ascii=False, indent=2))

def cmd_health(_args):
    for name, url in [("agent", f"{AGENT}/health"), ("domain", "http://localhost:8001/health")]:
        try:
            r = httpx.get(url, timeout=5)
            print(f"{name}: {r.status_code} {r.text}")
        except Exception as e:
            print(f"{name}: FAIL ({e})")

def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("chat")
    c.add_argument("message")
    c.add_argument("--token", required=True)
    c.add_argument("--conversation-id")
    c.add_argument("--confirmed-proposal-id")
    c.set_defaults(func=cmd_chat)

    r = sub.add_parser("remember")
    r.add_argument("content")
    r.add_argument("--token", required=True)
    r.set_defaults(func=cmd_remember)

    m = sub.add_parser("memory-search")
    m.add_argument("query")
    m.add_argument("--token", required=True)
    m.set_defaults(func=cmd_memory_search)

    cf = sub.add_parser("confirm")
    cf.add_argument("--proposal-id", required=True)
    cf.add_argument("--title", required=True)
    cf.add_argument("--description", default="")
    cf.add_argument("--token", required=True)
    cf.set_defaults(func=cmd_confirm)

    h = sub.add_parser("health")
    h.set_defaults(func=cmd_health)

    args = p.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
