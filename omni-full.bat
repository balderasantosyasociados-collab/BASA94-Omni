@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title BASA94 OMNI FULL 100/100 - PRODUCCION

set "TARGET_DIR=%~dp0"
set "EXTRA_ARGS="

:parse_args
if "%~1"=="" goto after_args
if /i "%~1"=="--path" (
    set "TARGET_DIR=%~2"
    shift
    shift
    goto parse_args
)
set "EXTRA_ARGS=!EXTRA_ARGS! %~1"
shift
goto parse_args

:after_args
echo ========================================================================
echo  BASA94 OMNI FULL 100/100 - VALIDACION, PRODUCCION Y ARRANQUE EN LINEA
echo  Directorio objetivo: "%TARGET_DIR%"
echo ========================================================================

if exist "%TARGET_DIR%\auto_update.py" (
    echo [1/3] Ejecutando motor auto_update.py...
    python "%TARGET_DIR%\auto_update.py"
    if !errorlevel! neq 0 (
        echo [ERROR] auto_update.py no alcanzo 100/100. Revise auto_update.log.
        exit /b 1
    )
) else if exist "%~dp0omni_universal.py" (
    echo [1/3] Ejecutando motor universal omni_universal.py...
    python "%~dp0omni_universal.py" --path "%TARGET_DIR%" !EXTRA_ARGS!
    if !errorlevel! neq 0 (
        echo [ERROR] omni_universal.py no alcanzo 100/100. Revise omni_universal.log.
        exit /b 1
    )
) else (
    echo [ERROR] No se encontro auto_update.py ni omni_universal.py.
    exit /b 1
)

if exist "%TARGET_DIR%\start.bat" (
    echo [2/3] Levantando backend con start.bat...
    start "BASA94 Backend" cmd /c "cd /d ""%TARGET_DIR%"" && call start.bat"
)

if exist "%TARGET_DIR%\app.py" (
    echo [3/3] Iniciando interfaz web en http://localhost:8501 ...
    start "BASA94 Streamlit" cmd /c "cd /d ""%TARGET_DIR%"" && streamlit run app.py"
)

echo [OK] Proceso 100/100 completado y listo en produccion.
endlocal
exit /b 0