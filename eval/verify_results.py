import json
from pathlib import Path
from eval.run_eval import load_cases, metrics

ROOT = Path(__file__).resolve().parents[1]

def verify(folder):
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (folder / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    cases = {c["id"]: c["category"] for c in load_cases()}
    assert config["ids"] == list(cases) and config["repeats"] == 3
    assert config["model"] == "qwen3.6-27b"
    expected = {(cid, i) for cid in cases for i in range(1, 4)}
    assert len(rows) == len(expected) and {(r["id"], r["repeat"]) for r in rows} == expected
    for r in rows:
        assert r["category"] == cases[r["id"]]
        assert r["passed"] == (not r["errors"])
        assert r["total_tokens"] == sum(s["tokens"] for s in r["trace"])
        assert r["requests"] == len(r["trace"])
    computed = metrics(rows)
    computed["categories"] = {cat: metrics([r for r in rows if r["category"] == cat])
                              for cat in set(cases.values())}
    assert computed == summary, folder
    print(folder.name, f'{computed["passed"]}/{len(rows)}', computed["total_tokens"],
          "tokens,", computed["avg_seconds"], "s")

if __name__ == "__main__":
    for version in ("v1", "v2", "v3", "v4"):
        verify(ROOT / "results" / version)
