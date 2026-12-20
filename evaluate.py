"""Run a fixed set. Review notes live in separate files and are not read by the engine."""

import json

from engine import Engine
from settings import DATA, HERE, dump


def run():
    tests = json.loads((HERE / "questions.json").read_text())
    model = Engine()
    output = []
    for no, (category, q) in enumerate(tests, 1):
        r = model.answer(q)
        refs = r["refs"]
        output.append(
            dict(
                no=no,
                category=category,
                question=q,
                answer=r["answer"],
                used=[x["id"] for x in refs],
                sources=[
                    dict(company=x["name"], chapter=x["section"], pdf_page=x["page"]) for x in refs
                ],
                top8=[dict(block=x["id"], BM25=x["bm"], cosine=x["cos"]) for x in r.get("trace", [])],
                checked=r.get("checked", []),
            )
        )
    dump(output, DATA / "replay.json")
    return output


if __name__ == "__main__":
    results = run()
    print("Wrote replay.json in FINSCOPE_HOME. Check the evidence in the original PDFs.")
    for row in results:
        print(row["no"], row["answer"][:70], row["used"])
