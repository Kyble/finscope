"""Derive comparable observations from disclosure rows. No company-specific values."""

import json
import re
from decimal import Decimal

from settings import DATA, dump, manifest

METRICS = {
    "revenue": "营业收入",
    "profit": "归母净利润",
    "core": "扣非归母净利润",
    "cash": "经营活动现金流量净额",
    "eps": "基本每股收益",
    "diluted": "稀释每股收益",
    "roe": "加权平均净资产收益率",
    "assets": "总资产",
    "equity": "归母净资产",
    "rd": "研发投入",
    "intensity": "研发投入占营收比例",
    "researchers": "研发人员数量",
    "expense": "研发费用",
    "foreign": "境外营业收入",
    "foreign_share": "境外营收占比",
    "margin": "归母净利率",
}
UNITS = {"千元": 1000, "万元": 10000, "元": 1, "百万元": 1000000, "亿元": 100000000}
NUM = re.compile(r"(?<![\d.])[−-]?\d+(?:,\d{3})*(?:\.\d+)?%?")


def dec(x):
    return Decimal(str(x).replace(",", "").replace("%", "").replace("−", "-"))


def scale(text, default="元"):
    hits = re.findall(
        r"(?:单位[：:]?|[（(])(?:人民币)?(百万元|亿元|万元|千元|元)", re.sub(r"\s", "", text)
    )
    return hits[-1] if hits else default


def get_values(row, pages):
    out = {}

    def add(key, p, raw, prev, unit, label, section, source):
        if key in out or raw is None:
            return

        def std(v):
            if v is None:
                return None
            n = dec(v)
            return float(n * UNITS[unit] / 100000000) if unit in UNITS else float(n)

        x = std(raw)
        y = std(prev)
        out[key] = dict(
            key=key,
            label=METRICS[key],
            page=p,
            section=section,
            raw=raw,
            prior=prev,
            scale=unit,
            value=x,
            prev=y,
            unit="亿元" if unit in UNITS else unit,
            row=label,
            source=source,
        )

    head = "公司简介和主要财务指标"
    mgmt = "管理层讨论与分析"
    # The first two annual columns are this year and the restated comparator, if any.
    started = False
    unit = "元"
    for pg in pages[:21]:
        p = pg["page"]
        lines = pg["lines"]
        for i, line in enumerate(lines):
            line = re.sub(r"(\d)\s+([%％])", r"\1%", line)
            line = (
                re.sub(r"^.*?(?=加权平均净资产收益率)", "", line)
                if re.match(r"^(?:增加|减少)", line)
                else line
            )
            vals = NUM.findall(line)
            if not started:
                if not (
                    re.match(r"^\s*营业收入(?:（元）|\(元\))?\s", line)
                    and len(vals) >= 3
                    and any("2025" in l for l in lines[:i])
                ):
                    continue
                started = True
                unit = scale("".join(lines[max(0, i - 14) : i + 1]))
            if "第一季度" in line or "分季度主要" in line:
                break
            if len(vals) < 2 or vals[0].startswith("2025"):
                continue
            before = re.split(r"[-−]?\d", line)[0].strip()
            if not before or len(before) < 3:
                before = (lines[i - 1] if i > 0 and not NUM.search(lines[i - 1]) else "") + before
            label = re.sub(r"\s+", "", before)
            context = label
            key = None
            if label.startswith("营业收入") and "revenue" not in out:
                key = "revenue"
            elif ("扣除非" in context or "非经常性损" in context) and "每股" not in context:
                key = "core"
            elif "经营活动产生" in context or "流量净额" in label:
                key = "cash"
            elif "基本每股" in context:
                key = "eps"
            elif "稀释每股" in context:
                key = "diluted"
            elif "加权平均净资产收益" in context and "扣除" not in context:
                key = "roe"
            elif label.startswith(("资产总额", "总资产")):
                key = "assets"
            elif label.startswith(("归属于", "属于上市公司")):
                if "净资产" in context or "净资产" in line or ("profit" in out and "cash" in out):
                    key = "equity"
                else:
                    key = "profit"
            if key and key not in out:
                measure = "元/股" if key in ("eps", "diluted") else "%" if key == "roe" else unit
                add(key, p, vals[0], vals[1], measure, METRICS[key], head, "主要会计数据及财务指标")
        if len(out) >= 9 or any("第一季度" in t for t in lines) and started:
            break

    for pg in pages[:86]:
        p = pg["page"]
        lines = pg["lines"]
        if p <= out["revenue"]["page"]:
            continue
        for i, l in enumerate(lines):
            if not re.search(r"\d", l):
                continue
            label = re.split(r"[-−]?\d", l)[0].strip().replace(" ", "")
            vals = NUM.findall(l)
            if not vals:
                continue
            context = "".join(lines[max(0, i - 13) : i + 1])

            def metric(k, u, s, first=0, second=1):
                if len(vals) <= first:
                    return
                prior = vals[second] if len(vals) > second else None
                add(k, p, vals[first], prior, u, label, mgmt, s)

            if not label and i and re.match("^(海外|境外|中国大陆以外)", lines[i - 1]):
                label = lines[i - 1]
            if re.fullmatch(r"研发投入(金额|合计)([（(].*[)）])?", label):
                metric("rd", scale(context, unit), "研发投入情况")
            elif re.fullmatch(r"研发投入(总额)?占营业收入(的)?(比例|比重)([（(].*[)）])?", label):
                metric("intensity", "%", "研发投入情况")
            elif re.fullmatch(r"(公司)?研发人员的?数量([（(]人[)）])?", label) and "%" not in vals[0]:
                metric("researchers", "人", "研发人员构成")
            elif label == "研发费用" and len(vals) >= 2 and abs(dec(vals[0])) > 10000:
                metric("expense", scale(context, unit), "费用变动")
            elif (
                re.fullmatch(
                    r"(境外|海外|国外|外销|中国大陆以外地?|境外地区|海外地区(?:[（(].*)?|国外地区|海外业务|海外市场|国际市场|海外销售)",
                    label,
                )
                and len(vals) >= 4
                and "%" in vals[1]
                and "%" in vals[3]
            ):
                label = (
                    re.sub(r"[（(].*", "", label).removesuffix("以外地") + "以外地区"
                    if label.endswith("以外地")
                    else re.sub(r"[（(].*", "", label)
                )
                metric("foreign", scale(context, unit), "营业收入构成 · 分地区", 0, 2)
                metric("foreign_share", "%", "营业收入构成 · 分地区", 1, 3)
    if "profit" in out and out["profit"]["page"] == out["revenue"]["page"]:
        a, b = out["profit"], out["revenue"]
        add(
            "margin",
            a["page"],
            str(round(a["value"] / b["value"] * 100, 6)),
            str(round(a["prev"] / b["prev"] * 100, 6)),
            "%",
            "归母净利润 ÷ 营业收入 × 100%",
            head,
            "按披露数据计算",
        )
    return out


if __name__ == "__main__":
    allfacts = {}
    for row in manifest():
        code = row["code"]
        pages = json.loads((DATA / (code + ".json")).read_text())
        facts = get_values(row, pages)
        print(row["name"], " ".join(f"{k}={round(v['value'], 3)}" for k, v in facts.items()))
        allfacts[code] = facts
    dump(allfacts, DATA / "facts.json")
