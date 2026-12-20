import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.getenv("FINSCOPE_HOME", Path.home() / "Library/Application Support/FinScopeCourse"))
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
PDF = DATA / "reports"
PDF.mkdir(exist_ok=True)
GROUPS = {
    "整车与电池": ["300750", "002594", "300014", "002074"],
    "锂电材料": ["002460", "002466", "002812", "002709"],
    "光伏与逆变器": ["601012", "300274", "002459", "600438"],
}
CODES = sum(GROUPS.values(), [])


def manifest():
    return json.loads((HERE / "reports.json").read_text(encoding="utf-8"))


def dump(obj, path):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
