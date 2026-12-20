"""Download the fixed annual report corpus and the two BGE inference files."""

import hashlib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from settings import CODES, DATA, GROUPS, HERE, PDF, dump, manifest

CN = "https://www.cninfo.com.cn"
HEAD = {
    "Referer": CN + "/new/commonUrl/pageOfSearch?url=disclosure/list/search",
    "User-Agent": "Mozilla/5.0 (compatible; FinScope/1.0; academic research)",
}


def fetch(url, form=None):
    for attempt in range(3):
        try:
            r = requests.request(
                "POST" if form else "GET",
                url,
                headers=HEAD if "cninfo.com.cn" in url else {},
                data=form,
                timeout=(8, 55),
            )
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(1 + attempt * 2)


def discover():
    stocks = {x["code"]: x for x in fetch(CN + "/new/data/szse_stock.json").json()["stockList"]}
    rows = []
    for code in CODES:
        item = stocks[code]
        q = dict(
            pageNum=1,
            pageSize=30,
            column="szse",
            tabName="fulltext",
            plate="",
            stock=code + "," + item["orgId"],
            searchkey="",
            secid="",
            category="category_ndbg_szsh;",
            trade="",
            seDate="2026-01-01~2026-12-31",
            sortName="",
            sortType="",
            isHLtitle="true",
        )
        candidates = fetch(CN + "/new/hisAnnouncement/query", q).json()["announcements"] or []
        choices = [
            i
            for i in candidates
            if re.search("2025年(年度报告|年报)", i["announcementTitle"])
            and not re.search("摘要|英文|英语|关于|意见|公告|说明|提示|H股|审计", i["announcementTitle"])
            and i["secCode"] == code
            and i["adjunctUrl"].lower().endswith(".pdf")
        ]
        if not choices:
            raise ValueError((code, [x["announcementTitle"] for x in candidates]))
        ann = max(choices, key=lambda i: i["announcementTime"])
        rows.append(
            dict(
                code=code,
                name=item["zwjc"],
                group=next(k for k, v in GROUPS.items() if code in v),
                year=2025,
                title=ann["announcementTitle"],
                published=ann["adjunctUrl"].split("/")[1],
                url="https://static.cninfo.com.cn/" + ann["adjunctUrl"],
            )
        )
        print(code, rows[-1]["name"], rows[-1]["title"], rows[-1]["url"], flush=True)
        time.sleep(0.38)
    return rows


def report(row):
    path = PDF / (row["code"] + ".pdf")
    data = path.read_bytes() if path.exists() else fetch(row["url"]).content
    if not data.startswith(b"%PDF-") or len(data) <= 500_000:
        raise ValueError("Invalid PDF: " + row["code"])
    digest = hashlib.sha256(data).hexdigest()
    if row.get("sha256", digest) != digest:
        raise ValueError("PDF content changed: " + row["code"])
    row["sha256"] = digest
    if not path.exists():
        path.write_bytes(data)
    print(row["name"], len(data), flush=True)


def model():
    for name, digest in [
        (
            "onnx/model_quantized.onnx",
            "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
        ),
        ("tokenizer.json", "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"),
    ]:
        path = DATA / name.split("/")[-1]
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            continue
        for base in [
            "https://modelscope.cn/models/Xenova/bge-small-zh-v1.5/resolve/master/",
            "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/main/",
        ]:
            try:
                raw = fetch(base + name).content
                if hashlib.sha256(raw).hexdigest() == digest:
                    path.write_bytes(raw)
                    break
            except requests.RequestException:
                continue
        else:
            raise ValueError("Check model download and sha256: " + name)


if __name__ == "__main__":
    rows = discover() if "--discover" in sys.argv else manifest()
    if "--discover" in sys.argv and any(PDF.glob("*.pdf")):
        raise ValueError("Discovery requires a fresh FINSCOPE_HOME")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(report, rows))
    if "--discover" in sys.argv:
        dump(rows, HERE / "reports.json")
    model()
