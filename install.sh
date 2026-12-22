#!/bin/sh
# macOS／Linux 安裝腳本（Windows 請用 install.cmd）。
# 把 pdf2overleaf 指令連結到 ~/.local/bin，並安裝離線轉寫引擎 MinerU 與它的模型。
# 這個資料夾搬家之後重新執行一次即可（已安裝的 MinerU 與模型不會重裝）。
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"

command -v uv >/dev/null 2>&1 || { echo "✗ 需要先安裝 uv：https://docs.astral.sh/uv/getting-started/installation/"; exit 1; }

mkdir -p "$HOME/.local/bin"
ln -sfn "$HERE/pdf2overleaf" "$HOME/.local/bin/pdf2overleaf"
echo "✓ 指令：~/.local/bin/pdf2overleaf → $HERE/pdf2overleaf"

case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "! ~/.local/bin 不在 PATH 裡，請在 ~/.zshrc 加上：export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac

command -v xelatex >/dev/null 2>&1 || echo "! 找不到 xelatex：仍可轉換與上傳，但會略過本機編譯檢查與公式試編譯。"

"$HERE/pdf2overleaf" setup
