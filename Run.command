#!/bin/sh
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  python3 -B archive.py menu
  result=$?
else
  echo "需要 Python 3.9 或更高版本。请查看 README.md。"
  result=1
fi
if [ -t 0 ]; then
  printf '\n回车关闭窗口 '
  read -r answer
fi
exit "$result"
