import json, urllib.request, urllib.error, time
IDX = json.load(open("/x/index.json")); OUT = open("/x/res.jsonl", "w", buffering=1)
def post(path, body, h):
    r = urllib.request.Request("http://127.0.0.1:4000" + path, json.dumps(body).encode(), {"Authorization": "Bearer sk-1234", "Content-Type": "application/json", **h})
    try:
        with urllib.request.urlopen(r, timeout=40) as x: return x.status, x.read()[:300].decode("utf8", "replace")
    except urllib.error.HTTPError as e: return e.code, e.read()[:400].decode("utf8", "replace")
    except Exception as e: return -1, repr(e)[:200]
for _ in range(120):
    try: urllib.request.urlopen("http://127.0.0.1:4000/health/liveliness", timeout=2); break
    except Exception: time.sleep(1)
P = {"chat": ("/v1/chat/completions", {"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]}),
     "resp": ("/v1/responses", {"input": [{"role": "user", "content": "hi"}], "instructions": "s"}),
     "msgs": ("/v1/messages", {"system": "s", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 20})}
for n in IDX:
    for d, (path, b) in P.items():
        for st in (False, True):
            for mode in ("off1", "off2", "on"):
                h = {"x-sweep-case": f"{n}|{d}|{int(st)}|{mode}", "x-api-key": "sk-1234", "anthropic-version": "2023-06-01"}
                if mode == "on": h["x-sweep-sid"] = "SWEEPSID-0199abc"
                s, t = post(path, {"model": n, **b, **({"stream": True} if st else {})}, h)
                OUT.write(json.dumps({"case": h["x-sweep-case"], "s": s, "t": t}) + "\n")
print("done")
