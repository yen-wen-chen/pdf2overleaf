# pdf2overleaf

把數學教材 PDF 轉成 LaTeX 專案，在本機編譯檢查，打包後送上 Overleaf。
轉換**完全在本機離線進行**：版面分析與公式辨識用開源的 [MinerU](https://github.com/opendatalab/MinerU) 模型，不經過 Claude 或任何雲端服務。

```
講義.pdf ─→ MinerU 離線辨識 ─→ 整理成 LaTeX ─→ 本機 XeLaTeX 試編譯 ─→ zip ─→ Overleaf
```

## 需求

- macOS、Linux 或 Windows 10/11
- [uv](https://docs.astral.sh/uv/)：用來執行主程式並安裝 MinerU
- 約 2.5 GB 磁碟空間（MinerU 與它的模型；Linux 因為 PyTorch 較大，會多用幾 GB）
- 選配：TeX Live、MacTeX 或 MiKTeX（提供 `xelatex`）。沒有也能轉換與上傳，但會略過本機編譯檢查與公式試編譯

## 安裝（一次）

```bash
git clone https://github.com/yen-wen-chen/pdf2overleaf.git
```

macOS、Linux：

```bash
cd pdf2overleaf && ./install.sh
```

Windows（命令提示字元；PowerShell 請打 `.\install.cmd`）：

```bat
cd pdf2overleaf && install.cmd
```

安裝腳本會做三件事：建立 `pdf2overleaf` 指令（放在 `~/.local/bin`，Windows 是 `%USERPROFILE%\.local\bin`）；把 MinerU 裝進獨立環境（不影響系統或 Anaconda 的 Python）；下載模型到家目錄下的 `.mineru`。這一步需要網路，之後轉換就不需要了。這個資料夾搬家之後要重新執行一次。

裝完如果找不到 `pdf2overleaf` 指令，執行 `uv tool update-shell` 後重開終端機。不想安裝指令的話，也可以在這個資料夾裡直接執行 `uv run --script pdf2overleaf 講義.pdf`。

移除方式：`uv tool uninstall mineru`，再刪除家目錄下的 `.mineru` 資料夾與上面建立的 `pdf2overleaf` 指令。

## 使用

```bash
pdf2overleaf 講義.pdf
```

做完會得到 `講義-overleaf/`：

```
main.tex          轉好的內文
preamble.tex      套件、中文字型（可自由修改）
figures/          從原 PDF 裁出的圖、表格（保留向量）
latexmkrc         指定 XeLaTeX
preview.pdf       本機編譯結果 —— 請和原 PDF 對照
講義-overleaf.zip  要上傳的壓縮檔
```

檢查沒問題後上傳：

```bash
pdf2overleaf upload 講義-overleaf
```

想一次做到底就用 `pdf2overleaf 講義.pdf --upload`。

### 速度

8 GB 記憶體的 M2 上，記憶體充足時每頁約 20–30 秒；記憶體吃緊（開著很多 App、系統在用置換空間）時可能慢到每頁數分鐘。轉換前關掉瀏覽器等大型 App 會快很多。辨識結果會留在專案的 `.pdf2overleaf/mineru/`，之後重新產生 LaTeX（`convert --force`）不必重新辨識。

## 上傳到 Overleaf 的三種方式

| 指令 | 做什麼 | 條件 |
|---|---|---|
| `upload DIR` | 開瀏覽器，用 Overleaf 官方的「Open in Overleaf」表單在你登入的帳號建立**新專案**（編譯器自動設為 XeLaTeX） | 瀏覽器已登入 Overleaf；免費帳號可用 |
| `upload DIR --git <專案網址>` | 把檔案推送到**既有專案**（同名檔案覆蓋，其他檔案不動） | Overleaf 付費方案的 Git 功能；第一次會問帳密：帳號 `git`、密碼是 Account Settings → Git Integration 產生的 token |
| `upload DIR --manual` | 只開啟 Overleaf 與 zip 位置，自己按 New Project → Upload Project | 無 |

工具不會經手你的 Overleaf 密碼或 token。上傳是整個流程中唯一會連網的步驟。

## 它怎麼處理各種內容

| 內容 | 處理方式 |
|---|---|
| 一般文字 | 取自 MinerU 的結果，並用 PDF 文字層校正全形標點 |
| 行內公式、獨立公式 | MinerU 的公式辨識模型 → 整理寫法（`\sin`、去多餘空白與括號、中文包進 `\text`） |
| 被公式「吃掉」的中文標點 | 對照 PDF 文字層放回原位（例如 `$a=7$、$b=5$`） |
| 夾在中文裡的單一字母（r、s、θ…） | 自動放進數學模式 |
| 標題 | 依字級判斷文件標題與章節層級；有編號的章節轉成 `\section` 並保持原編號 |
| `(1)(2)…`、`1. 2. …` | 轉成 `enumerate` |
| 填空底線、`____`、`(   )` | `\underline{\hspace{…}}`、`(\qquad)` |
| 圖 | 從原 PDF 裁成向量圖放進 `figures/` |
| 表格 | **預設用原稿裁圖**，並把辨識出的 `tabular` 草稿放在註解裡（表格內的分數常辨識錯）；加 `--tables latex` 則直接用辨識結果 |
| 頁首、頁尾、頁碼 | 省略 |
| 編不過的公式 | 轉換時會逐條試編譯；編不過的獨立公式改用原稿裁圖、行內公式以紅字標示，並留下 `TODO(pdf2overleaf)` |

## 轉完要人工檢查的地方

本機模型的辨識**一定會有錯**，請對照 `preview.pdf` 與原 PDF，尤其是：

- 在 `main.tex` 搜尋 `TODO(pdf2overleaf)`：表格、編不過的公式、標點不確定的地方都標在這裡。
- 公式的細節：上下標、相似符號（`v`/`\nu`、`x`/`\times`、`1`/`l`）、漏掉的負號。這類錯誤編譯得過，工具偵測不到。
- 定理、例題沒有轉成 LaTeX 環境，而是保留原樣的粗體開頭（「**例題 1.** …」）。
- 行內的分數是小號的；想全部改大號，在 `preamble.tex` 加一行 `\everymath{\displaystyle}`。
- 掃描的 PDF（沒有文字層）也能轉，但中文靠 OCR，而且無法用文字層校正標點，錯誤會多不少。

## 常用選項

```bash
pdf2overleaf 講義.pdf --pages 1-5,8      # 只轉部分頁面
pdf2overleaf 講義.pdf --tables latex     # 表格直接用辨識出的 LaTeX
pdf2overleaf 講義.pdf --lang en          # 英文教材（預設自動判斷）
pdf2overleaf 講義.pdf -o 輸出資料夾
```

分段執行：

```bash
pdf2overleaf status   DIR           # 看進度
pdf2overleaf convert  DIR --force   # 用既有的辨識結果重新產生 LaTeX
pdf2overleaf build    DIR           # 改過 main.tex 後重新編譯
pdf2overleaf pack     DIR           # 只打包
```

手動改過 `main.tex` 之後若又重跑 `convert`，舊版會先備份成 `main.tex.bak-時間`。

## 進階

- `templates/preamble-zh.tex`、`preamble-en.tex`：新專案使用的 preamble 樣板（加上你自己的巨集、換字型）。
- `--tier standard`：MinerU 較高的等級，多用一個 1.2B 的視覺語言模型，需要再下載約 2 GB 並建議 16 GB 記憶體。**尚未測試**；要試先執行 `pdf2overleaf setup --tier standard`。
- `--engine claude`：選用的替代引擎，把頁面影像交給 Claude 轉寫（需要 `claude` 指令並登入）。預設不會用到；想完全不經過 Claude 就不要加這個選項。

## 範例

[example/sample.pdf](example/sample.pdf) 是一份兩頁的中文測試講義（定義、定理、表格、向量圖、點陣圖、分段函數、填空題），[example/sample-converted.pdf](example/sample-converted.pdf) 與 [example/sample-main.tex](example/sample-main.tex) 是它用預設設定轉出來的結果。

## 測試狀況

這是個人使用的小工具，測試範圍有限，請先知道：

- 完整流程（MinerU 辨識 → LaTeX → XeLaTeX 編譯 → 打包）主要在 macOS（Apple M2、8 GB 記憶體）上測試。
- Windows 與 Linux：在 GitHub Actions 的 `windows-latest`、`ubuntu-latest` 上照本頁的方式安裝，並實際用 MinerU 轉換範例講義成功（CI 的 `full` 工作，手動觸發）。沒有在真人使用的 Windows 桌面環境測過，本機 XeLaTeX 編譯與開啟瀏覽器上傳在這兩個系統上也沒有測過。
- 每次推送都會在 Ubuntu、macOS、Windows 上跑 [tests/smoke.py](tests/smoke.py)：用存好的 MinerU 辨識結果走完 prepare → convert → pack → upload，不含 MinerU 本身與 TeX 編譯。
- NVIDIA 顯示卡需要另外安裝 MinerU 的 GPU 版套件，預設只跑 CPU。
- 只用上面那份自製的測試講義完整驗證過；其他排版的講義，圖表框選與標點校正的效果可能有落差。
- 「Open in Overleaf」上傳只確認了送出的表單與 zip 內容正確，Git 上傳只用本機儲存庫模擬過。
- `--tier standard` 與 `--engine claude` 的實際轉寫沒有測過。

歡迎回報問題或送 PR。

## 授權

本專案以 [GNU AGPL-3.0](LICENSE) 授權釋出。

相依的第三方軟體各有自己的授權，本儲存庫不包含它們的程式碼或模型：

- [PyMuPDF](https://github.com/pymupdf/PyMuPDF)：AGPL-3.0（或 Artifex 商業授權）
- [MinerU](https://github.com/opendatalab/MinerU) 與它的模型：由 `install.sh` 另外下載安裝，適用 MinerU 自己的開源授權條款，使用前請自行閱讀
