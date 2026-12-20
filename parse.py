"""Keep physical PDF page numbers, original table grids, headings and ordered lines."""

import os
import re
from concurrent.futures import ProcessPoolExecutor

import fitz

from settings import DATA, PDF, dump, manifest


def pageinfo(document, page):
    p = page.number + 1
    text = page.get_text("text", sort=True)
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if lines and ("年度报告" in lines[0] or re.fullmatch(r"\d+\s*/\s*\d+", lines[0])):
        lines = lines[1:]
    if lines and re.fullmatch(r"\s*\d+\s*(/\s*\d+)?\s*", lines[-1]):
        lines.pop()
    return p, lines


def chapter(lines, prior):
    for line in lines[:10]:
        t = re.sub(r"\s", "", line)
        m = re.match(r"^第[一二三四五六七八九十\d]+节([^.…]{2,30})$", t)
        if m and not t[-1].isdigit():
            return m[1]
    return prior


def extract(row):
    code = row["code"]
    pagefile = DATA / (code + ".json")
    if pagefile.exists():
        return
    doc = fitz.open(PDF / (code + ".pdf"))
    pages = []
    section = "封面与目录"
    for page in doc:
        p, lines = pageinfo(doc, page)
        section = chapter(lines, section)
        tables = []
        if len(lines) > 2 and len(page.get_cdrawings()) > 6:
            try:
                for grid in page.find_tables().tables:
                    if grid.col_count < 2:
                        continue
                    cells = [[re.sub(r"\s+", "", s or "") for s in row] for row in grid.extract()]
                    cells = [r for r in cells if any(r)]
                    if len(cells) < 1:
                        continue
                    cols = [j for j in range(len(cells[0])) if any(r[j] for r in cells)]
                    if len(cols) > 1:
                        tables.append(
                            {
                                "box": [round(float(v), 1) for v in grid.bbox],
                                "rows": [[r[j] for j in cols] for r in cells],
                            }
                        )
            except Exception as exc:
                print(code, p, type(exc).__name__, flush=True)
        pages.append(dict(page=p, section=section, lines=lines, tables=tables))
        if p % 60 == 0:
            print(code, p, flush=True)
    dump(pages, pagefile)
    print("ready", code, len(pages), sum(len(p["tables"]) for p in pages), flush=True)


if __name__ == "__main__":
    with ProcessPoolExecutor(min(4, os.cpu_count() or 2)) as pool:
        list(pool.map(extract, manifest()))
