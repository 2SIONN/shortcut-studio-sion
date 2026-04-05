#!/bin/bash
# Shortcut Studio 실행 스크립트

echo "🎬 Shortcut Studio 설치 및 실행"
echo "================================"

# 1. Python 확인 (3.10 이상 우선)
PYTHON=""
for cmd in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v $cmd &> /dev/null; then
        PYTHON=$cmd
        break
    fi
done

# Homebrew Python 우선 탐색 (macOS)
if [ "$(uname)" = "Darwin" ] && [ -d "/opt/homebrew/opt" ]; then
    for ver in python@3.13 python@3.12 python@3.11 python@3.10; do
        brew_py="/opt/homebrew/opt/$ver/bin/python3"
        if [ -x "$brew_py" ]; then
            PYTHON="$brew_py"
            break
        fi
    done
fi

if [ -z "$PYTHON" ]; then
    echo "❌ Python3가 설치되어 있지 않습니다."
    echo "   brew install python@3.13  (macOS)"
    exit 1
fi

PY_VER=$($PYTHON --version 2>&1)
echo "🐍 사용 중: $PY_VER ($PYTHON)"

# 2. FFmpeg 확인
if ! command -v ffmpeg &> /dev/null; then
    echo "❌ FFmpeg가 설치되어 있지 않습니다."
    echo "   brew install ffmpeg  (macOS)"
    exit 1
fi

# 3. Node.js 확인 (yt-dlp 서명 해독에 필요)
if ! command -v node &> /dev/null; then
    echo "⚠️ Node.js가 없습니다. YouTube 다운로드가 불안정할 수 있습니다."
    echo "   brew install node  (macOS)"
fi

# 4. 가상환경 생성 (최초 1회)
if [ ! -d "venv" ]; then
    echo "📦 가상환경 생성 중..."
    $PYTHON -m venv venv
fi

# 5. 가상환경 활성화
source venv/bin/activate

# 6. 기본 패키지 설치
echo "📦 기본 패키지 설치 중..."
pip install --upgrade pip -q
pip install -r requirements.txt

if [ $? -ne 0 ]; then
    echo "❌ 기본 패키지 설치 실패."
    exit 1
fi
echo "✅ 기본 패키지 설치 완료"

# 7. Whisper 설치 (선택 - 실패해도 서버는 실행됨)
python3 -c "import whisper" 2>/dev/null
if [ $? -ne 0 ]; then
    echo ""
    echo "📦 Whisper(자동 자막) 설치 중... (최초 1회, 3~5분 소요)"
    echo "   ⚠️ 설치 실패해도 자막 없이 쇼츠 생성은 가능합니다"
    pip install openai-whisper 2>&1 | tail -5
    if [ $? -ne 0 ]; then
        echo "⚠️ Whisper 설치 실패 - 자막 없이 실행합니다"
    else
        echo "✅ Whisper 설치 완료"
    fi
fi

# 8. 폴더 생성
mkdir -p downloads outputs subtitles

# 9. 실행
echo ""
echo "✅ 준비 완료!"
echo "🌐 브라우저에서 http://localhost:8000 을 열어주세요"
echo "   (종료: Ctrl+C)"
echo ""
python3 app.py
