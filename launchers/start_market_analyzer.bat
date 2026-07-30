@echo off
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src"
start "EVE Market Analyzer" pythonw -m eve_market_analyzer