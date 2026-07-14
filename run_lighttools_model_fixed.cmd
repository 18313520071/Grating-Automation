@echo off
set "MCR_ROOT=D:\Matlab\toolbox\compiler\deploy\win64\v911"
set "PATH=%MCR_ROOT%\runtime\win64;%MCR_ROOT%\bin\win64;%MCR_ROOT%\extern\bin\win64;%PATH%"
cd /d "%~dp0"
py -3.11 "%~dp0build_lighttools_model.py" %*
