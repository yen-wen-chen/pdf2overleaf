@echo off
setlocal
rem Install pdf2overleaf on Windows.
rem   1. writes a launcher to %USERPROFILE%\.local\bin\pdf2overleaf.cmd
rem   2. installs the offline engine (MinerU) and downloads its models
rem Run it again after moving this folder.

where uv >nul 2>nul
if errorlevel 1 (
  echo [x] uv is required. Install it first, for example:  winget install --id=astral-sh.uv -e
  exit /b 1
)

set "HERE=%~dp0"
set "BIN=%USERPROFILE%\.local\bin"
if not exist "%BIN%" mkdir "%BIN%"

> "%BIN%\pdf2overleaf.cmd" echo @echo off
>> "%BIN%\pdf2overleaf.cmd" echo uv run --script --quiet "%HERE%pdf2overleaf" %%*
echo [ok] launcher: %BIN%\pdf2overleaf.cmd

where xelatex >nul 2>nul
if errorlevel 1 echo [!] xelatex not found: conversion and upload still work, but the local compile check is skipped.

uv run --script --quiet "%HERE%pdf2overleaf" setup
if errorlevel 1 exit /b 1

echo.
echo Done. If the "pdf2overleaf" command is not found, run "uv tool update-shell" and open a new terminal.
