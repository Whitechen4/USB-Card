' 静默启动 USB 卡片（不弹黑框）
Option Explicit
Dim fso, sh, here, exe, cand, i
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)

exe = "pythonw.exe"
cand = Array( _
  "C:\Program Files\Python313\pythonw.exe", _
  "C:\Program Files\Python312\pythonw.exe", _
  "C:\Program Files\Python311\pythonw.exe", _
  "C:\Users\" & sh.ExpandEnvironmentStrings("%USERNAME%") & "\AppData\Local\Programs\Python\Python313\pythonw.exe")
For i = 0 To UBound(cand)
  If fso.FileExists(cand(i)) Then
    exe = cand(i)
    Exit For
  End If
Next

sh.CurrentDirectory = here
sh.Run """" & exe & """ """ & here & "\usb_card.pyw"" --manual", 0, False
