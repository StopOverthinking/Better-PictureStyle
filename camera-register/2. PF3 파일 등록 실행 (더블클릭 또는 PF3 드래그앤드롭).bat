@echo off
chcp 65001 >nul
setlocal EnableExtensions
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"

set "VENV_PY=C:\Users\trudy\Documents\Codex\2026-10-14\new-chat\work\canon-style-studio\.venv\Scripts\python.exe"
set "CLI_SCRIPT=%~dp0_scripts\register_pf3_cli.py"

if not exist "%VENV_PY%" goto :no_venv
if not exist "%CLI_SCRIPT%" goto :no_script

if "%~1"=="" goto :run_picker
"%VENV_PY%" -B "%CLI_SCRIPT%" --pf3 "%~1"
goto :done

:run_picker
"%VENV_PY%" -B "%CLI_SCRIPT%"
goto :done

:no_venv
echo [오류] 전용 Python 가상환경(.venv)을 찾을 수 없습니다:
echo   %VENV_PY%
goto :done

:no_script
echo [오류] 등록 스크립트를 찾을 수 없습니다:
echo   %CLI_SCRIPT%
goto :done

:done
echo.
pause
endlocal
