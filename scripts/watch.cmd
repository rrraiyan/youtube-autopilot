@echo off
rem Starts the dashboard watcher (Task Scheduler runs this at sign-in). Only one watcher can run at a time.
cd /d "%~dp0.."
".venv\Scripts\python.exe" -m autopilot.sitcom.dashboard watch >> "out\dashboard-watch.log" 2>&1
