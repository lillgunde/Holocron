Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "cmd.exe /c cd /d "" & dir & "" && pyw -3 server.py --tray"
WshShell.Run cmd, 0, False
