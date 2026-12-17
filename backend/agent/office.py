"""办公文档生成 — Word(.docx) / PPT(.pptx) / 代码文件。"""
from __future__ import annotations
import ast
import re
import subprocess
import sys
from pathlib import Path
from utils.logger import get_logger

logger = get_logger("office")


def write_document(path: str, content: str, title: str = "") -> str:
    """写文档:按扩展名生成 .docx / .md / .txt。返回绝对路径。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    suffix = p.suffix.lower()

    if suffix == ".docx":
        try:
            from docx import Document
        except ImportError:
            raise RuntimeError("python-docx 未安装,请执行: pip install python-docx")

        doc = Document()
        if title:
            doc.add_heading(title, level=0)
        for raw in content.splitlines():
            line = raw.rstrip()
            if not line.strip():
                continue
            if line.startswith("### "):
                doc.add_heading(line[4:].strip(), level=3)
            elif line.startswith("## "):
                doc.add_heading(line[3:].strip(), level=2)
            elif line.startswith("# "):
                doc.add_heading(line[2:].strip(), level=1)
            elif line.lstrip().startswith(("- ", "* ", "• ")):
                doc.add_paragraph(line.lstrip()[2:].strip(), style="List Bullet")
            elif re.match(r"^\d+\.\s+", line.lstrip()):
                doc.add_paragraph(re.sub(r"^\d+\.\s+", "", line.lstrip()).strip(), style="List Number")
            else:
                doc.add_paragraph(line)
        doc.save(str(p))
    else:
        text = content
        if title:
            if suffix == ".md":
                if not text.lstrip().startswith("#"):
                    text = f"# {title}\n\n{text}"
            elif not text.lstrip().startswith(title):
                text = f"{title}\n\n{text}"
        p.write_text(text, encoding="utf-8")

    return str(p.resolve())


def create_pptx(path: str, title: str, slides: list, subtitle: str = "") -> dict:
    """生成 PPT。slides 每项: {title, bullets: [str] | str, notes?}"""
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
    except ImportError:
        raise RuntimeError("python-pptx 未安装,请执行: pip install python-pptx")

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    if title:
        slide = prs.slides.add_slide(prs.slide_layouts[0])
        slide.shapes.title.text = title
        if subtitle and len(slide.placeholders) > 1:
            slide.placeholders[1].text = subtitle

    count = 0
    for s in slides or []:
        if not isinstance(s, dict):
            continue
        st = str(s.get("title") or "")
        bullets = s.get("bullets")
        if bullets is None:
            bullets = s.get("content", [])
        if isinstance(bullets, str):
            bullets = [x.strip() for x in bullets.splitlines() if x.strip()]
        if not isinstance(bullets, list):
            bullets = [str(bullets)]

        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = st
        body = slide.placeholders[1]
        tf = body.text_frame
        tf.clear()
        for i, b in enumerate(bullets):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.text = str(b)
            for run in para.runs:
                run.font.size = Pt(20)

        notes = s.get("notes")
        if notes:
            slide.notes_slide.notes_text_frame.text = str(notes)
        count += 1

    if not title and count == 0:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "PPT"
        count = 1

    prs.save(str(p))
    return {"path": str(p.resolve()), "slides": count}


def write_code_document(path: str, code: str, run: bool = False) -> dict:
    """写代码文件,Python 文件会做语法检查;run=True 且 .py 时执行并返回输出。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(code, encoding="utf-8")

    result: dict = {
        "path": str(p.resolve()),
        "bytes": len(code.encode("utf-8")),
        "syntax_ok": True,
        "syntax_error": None,
    }

    if p.suffix.lower() == ".py":
        try:
            ast.parse(code)
        except SyntaxError as e:
            result["syntax_ok"] = False
            result["syntax_error"] = f"{e.msg} (line {e.lineno})"
        if run and result["syntax_ok"]:
            try:
                proc = subprocess.run(
                    [sys.executable, str(p)],
                    capture_output=True, text=True, timeout=20,
                    cwd=str(p.parent),
                )
                result["stdout"] = proc.stdout[:2000]
                result["stderr"] = proc.stderr[:1000]
                result["returncode"] = proc.returncode
            except subprocess.TimeoutExpired:
                result["stderr"] = "运行超时 (20s)"
            except Exception as e:
                result["stderr"] = str(e)

    return result
