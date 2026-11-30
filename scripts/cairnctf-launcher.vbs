' Zorvyn CTF one-click launcher (desktop icon entry). Fully silent: no window at all.
' Chain: this VBS -> restart-zorvynctf.ps1 (stop old, clean .next, start 3 services hidden).
' NOTE: keep this file ASCII-only (wscript parses it as ANSI; non-ASCII bytes corrupt parsing).
'       Path is derived from this script's own location, so the folder can be moved freely.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
ps = fso.BuildPath(scriptDir, "restart-zorvynctf.ps1")
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & ps & """", 0, False
