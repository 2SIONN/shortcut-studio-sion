#!/bin/bash
cd "$(dirname "$0")"

echo "🔄 기존 서버 종료 중..."
# 포트 8000 사용 중인 프로세스 종료
lsof -ti:8000 | xargs kill -9 2>/dev/null
sleep 1

echo "🚀 서버 재시작 중..."
source venv/bin/activate
python3 app.py
