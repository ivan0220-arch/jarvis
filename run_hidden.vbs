' run_hidden.vbs
' Запускает run_server.ps1 без видимого окна терминала.
' Двойной клик по этому файлу — сервер стартует в фоне.
' Чтобы остановить — откройте Диспетчер задач и завершите python.exe.

Dim fso, shell, projectRoot, scriptPath
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

projectRoot = fso.GetParentFolderName(WScript.ScriptFullName)
scriptPath = fso.BuildPath(projectRoot, "run_server.ps1")

' 0 = hidden window, False = don't wait
shell.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & scriptPath & """", 0, False