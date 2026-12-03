@echo off
chcp 65001 >nul
title 关闭 USB 卡片旧实例
echo 正在结束旧的 USB 卡片进程 ...
powershell -NoProfile -Command ^
  "Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'pythonw.exe','python.exe','USB卡片.exe' -and $_.CommandLine -match 'usb_card|USB卡片' } | ForEach-Object { Write-Host ('  结束 PID ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
echo 完成。现在可以重新启动卡片了。
timeout /t 2 >nul
