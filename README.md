# pdf2overleaf

我手上有一批自己打的數學講義，原始檔早就找不到了，只剩 PDF。想搬到 Overleaf 繼續改，又不想一頁一頁重打，也不想把檔案丟給雲端服務辨識，所以做了這個小工具。

它做的事情很單純：

```
講義.pdf → MinerU 在本機辨識 → 整理成 LaTeX → XeLaTeX 試編一次 → 打包成 zip → 送上 Overleaf
```

辨識用的是開源的 [MinerU](https://github.com/opendatalab/MinerU)，模型跑在自己的電腦上。整個流程只有最後上傳 Overleaf 那一步會連網。

先講清楚：轉出來的東西不會是完美的。[example/](example/) 裡那份兩頁的測試講義，32 條公式都轉對了，只有表格要自己確認；但真實的講義排版更亂，一定會有要手動修的地方。這個工具的目標是讓你從「全部重打」變成「對著原稿校對」。

## 需要什麼

- macOS、Linux 或 Windows 10/11
- [uv](https://docs.astral.sh/uv/)，用來跑主程式和安裝 MinerU
- 大約 2.5 GB 的磁碟空間，給 MinerU 和它的模型（Linux 的 PyTorch 比較肥，會再多幾 GB）
- 有 TeX Live、MacTeX 或 MiKTeX 更好。沒裝也能轉換和上傳，只是少了本機試編這一關，錯誤要等上了 Overleaf 才看得到

## 安裝

```bash
git clone https://github.com/yen-wen-chen/pdf2overleaf.git
```

macOS、Linux：

```bash
cd pdf2overleaf && ./install.sh
```

Windows（命令提示字元；用 PowerShell 的話打 `.\install.cmd`）：

```bat
cd pdf2overleaf && install.cmd
```

安裝腳本會建立 `pdf2overleaf` 指令、把 MinerU 裝進獨立的環境（不會動到系統或 Anaconda 的 Python），然後下載模型到家目錄的 `.mineru`。下載要一點時間，裝完之後轉換就不需要網路了。

幾個可能會遇到的狀況：

- 裝完找不到 `pdf2overleaf` 指令：執行 `uv tool update-shell`，重開終端機。
- 把這個資料夾搬到別的地方：重跑一次安裝腳本就好，MinerU 不會重裝。
- 不想裝指令：在資料夾裡直接跑 `uv run --script pdf2overleaf 講義.pdf` 也可以。
- 想移除：`uv tool uninstall mineru`，再把家目錄的 `.mineru` 和 `pdf2overleaf` 指令刪掉。

## 用法

```bash
pdf2overleaf 講義.pdf
```

跑完會多一個 `講義-overleaf/` 資料夾：

```
main.tex          轉好的內文
preamble.tex      套件和中文字型，可以隨便改
figures/          從原 PDF 裁下來的圖和表格（向量圖）
latexmkrc         告訴 Overleaf 要用 XeLaTeX
preview.pdf       本機編出來的結果，拿來和原稿對照
講義-overleaf.zip  要上傳的壓縮檔
```

對照過 `preview.pdf`、覺得可以了再上傳：

```bash
pdf2overleaf upload 講義-overleaf
```

懶得分兩步的話，`pdf2overleaf 講義.pdf --upload` 會一路做到底。

### 會跑多久

看記憶體。我的 M2（8 GB）在記憶體夠的時候一頁大概 20 到 30 秒；但如果開著一堆分頁、系統已經在用置換空間，一頁拖到好幾分鐘也遇過。轉之前把瀏覽器關掉差很多。

辨識結果會存在專案的 `.pdf2overleaf/mineru/` 裡，之後想調整輸出重跑（`convert --force`）不用再等一次辨識。

## 上傳到 Overleaf

有三種方式，差別在要不要付費方案、是開新專案還是更新舊專案：

| 指令 | 會發生什麼 | 需要 |
|---|---|---|
| `upload DIR` | 開瀏覽器，透過 Overleaf 官方的「Open in Overleaf」表單在你的帳號開一個新專案，編譯器會自動設成 XeLaTeX | 瀏覽器已登入 Overleaf，免費帳號就行 |
| `upload DIR --git <專案網址>` | 推送到既有的專案，同名檔案會被蓋掉，其他檔案不動 | 付費方案的 Git 功能。第一次會問帳密：帳號填 `git`，密碼填 Account Settings → Git Integration 產生的 token |
| `upload DIR --manual` | 只幫你打開 Overleaf 和 zip 的位置，自己按 New Project → Upload Project | 什麼都不用 |

你的 Overleaf 密碼和 token 都不會經過這個工具。

## 轉換時做了什麼

MinerU 給的是版面分析和公式辨識的原始結果，直接拿來用會有不少小毛病，所以中間多做了一些整理：

- **標點**：中文的全形標點常被辨識成半形，或被旁邊的公式「吃掉」（`$a=7$、$b=5$` 變成一條公式）。有文字層的 PDF 會拿文字層來對，把標點放回原位。
- **公式寫法**：`\operatorname{s i n}` 改回 `\sin`、拿掉多餘的空白和大括號、公式裡的中文包進 `\text`。
- **夾在中文裡的單一字母**（r、s、θ 之類）會自動放進數學模式。
- **標題**：依字級判斷哪個是文件標題、哪些是章節。原本有編號的章節轉成 `\section`，編號維持和原稿一樣。
- **列舉**：連續的 `(1)(2)…` 或 `1. 2. …` 轉成 `enumerate`。
- **填空**：底線、`____`、`(   )` 都會保留成可以填寫的空格。
- **圖**：直接從原 PDF 裁成向量圖，不重畫。
- **表格**：預設也是裁圖，辨識出來的 `tabular` 放在旁邊的註解裡當草稿。原因是表格裡的分數錯得太多，我測試時 6 格錯了 4 格。想直接用辨識結果可以加 `--tables latex`。
- **編不過的公式**：每一條公式都會先試編一次。編不過的，獨立公式換成原稿裁圖，行內公式用紅字標出來，兩種都會留下 `TODO(pdf2overleaf)`。
- 頁首、頁尾、頁碼直接丟掉。

## 轉完一定要檢查

模型一定會出錯，請把 `preview.pdf` 和原稿擺在一起看。我自己的檢查順序：

1. 在 `main.tex` 搜尋 `TODO(pdf2overleaf)`。表格、編不過的公式、不確定的標點都標在這裡。
2. 一條一條看公式。上下標、長得像的符號（`v` 和 `\nu`、`x` 和 `\times`、`1` 和 `l`）、漏掉的負號，這種錯編譯照樣會過，工具抓不到。
3. 看整體排版有沒有跑掉。

另外幾件事先知道比較好：

- 定理、例題不會變成 LaTeX 的定理環境，而是保留原本的粗體開頭（「**例題 1.** …」）。`preamble.tex` 裡已經定義好環境了，想用可以自己換上去。
- 行內的分數是小號的。想全部變大，在 `preamble.tex` 加一行 `\everymath{\displaystyle}`。
- 掃描的 PDF 也能轉，但沒有文字層可以對標點，中文又全靠 OCR，錯誤會明顯變多。

## 其他選項

```bash
pdf2overleaf 講義.pdf --pages 1-5,8      # 只轉其中幾頁
pdf2overleaf 講義.pdf --tables latex     # 表格直接用辨識出來的 LaTeX
pdf2overleaf 講義.pdf --lang en          # 英文教材（預設會自己判斷）
pdf2overleaf 講義.pdf -o 輸出資料夾
```

也可以一步一步來：

```bash
pdf2overleaf status   DIR           # 看做到哪了
pdf2overleaf convert  DIR --force   # 用現有的辨識結果重新產生 LaTeX
pdf2overleaf build    DIR           # 改過 main.tex 之後重新編譯
pdf2overleaf pack     DIR           # 只打包
```

如果你已經手動改過 `main.tex` 又重跑 `convert`，舊的會先備份成 `main.tex.bak-時間`，不會直接被蓋掉。

想改預設的 preamble（加自己的巨集、換字型），改 `templates/` 裡的 `preamble-zh.tex` 和 `preamble-en.tex`。

還有兩個我沒在用、也沒實際測過的選項，放著給想試的人：

- `--tier standard`：MinerU 比較高的等級，多一個 1.2B 的視覺語言模型，要再下載約 2 GB，建議 16 GB 記憶體。先跑 `pdf2overleaf setup --tier standard`。
- `--engine claude`：不用 MinerU，改把頁面影像交給 Claude 轉寫，需要自己裝好 `claude` 指令並登入。預設不會啟用，不加這個選項就不會有任何東西離開你的電腦。

## 測過什麼、沒測過什麼

這是我自己在用的工具，測試範圍有限：

- 我平常在 macOS（M2、8 GB）上用，完整流程包含 XeLaTeX 編譯都是在這裡跑的。
- Windows 和 Linux 是用 GitHub Actions 的機器測的：照上面的步驟安裝，實際跑 MinerU 轉換範例講義，結果和 Mac 上一樣。但我沒有在一般的 Windows 桌面上用過，這兩個系統上的本機編譯和開瀏覽器上傳也沒測。
- 每次推送會在三個系統上跑 [tests/smoke.py](tests/smoke.py)，用存好的辨識結果走完轉換、打包、產生上傳頁。這個測試不含 MinerU 本身和 TeX 編譯。
- 完整驗證過的只有 example 裡那份測試講義。排版差很多的講義，圖表的框選和標點校正可能沒那麼準。
- 上傳的部分，我確認過送出的表單和 zip 內容是對的；Git 推送只用本機的儲存庫模擬過。
- 有 NVIDIA 顯示卡的話，要另外裝 MinerU 的 GPU 版套件才會用到，預設只跑 CPU。

遇到問題歡迎開 issue，附上出問題的那一頁會很有幫助。也歡迎 PR。

## 授權

[AGPL-3.0](LICENSE)。

選這個授權是因為程式用到 [PyMuPDF](https://github.com/pymupdf/PyMuPDF)，它本身是 AGPL-3.0（另有 Artifex 的商業授權）。[MinerU](https://github.com/opendatalab/MinerU) 和它的模型不在這個儲存庫裡，是安裝時另外下載的，適用 MinerU 自己的授權條款，用之前請自己看過。
