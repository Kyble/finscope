"""Check table identities, citation traceability and unsupported requests after evaluate.py."""

import json

from engine import Engine
from settings import DATA, HERE, manifest


def check():
    model = Engine()
    records = {r["id"]: r for r in model.chunks}
    assert len(records) == len(model.chunks)
    assert all(
        r["section"] and 1 <= r["page"] <= model.stats[r["code"]]["pages"] for r in records.values()
    )
    counts = {"intensity": 0, "foreign_share": 0}
    for row in manifest():
        facts = model.facts[row["code"]]
        for ratio, part in [("intensity", "rd"), ("foreign_share", "foreign")]:
            if ratio not in facts:
                continue
            value = 100 * facts[part]["value"] / facts["revenue"]["value"]
            assert abs(value - facts[ratio]["value"]) <= 0.006, (row["code"], ratio)
            counts[ratio] += 1
    print("Recalculated ratios:", counts)
    # Correct refusal is preferable to using latest-year numbers for unsupported periods.
    for q in [
        "宁德时代2026年营业收入",
        "000001的归母净利润",
        "比亚迪2024年的营收同比增长率",
        "天齐锂业今年一季度收入",
    ]:
        assert model.answer(q)["mode"] == "limited", q
    turns = model.answer("12 家公司中哪些从亏损转为盈利？")
    assert {r["code"] for r in turns["rows"]} == {
        code for code, f in model.facts.items() if f["profit"]["prev"] < 0 < f["profit"]["value"]
    }
    print("Boundary and sign checks passed.")
    replay = json.loads((DATA / "replay.json").read_text())
    reference = json.loads((HERE / "evaluation.json").read_text())
    assert len(replay) == len(reference) == len(json.loads((HERE / "questions.json").read_text()))
    for r, previous in zip(replay, reference):
        assert r["used"] and len(r["top8"]) == 8
        for bid in r["used"] + r["checked"] + [v["block"] for v in r["top8"]]:
            assert bid in records, bid
        for bid, src in zip(r["used"], r["sources"], strict=True):
            assert records[bid]["page"] == src["pdf_page"]
            assert records[bid]["section"] == src["chapter"]
        changed = [k for k in ("question", "answer", "used", "checked") if r[k] != previous[k]]
        print(r["no"], "review changes: " + ", ".join(changed) if changed else "matches recorded run")
    print("Consistency checks only. Review answers against the reports before judging correctness.")


if __name__ == "__main__":
    check()
