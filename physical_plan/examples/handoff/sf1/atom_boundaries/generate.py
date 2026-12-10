"""Equivalent physical boundaries for projection over two parallel RPQ atoms."""
from pathlib import Path
from physical_plan.examples.handoff.generate import save
from physical_plan.handoff import export_plan
from physical_plan.optimizer.planning import Construction, QueryTree, assemble_bundle
from physical_plan.optimizer.curpq import lower_decoded
from physical_plan.optimizer.reference import Graph, execute
from physical_plan.semantics import endpoints
from query_representation import compile_query

HERE = Path(__file__).resolve().parent
SOURCE = ("H=(likes/hasCreator)*/isLocatedIn J=knows/isLocatedIn "
          "Q(x)=H(x,y) AND J(x,y) OUTPUT DISTINCT x")
VARIANTS = ("atoms", "split-H", "split-both", "J-verifies-H", "H-verifies-J", "closed-walk")


def make(variant):
    tree = QueryTree(compile_query(SOURCE, numeric=True))
    b = Construction(tree, None, True, False, False)
    out = len(tree.kind)-1
    body, = tree.children[out]
    h, j = tree.children[body]
    x, y = endpoints(tree.q, h)
    if variant == "closed-walk":
        root = b.slot("WALK", sorted(set(tree.region(h)) | set(tree.region(j))), [x],
                      direction="mixed", seed="all", required=[], access="enumerate",
                      fused_roots=[h,j], directions=["forward","reverse"],
                      traversal_chain=dict(start=x, via=y, carry=[x], close_on=x,
                                           retain_on_first_match=True))
    elif "verifies" in variant:
        driver, target = (j,h) if variant.startswith("J") else (h,j)
        candidates = b.path(driver)
        root = b.path(target)
        b.slots[root][2].update(access="verify_pair", required=[x,y], seed="upstream")
        b.link(candidates,root,"pairs",kind="candidate")
    else:
        fragments, owners = [], []
        for atom in (h,j):
            if variant == "split-both" or (variant == "split-H" and atom == h):
                fragments.extend(tree.children[atom])
                owners.append(atom)
            else:
                fragments.append(atom)
        mats = [b.materialize(b.path(i)) for i in fragments]
        order = list(dict.fromkeys(v for i in fragments for v in endpoints(tree.q,i)))
        root = b.slot("JOIN",owners, [x,y], implementation="wcoj",variable_order=order)
        for m in mats:
            b.link(m,root,str(m))
    b.slots[root][1].extend([body,out])
    return assemble_bundle(tree,b.slots,b.edges)


def generate():
    # x=1 matches at two places, including via one closure iteration. x=5
    # has both atoms but their places differ. x=9 matches only via a nonzero iteration.
    edges = [(1,"likes",20),(20,"hasCreator",2),(1,"isLocatedIn",30),
             (2,"isLocatedIn",31),(1,"knows",3),(3,"isLocatedIn",30),
             (1,"knows",4),(4,"isLocatedIn",31),(5,"knows",4),(5,"isLocatedIn",32),
             (9,"likes",20),(9,"knows",4)]
    graph = Graph(edges)
    index = []
    for variant in VARIANTS:
        bundle = make(variant)
        plan = export_plan(bundle, source=SOURCE, query_id="SF1-parallel-atoms")
        assert execute(bundle, graph) == {(1,), (9,)}
        save(HERE/f"{variant}.plan.json", plan)
        case = dict(variant=variant, plan_id=plan["plan_id"], file=f"{variant}.plan.json")
        if variant in ("atoms", "split-H", "split-both"):
            text, order = lower_decoded(plan)
            # The native collector emits full bindings. Identify x by variable
            # name in the actual output header before projecting and deduplicating.
            case.update(native_stage=f"{variant}.native.json", postprocess="distinct_rows",
                        output_variables=[f"v{c}" for c in plan["projection"]])
            save(HERE/case["native_stage"], dict(format="curpq-native-request-v1",
                 plan_id=plan["plan_id"], planir=text))
        index.append(case)
    save(HERE/"runs.json",dict(query=SOURCE, cases=index, fixture=dict(edges=edges, expected=[[1],[9]])))


if __name__ == "__main__":
    generate()
