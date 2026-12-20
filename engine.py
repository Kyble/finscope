"""Local retrieval. Evaluation files are deliberately outside the answer path."""

import json
import re
import sqlite3
import threading
import time
from collections import Counter

import numpy as np

from facts import METRICS
from indexer import BGE, terms
from settings import CODES, DATA, GROUPS, manifest

CORP = {r["code"]: r for r in manifest()}
PATTERNS = [
    ("core", r"扣非(?:归母)?(?:净利润|净利|利润)?|扣除非经常性损益(?:后)?(?:的)?净利润"),
    ("margin", r"归母净利率|归母利润率|归母净利润占(?:营业收入|营收)(?:的)?(?:比重|比例)"),
    (
        "intensity",
        r"研发(?:投入|支出|经费)?(?:总额)?(?:占(?:营业收入|营收|收入|销售额)?(?:的)?(?:比重|比例|比)?|强度|投入率)|研收比",
    ),
    ("researchers", r"研发(?:人员|员工|团队|人数|人力)"),
    ("expense", r"研发费用|研究开发费用"),
    ("rd", r"研发(?:投入|支出|经费|金额|投了多少|投了|开支)|投入(?:了)?多少(?:资金)?(?:用于)?研发"),
    (
        "foreign_share",
        r"(?:境外|海外|国外|外销|海外地区|境外地区)(?:销售)?(?:营业收入|营收|收入|业务)?(?:占(?:公司)?(?:总)?(?:营业收入|营收|收入)?(?:的)?(?:比重|比例|比)?|比重|比例)",
    ),
    ("foreign", r"(?:境外|海外|国外|外销)(?:地区)?(?:销售)?(?:营业收入|营收|收入|销售额)"),
    (
        "cash",
        r"经营(?:活动)?(?:产生)?(?:的)?(?:现金流量|现金流|现金净流量|净现金流)(?:量)?(?:净额)?|经营性现金流(?:净额)?|经营净现金流|经营现金净流入|经营现金净额|净经营现金流",
    ),
    ("roe", r"加权平均净资产收益率|净资产收益率|roe"),
    ("diluted", r"稀释每股收益"),
    ("eps", r"(?:基本)?每股(?:收益|盈利)|eps"),
    ("equity", r"(?:归母|归属于上市公司股东的)?净资产"),
    ("assets", r"总资产|资产总额|资产总计|资产规模"),
    (
        "profit",
        r"(?:归母|归属(?:于)?(?:上市公司)?股东(?:的)?)?(?:净利润|净利|净损益|净亏损)|归母利润|归母盈利",
    ),
    ("revenue", r"营业收入|总营收|营收|营业额|销售收入|营业总收入"),
]


def metrics(q):
    matches = []
    for key, regex in PATTERNS:
        found = list(re.finditer(regex, q))
        if found:
            matches.append((found[0].start(), key))
            q = re.sub(regex, lambda m: " " * len(m[0]), q)
    if not matches and re.search("扭亏|转盈|转亏|盈利|亏损|赚钱|挣钱", q):
        return ["profit"]
    return [k for _, k in sorted(matches)]


def codes_of(q, chosen):
    matches = [c for c, r in CORP.items() if c in q or r["name"] in q]
    if matches:
        return matches
    if chosen in CODES:
        return [chosen]
    for k, v in GROUPS.items():
        if k in q:
            return v
    if re.search("光伏板块|光伏组|光伏公司|光伏企业", q):
        return GROUPS["光伏与逆变器"]
    if re.search("锂电材料|上游材料", q):
        return GROUPS["锂电材料"]
    return list(CODES)


def valuefmt(x, unit):
    if x is None:
        return "未披露"
    return (
        f"{x:,.0f}"
        if unit == "人"
        else f"{x:,.4f}".rstrip("0").rstrip(".")
        if unit == "元/股"
        else f"{x:,.2f}"
    ) + unit


def change(f):
    v, p = f["value"], f["prev"]
    if p is None:
        return (None, "—")
    if f["unit"] == "%":
        return (v - p, f"{v - p:+.2f} 个百分点")
    if p < 0:
        return (None, "扭亏为盈" if v > 0 else "减亏" if v > p else "亏损扩大" if v < p else "持平")
    if p == 0:
        return (None, "上年基数为零")
    y = 100 * (v / p - 1)
    return (y, f"{y:+.2f}%")


def unitfmt(v, u, q):
    if u == "亿元" and "万元" in q and "亿元" not in q:
        return f"{v * 10000:,.2f}万元"
    if u == "亿元" and re.search("多少元|用元|以元|精确到元", q) and "亿元" not in q:
        return f"{v * 100000000:,.2f}元"
    return valuefmt(v, u)


def highlow(q):
    m = re.search(
        r"(?:前|top|最高的?|最低的?|最大(?:的)?|最小(?:的)?|倒数|排名前)([一二三四五六七八九十]|\d{1,2})",
        q,
    )
    if m:
        return int(m[1]) if m[1].isdigit() else "一二三四五六七八九十".index(m[1]) + 1
    if re.search(
        "最高|最大|最多|最快|最低|最少|最小|排名第一|谁更|哪家更|哪一家更", q
    ) and not re.search("排序|排列|排名表|高到低|低到高|分别", q):
        return 1
    return 0


def predicates(q, keys):
    """Basic sign conditions tied to the metric immediately preceding them."""
    result = {}
    for phrase in re.split(r"[,，。；、]|但是|但|而且|同时|且|并且", q):
        active = metrics(phrase)
        for key in active:
            if key not in keys:
                continue
            if re.search(r"为负|负值|小于[零0]|低于[零0]|亏损", phrase):
                result[key] = "negative"
            if re.search(r"为正|正值|大于[零0]|高于[零0]|盈利", phrase):
                result[key] = "positive"
            if re.search("扭亏|转盈|亏(?:损)?.{0,6}转(?:为|成)?盈|负转正", phrase):
                result[key] = "turn"
            elif re.search("转亏|盈(?:利)?.{0,6}转(?:为|成)?亏|正转负", phrase):
                result[key] = "loss"
    return result


class Engine:
    def __init__(self):
        self.chunks = json.loads((DATA / "chunks.json").read_text())
        self.facts = json.loads((DATA / "facts.json").read_text())
        self.ids = {(r["code"], r["key"]): i for i, r in enumerate(self.chunks) if r["kind"] == "fact"}
        self.encoder = BGE(2)
        self.vectors = np.load(DATA / "vectors.npy", mmap_mode="r")
        self.lengths = np.load(DATA / "lengths.npy")
        self.weights = 1.35 * (0.3 + 0.7 * self.lengths / self.lengths.mean())
        self.names = np.array([c["code"] for c in self.chunks])
        self.lock = threading.Lock()
        self.freq = Counter()
        for chunk in self.chunks:
            self.freq.update(set(terms(chunk["text"])))
        self.stats = {}
        for code in CODES:
            pages = json.loads((DATA / (code + ".json")).read_text())
            self.stats[code] = dict(
                pages=len(pages),
                tables=sum(len(pg["tables"]) for pg in pages),
                chunks=int((self.names == code).sum()),
            )
        if len(self.ids) != sum(len(m) for m in self.facts.values()):
            raise ValueError("Rebuild facts and index together")
        if len(self.chunks) != len(self.vectors) or len(self.vectors) != len(self.weights):
            raise ValueError("Mixed index versions")

    def retrieve(self, query, scope):
        n = len(self.chunks)
        v = self.encoder.query(query)
        dense = self.vectors @ v
        bm = np.zeros(n, dtype=np.float32)
        db = sqlite3.connect(DATA / "lexical.sqlite")
        try:
            for term in sorted(set(terms(query))):
                row = db.execute("SELECT posting FROM terms WHERE term=?", (term,)).fetchone()
                if not row:
                    continue
                postings = np.frombuffer(row[0], dtype=np.int32).reshape(-1, 2)
                idx, tf = postings.T
                idf = np.log1p((n - len(tf) + 0.5) / (len(tf) + 0.5))
                bm[idx] += idf * tf * 2.35 / (tf + self.weights[idx])
        finally:
            db.close()
        keep = np.isin(self.names, scope)

        def ranks(arr):
            order = np.argsort(-np.where(keep, arr, -1e6), kind="stable")
            index = np.empty(n, dtype=int)
            index[order] = np.arange(1, n + 1)
            return index

        rd = ranks(dense)
        rb = ranks(bm)
        score = 1 / (45 + rd) + np.where(bm > 0, 1 / (45 + rb), 0)
        score[~keep] = 0

        def cite(i):
            c = self.chunks[i]
            return dict(
                **c,
                name=CORP[c["code"]]["name"],
                cos=round(float(dense[i]), 4),
                bm=round(float(bm[i]), 3),
                dense_rank=int(rd[i]),
                bm_rank=int(rb[i]) if bm[i] > 0 else None,
            )

        return np.argsort(-score)[: min(55, int(keep.sum()))], cite, v

    def answer(self, q, chosen=None):
        with self.lock:
            return self._answer(q, chosen)

    def _answer(self, q, chosen):
        start = time.monotonic()
        q0 = q.strip()
        q = re.sub(r"\s+", "", q0).lower().replace("％", "%")
        if not q or len(q) > 320:
            raise ValueError("请输入 1–320 字的问题")
        scope = codes_of(q, chosen)
        keys = metrics(q)
        years = set(map(int, re.findall("20[0-9]{2}", re.sub(r"(?<!\d)\d{6}(?!\d)", "", q))))

        def result(mode, title, answer, refs=None, **other):
            return dict(
                question=q0,
                mode=mode,
                title=title,
                answer=answer,
                refs=refs or [],
                scope=scope,
                ms=round(1000 * (time.monotonic() - start)),
                **other,
            )

        def refuse(msg):
            return result("limited", "这份资料不足以回答", msg)

        if years - {2024, 2025} or re.search(
            "实时|明年|明天|股价预测|季度|半年报|一季报|三季报|预测.*股价", q
        ):
            return refuse(
                "当前索引收录 2025 年报全文，数值比较支持年报所列的 2025 年和 2024 年。其他期间、实时行情及预测请另查来源。"
            )
        if any(c not in CORP for c in re.findall(r"(?<!\d)\d{6}(?!\d)", q)):
            return refuse("问题包含库外证券代码，请在年报库中选择已收录公司。")
        if len(scope) == 12 and not re.search(
            "12家|十二家|样本|所有|各家|这些|哪家|哪些|行业|排名|排行|最高|最低|排序|谁|前[一二三四五0-9]|比较|对比|公司中|全库|全体|这批|这组",
            q,
        ):
            return refuse(
                "请注明公司简称、六位证券代码，或在输入框中选定一家企业。跨公司问题可以指定“12 家公司”。"
            )
        ask = q
        for c in scope:
            ask = ask.replace(CORP[c]["name"], "").replace(c, "")
        ask = re.sub(r"202[45]年?|请问|请列出|年报中|年报里", "", ask)
        if "净利润率" in ask and "归母" not in ask:
            return refuse(
                "净利润率存在合并净利润和归母净利润两种口径。当前已核验归母净利率，请明确是否使用归母口径。"
            )
        if re.search("上半年|下半年|月度|单月|上季度|q[1-4]|三年|近几年", ask):
            return refuse("数值比较目前只覆盖本年和上年两个年度，暂不对其他时间跨度给出单个数值。")
        narrative = bool(
            re.search(
                "为什么|原因|如何解释|怎么看|怎么看待|哪些措施|哪些风险|怎样|主要风险|风险因素|如何应对|战略|竞争力|主营业务|业务模式|主要产品|风险|怎么解释|为何|如何管理|有哪些产品",
                ask,
            )
        )
        if years == {2024} and (narrative or re.search("增长|同比|增速|增减|降幅|扭亏|少了|多了", ask)):
            return refuse("2024 年仅收录可比数据列，无法核实当期经营解释或相对 2023 年的变化。")
        if not narrative and re.search(
            r"合计多少|总和|均值|平均值|加起来|中位数|(?:超过|大于|小于|不低于|高于|低于)[1-9一二三四五六七八九十]",
            ask,
        ):
            return refuse("该问题需要额外汇总或指定阈值。请先在指标对比页核对各公司的可比数据。")
        if not narrative and re.search(
            "分季度|分产品|母公司口径|按地区|一季度|扣非每股|毛利率|负债率|研发费用率|市盈率|研发人员占比|人均|应收账款|净利润率|季度|分红|出货|销量|市场份额|产能|出货量|储能|动力电池|现金流占|占.*利润|合并净利润",
            ask,
        ):
            keys = []
        if re.search("主营业务|主要业务|做什么|核心业务|做什么的|主要产品", ask):
            ask += " 主要从事 主要经营 主要业务"
            narrative = True
        query = ask + " " + " ".join(METRICS[k] for k in keys)
        order, cite, queryvec = self.retrieve(query, scope)
        trace = [cite(i) for i in order[:8]]
        if years == {2024} and not keys:
            return refuse("仅可查询 2025 年报中的 2024 年可比指标，请明确指标名称。")
        if not keys or narrative:
            return self.extractive(result, ask, order, cite, queryvec, trace, scope)
        refs = []
        rows = []
        missing = []
        growth = bool(
            re.search(
                "增幅|增速|增长率|同比.*(?:排名|排|增|下降|高|低)|同比变化率|增长.*(?:高|低|快)|涨幅|变动率",
                ask,
            )
        )
        prior = years == {2024} or (
            not years
            and re.search("去年|上年", ask) is not None
            and not re.search("今年|本年|较|同比|比上年|比去年", ask)
        )
        if prior and growth:
            return refuse("2024 年同比需要 2023 年同口径基数。当前比较索引没有校验该列。")
        for code in scope:
            f = self.facts[code]
            if not all(k in f and (not prior or f[k]["prev"] is not None) for k in keys):
                missing.append(CORP[code]["name"])
                continue
            items = []
            for k in keys:
                cell = f[k].copy()
                i = self.ids[code, k]
                y, s = change(cell)
                val = cell["prev"] if prior else cell["value"]
                delta = None if cell["prev"] is None else cell["value"] - cell["prev"]
                items.append(
                    dict(
                        **cell,
                        display=unitfmt(val, cell["unit"], ask),
                        last=valuefmt(cell["prev"], cell["unit"]),
                        growth=y,
                        change=s,
                        diff=delta,
                        sort=y if growth else val,
                        idx=int(i),
                    )
                )
            rows.append(dict(code=code, name=CORP[code]["name"], items=items))
        if not rows:
            return refuse("没有可直接比较的同口径披露。可在年报库查看具体章节和原表。")
        conditions = predicates(q, keys) if len(scope) > 1 else {}

        def matches(item):
            v = item["prev"] if prior else item["value"]
            cond = conditions.get(item["key"])
            if cond == "negative":
                return v < 0
            if cond == "positive":
                return v > 0
            if cond == "loss":
                return v < 0 and item["prev"] is not None and item["prev"] > 0
            if cond == "turn":
                return v > 0 and item["prev"] is not None and item["prev"] < 0
            return True

        scanned = [it["idx"] for r in rows for it in r["items"]]
        if prior and set(conditions.values()) & {"loss", "turn"}:
            return refuse("判断上年是否发生盈亏转换还需要前一年的数据。")
        if conditions:
            rows = [r for r in rows if all(matches(it) for it in r["items"])]
        ascending = bool(
            re.search("最低|最少|从低到高|由低到高|从小到大|升序|倒数|降幅最大|谁更低|哪家更低", q)
        )

        def sortkey(r):
            s = r["items"][0]["sort"]
            return (s is None, 0 if s is None else (s if ascending else -s))

        rows.sort(key=sortkey)
        if not rows:
            return result(
                "limited",
                "未发现符合条件的企业",
                "按可比口径逐家公司筛选后，没有同时满足这些条件的记录。",
                trace[:3],
                trace=trace,
            )
        if growth and len(scope) > 1 and any(r["items"][0]["sort"] is None for r in rows):
            unranked = [r for r in rows if r["items"][0]["sort"] is None]
            missing.extend(r["name"] for r in unranked)
            rows = [r for r in rows if r["items"][0]["sort"] is not None]
            if not rows:
                return refuse("上年基数非正或缺少同口径数据，无法按增长率排序。")
        top = highlow(q) if len(rows) > 1 else 0
        if top:
            rows = rows[:top]
        for row in rows:
            for it in row["items"]:
                refs.append(cite(it.pop("idx")))
                it["ref"] = len(refs)
        label = "、".join(METRICS[k] for k in keys)
        year = "2024" if prior else "2025"
        if len(scope) == 1:
            row = rows[0]
            parts = []
            for it in row["items"]:
                phrase = f"{it['label']}为 {it['display']}"
                if not prior and it["prev"] is not None:
                    phrase += f"，上年为 {it['last']}"
                    if it["change"] != "—":
                        phrase += ("，" if it["growth"] is None else "，同比 ") + it["change"]
                    if it["unit"] != "%" and re.search(
                        "多了|增加了|增长了|减少了|少了|差额|相差|变化了|变动额|增加多少|差多少", ask
                    ):
                        u = "个百分点" if it["unit"] == "%" else it["unit"]
                        phrase += (
                            "，"
                            + ("增加" if it["diff"] >= 0 else "减少")
                            + " "
                            + unitfmt(abs(it["diff"]), u, ask)
                        )
                parts.append(phrase + f" [{it['ref']}]。")
            title = f"{row['name']} · {year} 年{label}"
            answer = "".join(parts)
        else:
            tag = "同比变动" if growth else ""
            title = f"{year} 年{label}{tag}" + (" · 条件筛选" if conditions else " · 横向比较")

            def brief(r):
                return (
                    r["name"]
                    + " "
                    + "、".join(
                        (it["change"] if growth else it["display"]) + f" [{it['ref']}]"
                        for it in r["items"]
                    )
                )

            if conditions:
                answer = f"满足筛选条件的有 {len(rows)} 家。" + "，".join(brief(r) for r in rows) + "。"
            else:
                answer = (
                    ("由低到高" if ascending else "由高到低")
                    + "排列，"
                    + "，".join(brief(r) for r in rows[: min(4, len(rows))])
                    + "。"
                )
                if len(rows) > 4:
                    answer += "其余企业见下方完整列表。"
                if (
                    len(rows) == 2
                    and len(keys) == 1
                    and re.search("相差|差多少|差距|高出|多多少|多了", q)
                ):
                    a, b = (r["items"][0] for r in rows)
                    if a["sort"] is not None and b["sort"] is not None:
                        u = "个百分点" if growth or a["unit"] == "%" else a["unit"]
                        answer += "两者相差 " + unitfmt(abs(a["sort"] - b["sort"]), u, ask) + "。"
        return result(
            "facts",
            title,
            answer,
            refs,
            rows=rows,
            year=year,
            metrics=keys,
            growth=growth,
            missing=missing,
            trace=trace,
            checked=[self.chunks[i]["id"] for i in scanned],
        )

    def extractive(self, result, q, order, cite, vector, trace, scope):
        # Rank coherent sentence windows; answer with attributed extracts, never invent a rationale.
        candidates = []
        seen = set()
        terms_q = {
            w
            for w in terms(q)
            if w
            not in (
                "为什么",
                "什么",
                "如何",
                "哪些",
                "公司",
                "年报",
                "请问",
                "报告",
                "因素",
                "采取",
                "提到",
                "措施",
                "哪些",
                "内容",
                "主要",
                "原因",
                "多少",
            )
        }
        # Retain the modifier in compound concepts such as currency vs. interest risk.
        modifiers = re.findall(r"([一-鿿]{2})(?:波动|变动|变化|上升|下降|管理)?风险", q)
        modifiers = [
            x
            for x in modifiers
            if x not in ("哪些", "面临", "主要", "什么", "经营", "相关", "重大", "市场", "存在")
        ]
        for pos, i in enumerate(order):
            r = self.chunks[i]
            if r["kind"] == "fact":
                continue
            segments = re.split(r"\n|(?<=。)", r["text"])
            for j, s in enumerate(segments):
                s = s.strip()
                if len(s) < 12 or len(s) > 390 or s[:35] in seen:
                    continue
                if s.count("|") > 5 or len(re.findall("[\u4e00-\u9fff]", s)) < 10:
                    continue
                score = len(set(terms(s)) & terms_q)
                if score == 0 and pos > 8:
                    continue
                seen.add(s[:35])
                chunk = s
                if j + 1 < len(segments):
                    following = segments[j + 1].strip()
                    if (
                        following
                        and len(chunk + following) < 270
                        and "|" not in following
                        and not re.match(r"^\d+[、.]", following)
                    ):
                        chunk += following
                if not score and len(chunk) < 40:
                    continue
                if modifiers and not any(mod in chunk for mod in modifiers):
                    continue
                if re.search("□|不适用|调整后的主营业务|非主营业务分析", chunk) or re.search(
                    "^[，、；。]", s
                ):
                    continue
                candidates.append((i, chunk, score, pos))
        if not candidates:
            return result(
                "limited",
                "没有可靠的证据",
                "未定位到能回答问题的完整段落，请尝试明确指标或业务名称。",
                trace[:3],
                trace=trace,
            )
        candidates = sorted(candidates, key=lambda t: (-t[2], t[3]))[:40]
        sim = self.encoder.encode([t[1] for t in candidates]) @ vector

        # Rare query concepts carry more information than generic words such as risk.
        def coverage(s):
            matched = set(terms(s)) & terms_q
            idf = sum(np.log((len(self.chunks) + 1) / (self.freq[t] + 1)) for t in sorted(matched))
            phrase = sum(1 for i in range(len(q) - 2) if q[i : i + 3] in s)
            return float(idf + min(phrase, 5) * 1.75)

        weight = [coverage(t[1]) for t in candidates]
        best = max(max(weight), 1)

        def score(j):
            return float(sim[j]) + 0.21 * weight[j] / best + 0.07 / (1 + candidates[j][3] / 6)

        ranks = sorted(range(len(candidates)), key=lambda j: -score(j))
        picks = []
        refs = []
        for j in ranks:
            i, chunk, hits, _ = candidates[j]
            r = cite(i)
            if not hits or sim[j] < 0.40 or weight[j] < best * 0.43:
                continue
            if score(j) < score(ranks[0]) - 0.13:
                continue
            if any(old["code"] == r["code"] and old["page"] == r["page"] for old in refs):
                continue
            if any(
                len(set(terms(chunk)) & set(terms(t)))
                / max(1, min(len(set(terms(chunk))), len(set(terms(t)))))
                > 0.65
                for t in picks
            ):
                continue
            if len(picks) >= 2:
                break
            refs.append(r)
            picks.append(chunk)
        if not refs:
            return result(
                "limited",
                "未找到足够相关的段落",
                "请缩小问题范围后重试。下方仅列关联页面。",
                trace[:3],
                trace=trace,
            )
        name = CORP[scope[0]]["name"] if len(scope) == 1 else "多家公司"
        return result(
            "passage",
            name + " · 年报原文摘录",
            "\n".join(f"{r['name']}  ·  {s} [{j}]" for j, (r, s) in enumerate(zip(refs, picks), 1)),
            refs,
            trace=trace,
        )
