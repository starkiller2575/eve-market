Option Explicit

' Этот запускатель можно переместить в любую папку, включая рабочий стол.
' Сам проект должен оставаться по указанному ниже абсолютному пути.
Const PROJECT_DIRECTORY = "D:\eve market analyzer"
Const APP_DIRECTORY = "src\eve_market_analyzer"

Dim fileSystem
Dim shell
Dim appDirectoryPath
Dim pythonwPath

Set fileSystem = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

appDirectoryPath = fileSystem.BuildPath(PROJECT_DIRECTORY, APP_DIRECTORY)
pythonwPath = shell.ExpandEnvironmentStrings( _
    "%LOCALAPPDATA%\Python\bin\pythonw.exe" _
)

' Некоторые установки Python используют системный каталог WindowsApps.
If Not fileSystem.FileExists(pythonwPath) Then
    pythonwPath = shell.ExpandEnvironmentStrings( _
        "%LOCALAPPDATA%\Microsoft\WindowsApps\pythonw.exe" _
    )
End If

If Not fileSystem.FolderExists(appDirectoryPath) Then
    MsgBox _
        "Не найден каталог приложения:" & vbCrLf & appDirectoryPath & vbCrLf & vbCrLf & _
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
    WScript.Echo "OK: " & pythonwPath & " -> " & appDirectoryPath
    WScript.Quit 0
End If

shell.CurrentDirectory = PROJECT_DIRECTORY
shell.Environment("PROCESS")("PYTHONPATH") = _
    fileSystem.BuildPath(PROJECT_DIRECTORY, "src")
shell.Run Quote(pythonwPath) & " -m eve_market_analyzer", 0, False


Function Quote(value)
    Quote = Chr(34) & value & Chr(34)
End Function