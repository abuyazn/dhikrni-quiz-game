#!/usr/bin/env python3
"""يبني ملف المعاينة الواحد ونسخة المشروع من القالب وبنك الأسئلة."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREVIEW = ROOT.parent / "your_files" / "dhikrni_quiz_game.html"


def main() -> None:
    bank = json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))
    template = (ROOT / "template.html").read_text(encoding="utf-8")
    if "__BANK_JSON__" not in template:
        raise SystemExit("العنصر النائب __BANK_JSON__ غير موجود في القالب")
    html = template.replace(
        "__BANK_JSON__", json.dumps(bank, ensure_ascii=False, separators=(",", ":"))
    )
    (ROOT / "index.html").write_text(html, encoding="utf-8")
    PREVIEW.parent.mkdir(parents=True, exist_ok=True)
    PREVIEW.write_text(html, encoding="utf-8")
    print(f"تم البناء: {len(bank['questions'])} سؤالاً")
    print(ROOT / "index.html")
    print(PREVIEW)


if __name__ == "__main__":
    main()
