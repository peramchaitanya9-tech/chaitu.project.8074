@echo off
title Chaitu Vault - Unlimited Images & Contacts
cd /d "%~dp0"
echo Starting Chaitu Vault on http://127.0.0.1:8074 ...
start "" http://127.0.0.1:8074
python server.py
pause

