Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = baseDir & "\.venv\Scripts\pythonw.exe"
script = baseDir & "\app.py"
If Not fso.FileExists(pythonw) Then
    MsgBox "Virtual environment not found. Please run setup.bat first.", vbExclamation, "Hey Gemini"
    WScript.Quit 1
End If
extraArgs = ""
For i = 0 To WScript.Arguments.Count - 1
    extraArgs = extraArgs & " """ & WScript.Arguments(i) & """"
Next
WshShell.CurrentDirectory = baseDir
WshShell.Run """" & pythonw & """ """ & script & """" & extraArgs, 0, False
