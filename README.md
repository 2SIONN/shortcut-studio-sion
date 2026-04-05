# Shortcut Studio

로컬에서 실행하는 유튜브 쇼츠 자동 생성 도구입니다.
YouTube URL만 입력하면 AI가 하이라이트를 추출하고, 자막과 타이틀이 포함된 쇼츠 영상을 자동으로 만들어줍니다.

## 주요 기능

- **YouTube 영상 다운로드** - URL 입력만으로 영상 다운로드
- **구간 선택 & 미리보기** - 원하는 구간을 직접 선택하고 미리보기
- **AI 하이라이트 자동 추출** - Whisper STT + Claude Sonnet으로 최대 10개 하이라이트 구간 자동 분석
- **자동 자막 생성** - Whisper 음성 인식 기반 한국어 자막 자동 생성
- **타이틀 오버레이** - 상단에 자동 생성된 타이틀 표시 (긴 텍스트 자동 줄바꿈)
- **일괄 생성** - 추출된 하이라이트 전체를 한 번에 쇼츠로 생성
- **자막 스타일** - 기본(흰색 외곽선) / MrBeast(노란색 강조) 스타일 선택

## 사전 준비

### 필수 설치

| 항목 | 설치 방법 (macOS) | 설치 방법 (Ubuntu/Debian) |
|------|-------------------|--------------------------|
| **Python 3.10+** | `brew install python@3.12` | `sudo apt install python3 python3-venv` |
| **FFmpeg** | `brew install ffmpeg` | `sudo apt install ffmpeg` |

### 선택 설치

| 항목 | 설치 방법 | 용도 |
|------|-----------|------|
| **Node.js** | `brew install node` | YouTube 다운로드 안정성 향상 |

### API 키

AI 하이라이트 추출 기능을 사용하려면 **Anthropic API 키**가 필요합니다.

1. [Anthropic Console](https://console.anthropic.com/)에서 계정 생성
2. API Keys 메뉴에서 새 키 발급 (`sk-ant-...` 형식)
3. 앱 실행 후 우측 상단 **API 키 설정** 버튼으로 입력

> API 키 없이도 수동 구간 선택 + 쇼츠 생성은 가능합니다. AI 하이라이트 자동 추출 기능만 API 키가 필요합니다.

## 설치 & 실행

### 방법 1: 자동 실행 스크립트 (권장)

```bash
git clone https://github.com/2SIONN/shortcut-studio-sion.git
cd shortcut-studio
chmod +x run.sh
./run.sh
```

스크립트가 자동으로 가상환경 생성, 패키지 설치, Whisper 설치, 서버 실행을 처리합니다.

### 방법 2: 수동 설치

```bash
git clone https://github.com/2SIONN/shortcut-studio-sion.git
cd shortcut-studio

# 가상환경 생성 & 활성화
python3 -m venv venv
source venv/bin/activate

# 패키지 설치
pip install -r requirements.txt

# Whisper 설치 (자동 자막용, 최초 1회 3~5분 소요)
pip install openai-whisper

# 폴더 생성
mkdir -p downloads outputs subtitles

# 서버 실행
python3 app.py
```

### 방법 3: macOS 더블클릭 실행

`restart.command` 파일을 더블클릭하면 서버가 재시작됩니다.

## 사용 방법

서버 실행 후 브라우저에서 **http://localhost:8000** 에 접속합니다.

### 1단계: 영상 다운로드
YouTube URL을 입력하고 **다운로드** 버튼을 클릭합니다.

### 2단계: 구간 선택
- **수동 선택**: 시작/종료 시간을 입력하고 미리보기로 확인
- **AI 자동 추출**: 하이라이트 분석 버튼으로 최대 10개 구간 자동 추출

### 3단계: 쇼츠 생성
- **개별 생성**: 구간 하나를 선택하여 쇼츠 생성
- **일괄 생성**: AI 추출 후 전체 쇼츠를 한 번에 자동 생성

### 4단계: 다운로드
생성된 쇼츠를 미리보기하고 다운로드합니다.

## 설정 옵션

| 항목 | 설명 | 기본값 |
|------|------|--------|
| 자막 스타일 | 기본(흰색) / MrBeast(노란색) | 기본 |
| 타이틀 폰트 크기 | 쇼츠 상단 타이틀 크기 | 36 |
| 자동 자막 | Whisper 기반 음성 자막 | ON |

## 프로젝트 구조

```
shortcut-studio/
├── app.py              # FastAPI 백엔드 (영상 처리, AI 분석)
├── static/
│   └── index.html      # 프론트엔드 (단일 HTML)
├── requirements.txt    # Python 패키지 목록
├── run.sh              # 자동 실행 스크립트
├── restart.command     # macOS 재시작 스크립트
├── .env                # API 키 저장 (자동 생성, git 제외)
├── downloads/          # 다운로드된 원본 영상
├── outputs/            # 생성된 쇼츠 영상
└── subtitles/          # 생성된 자막 파일 (ASS)
```

## 기술 스택

- **백엔드**: Python, FastAPI, Uvicorn
- **영상 처리**: FFmpeg (scale, crop, pad, drawtext, subtitles)
- **음성 인식**: OpenAI Whisper (로컬 실행)
- **AI 분석**: Anthropic Claude Sonnet API
- **다운로드**: yt-dlp
- **자막 형식**: ASS (Advanced SubStation Alpha)

## 트러블슈팅

### FFmpeg를 찾을 수 없다는 오류
```bash
# macOS
brew install ffmpeg

# 설치 확인
which ffmpeg
```

### Whisper 설치 실패
```bash
# pip 업그레이드 후 재시도
pip install --upgrade pip setuptools wheel
pip install openai-whisper
```

### YouTube 다운로드 실패
```bash
# yt-dlp 업데이트
pip install --upgrade yt-dlp

# Node.js 설치 (서명 해독 지원)
brew install node
```

### 한글 자막/타이틀이 깨지는 경우
macOS에서는 시스템 폰트 `Apple SD Gothic Neo`를 자동으로 사용합니다.
다른 OS에서는 `app.py`의 폰트 경로를 해당 시스템의 한글 폰트로 변경해주세요.

```python
# app.py 내 폰트 경로 수정 예시
# Linux: "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"
# Windows: "C:/Windows/Fonts/malgunbd.ttf"
```

## 라이선스

MIT License
