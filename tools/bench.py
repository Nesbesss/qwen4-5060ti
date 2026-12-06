#!/usr/bin/env python3
"""Benchmark a local model server (OpenAI-compatible API). Standard library only.

    python3 bench.py                      # all tests, 3 runs each, against http://127.0.0.1:8080
    python3 bench.py --label fast --json out.json
    python3 bench.py --tests chat,think --runs 2

Tests
  chat     short prompt, long plain answer, thinking off      -> decode tok/s, first-token time
  code     short prompt, long code answer, thinking off       -> decode tok/s
  think    a reasoning problem, thinking on                   -> tok/s, tokens spent, time to full answer
  prefill  a long (~6K token) unique prompt, 8 output tokens  -> prompt tok/s
  par      --concurrency N requests at once (not in the default set) -> total tok/s and per-stream tok/s

Decode tok/s is (completion tokens - 1) / (time of last token - time of first token), measured at the
client, so it includes the server's own overhead. That is the number a chat client would see.
"""
import argparse
import json
import statistics
import sys
import time
import urllib.request
import uuid

CHAT = "Write a detailed, well structured essay about the history of the printing press and how it changed Europe."
CODE = ("Write a complete Python module implementing an LRU cache with TTL expiry, a thread-safe variant, "
        "and unit tests. Include docstrings.")
THINK = ("A farmer has chickens and rabbits. There are 35 heads and 94 legs in total. Then 5 animals escape and "
         "the remaining animals have 80 legs. How many chickens and how many rabbits escaped? "
         "Give the final answer on the last line as 'ANSWER: <chickens>,<rabbits>'.")
THINK_EXPECT = "ANSWER: 3,2"
FILLER = ("The quarterly logistics report covers warehouse throughput, carrier performance, damaged goods, "
          "returns processing time, and regional demand forecasts for the coming period. ")


def post_stream(url, key, body, timeout):
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + key} if key else {})})
    t0 = time.perf_counter()
    first = last = None
    text, think, usage, timings = [], [], None, None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                ev = json.loads(data)
            except ValueError:
                continue
            if ev.get("usage"):
                usage = ev["usage"]
            if ev.get("timings"):
                timings = ev["timings"]
            for ch in ev.get("choices") or []:
                d = ch.get("delta") or {}
                c, rc = d.get("content"), d.get("reasoning_content") or d.get("reasoning")
                if c or rc:
                    now = time.perf_counter()
                    first = first or now
                    last = now
                    if c:
                        text.append(c)
                    if rc:
                        think.append(rc)
    end = time.perf_counter()
    return {"t0": t0, "first": first, "last": last or end, "end": end, "text": "".join(text), "think": "".join(think),
            "usage": usage or {}, "timings": timings}


def run_one(url, key, model, prompt, max_tokens, thinking, timeout, extra=None):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
            "temperature": 0, "stream": True, "stream_options": {"include_usage": True}}
    if thinking:
        body["reasoning_effort"] = thinking
    else:
        body["reasoning_effort"] = "none"
        body["chat_template_kwargs"] = {"enable_thinking": False}
    if extra:
        body.update(extra)
    r = post_stream(url, key, body, timeout)
    u = r["usage"]
    ctok, ptok = u.get("completion_tokens") or 0, u.get("prompt_tokens") or 0
    span = (r["last"] - r["first"]) if r["first"] else 0.0
    out = {"prompt_tokens": ptok, "completion_tokens": ctok,
           "ttft_s": (r["first"] - r["t0"]) if r["first"] else None,
           "total_s": r["end"] - r["t0"],
           "decode_tps": ((ctok - 1) / span) if span > 0 and ctok > 1 else None,
           "think_chars": len(r["think"]), "text_chars": len(r["text"]), "text": r["text"], "timings": r["timings"]}
    rt = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
    if rt is not None:
        out["reasoning_tokens"] = rt
    return out


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def fmt(x, nd=1):
    return "-" if x is None else f"{x:.{nd}f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--key", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--tests", default="chat,code,think,prefill")
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--think-max-tokens", type=int, default=4096)
    ap.add_argument("--effort", default="high", help="reasoning_effort of the think test")
    ap.add_argument("--extra", default="", help="JSON object merged into every request body, e.g. '{\"loop_passes\":1}'")
    ap.add_argument("--concurrency", type=int, default=4, help="simultaneous requests of the 'par' test")
    ap.add_argument("--label", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args()
    extra = json.loads(a.extra) if a.extra else None

    model = a.model
    if not model:
        req = urllib.request.Request(a.url + "/v1/models", headers={"Authorization": "Bearer " + a.key} if a.key else {})
        model = json.load(urllib.request.urlopen(req, timeout=30))["data"][0]["id"]
    print(f"# {a.label or 'bench'}  model={model}  url={a.url}  runs={a.runs}")

    # one warm-up request so the first measured run is not paying for a cold start
    run_one(a.url, a.key, model, "Say hi.", 16, None, a.timeout, extra)

    results = {}
    for t in [x.strip() for x in a.tests.split(",") if x.strip()]:
        rows = []
        for i in range(a.runs):
            if t == "chat":
                rows.append(run_one(a.url, a.key, model, CHAT, a.max_tokens, None, a.timeout, extra))
            elif t == "code":
                rows.append(run_one(a.url, a.key, model, CODE, a.max_tokens, None, a.timeout, extra))
            elif t == "think":
                rows.append(run_one(a.url, a.key, model, THINK, a.think_max_tokens, a.effort, a.timeout, extra))
                rows[-1]["correct"] = THINK_EXPECT in rows[-1]["text"].replace(" ", "").replace("ANSWER:", "ANSWER: ")
            elif t == "prefill":
                doc = f"[document id {uuid.uuid4()}]\n" + FILLER * 220      # unique head: no prompt-cache hit
                rows.append(run_one(a.url, a.key, model, doc + "\n\nIn one word, what kind of report is this?", 8, None, a.timeout, extra))
                r = rows[-1]
                r["prefill_tps"] = (r["prompt_tokens"] / r["ttft_s"]) if r["ttft_s"] else None
            elif t == "par":
                # N different requests released together: total tok/s is all tokens over the wall time of the batch
                import concurrent.futures
                topics = ["the printing press", "the steam engine", "the telegraph", "vaccination", "the compass", "paper money",
                          "the bicycle", "the transistor", "concrete", "the telescope", "refrigeration", "the zipper",
                          "the lighthouse", "the sewing machine", "the elevator", "the typewriter"]
                prompts = [f"Write a detailed essay about the history of {topics[k % len(topics)]} and its effect on society."
                           for k in range(a.concurrency)]
                w0 = time.perf_counter()
                with concurrent.futures.ThreadPoolExecutor(a.concurrency) as ex:
                    rs = list(ex.map(lambda p: run_one(a.url, a.key, model, p, a.max_tokens, None, a.timeout, extra), prompts))
                wall = time.perf_counter() - w0
                per = [r["decode_tps"] for r in rs if r["decode_tps"]]
                rows.append({"concurrency": a.concurrency, "wall_s": wall, "total_tokens": sum(r["completion_tokens"] for r in rs),
                             "aggregate_tps": sum(r["completion_tokens"] for r in rs) / wall, "per_stream_min": min(per), "per_stream_max": max(per)})
            else:
                sys.exit(f"unknown test {t}")
            for r in rows[-1:]:
                r.pop("text", None)
        results[t] = rows
        if t == "par":
            print(f"{t:8s} {a.concurrency} at once: total {fmt(med([r['aggregate_tps'] for r in rows]))} tok/s   "
                  f"each stream {fmt(min(r['per_stream_min'] for r in rows))}-{fmt(max(r['per_stream_max'] for r in rows))} tok/s")
        elif t == "prefill":
            print(f"{t:8s} prompt {rows[0]['prompt_tokens']} tok   prompt speed {fmt(med([r['prefill_tps'] for r in rows]), 0)} tok/s   first token {fmt(med([r['ttft_s'] for r in rows]), 2)} s")
        elif t == "think":
            ok = sum(1 for r in rows if r.get("correct"))
            print(f"{t:8s} decode {fmt(med([r['decode_tps'] for r in rows]))} tok/s   tokens {fmt(med([r['completion_tokens'] for r in rows]), 0)}   "
                  f"time to full answer {fmt(med([r['total_s'] for r in rows]), 1)} s   correct {ok}/{len(rows)}")
        else:
            tps = [r["decode_tps"] for r in rows]
            print(f"{t:8s} decode {fmt(med(tps))} tok/s  (runs: {', '.join(fmt(x) for x in tps)})   first token {fmt(med([r['ttft_s'] for r in rows]), 2)} s   "
                  f"tokens {fmt(med([r['completion_tokens'] for r in rows]), 0)}")
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"label": a.label, "model": model, "results": results}, f, indent=1)


if __name__ == "__main__":
    main()
