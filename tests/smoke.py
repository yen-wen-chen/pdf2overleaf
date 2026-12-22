#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.10"
# dependencies = ["pymupdf>=1.24", "psutil>=5.9"]
# ///
# SPDX-License-Identifier: AGPL-3.0-only
"""煙霧測試：不需要 MinerU 也不需要 TeX，macOS、Linux、Windows 都能跑。

用事先存好的 MinerU 辨識結果（tests/fixtures/sample-mineru.zip，來源是 example/sample.pdf）
走完 prepare → convert → pack → upload，並測試「卡住偵測」用到的行程樹工具。

執行：uv run --script tests/smoke.py
檢查實際轉換 example/sample.pdf 的結果：uv run --script tests/smoke.py --check 專案資料夾
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "pdf2overleaf"
FIXTURE = ROOT / "tests" / "fixtures" / "sample-mineru.zip"
sys.path.insert(0, str(ROOT))


def run(*args: str | Path, cwd: Path) -> str:
    """執行 pdf2overleaf；輸出走管線，順便測試非終端機輸出時的文字編碼。"""
    r = subprocess.run([sys.executable, str(TOOL), *map(str, args)], cwd=cwd, capture_output=True)
    out = (r.stdout + r.stderr).decode("utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"FAILED: pdf2overleaf {' '.join(map(str, args))}\n{out}")
    return out


def check_main(proj: Path) -> None:
    """轉出來的 main.tex 該有的東西都在（以 example/sample.pdf 為準）。"""
    main = (proj / "main.tex").read_text("utf-8")
    assert "\\begin{document}" in main and "\\end{document}" in main
    assert "\\section" in main, "找不到章節標題"
    assert main.count("\\[") + main.count("\\begin{equation") >= 5, "獨立公式太少"
    assert main.count("$") >= 20, "行內公式太少"
    assert "\\begin{enumerate}" in main, "找不到列舉"
    assert "\\underline{\\hspace" in main, "找不到填空底線"
    figs = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{(figures/[^}]+)\}", main)
    assert len(figs) >= 3, figs  # 兩張圖＋一張表格
    assert "\\" not in "".join(f.replace("\\", "/") for f in figs if "\\" in f), figs
    for f in figs:
        assert any((proj / f).with_suffix(ext).is_file() for ext in (".pdf", ".png")), f"缺少 {f}"
    assert "。" in main and "，" in main, "中文標點不見了"


def test_pipeline(tmp: Path) -> None:
    # 檔名故意帶中文與空白
    pdf = tmp / "測試 講義.pdf"
    shutil.copyfile(ROOT / "example" / "sample.pdf", pdf)
    proj = tmp / "測試 講義-overleaf"

    run("prepare", pdf, "-o", proj, cwd=tmp)
    work = proj / ".pdf2overleaf"
    manifest = json.loads((work / "manifest.json").read_text("utf-8"))
    assert manifest["total_pages"] == 2, manifest["total_pages"]

    # 放進事先存好的辨識結果，convert 就不會去呼叫 MinerU
    (work / "mineru").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIXTURE, work / "mineru" / "out.zip")
    stamp = {"sha": manifest["source_sha"], "pages": [1, 2], "tier": "basic"}
    (work / "mineru" / "stamp.json").write_text(json.dumps(stamp), "utf-8")

    out = run("convert", proj, cwd=tmp)
    assert "沿用先前的 MinerU 辨識結果" in out, out
    check_main(proj)

    run("pack", proj, cwd=tmp)
    zip_path = proj / f"{proj.name}.zip"
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
    assert {"main.tex", "preamble.tex", "latexmkrc"} <= set(names), names
    assert sum(n.startswith("figures/") for n in names) >= 3, names
    assert not any("\\" in n or n.startswith(".pdf2overleaf") for n in names), names

    run("upload", proj, "--no-open", cwd=tmp)
    page = (work / "upload.html").read_text("utf-8")
    m = re.search(r'name="snip_uri" value="data:application/zip;base64,([^"]+)"', page)
    assert m and base64.b64decode(m.group(1)) == zip_path.read_bytes(), "上傳頁內嵌的 zip 與打包結果不同"
    assert 'action="https://www.overleaf.com/docs"' in page
    assert 'name="engine" value="xelatex"' in page

    out = run("status", proj, cwd=tmp)
    assert out.strip(), "status 沒有輸出"
    print("ok  pipeline: prepare, convert, pack, upload")


def test_process_tree() -> None:
    """卡住偵測要能看到「啟動器 → 真正工作的子行程」整棵樹的 CPU 用量，並能整棵砍掉。"""
    import psutil

    import mineru_engine as eng

    child = "import time\nt=time.time()\nwhile time.time()-t<60: sum(range(20000))\n"
    parent = ("import subprocess,sys,time\n"
              f"p=subprocess.Popen([sys.executable,'-c',{child!r}])\n"
              "print(p.pid,flush=True)\ntime.sleep(60)\n")
    proc = subprocess.Popen([sys.executable, "-c", parent], stdout=subprocess.PIPE, text=True)
    try:
        child_pid = int(proc.stdout.readline())
        time.sleep(0.5)
        assert len(eng._tree(proc.pid)) >= 2, "看不到子行程"
        a = eng._tree_cpu(proc.pid)
        time.sleep(1.5)
        b = eng._tree_cpu(proc.pid)
        assert b - a > 0.3, f"子行程的 CPU 用量沒有算進來（{a} → {b}）"
    finally:
        eng._kill_tree(proc)
    time.sleep(0.5)
    assert proc.poll() is not None
    assert not psutil.pid_exists(child_pid) or psutil.Process(child_pid).status() == psutil.STATUS_ZOMBIE, \
        "子行程沒有被砍掉"
    print("ok  process tree: cpu time and kill")


def test_math_helpers() -> None:
    import mineru_engine as eng

    assert eng.tidy_math(r"\operatorname{s i n} x") == r"\sin x", eng.tidy_math(r"\operatorname{s i n} x")
    assert eng.balanced(r"\frac{a}{b}") and not eng.balanced(r"\frac{a}{b")
    assert eng.balanced(r"\left( x \right)") and not eng.balanced(r"\left( x")
    print("ok  math helpers")


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows 的管線輸出預設不是 UTF-8
        _s.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) == 3 and sys.argv[1] == "--check":  # 檢查一個已經轉好的專案資料夾
        check_main(Path(sys.argv[2]))
        print("ok  main.tex")
        sys.exit(0)
    test_math_helpers()
    test_process_tree()
    with tempfile.TemporaryDirectory(prefix="pdf2overleaf-test-") as d:
        test_pipeline(Path(d))
    print("all passed")
