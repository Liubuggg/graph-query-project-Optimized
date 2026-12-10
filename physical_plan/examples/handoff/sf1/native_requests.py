"""Single-process count requests for the four reviewed SF1 physical selections."""
import json

from physical_plan.optimizer.curpq import lower_decoded
from .generate import HERE, make, save


def generate():
    for group in json.loads((HERE / "runs.json").read_text()):
        base = group["native_baseline"]
        name = base["id"]
        for case in group["plans"]:
            variant = case["file"][len(name)+1:-len(".plan.json")]
            if variant in ("segmented", "verify"):
                continue
            plan = make(name, variant)
            if plan["plan_id"] != case["plan_id"] or plan != json.loads((HERE / case["file"]).read_text()):
                raise ValueError("stale selected-plan sidecar")
            text, order = lower_decoded(plan)
            result = plan["result"]
            if (result["mode"] not in ("count_projected_distinct", "count_full_bindings")
                    or set(result["columns"]) != set(order)
                    or len(result["columns"]) != len(set(order))
                    or any(plan["query_input"]["port_columns"][c]["kind"] != "variable" for c in order)):
                raise ValueError("native binding count does not implement selected projection")
            rows = text.splitlines()
            rows[rows.index("output\tcollect")] = "output\tcount"
            # CQ1 attaches unary labels to atom walks. Legacy lower_decoded
            # emits labels only for standalone unary slots. Preserve all four.
            for op in plan["operators"]:
                for i in op["filters"]:
                    pred = plan["syntax"][i]
                    if pred["kind"] != "node_label":
                        raise ValueError("unmapped local predicate")
                    rows.append(f'label\tv{pred["subject"]}\t{pred["label"]}')
            if name == "SF1-CQ1" and sum(line.startswith("label\t") for line in rows) != 4:
                raise ValueError("missing CQ1 label constraints")
            save(HERE / case["file"].replace(".plan.", ".request."),
                 dict(format="curpq-native-request-v1", plan_id=plan["plan_id"],
                      planir="\n".join(rows)+"\n", expected_count=base["expected"]))


if __name__ == "__main__":
    generate()
