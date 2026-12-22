import collections
import json
import time
import urllib.request

for i in range(20):
    with urllib.request.urlopen("http://127.0.0.1:8777/api/state") as r:
        d = json.load(r)
    s = d["state"]
    es = d["events"]
    c = collections.Counter(e["kind"] for e in es)
    print(
        f"t={i*30}s status={s.get('status')} events={len(es)} "
        f"calls={sum(a['calls'] for a in d['agents'].values())} "
        f"writes={c['file_write']} files={len(d['files'])} "
        f"tokens={sum(a['tokens'] for a in d['agents'].values())}",
        flush=True,
    )
    if s.get("status") in ("done", "error"):
        print("FINAL:", json.dumps(s.get("result") or s.get("error"), ensure_ascii=False)[:2500], flush=True)
        break
    time.sleep(30)
