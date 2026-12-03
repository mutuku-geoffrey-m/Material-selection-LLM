"""
Runs the 100 benchmark scenarios through the SAME path the Streamlit app uses
(parser -> LLMOrchestrator in deterministic mode -> Ashby filters -> techno-economics),
without needing Ollama. Writes benchmark_100_full_pipeline.csv for supervisor/peer review.

Usage:  python scripts/run_benchmark_full_pipeline.py
"""
import os, sys, csv, time, collections
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from tests.test_100_benchmarks import SCENARIOS
from src.nlp_parser import NLPTranslationLayer
from src.llm_orchestrator import LLMOrchestrator

orch = LLMOrchestrator(mode=LLMOrchestrator.MODE_AUTONOMOUS_EXPERT)
rows, lat = [], []
for i, prompt in enumerate(SCENARIOS, 1):
    t0 = time.perf_counter()
    spec = NLPTranslationLayer.parse_engineering_prompt(prompt)
    res = orch.generate_recommendation(prompt, spec, "", [], 1500.0)
    dt = (time.perf_counter() - t0) * 1000.0
    lat.append(dt)
    ranked = res.get("ranked_materials") or []
    syn = spec["synthesized_engineering_spec"]
    rows.append([i, prompt, syn.get("component_classification"), res.get("ashby_index_used"),
                 " | ".join(m["name"] for m in ranked[:3]), round(dt, 1), "", ""])

out = os.path.join(ROOT, "benchmark_100_full_pipeline.csv")
with open(out, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["#", "Prompt", "Parsed component class", "Ashby index used", "Top-3 materials",
                "Latency ms", "Expected index (reviewer)", "Correct? Y/N (reviewer)"])
    w.writerows(rows)

top1 = collections.Counter(r[4].split(" | ")[0] for r in rows if r[4])
lat.sort()
mean_ms, p95_ms = sum(lat) / len(lat), lat[int(0.95 * len(lat)) - 1]
print(f"Scenarios: {len(rows)}   mean {mean_ms:.0f} ms   p95 {p95_ms:.0f} ms")
import datetime
import json
from src.hardware import detect_hardware
summary = {"date": datetime.date.today().isoformat(), "scenarios": len(rows), "mean_latency_ms": round(mean_ms, 1),
           "p95_latency_ms": round(p95_ms, 1), "hardware": detect_hardware(),
           "note": "Deterministic pipeline (parse, Ashby screening, techno-economic ranking) without a language model."}
with open(os.path.join(ROOT, "benchmark_summary.json"), "w", encoding="utf-8") as handle:
    json.dump(summary, handle, indent=2)
print("Wrote benchmark_summary.json (latency together with the hardware description)")
print("Most frequent #1 picks:")
for k, v in top1.most_common(6):
    print(f"  {v:3d}  {k}")
print("Wrote", out)
