# SPDX-License-Identifier: AGPL-3.0-only
"""MinerU 引擎：完全離線，把 MinerU（本機開源模型）的結構化輸出轉成 LaTeX。

MinerU 負責版面分析與公式辨識；這個模組負責把結果整理成乾淨的 LaTeX：
  • 用 PDF 文字層還原被公式「吃掉」的中文標點與全形標點
  • 整理公式寫法（\\operatorname{s i n} → \\sin、去掉多餘空白、中文包進 \\text）
  • 逐條公式試編譯，編不過的獨立公式改用原 PDF 的裁圖
  • 圖與表格直接從原 PDF 裁成向量圖
"""
from __future__ import annotations

import html.parser
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from collections import Counter
from pathlib import Path

CJK = "\u3400-\u9fff\uf900-\ufaff"
CJK_PUNCT = "，、。；：？！"
FUNCS = {"sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "lg", "lim", "max", "min", "exp", "det", "gcd",
         "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "sup", "inf", "deg", "dim", "ker", "arg"}
GREEK = dict(zip("αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΦΨΩ",
                 ["\\alpha", "\\beta", "\\gamma", "\\delta", "\\varepsilon", "\\zeta", "\\eta", "\\theta", "\\iota",
                  "\\kappa", "\\lambda", "\\mu", "\\nu", "\\xi", "\\pi", "\\rho", "\\sigma", "\\tau", "\\upsilon",
                  "\\varphi", "\\chi", "\\psi", "\\omega", "\\Gamma", "\\Delta", "\\Theta", "\\Lambda", "\\Xi",
                  "\\Pi", "\\Sigma", "\\Phi", "\\Psi", "\\Omega"]))
# 文字裡零星出現的數學符號（沒被偵測成公式時）
UNI_MATH = {"°": "^\\circ", "◦": "^\\circ", "△": "\\triangle", "∠": "\\angle", "≤": "\\le", "≥": "\\ge",
            "≠": "\\ne", "±": "\\pm", "∓": "\\mp", "×": "\\times", "÷": "\\div", "∞": "\\infty", "→": "\\to",
            "←": "\\leftarrow", "⇒": "\\Rightarrow", "⇔": "\\Leftrightarrow", "∈": "\\in", "∉": "\\notin",
            "∩": "\\cap", "∪": "\\cup", "⊂": "\\subset", "⊆": "\\subseteq", "⊥": "\\perp", "∥": "\\parallel",
            "≈": "\\approx", "≡": "\\equiv", "∵": "\\because", "∴": "\\therefore", "√": "\\surd", "∑": "\\sum",
            "∫": "\\int", "∀": "\\forall", "∃": "\\exists", "∅": "\\varnothing", "⋅": "\\cdot", "∼": "\\sim",
            "−": "-", "′": "'", "∘": "\\circ", "≅": "\\cong", "∝": "\\propto", "∂": "\\partial", "∇": "\\nabla"}
TEXT_ESC = {"\\": "\\textbackslash{}", "{": "\\{", "}": "\\}", "$": "\\$", "&": "\\&", "#": "\\#", "_": "\\_",
            "%": "\\%", "~": "\\textasciitilde{}", "^": "\\textasciicircum{}"}
TEXTLIKE = {"\\text", "\\mbox", "\\textbf", "\\textrm", "\\textit", "\\hbox", "\\operatorname", "\\mathrm",
            "\\begin", "\\end", "\\tag"}
WIDE = {":": "：", ";": "；", ",": "，", "?": "？", "!": "！"}


# ───────────────────────────── 公式整理 ─────────────────────────────

def _match_brace(s: str, i: int) -> int:
    """s[i] 是 '{'，回傳對應 '}' 的位置；找不到回傳 -1。"""
    depth = 0
    k = i
    while k < len(s):
        if s[k] == "\\":
            k += 2
            continue
        if s[k] == "{":
            depth += 1
        elif s[k] == "}":
            depth -= 1
            if depth == 0:
                return k
        k += 1
    return -1


def _compact(s: str) -> str:
    """去掉 token 之間多餘的空白（辨識模型會輸出 `1 8 0 ^ { \\circ }` 這種寫法）。"""
    out: list[str] = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "\\":
            m = re.match(r"\\([a-zA-Z]+\*?|.)", s[i:], re.S)
            tok = m.group(0) if m else ch
            out.append(tok)
            i += len(tok)
            if tok == "\\\\":
                out.append("\n")
            elif tok in TEXTLIKE:  # 這些指令的大括號內容原樣保留（空白有意義）
                j = i
                while j < n and s[j].isspace():
                    j += 1
                if j < n and s[j] == "{":
                    k = _match_brace(s, j)
                    if k > 0:
                        out.append(s[j:k + 1])
                        i = k + 1
            continue
        if ch.isspace():
            j = i
            while j < n and s[j].isspace():
                j += 1
            prev = out[-1] if out else ""
            if j < n and re.fullmatch(r"\\[a-zA-Z]+\*?", prev) and s[j].isalpha():
                out.append(" ")  # \alpha x 之間的空白不能省
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out).strip()


def _wrap_cjk(s: str) -> str:
    """數學模式裡的中文要包在 \\text{} 裡才印得出來。"""
    out: list[str] = []
    i, n = 0, len(s)
    pat = re.compile(f"[{CJK}{CJK_PUNCT}]+")
    last = 0
    while i < n:
        if s[i] == "\\":
            m = re.match(r"\\([a-zA-Z]+\*?|.)", s[i:], re.S)
            tok = m.group(0) if m else s[i]
            j = i + len(tok)
            if tok in TEXTLIKE and j < n and s[j] == "{":
                k = _match_brace(s, j)
                if k > 0:
                    out.append(pat.sub(lambda m: "\\text{" + m.group(0) + "}", s[last:i]))
                    out.append(s[i:k + 1])
                    i = last = k + 1
                    continue
            i = j
            continue
        i += 1
    out.append(pat.sub(lambda m: "\\text{" + m.group(0) + "}", s[last:]))
    return "".join(out)


_DECL = re.compile(r"\\(over|choose|atop|above|brace|brack|rm|bf|it|sf|tt|cal|displaystyle|textstyle|scriptstyle"
                   r"|scriptscriptstyle|color|small|large|Large|boldmath|limits|nolimits)(?![a-zA-Z])")


def _unbrace(s: str) -> str:
    """拿掉不影響意義的大括號：`={\frac{1}{2}}` → `=\frac{1}{2}`、`{{x}}` → `{x}`。"""
    changed = True
    while changed:
        changed = False
        i = 0
        while i < len(s):
            if s[i] == "\\":
                m = re.match(r"\\([a-zA-Z]+\*?|.)", s[i:], re.S)
                i += len(m.group(0)) if m else 1
                continue
            if s[i] == "{":
                j = _match_brace(s, i)
                if j < 0:
                    return s
                inner, prev, nxt = s[i + 1:j], s[i - 1] if i else "", s[j + 1:j + 2]
                whole = prev == "{" and nxt == "}" and not (i >= 2 and s[i - 2] == "\\")
                loose = (i == 0 or prev in "=+-(,&\n") and nxt not in ("^", "_")
                if inner and not _DECL.search(inner) and (whole or loose):
                    s = s[:i] + inner + s[j + 1:]
                    changed = True
                    continue
            i += 1
    return s


def tidy_math(s: str) -> str:
    def op(m: re.Match) -> str:
        name = re.sub(r"\s+", "", m.group(1))
        return f"\\{name} " if name in FUNCS else "\\operatorname{" + name + "}"

    s = re.sub(r"\\operatorname\s*\*?\s*\{([^{}]*)\}", op, s)
    s = re.sub(r"\\mathrm\s*\{\s*((?:[a-z]\s*){2,6})\}",
               lambda m: op(m) if re.sub(r"\s+", "", m.group(1)) in FUNCS else m.group(0), s)
    s = _wrap_cjk(_unbrace(_compact(s)))
    s = re.sub(r"\\(sin|cos|tan|cot|sec|csc|log|ln|lim|max|min|exp|det) (?=[\\^_({\[\d])", r"\\\1", s)
    return re.sub(r"[ \t]+\n", "\n", s).strip()


def balanced(s: str) -> bool:
    depth = 0
    i = 0
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    if depth != 0:
        return False
    if len(re.findall(r"\\left(?![a-zA-Z])", s)) != len(re.findall(r"\\right(?![a-zA-Z])", s)):
        return False
    stack: list[str] = []
    for kind, name in re.findall(r"\\(begin|end)\s*\{([^}]*)\}", s):
        if kind == "begin":
            stack.append(name)
        elif not stack or stack.pop() != name:
            return False
    return not stack


# ───────────────────────────── 文字處理 ─────────────────────────────

_LET = "A-Za-z\u0391-\u03a9\u03b1-\u03c9"
_RUN = re.compile(rf"(?<![{_LET}0-9\\'’.])([{_LET}](?:\s*,\s*[{_LET}])*)(?![{_LET}0-9'’])")


BLANK0, BLANK1, PAREN_GAP = 0xE000, 0xE0FF, "\ue100"  # 私用區字元：填空底線（寬度編在字碼裡）、括號填答


def blank_char(width_cm: float) -> str:
    return chr(BLANK0 + max(2, min(60, round(width_cm / 0.25))))


def is_blank(ch: str) -> bool:
    return BLANK0 <= ord(ch) <= BLANK1


def _esc(s: str) -> str:
    out = []
    for ch in s:
        if is_blank(ch):
            out.append("\\underline{\\hspace{%.1fcm}}" % ((ord(ch) - BLANK0) * 0.25))
        elif ch == PAREN_GAP:
            out.append("\\qquad ")
        elif ch in TEXT_ESC:
            out.append(TEXT_ESC[ch])
        elif ch in UNI_MATH:
            out.append("$" + UNI_MATH[ch] + "$")
        elif ch in GREEK:
            out.append("$" + GREEK[ch] + "$")
        else:
            out.append(ch)
    return re.sub(r"\$\$", "", "".join(out))  # 相鄰的兩段行內數學併成一段


def text_to_tex(s: str, auto_math: bool) -> str:
    """一般文字 → LaTeX。auto_math：把夾在中文裡的單一字母（變數）自動放進數學模式。"""
    s = re.sub(r"_{3,}", lambda m: blank_char(len(m.group(0)) * 0.2), s)  # ____ → 填空底線
    s = re.sub(r"([(（])\s+([)）])", lambda m: m.group(1) + PAREN_GAP + m.group(2), s)  # (   ) → 括號填答
    if not auto_math:
        return _esc(s)
    out: list[str] = []
    last = 0
    for m in _RUN.finditer(s):
        a, b = m.span(1)
        run = m.group(1)
        before, after = s[a - 1] if a else "", s[b] if b < len(s) else ""
        greek_only = all(c in GREEK or c in ", " for c in run)
        if not greek_only:
            if before == "(" and after == ")":  # (A) 這種選項標號
                continue
            if after == "." and (a == 0 or before.isspace()):  # A. 這種標號
                continue
            near = (s[max(0, a - 2):a] + s[b:b + 2])
            if not re.search(f"[{CJK}{CJK_PUNCT}]", near):  # 前後沒有中文就不動（英文單字 a、I…）
                continue
        out.append(_esc(s[last:a]))
        out.append("$" + "".join(GREEK.get(c, c) for c in re.sub(r"\s+", "", run)) + "$")
        last = b
    out.append(_esc(s[last:]))
    return "".join(out)


# ───────────────────────────── 用文字層修標點 ─────────────────────────────

_MID = re.compile(r"(?:\\[ ,;:!]\s*)*\\text\s*\{\s*[·・,，、.;；:：]\s*\}(?:\s*\\[ ,;:!])*|\s*[丶、，；]\s*")
_TAIL = re.compile(r"(?:(?<![\^{]\s)(?<![\^{])\\circ|[.,?;:!]|\\text\s*\{[^{}]{0,2}\})\s*$")
_HEAD = re.compile(r"^\s*(?:\\text\s*\{\s*[·・,，、.;；:：]\s*\}|[丶、，；])\s*")


def _norm_map(raw: str) -> tuple[str, list[int]]:
    """去掉空白並把全形標點換成半形，回傳 (正規化字串, 每個字在 raw 的位置)。"""
    chars, idx = [], []
    narrow = {v: k for k, v in WIDE.items()} | {"（": "(", "）": ")", "．": "."}
    for i, ch in enumerate(raw):
        if ch.isspace() or is_blank(ch):
            continue
        chars.append(narrow.get(ch, ch))
        idx.append(i)
    return "".join(chars), idx


def repair_spans(spans: list[dict], raw: str) -> list[dict]:
    """spans: [{'t': 'text'|'eq', 'c': str, 'bold': bool}]；raw: 這個區塊在 PDF 文字層的文字。

    把文字 span 對齊到文字層，藉此 (1) 還原全形標點 (2) 找出每個行內公式實際涵蓋的原文，
    把被辨識成 \\circ、\\text{·}、句點之類的中文標點放回正確位置。
    """
    if not raw.strip():  # 沒有文字層（掃描檔）：無從校正，只能把可疑的公式標出來
        for sp in spans:
            if sp["t"] == "eq" and re.search(r"\\text\s*\{\s*[·・丶丼]|[丶丼]", sp["c"]):
                sp["todo"] = "公式裡可能夾有被誤認的中文標點，請對照原稿"
        return spans
    norm, idx = _norm_map(raw)
    pos = 0
    loc: list[tuple[int, int] | None] = []
    for sp in spans:
        if sp["t"] != "text":
            loc.append(None)
            continue
        key, _ = _norm_map(sp["c"])
        if not key:
            loc.append(None)
            continue
        at = norm.find(key, pos)
        if at < 0:
            loc.append(None)
            continue
        loc.append((at, at + len(key)))
        pos = at + len(key)
        # (1) 還原全形標點
        out, k = [], at
        for ch in sp["c"]:
            if ch.isspace():
                out.append(ch)
                continue
            src = raw[idx[k]]
            out.append(src if ch in WIDE and src == WIDE[ch] else ch)
            k += 1
        sp["c"] = "".join(out)

    # 文字層裡的填空底線（私用區字元）依位置放回對應的文字 span
    marks, seen = [], 0
    for ch in raw:
        if is_blank(ch):
            marks.append((seen, ch))
        elif not ch.isspace():
            seen += 1
    for k, ch in reversed(marks):
        tgt = next((j for j, lc in enumerate(loc) if lc and lc[0] <= k - 1 < lc[1]), None)
        if tgt is not None:
            want, cnt, cut = k - loc[tgt][0], 0, len(spans[tgt]["c"])
            for q, c in enumerate(spans[tgt]["c"]):
                if cnt == want:
                    cut = q
                    break
                if not c.isspace() and not is_blank(c):
                    cnt += 1
            spans[tgt]["c"] = spans[tgt]["c"][:cut] + ch + spans[tgt]["c"][cut:]
            continue
        tgt = next((j for j, lc in enumerate(loc) if lc and lc[0] >= k), None)
        if tgt is not None:
            spans[tgt]["c"] = ch + spans[tgt]["c"]
        else:
            spans.append({"t": "text", "c": ch})
            loc.append(None)

    res: list[dict] = []
    for i, sp in enumerate(spans):
        if sp["t"] != "eq":
            res.append(sp)
            continue
        prev = next((loc[j] for j in range(i - 1, -1, -1) if spans[j]["t"] == "text"), "start")
        nxt = next((loc[j] for j in range(i + 1, len(spans)) if spans[j]["t"] == "text"), "end")
        nxt_text = next((spans[j]["c"] for j in range(i + 1, len(spans)) if spans[j]["t"] == "text"), "")
        tex = sp["c"]
        if prev is None or nxt is None or (i + 1 < len(spans) and spans[i + 1]["t"] == "eq") \
                or (i and spans[i - 1]["t"] == "eq"):
            # 對不上文字層：只處理「公式尾巴多出一個標點，後面緊接中文標點」的情形
            if nxt_text.lstrip()[:1] in CJK_PUNCT and re.search(r"[.,]\s*$", tex):
                tex = re.sub(r"[.,]\s*$", "", tex)
            res.append({**sp, "c": tex})
            continue
        a = 0 if prev == "start" else prev[1]
        b = len(norm) if nxt == "end" else nxt[0]
        seg = "".join(raw[idx[k]] for k in range(a, b)) if b > a else ""
        puncts = [c for c in seg if c in CJK_PUNCT]
        m = _HEAD.match(tex)
        if m:
            tex = tex[m.end():]
        lead = seg[:1] if seg[:1] and seg[:1] in CJK_PUNCT else ""
        trail = seg[-1] if len(seg) > 1 and seg[-1] in CJK_PUNCT else ""
        if not trail and puncts:
            # 分數的分母、積分下限等在文字層裡會排到句末標點後面；
            # 最後一個標點之後若只剩少量非中文字元，而且數量對得上，就把它當成句末標點
            last = max(k for k, c in enumerate(seg) if c in CJK_PUNCT)
            rest = seg[last + 1:]
            n_tok = len([x for x in _MID.findall(tex) if x.strip() or True])
            if last > 0 and len(rest) <= 12 and not re.search(f"[{CJK}]", rest) \
                    and (len(puncts) - bool(lead) == n_tok + 1 or _TAIL.search(tex)):
                trail = seg[last]
        mid = len(puncts) - bool(lead) - bool(trail)
        if trail:
            tex = _TAIL.sub("", tex)
        elif nxt_text.lstrip()[:1] in CJK_PUNCT and re.search(r"[.,]\s*$", tex):
            tex = re.sub(r"[.,]\s*$", "", tex)
        tex = re.sub(r"(?:\\[ ,;:!]\s*)+$", "", tex.strip())
        parts = _MID.split(tex) if mid else [tex]
        mids = [c for c in puncts[bool(lead):len(puncts) - bool(trail)]]
        if lead:
            res.append({"t": "text", "c": lead})
        if mid and len(parts) == mid + 1 and all(x.strip() for x in parts):
            for k, part in enumerate(parts):
                res.append({"t": "eq", "c": part})
                if k < mid:
                    res.append({"t": "text", "c": mids[k]})
        else:
            res.append({"t": "eq", "c": tex, "todo": "公式裡可能夾有中文標點，請對照原稿" if mid else ""})
        if trail:
            res.append({"t": "text", "c": trail})
    return res


# ───────────────────────────── 表格 ─────────────────────────────

class _TableParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[tuple[str, int]]] = []
        self.cell: list[str] | None = None
        self.span = 1
        self.in_eq = False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.cell = []
            self.span = int(dict(attrs).get("colspan") or 1)
        elif tag == "eq":
            self.in_eq = True

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.rows:
            self.rows[-1].append(("".join(self.cell).strip(), self.span))
            self.cell = None
        elif tag == "eq":
            self.in_eq = False

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append("$" + tidy_math(data) + "$" if self.in_eq else _esc(data))


def table_to_tex(html_src: str) -> str:
    tp = _TableParser()
    tp.feed(html_src)
    rows = [r for r in tp.rows if r]
    if not rows:
        return ""
    ncol = max(sum(sp for _, sp in r) for r in rows)
    lines = ["\\begin{tabular}{|" + "c|" * ncol + "}", "\\hline"]
    for r in rows:
        cells = [c if sp == 1 else f"\\multicolumn{{{sp}}}{{|c|}}{{{c}}}" for c, sp in r]
        lines.append(" & ".join(cells) + " \\\\ \\hline")
    lines.append("\\end{tabular}")
    return "\n".join(lines)


# ───────────────────────────── MinerU 執行 ─────────────────────────────

def find_mineru() -> str | None:
    exe = os.environ.get("PDF2OVERLEAF_MINERU") or shutil.which("mineru-kit")
    if exe:
        return exe
    # 不在 PATH 裡：到 uv 放工具的資料夾找（剛裝完、還沒重開終端機時常見）
    dirs = [Path.home() / ".local" / "bin"]
    if shutil.which("uv"):
        try:
            r = subprocess.run(["uv", "tool", "dir", "--bin"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=30)
            if r.returncode == 0 and r.stdout.strip():
                dirs.insert(0, Path(r.stdout.strip()))
        except (OSError, subprocess.TimeoutExpired):
            pass
    for d in dirs:
        for name in ("mineru-kit", "mineru-kit.exe"):
            if (d / name).is_file():
                return str(d / name)
    return None


def _tree(pid: int) -> list:
    """行程本身加上它所有的子行程。Windows 上 mineru-kit.exe 只是啟動器，真正工作的是它的子行程。"""
    import psutil
    try:
        root = psutil.Process(pid)
        return [root] + root.children(recursive=True)
    except psutil.Error:
        return []


def _tree_cpu(pid: int) -> float:
    """整棵行程樹已經用掉的 CPU 秒數。"""
    import psutil
    total = 0.0
    for pr in _tree(pid):
        try:
            t = pr.cpu_times()
            total += t.user + t.system
        except psutil.Error:
            pass
    return round(total, 2)


def _kill_tree(proc: subprocess.Popen) -> None:
    import psutil
    for pr in reversed(_tree(proc.pid)):
        try:
            pr.kill()
        except psutil.Error:
            pass
    proc.wait()


def models_ready(tier: str) -> bool:
    base = Path(os.environ.get("MINERU_HOME", Path.home() / ".mineru")) / "models"
    need = ["MinerU-4_models_torch"] + (["MinerU2.5-Pro-2605-1.2B-GGUF"] if tier != "basic" else [])
    return all((base / n).is_dir() or (base / n.replace("_torch", "_onnx")).is_dir() for n in need)


def run_mineru(core, pdf: Path, pages: list[int], total: int, tier: str, workdir: Path, sha: str) -> dict:
    stamp = {"sha": sha, "pages": pages, "tier": tier}
    stamp_file = workdir / "stamp.json"
    if (workdir / "out.zip").is_file() and stamp_file.is_file() and json.loads(stamp_file.read_text("utf-8")) == stamp:
        core.info("• 沿用先前的 MinerU 辨識結果（要重新辨識請刪除專案裡的 .pdf2overleaf/mineru 資料夾）")
        with zipfile.ZipFile(workdir / "out.zip") as z:
            return json.loads(z.read("middle_json.json"))
    exe = find_mineru()
    if not exe:
        core.die("找不到 MinerU（mineru-kit）。請先執行：pdf2overleaf setup")
    if not models_ready(tier):
        core.die(f"MinerU 的 {tier} 模型還沒下載。請先執行：pdf2overleaf setup" + ("" if tier == "basic" else f" --tier {tier}"))
    workdir.mkdir(parents=True, exist_ok=True)
    out_zip = workdir / "out.zip"
    out_zip.unlink(missing_ok=True)
    cmd = [exe, "parse", str(pdf), "-o", str(out_zip), "--format", "zip", "--tier", tier]
    if len(pages) != total:
        cmd += ["--pages", ",".join(str(n) for n in pages)]
    # 強制離線：只用本機模型，不連任何下載站或雲端服務
    # PYTHONUTF8：紀錄檔一律用 UTF-8，Windows 上遇到中文檔名才不會出錯
    env = dict(os.environ, MINERU_MODEL_SOURCE="local", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               PYTHONUTF8="1", PYTHONIOENCODING="utf-8:replace")
    core.info(f"• MinerU 離線辨識 {len(pages)} 頁（{tier}；記憶體充足時每頁約 20–30 秒，吃緊時會慢很多）…")
    t0 = time.time()
    log_path = workdir / "mineru.log"
    rc = -1
    for attempt in range(3):
        # MinerU 載入模型時偶爾會死結（CPU 用量歸零、不再輸出）；偵測到就砍掉重來
        with open(log_path, "wb") as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
            mark = (-1, -1.0, time.time())  # (紀錄檔大小, 已用 CPU 秒數, 上次有動靜的時刻)
            stalled = False
            while proc.poll() is None:
                time.sleep(5)
                cpu = _tree_cpu(proc.pid)
                size = log_path.stat().st_size
                if (size, cpu) != mark[:2]:
                    mark = (size, cpu, time.time())
                elif time.time() - mark[2] > 90:
                    _kill_tree(proc)
                    stalled = True
            rc = proc.returncode
        if not stalled:
            break
        if attempt < 2:
            core.info("  ! MinerU 停止回應（載入模型時的偶發問題），重新啟動…")
        else:
            core.die("MinerU 連續三次停止回應。請關掉一些 App 釋出記憶體後再試一次。")
    if rc != 0 or not out_zip.is_file():
        tail = log_path.read_text("utf-8", errors="replace").replace("\r", "\n").strip().splitlines()[-6:]
        core.die("MinerU 執行失敗：\n  " + "\n  ".join(tail) + f"\n  完整紀錄：{log_path}")
    core.info(f"  完成，花了 {time.time() - t0:.0f} 秒")
    stamp_file.write_text(json.dumps(stamp), "utf-8")
    with zipfile.ZipFile(out_zip) as z:
        return json.loads(z.read("middle_json.json"))


# ───────────────────────────── 轉成 LaTeX ─────────────────────────────

_NUM_HEAD = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,2})[.．、]?\s+(\S.*)$", re.S)
_LIST_PATS = [("paren", re.compile(r"^\s*[(（](\d{1,2})[)）]\s*"), "(\\arabic*)"),
              ("dot", re.compile(r"^\s*(\d{1,2})[.．、]\s*(?=\D)"), "\\arabic*.")]


def find_blanks(page, rect, drawings) -> list[tuple[float, float, float]]:
    """段落範圍內的填空底線：夠長的水平線，而且正上方、正下方都沒有文字（排除分數線、根號、底線字）。"""
    import pymupdf as fitz
    out = []
    for d in drawings:
        for it in d.get("items", []):
            if it[0] == "l":
                x0, y0, x1, y1 = it[1].x, it[1].y, it[2].x, it[2].y
            elif it[0] == "re":
                x0, y0, x1, y1 = it[1].x0, it[1].y0, it[1].x1, it[1].y1
            else:
                continue
            xa, xb, y = min(x0, x1), max(x0, x1), (y0 + y1) / 2
            if abs(y1 - y0) > 1.5 or xb - xa < 25:
                continue
            if not (rect.x0 - 2 <= xa and xb <= rect.x1 + 2 and rect.y0 - 2 <= y <= rect.y1 + 4):
                continue
            if page.get_text("text", clip=fitz.Rect(xa + 2, y - 8, xb - 2, y - 0.5)).strip() \
                    or page.get_text("text", clip=fitz.Rect(xa + 2, y + 0.5, xb - 2, y + 7)).strip():
                continue
            if not any(abs(o[2] - y) < 2 and o[0] < xb and xa < o[1] for o in out):
                out.append((xa, xb, y))
    return out


def block_raw(page, rect, blanks) -> str:
    """區塊在文字層的文字（依閱讀順序），填空底線以私用區字元插在它所在的位置。"""
    words = page.get_text("words", clip=rect + (-2, -2, 2, 2), sort=True)
    seq: list[tuple[str, tuple | None]] = [(w[4], w) for w in words]
    for xa, xb, y in sorted(blanks):
        mark = (blank_char((xb - xa) / 28.35), None)
        left = [k for k, (_, w) in enumerate(seq) if w and abs(w[3] - y) < 7 and w[2] <= xa + 2]
        right = [k for k, (_, w) in enumerate(seq) if w and abs(w[3] - y) < 7 and w[0] >= xb - 2]
        if left:
            seq.insert(max(left, key=lambda k: seq[k][1][2]) + 1, mark)
        elif right:
            seq.insert(min(right, key=lambda k: seq[k][1][0]), mark)
        else:
            seq.append(mark)
    return " ".join(t for t, _ in seq)


def _font_size(page, rect) -> float:
    sizes: Counter = Counter()
    for b in page.get_text("dict", clip=rect).get("blocks", []):
        for ln in b.get("lines", []):
            for sp in ln.get("spans", []):
                n = len(sp["text"].strip())
                if n:
                    sizes[round(sp["size"] * 2) / 2] += n
    return sizes.most_common(1)[0][0] if sizes else 0.0


def convert(core, p, args) -> bool:
    import pymupdf as fitz
    m = p.m
    pdf = Path(m["source"])
    if not pdf.is_file():
        core.die(f"找不到原始 PDF：{pdf}")
    page_nos = [pg["no"] for pg in m["pages"]]
    tier = m["options"].get("tier") or "basic"
    middle = run_mineru(core, pdf, page_nos, m["total_pages"], tier, p.work / "mineru", m["source_sha"])
    doc = fitz.open(pdf)
    zh = m["lang"] == "zh"
    tables_as_tex = m["options"].get("tables") == "latex"
    figdir = p.root / "figures"
    figdir.mkdir(exist_ok=True)
    for old in list(figdir.glob("fig-p*-*.*")) + list(figdir.glob("tab-p*-*.*")) + list(figdir.glob("eq-p*-*.*")):
        old.unlink()

    # ── 第一輪：整理成中間表示 ──
    body_sizes: Counter = Counter()
    stats_blank = [0]
    pages_ir: dict[int, list[dict]] = {}
    for pg in middle["pages"]:
        no = pg["page_idx"] + 1
        page = doc[no - 1]
        if page.rotation:
            page.remove_rotation()
        pr = page.rect
        try:
            drawings = page.get_drawings()
        except Exception:  # noqa: BLE001
            drawings = []
        items: list[dict] = []
        for b in pg["blocks"]:
            typ = b.get("type", "")
            bb = b.get("bbox") or [0, 0, 0, 0]
            rect = fitz.Rect(bb[0] * pr.width, bb[1] * pr.height, bb[2] * pr.width, bb[3] * pr.height)
            if typ in ("header", "footer", "page_number", "page_footnote_number"):
                continue
            if typ == "equation":
                items.append({"k": "eq", "tex": tidy_math(b.get("content") or ""), "rect": rect, "id": b.get("index")})
                continue
            if typ in ("image", "table", "chart"):
                body = next((c for c in b.get("content", []) if c.get("type", "").endswith("_body")), None)
                caps = [c for c in b.get("content", []) if "caption" in c.get("type", "") or "footnote" in c.get("type", "")]
                cap = " ".join(_plain(c.get("content")) for c in caps).strip()
                items.append({"k": "table" if typ == "table" else "image", "rect": rect, "cap": cap,
                              "html": (body or {}).get("content", "") if typ == "table" else ""})
                continue
            content = b.get("content")
            if isinstance(content, str):
                content = [{"type": "text", "content": content}]
            spans = []
            for c in content or []:
                if c.get("type") == "equation_inline":
                    spans.append({"t": "eq", "c": c.get("content", "")})
                elif isinstance(c.get("content"), str):
                    spans.append({"t": "text", "c": c["content"].translate(core.PUNCT_FIX),
                                  "bold": "bold" in (c.get("styles") or [])})
            if not spans:
                continue
            blanks = find_blanks(page, rect, drawings) if typ not in ("doc_title", "paragraph_title", "title") else []
            raw = block_raw(page, rect, blanks).translate(core.PUNCT_FIX)
            stats_blank[0] += len(blanks)
            spans = repair_spans(spans, raw)
            for sp in spans:
                if sp["t"] == "eq":
                    sp["c"] = tidy_math(sp["c"])
            size = _font_size(page, rect)
            plain = "".join(sp["c"] for sp in spans if sp["t"] == "text").strip()
            only_bold = all(sp.get("bold") for sp in spans if sp["t"] == "text" and sp["c"].strip()) \
                and all(sp["t"] == "text" for sp in spans)
            centered = abs((rect.x0 + rect.x1) / 2 - pr.width / 2) < 0.08 * pr.width and rect.width < 0.7 * pr.width
            is_title = typ in ("doc_title", "paragraph_title", "title")
            if not is_title:
                body_sizes[size] += len(plain)
            items.append({"k": "head" if is_title else "para", "spans": spans, "size": size, "plain": plain,
                          "only_bold": only_bold, "centered": centered, "typ": typ})
        pages_ir[no] = items

    body = body_sizes.most_common(1)[0][0] if body_sizes else 0.0
    for items in pages_ir.values():  # 只有粗體、字又比內文大的短段落視為標題
        for it in items:
            if it["k"] == "para" and it["only_bold"] and len(it["plain"]) <= 40 and body and it["size"] > body * 1.08:
                it["k"] = "head"

    # 文件標題：第一頁最前面、字最大的標題
    first = pages_ir.get(page_nos[0], [])
    heads = [it for it in first[:5] if it["k"] == "head"]
    title = None
    if heads and body:
        cand = max(heads, key=lambda it: it["size"])
        all_heads = [it for items in pages_ir.values() for it in items if it["k"] == "head"]
        if cand["size"] >= max(it["size"] for it in all_heads) and not _NUM_HEAD.match(cand["plain"]) \
                and sum(1 for it in all_heads if it["size"] == cand["size"]) == 1:
            title = cand
            cand["k"] = "title"
            nxt = first[first.index(cand) + 1] if first.index(cand) + 1 < len(first) else None
            if nxt and nxt["k"] in ("head", "para") and nxt["centered"] and len(nxt["plain"]) <= 30 \
                    and not _NUM_HEAD.match(nxt["plain"]):
                nxt["k"] = "author"
    sizes = sorted({it["size"] for items in pages_ir.values() for it in items if it["k"] == "head"}, reverse=True)
    level_of = {s: min(i, 2) for i, s in enumerate(sizes)}

    # ── 逐條公式試編譯 ──
    formulas: dict[tuple[str, str], None] = {}
    for items in pages_ir.values():
        for it in items:
            if it["k"] == "eq":
                formulas[("d", it["tex"])] = None
            for sp in it.get("spans", []):
                if sp["t"] == "eq":
                    formulas[("i", sp["c"])] = None
    bad = check_formulas(core, p, list(formulas))

    # ── 第二輪：輸出 LaTeX ──
    CMD = ["\\section", "\\subsection", "\\subsubsection"]
    counters = [0, 0, 0]
    stats = Counter()
    p.chunk_file(1).parent.mkdir(parents=True, exist_ok=True)

    def spans_tex(spans: list[dict]) -> str:
        out = []
        for sp in spans:
            if sp["t"] == "eq":
                stats["inline"] += 1
                if ("i", sp["c"]) in bad or not sp["c"]:
                    stats["bad_inline"] += 1
                    out.append("\\textcolor{red}{〔公式辨識失敗〕}% " + core.TODO_TAG + "：這條行內公式無法編譯，"
                               "辨識結果：" + sp["c"].replace("\n", " ") + "\n")
                else:
                    out.append("$" + sp["c"].replace("\n", " ") + "$")
                    if sp.get("todo"):
                        stats["todo"] += 1
                        out.append("% " + core.TODO_TAG + "：" + sp["todo"] + "\n")
            else:
                t = text_to_tex(sp["c"], zh)
                out.append("\\textbf{" + t.strip() + "}" + (" " if t.endswith(" ") else "")
                           if sp.get("bold") and t.strip() else t)
        s = re.sub(r"[ \t]+", " ", "".join(out)).strip()
        s = re.sub(rf" (?=[{CJK_PUNCT}])", "", s)
        if zh:  # 兩個中文字之間的空白是原稿刻意留的寬空白；xeCJK 會吃掉一般空白，所以改成 \quad
            s = re.sub(rf"([{CJK}]\}}?) (?=(?:\\textbf\{{)?[{CJK}])", r"\1\\quad ", s)
        return s

    def crop(no: int, rect, prefix: str, k: int) -> tuple[str, float]:
        page = doc[no - 1]
        pr = page.rect
        r = fitz.Rect(rect)
        if prefix == "fig":  # 併入啟發式偵測到、與之重疊的圖形範圍（把頂點標記等一起框進來）
            for fr, _ in core.find_figures(page):
                inter = fitz.Rect(fr) & r
                if not inter.is_empty and inter.get_area() > 0.5 * min(fr.get_area(), r.get_area()):
                    r |= fr
        r = fitz.Rect(int(r.x0 - 2), int(r.y0 - 2), int(r.x1 + 3), int(r.y1 + 3)) & pr
        name = f"{prefix}-p{no:02d}-{k}"
        core.save_crop(doc, no - 1, r, figdir / name)
        width = min(1.0, max(0.1, round(r.width / max(pr.width - 128, 1) / 0.05) * 0.05))
        return name, round(width, 2)

    for ch in m["chunks"]:
        L: list[str] = []
        for no in ch["pages"]:
            items = pages_ir.get(no, [])
            n_fig = n_tab = n_eq = 0
            # 連續的 (1)(2)… 或 1. 2. … 段落 → enumerate
            for it in items:
                it["li"] = None
                if it["k"] == "para" and it["spans"][0]["t"] == "text" and not it["spans"][0].get("bold"):
                    for style, pat, label in _LIST_PATS:
                        mm = pat.match(it["spans"][0]["c"])
                        if mm:
                            it["li"] = (style, int(mm.group(1)), label, mm.end())
                            break
            i = 0
            while i < len(items):
                it = items[i]
                if it["k"] == "title":
                    author = next((x for x in items if x["k"] == "author"), None)
                    L += ["\\title{" + spans_tex(it["spans"]) + "}",
                          "\\author{" + (spans_tex(author["spans"]) if author else "") + "}", "\\date{}",
                          "\\maketitle", ""]
                elif it["k"] == "author":
                    pass
                elif it["k"] == "head":
                    mm = _NUM_HEAD.match(it["plain"])
                    if mm:
                        nums = [int(x) for x in mm.group(1).split(".")]
                        lv = len(nums) - 1
                        expect = counters[:lv] + [counters[lv] + 1]
                        if nums != expect:  # 原稿的編號不是 LaTeX 會自動排出的號碼 → 先把計數器調好
                            for d, v in enumerate(nums):
                                if d < lv and counters[d] != v:
                                    L.append(f"\\setcounter{{{CMD[d][1:]}}}{{{v}}}")
                            L.append(f"\\setcounter{{{CMD[lv][1:]}}}{{{nums[lv] - 1}}}")
                        counters[:lv + 1] = nums
                        counters[lv + 1:] = [0] * (2 - lv)
                        spans = [dict(sp) for sp in it["spans"]]
                        spans[0]["c"] = re.sub(r"^\s*\d{1,2}(?:\.\d{1,2}){0,2}[.．、]?\s+", "", spans[0]["c"])
                        for sp in spans:
                            sp["bold"] = False
                        L += [CMD[lv] + "{" + spans_tex(spans) + "}", ""]
                    else:
                        spans = [dict(sp, bold=False) for sp in it["spans"]]
                        L += [CMD[level_of.get(it["size"], 0)] + "*{" + spans_tex(spans) + "}", ""]
                elif it["k"] == "para":
                    run = [it]
                    if it["li"]:
                        while i + len(run) < len(items) and items[i + len(run)]["li"] \
                                and items[i + len(run)]["li"][0] == it["li"][0] \
                                and items[i + len(run)]["li"][1] == run[-1]["li"][1] + 1:
                            run.append(items[i + len(run)])
                    if len(run) >= 2:
                        _, start, label, _ = it["li"]
                        opt = f"label={label}" + (f", start={start}" if start != 1 else "")
                        L.append(f"\\begin{{enumerate}}[{opt}]")
                        for x in run:
                            spans = [dict(sp) for sp in x["spans"]]
                            spans[0]["c"] = spans[0]["c"][x["li"][3]:]
                            L.append("  \\item " + spans_tex(spans))
                        L += ["\\end{enumerate}", ""]
                        i += len(run)
                        continue
                    L += [spans_tex(it["spans"]), ""]
                elif it["k"] == "eq":
                    stats["display"] += 1
                    tex = it["tex"]
                    if ("d", tex) in bad or not tex:
                        n_eq += 1
                        stats["bad_display"] += 1
                        name, w = crop(no, it["rect"], "eq", n_eq)
                        L += [f"% {core.TODO_TAG}：這條公式的辨識結果無法編譯，先用原稿的裁圖代替。辨識結果：",
                              *("% " + ln for ln in tex.split("\n")),
                              f"\\begin{{center}}\\includegraphics[width={w}\\linewidth]{{figures/{name}}}\\end{{center}}", ""]
                    else:
                        if L and L[-1] == "" and len(L) >= 2 and not L[-2].startswith(("\\end{", "\\section", "\\subsection",
                                                                                       "\\subsubsection", "\\maketitle", "%")) \
                                and not L[-2].endswith(("\\]", "\\end{equation*}", "\\end{center}")):
                            L.pop()  # 接在上一段文字後面
                        if "\\tag" in tex:
                            L += ["\\begin{equation*}", tex, "\\end{equation*}", ""]
                        else:
                            L += ["\\[", tex, "\\]", ""]
                elif it["k"] == "image":
                    n_fig += 1
                    stats["fig"] += 1
                    name, w = crop(no, it["rect"], "fig", n_fig)
                    L.append(f"\\begin{{center}}\\includegraphics[width={w}\\linewidth]{{figures/{name}}}"
                             + ("\\\\[2pt]\n" + _esc(it["cap"]) if it["cap"] else "") + "\\end{center}")
                    L.append("")
                elif it["k"] == "table":
                    n_tab += 1
                    stats["table"] += 1
                    name, w = crop(no, it["rect"], "tab", n_tab)
                    img = f"\\includegraphics[width={w}\\linewidth]{{figures/{name}}}"
                    draft = table_to_tex(it["html"]) or "% （沒有辨識出表格內容）"
                    if it["cap"]:
                        L.append("\\begin{center}" + _esc(it["cap"]) + "\\end{center}")
                    if tables_as_tex:
                        L += [f"% {core.TODO_TAG}：表格內容由模型辨識，請對照原稿（原稿裁圖：{img}）",
                              "\\begin{center}", "\\renewcommand{\\arraystretch}{1.6}", draft, "\\end{center}", ""]
                    else:
                        L += [f"% {core.TODO_TAG}：表格先用原稿的裁圖。下面是模型辨識的 LaTeX 草稿（可能有錯），"
                              "校對後可取消註解並刪掉裁圖那一行：",
                              *("% " + ln for ln in draft.split("\n")),
                              f"\\begin{{center}}{img}\\end{{center}}", ""]
                i += 1
        p.chunk_file(ch["n"]).write_text("\n".join(L).strip("\n") + "\n", "utf-8")

    core.info(f"  公式：獨立 {stats['display']} 條、行內 {stats['inline']} 條｜圖 {stats['fig']} 張｜"
              f"表格 {stats['table']} 個｜填空 {stats_blank[0]} 處")
    nbad = stats["bad_display"] + stats["bad_inline"]
    if nbad:
        core.info(f"  ! {nbad} 條公式的辨識結果無法編譯（獨立公式已改用原稿裁圖，行內公式以紅字標示）")
    core.assemble(p)
    return True


def _plain(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(_plain(c.get("content")) if isinstance(c, dict) else str(c) for c in content)
    return ""


def check_formulas(core, p, formulas: list[tuple[str, str]]) -> set:
    """把所有公式各放一行試編譯一次，回傳編不過的那些。沒有 XeLaTeX 時只做括號配對檢查。"""
    bad = {f for f in formulas if not balanced(f[1])}
    todo = [f for f in formulas if f not in bad]
    if not todo or not shutil.which("xelatex"):
        return bad
    work = p.work / "mathcheck"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    head = ["\\documentclass{article}", "\\input{preamble}", "\\begin{document}"]
    lines = list(head)
    for kind, tex in todo:
        one = tex.replace("\n", " ")
        lines.append("{$" + one + "$}\\par" if kind == "i" else
                     "\\begin{equation*}" + one + "\\end{equation*}\\par")
    lines.append("\\end{document}")
    (work / "check.tex").write_text("\n".join(lines) + "\n", "utf-8")
    env = dict(os.environ, max_print_line="1000")
    rel = f"{core.WORK}/mathcheck"
    try:
        subprocess.run(["xelatex", "-interaction=nonstopmode", "-file-line-error", "-no-pdf",
                        f"-output-directory={rel}", f"{rel}/check.tex"],
                       cwd=p.root, env=env, capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return bad
    log = work / "check.log"
    if not log.is_file():
        return bad
    for mm in re.finditer(r"check\.tex:(\d+): ", log.read_text("utf-8", errors="replace")):
        k = int(mm.group(1)) - len(head) - 1
        if 0 <= k < len(todo):
            bad.add(todo[k])
    return bad


# ───────────────────────────── 安裝 ─────────────────────────────

def setup(core, tier: str) -> None:
    free_gb = shutil.disk_usage(Path.home()).free / 1e9
    exe = find_mineru()
    need = (0 if exe else 1.3) + (0 if models_ready(tier) else (0.9 if tier == "basic" else 2.5))
    core.info(f"• 磁碟可用 {free_gb:.1f} GB；還需要下載約 {need:.1f} GB")
    if need and free_gb - need < 1.5:
        core.die("磁碟空間不足（裝完會剩不到 1.5 GB）。請先清出一些空間再執行。")
    if not exe:
        if not shutil.which("uv"):
            core.die("需要先安裝 uv：https://docs.astral.sh/uv/getting-started/installation/")
        core.info("• 安裝 MinerU（獨立環境，不影響其他 Python）…")
        r = subprocess.run(["uv", "tool", "install", "--python", "3.12", "mineru>=4.0,<5"])
        if r.returncode != 0:
            core.die("MinerU 安裝失敗。")
        exe = find_mineru()
        if not exe:
            core.die("MinerU 已安裝，但找不到 mineru-kit；請執行 uv tool update-shell 後重開終端機再試一次。")
    if not models_ready(tier):
        core.info(f"• 下載 {tier} 模型（只需要一次，之後完全離線）…")
        r = subprocess.run([exe, "models", "download", "--tier", tier])
        if r.returncode != 0:
            core.die("模型下載失敗。")
    core.info(f"✓ MinerU 已就緒（{tier}）。移除方式：uv tool uninstall mineru，再刪除 {Path.home() / '.mineru'}")
