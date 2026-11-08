' CairnCTF 一键启动（桌面图标入口）——全程静默：不弹任何窗口
' 做了三件事：停旧进程 → 清 .next 残留（防 build/dev 缓存冲突 500）→ 静默拉起三件套
' 由桌面快捷方式调用，用户永远只看到一个图标。
Set sh = CreateObject("WScript.Shell")
root = "C:\Users\30357\Desktop\CTF项目\CairnCTF"
ps = root & "\scripts\restart-cairnctf.ps1"
' -WindowStyle Hidden + BypassExecutionPolicy，0 窗口完成全部工作
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps & """", 0, False
