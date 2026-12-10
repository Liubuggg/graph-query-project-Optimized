"""Alternative cuts of one SF1 query. Signed label tokens follow the native mixed-cut dialect."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
M, L, R, C = "hasMember", "likes", "replyOf", "containerOf"
# x=forum, u=member, y=liked reply, v=post. A reply to a comment does
# not qualify unless its direct parent is itself contained by that forum.
H = ("H", "x", "y", [M,L])
J = ("J", "x", "y", [C,"-"+R])
MEMBER = ("M","x","u",[M])
LIKES = ("L","u","y",[L])
POST = ("C","x","v",[C])
REPLY = ("R","y","v",[R])
PLANS = {
    "whole-atoms": ([H,J], ["x","y"]),
    "split-H": ([MEMBER,LIKES,J], ["x","y","u"]),
    "split-both": ([MEMBER,LIKES,REPLY,POST], ["x","v","y","u"]),
    "cut-at-post": ([("P","x","v",[M,L,R]),POST], ["x","v"]),
    "cut-at-member": ([MEMBER,("K","u","x",[L,R,"-"+C])], ["x","u"]),
}
EDGES = [(1,M,10),(1,M,11),(2,M,12),(3,M,10),(1,C,20),(1,C,21),(2,C,22),
         (10,L,30),(10,L,31),(11,L,30),(12,L,32),(10,L,20),(12,L,33),
         (30,R,20),(31,R,21),(32,R,22),(33,R,30)]


def query_rows(token, edges):
    reverse = token.startswith("-")
    return {(b,a) if reverse else (a,b) for a,label,b in edges if label==token.lstrip("-")}


def evaluate(atoms):
    bindings = [{}]
    for _, a, b, tokens in atoms:
        pairs = query_rows(tokens[0], EDGES)
        for token in tokens[1:]:
            rhs = query_rows(token, EDGES)
            pairs = {(x,z) for x,y in pairs for w,z in rhs if y==w}
        bindings = [dict(row, **{a:i,b:j}) for row in bindings for i,j in pairs
                    if row.get(a,i)==i and row.get(b,j)==j]
    return bindings


def save(name, obj):
    (HERE/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False)+"\n",encoding="utf8")


def generate():
    cases = []
    for name,(atoms,order) in PLANS.items():
        lines = ["planir\t1","type\tcrpq","output\tcollect","variables\t"+",".join(order),
                 "order\t"+",".join(order)]
        for atom,a,b,tokens in atoms:
            regex = "".join("[<~"+t[1:]+">]" if t.startswith("-") else "["+t+"]" for t in tokens)
            lines += [f"atom\t{atom}\t{atom}\t{a}\t{b}\t{regex}\tforward",
                      f"materialize\t{atom}\t"+("out" if order.index(a)<order.index(b) else "in")]
        text = "\n".join(lines)+"\n"
        rows = evaluate(atoms)
        assert sorted({row["x"] for row in rows}) == [1,2]
        filename = name+".request.json"
        save(filename, dict(format="curpq-native-request-v1",plan_id=hashlib.sha256(text.encode()).hexdigest(),planir=text))
        cases.append(dict(name=name,file=filename,order=order,
                          fixture_full_rows=sorted([row[v] for v in order] for row in rows)))
    save("runs.json",dict(query="Q(x) = exists u,y,v: hasMember(x,u) AND likes(u,y) AND replyOf(y,v) AND containerOf(x,v)",
                          result="DISTINCT x after native collect",fixture_expected_x=[1,2],cases=cases))
    (HERE/"fixture.tsv").write_text("".join(f"{a}\t{l}\t{b}\n" for a,l,b in EDGES))


if __name__=="__main__":
    generate()
