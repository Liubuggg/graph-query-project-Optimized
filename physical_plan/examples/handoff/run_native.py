"""Run both standalone handoffs followed by the generated conformance suite."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from physical_plan.curpq_executor import CurpqExecutor
from physical_plan.submission import _answer_matches, _physical_match

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bin_dir")
    parser.add_argument("results")
    args = parser.parse_args()
    suite = json.loads((HERE / "plan-space.json").read_text())
    fixture = json.loads((HERE / "fixture.json").read_text())
    cases = [(name, json.loads((HERE / (name + ".plan.json")).read_text()),
              fixture["expected"][name]["rows"]) for name in ("q9", "crpq")]
    cases.extend(("positive-"+name, json.loads((HERE / ("positive-" + name + ".plan.json")).read_text()), fixture["expected"][name]["rows"]) for name in ("q9","crpq"))

    cases.extend((f"case-{i+1}", c["plan"], c["expected"]) for i, c in enumerate(suite["cases"]))
    with TemporaryDirectory() as tmp, open(args.results, "x") as records:
        graph = Path(tmp) / "graph.tsv"
        assert fixture["edges"] == suite["graph"]["edges"]
        graph.write_text("".join(f"{s} {label} {t}\n" for s, label, t in fixture["edges"]))
        executor = CurpqExecutor(graph, args.bin_dir, timeout_s=120, labels=suite["graph"]["labels"])
        for name, plan, expected in cases:
            reply = executor.run(plan)
            if reply["status"] == "ok":
                if not _physical_match(plan, reply["actual_plan"]):
                    reply["status"] = "plan_mismatch"
                elif not _answer_matches(plan, reply["answer"], expected):
                    reply["status"] = "incorrect"
            print(json.dumps(dict(case=name, **reply)), file=records, flush=True)


if __name__ == "__main__":
    main()
