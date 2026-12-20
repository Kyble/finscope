"""Page-local chunks, locally computed BGE vectors, and a full-text BM25 inverted file."""

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict

import numpy as np

from settings import CODES, DATA, dump, manifest

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


class BGE:
    def __init__(self, threads=3):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.model = ort.InferenceSession(
            str(DATA / "model_quantized.onnx"), opts, providers=["CPUExecutionProvider"]
        )
        self.tok = Tokenizer.from_file(str(DATA / "tokenizer.json"))
        self.tok.enable_truncation(max_length=144)

    def encode(self, strings):
        items = [e.ids for e in self.tok.encode_batch(strings)]
        order = sorted(range(len(items)), key=lambda i: len(items[i]))
        out = np.zeros((len(items), 512), dtype="float32")
        for a in range(0, len(items), 16):
            ids = order[a : a + 16]
            tokens = np.zeros((len(ids), len(items[ids[-1]])), dtype="int64")
            for j, i in enumerate(ids):
                tokens[j, : len(items[i])] = items[i]
            out[ids] = self.model.run(
                None,
                dict(
                    input_ids=tokens,
                    attention_mask=(tokens != 0).astype("int64"),
                    token_type_ids=np.zeros_like(tokens),
                ),
            )[0][:, 0, :]
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-8)

    def query(self, q):
        return self.encode(["为这个句子生成表示以用于检索相关文章：" + q])[0]


def tidy(t):
    s = re.sub(r"[\ue000-\uf8ff]", "", t)
    s = re.sub(r"\s{2,}", " | ", s)
    return re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])", "", s.strip())


def blocks(text, limit=490):
    buff = ""
    for t in text:
        for part in re.findall(r".{1,490}", t):
            if len(buff) + len(part) > limit and len(buff) > 90:
                yield buff.strip()
                buff = ""
            if buff and (
                buff[-1] in "。！？；："
                or "|" in part
                or "|" in buff.split("\n")[-1]
                or re.match(r"^[(（一二三四五六七八九\d]", part)
            ):
                buff += "\n"
            buff += part
    if buff:
        yield buff.strip()


def build_chunks(row):
    pages = json.loads((DATA / (row["code"] + ".json")).read_text())
    chapters = {}
    if len({p["section"] for p in pages}) < 9:
        for pg in pages[:12]:
            for line in pg["lines"]:
                m = re.match(
                    r"^第[一二三四五六七八九十]+节(.{2,32}?)\.{3,}(\d+)$", re.sub(r"\s+", "", line)
                )
                if m:
                    chapters.setdefault(int(m[2]), []).append(m[1])
    chunks = []
    for pg in pages:
        section = pg["section"]
        if any(
            re.match(r"^.{0,4}公司简介和主要财务指标$", re.sub(r"\s", "", l)) for l in pg["lines"][:5]
        ):
            section = "公司简介和主要财务指标"
        if pg["page"] <= 20 and any("主要会计数据" in s for s in pg["lines"]):
            section = "公司简介和主要财务指标"
        if len(chapters) >= 6 and any(k <= pg["page"] for k in chapters):
            section = " · ".join(chapters[max(k for k in chapters if k <= pg["page"])])
        code = row["code"]

        def append(kind, txt):
            if len(txt) < 6:
                return
            chunks.append(
                dict(
                    code=code,
                    page=pg["page"],
                    section=section,
                    kind=kind,
                    text=txt,
                    id=f"{code}-{pg['page']:03d}-{kind[0]}{len(chunks) + 1}",
                )
            )

        for part in blocks([tidy(t) for t in pg["lines"]]):
            append("passage", part)
        for tb in pg["tables"]:
            lines = [" | ".join(x for x in r if x) for r in tb["rows"]]
            if len(lines) < 2 or sum(map(len, lines)) < 60:
                continue
            header = lines[0] if not re.search(r"\d,\d{3}", lines[0]) else ""
            for part in blocks(lines, 640):
                if header and not part.startswith(header):
                    part = header + "\n" + part
                append("table", part)
    return chunks


def compact(t):
    # Dense representation emphasizes concepts; every original value remains in BM25.
    t = re.sub(r"[-+]?\d[\d,]*\.\d+%?|\d{1,3}(?:,\d{3})+", " ", t)
    t = re.sub(r"[| \n]+", " ", t)
    if len(t) > 124:
        t = t[:68] + " " + t[len(t) // 2 - 13 : len(t) // 2 + 13] + " " + t[-30:]
    return t


def terms(t):
    for word in re.findall(r"[a-z]+|[0-9]+(?:\.[0-9]+)?|[\u4e00-\u9fff]+", t.lower().replace(",", "")):
        if "\u4e00" <= word[0] <= "\u9fff":
            if len(word) == 1:
                yield word
            for j in range(len(word) - 1):
                yield word[j : j + 2]
        else:
            yield word


def lexical(chunks):
    sizes = []
    postings = defaultdict(list)
    for i, c in enumerate(chunks):
        freqs = Counter(terms(c["section"] + " " + c["text"]))
        sizes.append(sum(freqs.values()))
        for token, n in freqs.items():
            postings[token].append((i, n))
    db = sqlite3.connect(DATA / "lexical.sqlite")
    db.execute("DROP TABLE IF EXISTS terms")
    db.execute("CREATE TABLE terms(term TEXT PRIMARY KEY, posting BLOB)")
    db.executemany(
        "INSERT INTO terms VALUES (?,?)",
        ((k, np.asarray(v, dtype=np.int32).tobytes()) for k, v in postings.items()),
    )
    db.commit()
    db.close()
    np.save(DATA / "lengths.npy", np.array(sizes, dtype="float32"))


if __name__ == "__main__":
    remaining = manifest()
    started = time.time()
    encoder = BGE(int(os.getenv("FINSCOPE_THREADS", "3")))
    while remaining:
        choices = [r for r in remaining if (DATA / (r["code"] + ".json")).exists()]
        if not choices:
            if "--wait" not in sys.argv:
                raise FileNotFoundError("Run parse.py first")
            time.sleep(2)
            continue
        r = choices[0]
        code = r["code"]
        remaining.remove(r)
        chunks = build_chunks(r)
        out = DATA / (code + ".npy")
        tag = DATA / (code + ".digest")
        strs = [c["section"] + " " + compact(c["text"]) for c in chunks]
        key = hashlib.sha256(json.dumps(strs).encode()).hexdigest()
        print("encoding", code, len(chunks), flush=True)
        if not (out.exists() and tag.exists() and tag.read_text() == key):
            vec = encoder.encode(strs)
            np.save(out, vec)
            tag.write_text(key)
        dump(chunks, DATA / (code + ".blocks"))
        print("encoded", code, round(time.time() - started, 1), flush=True)
    chunks = sum([json.loads((DATA / (c + ".blocks")).read_text()) for c in CODES], [])
    V = np.concatenate([np.load(DATA / (c + ".npy")) for c in CODES])
    from facts import get_values

    facts = {}
    records = []
    for row in manifest():
        c = row["code"]
        facts[c] = get_values(row, json.loads((DATA / (c + ".json")).read_text()))
        for k, item in facts[c].items():
            t = f"{item['source']} | {item['label']} | {item['row']} | 单位 {item['scale']} | 2025 年 {item['raw']}"
            if item["prior"] is not None:
                t += f" | 2024 年 {item['prior']}"
            records.append(
                dict(
                    id=f"{c}-{item['page']:03d}-F-{k}",
                    code=c,
                    page=item["page"],
                    section=item["section"],
                    kind="fact",
                    key=k,
                    text=t,
                )
            )
    dump(facts, DATA / "facts.json")
    V = np.concatenate((V, encoder.encode([r["text"] for r in records])))
    chunks.extend(records)
    assert V.shape == (len(chunks), 512)
    np.save(DATA / "vectors.npy", V)
    dump(chunks, DATA / "chunks.json")
    lexical(chunks)
    print("complete", len(chunks), round(time.time() - started, 1))
