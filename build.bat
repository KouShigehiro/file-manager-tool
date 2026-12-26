@echo off
REM 打包脚本：使用 PyInstaller 生成单文件 EXE
REM 用法：双击运行 或 在 PowerShell 中执行 .\build.bat

setlocal
cd /d "%~dp0"

echo [1/2] 清理旧的构建产物...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist file_manager.spec del /q file_manager.spec

echo [2/2] 正在构建 EXE（单文件 + 窗口模式，无控制台）...
pyinstaller --noconfirm --onefile --windowed ^
    --name "FileManager" ^
    --collect-submodules PIL ^
    file_manager.py

if exist dist\FileManager.exe (
    echo.
    echo 构建成功：dist\FileManager.exe
    echo 可以将该 EXE 拷贝到任意位置运行。
) else (
    echo.
    echo 构建失败，请检查上面的错误信息。
    exit /b 1
)

endlocal
