# pdf2overleaf

## Requirement

- macOS、Linux 或 Windows 10/11
- [uv](https://docs.astral.sh/uv/)，用來跑主程式和安裝 MinerU
- 大約 2.5 GB 的磁碟空間，給 MinerU 和它的模型（Linux 的 PyTorch 比較肥，會再多幾 GB）
- 有 TeX Live、MacTeX 或 MiKTeX 更好。沒裝也能轉換和上傳，只是少了本機試編這一關，錯誤要等上了 Overleaf 才看得到

## Installation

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

## Usage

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

### RunTime

看記憶體。我的 M2（8 GB）在記憶體夠的時候一頁大概 20 到 30 秒；但如果開著一堆分頁、系統已經在用置換空間，一頁拖到好幾分鐘也遇過。轉之前把瀏覽器關掉差很多。

辨識結果會存在專案的 `.pdf2overleaf/mineru/` 裡，之後想調整輸出重跑（`convert --force`）不用再等一次辨識。

## Uploading to Overleaf

有三種方式，差別在要不要付費方案、是開新專案還是更新舊專案：

| 指令 | 會發生什麼 | 需要 |
|---|---|---|
| `upload DIR` | 開瀏覽器，透過 Overleaf 官方的「Open in Overleaf」表單在你的帳號開一個新專案，編譯器會自動設成 XeLaTeX | 瀏覽器已登入 Overleaf，免費帳號就行 |
| `upload DIR --git <專案網址>` | 推送到既有的專案，同名檔案會被蓋掉，其他檔案不動 | 付費方案的 Git 功能。第一次會問帳密：帳號填 `git`，密碼填 Account Settings → Git Integration 產生的 token |
| `upload DIR --manual` | 只幫你打開 Overleaf 和 zip 的位置，自己按 New Project → Upload Project | 什麼都不用 |

你的 Overleaf 密碼和 token 都不會經過這個工具。

## Options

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
