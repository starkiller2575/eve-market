Option Explicit

' Этот запускатель можно переместить в любую папку, включая рабочий стол.
' Сам проект должен оставаться по указанному ниже абсолютному пути.
Const PROJECT_DIRECTORY = "D:\eve market analyzer"
Const APP_FILE = "app.py"

Dim fileSystem
Dim shell
Dim appPath
Dim pythonwPath

Set fileSystem = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

appPath = fileSystem.BuildPath(PROJECT_DIRECTORY, APP_FILE)
pythonwPath = shell.ExpandEnvironmentStrings( _
    "%LOCALAPPDATA%\Python\bin\pythonw.exe" _
)

' Некоторые установки Python используют системный каталог WindowsApps.
If Not fileSystem.FileExists(pythonwPath) Then
    pythonwPath = shell.ExpandEnvironmentStrings( _
        "%LOCALAPPDATA%\Microsoft\WindowsApps\pythonw.exe" _
    )
End If

If Not fileSystem.FileExists(appPath) Then
    MsgBox _
        "Не найден файл проекта:" & vbCrLf & appPath & vbCrLf & vbCrLf & _
        "Если проект был перемещён, измените PROJECT_DIRECTORY " & _
        "в файле запуска.", _
        vbCritical, _
        "EVE Market Analyzer"
    WScript.Quit 1
End If

If Not fileSystem.FileExists(pythonwPath) Then
    MsgBox _
        "Не найден pythonw.exe. Проверьте, что Python установлен " & _
        "для текущего пользователя.", _
        vbCritical, _
        "EVE Market Analyzer"
    WScript.Quit 1
End If

' Режим /check нужен только для безопасной проверки запускателя.
If WScript.Arguments.Named.Exists("check") Then
    WScript.Echo "OK: " & pythonwPath & " -> " & appPath
    WScript.Quit 0
End If

shell.CurrentDirectory = PROJECT_DIRECTORY
shell.Run Quote(pythonwPath) & " " & Quote(appPath), 0, False


Function Quote(value)
    Quote = Chr(34) & value & Chr(34)
End Function