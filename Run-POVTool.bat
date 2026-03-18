@echo off
setlocal
set "APP=%~dp0dist\POVTool.exe"
if not exist "%APP%" (
  echo Cannot find: %APP%
  pause
  exit /b 1
)
start "" "%APP%"
