@echo off
title Conciliador de Pagos
echo Iniciando Servidor Local de Conciliacion...
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pause