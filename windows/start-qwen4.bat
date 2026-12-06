@echo off
rem Qwen4-35B-A3B on an RTX 5060 Ti 16 GB: start script for Basalt's WINDOWS build.
rem
rem NOT TESTED by the authors of this kit, who run Linux. It is the kit's command line with one change:
rem --mmap-experts is left out. On Windows that mode makes the engine's memory grow as it reads the model,
rem until its RAM guard stops requests with "RAM critical". Without the flag the engine copies the experts
rem that do not fit on the card into RAM once, at start, sized to the RAM that is free then.
rem
rem Before starting: close memory-heavy programs. The engine sizes itself from the free RAM it finds.
rem You need Basalt's Windows release unpacked, its Python environment set up, and the CUDA 13 runtime on PATH
rem (see docs\platforms.md in the Basalt release). If your own start command already works, you can instead
rem just delete --mmap-experts from it.

setlocal
rem ---- edit these two lines if your folders are elsewhere ------------------------------------------------
set "BASALT=%~dp0basalt-v0.7.0-windows-x64"
set "PACK=%~dp0Qwen4-35B-A3B-NVFP4.basalt"
rem ---------------------------------------------------------------------------------------------------------

if not exist "%BASALT%\bin\basalt.exe" (
  echo Cannot find "%BASALT%\bin\basalt.exe".
  echo Put this file next to the unpacked basalt-v0.7.0-windows-x64 folder, or edit BASALT at the top of this file.
  pause
  exit /b 1
)
if not exist "%PACK%" (
  echo Cannot find "%PACK%".
  echo Put Qwen4-35B-A3B-NVFP4.basalt next to this file, or edit PACK at the top of this file.
  pause
  exit /b 1
)

title Basalt - qwen4
cd /d "%BASALT%"
bin\basalt.exe serve "%PACK%" --port 8080 --max-context 262144 --kv int8 --max-running 1 --vision dynamic ^
  --vram-reserve-mib 2000 --checkpoint-pool-mib 512 --prefill-cpu-share 0.45 --adapt-every 8 ^
  --conversation-cache-mib 1024 --prompt-cache-root 1024
echo.
echo The server has stopped.
pause
