"""
Shortcut Studio - 로컬 유튜브 쇼츠 생성 도구
YouTube URL → 구간 선택 → 자동 자막 → 쇼츠 생성
+ AI 하이라이트 자동 추출 (Whisper + Claude Sonnet)
"""

import os
import json
import uuid
import subprocess
import tempfile
import re
import sys
from pathlib import Path
from typing import Optional

# Homebrew 경로를 PATH에 추가 (macOS에서 ffmpeg/ffprobe 인식용)
for p in ["/opt/homebrew/bin", "/usr/local/bin"]:
    if p not in os.environ.get("PATH", ""):
        os.environ["PATH"] = p + ":" + os.environ.get("PATH", "")

from fastapi import FastAPI, HTTPException, BackgroundTasks, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

app = FastAPI(title="Shortcut Studio")

# ── API 키 설정 (로컬 .env 파일에서 읽기) ──
ENV_PATH = Path(__file__).parent / ".env"

def load_api_key():
    """로컬 .env 파일에서 ANTHROPIC_API_KEY 읽기"""
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text().splitlines():
            if line.startswith("ANTHROPIC_API_KEY="):
                return line.split("=", 1)[1].strip()
    return os.environ.get("ANTHROPIC_API_KEY")

def save_api_key(key: str):
    """.env 파일에 API 키 저장"""
    lines = []
    if ENV_PATH.exists():
        lines = [l for l in ENV_PATH.read_text().splitlines()
                 if not l.startswith("ANTHROPIC_API_KEY=")]
    lines.append(f"ANTHROPIC_API_KEY={key}")
    ENV_PATH.write_text("\n".join(lines) + "\n")

# ── 경로 설정 ──
BASE_DIR = Path(__file__).parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
OUTPUTS_DIR = BASE_DIR / "outputs"
SUBTITLES_DIR = BASE_DIR / "subtitles"

# ── 쇼츠 캔버스 레이아웃 ──
SHORT_WIDTH = 1080
SHORT_HEIGHT = 1920
TOP_MARGIN = 400
BOTTOM_MARGIN = 400
CONTENT_HEIGHT = SHORT_HEIGHT - TOP_MARGIN - BOTTOM_MARGIN

for d in [DOWNLOADS_DIR, OUTPUTS_DIR, SUBTITLES_DIR]:
    d.mkdir(exist_ok=True)

# ── Whisper 모델 (지연 로딩, 선택사항) ──
_whisper_model = None
_whisper_available = None

def is_whisper_available():
    global _whisper_available
    if _whisper_available is None:
        try:
            import whisper
            _whisper_available = True
        except ImportError:
            _whisper_available = False
            print("⚠️ Whisper 미설치 - 자동 자막 비활성화")
    return _whisper_available

def get_whisper_model():
    global _whisper_model
    if not is_whisper_available():
        return None
    if _whisper_model is None:
        import whisper
        _whisper_model = whisper.load_model("base")
        print("✅ Whisper 모델 로드 완료")
    return _whisper_model


# ── 자막 스타일 프리셋 ──
SUBTITLE_STYLES = {
    "default": {
        "name": "기본 (흰색 + 검정 외곽선)",
        "fontsize": 78,
        "fontcolor": "&H00FFFFFF",
        "bordercolor": "&H00000000",
        "borderstyle": 3,
        "outline": 3,
        "shadow": 1,
        "alignment": 2,   # 하단 중앙
        "fontname": "Apple SD Gothic Neo",
        "bold": 1,
        "margin_v": 500,
        "margin_lr": 40,
    },
    "mrbeast": {
        "name": "MrBeast (큰 글씨 + 강조)",
        "fontsize": 78,
        "fontcolor": "&H0000FFFF",  # 노란색 (ASS BGR)
        "bordercolor": "&H00000000",
        "borderstyle": 1,
        "outline": 5,
        "shadow": 2,
        "alignment": 2,   # 하단 중앙
        "fontname": "Apple SD Gothic Neo",
        "bold": 1,
        "margin_v": 510,
        "margin_lr": 40,
    },
}


# ── Pydantic 모델 ──
class DownloadRequest(BaseModel):
    url: str

class TranscribeRequest(BaseModel):
    video_id: str
    start: float
    end: float

class GenerateRequest(BaseModel):
    video_id: str
    start: float
    end: float
    title: Optional[str] = None
    subtitle: Optional[str] = None
    subtitle_style: str = "default"
    enable_auto_subtitle: bool = True
    title_position: str = "top"        # top / center / bottom
    title_fontsize: int = 36
    title_color: str = "white"

class AnalyzeRequest(BaseModel):
    video_id: str
    max_highlights: int = 10

class BatchGenerateRequest(BaseModel):
    video_id: str
    highlights: list  # [{start, end, title}, ...]
    subtitle_style: str = "default"
    title_fontsize: int = 36

class ApiKeyRequest(BaseModel):
    api_key: str


# ── 유틸리티 ──
def parse_time(t: str) -> float:
    """'1:30' 또는 '90' 또는 '1:30.5' → 초(float)"""
    parts = t.strip().split(":")
    if len(parts) == 1:
        return float(parts[0])
    elif len(parts) == 2:
        return float(parts[0]) * 60 + float(parts[1])
    else:
        return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])


def get_video_duration(path: str) -> float:
    """FFprobe로 영상 길이 반환"""
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True
    )
    return float(result.stdout.strip())


def generate_ass_subtitle(segments, style_key="default", video_width=1080, video_height=1920):
    """Whisper segments → ASS 자막 파일 내용 생성"""
    style = SUBTITLE_STYLES.get(style_key, SUBTITLE_STYLES["default"])

    ass_content = f"""[Script Info]
Title: Shortcut Studio Subtitles
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style['fontname']},{style['fontsize']},{style['fontcolor']},&H000000FF&,{style['bordercolor']},&H80000000&,{style['bold']},0,0,0,100,100,0,0,{style['borderstyle']},{style['outline']},{style['shadow']},{style['alignment']},{style.get('margin_lr',40)},{style.get('margin_lr',40)},{style['margin_v']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    for seg in segments:
        start = format_ass_time(seg["start"])
        end = format_ass_time(seg["end"])
        text = seg["text"].strip().replace("\n", "\\N")
        ass_content += f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}\n"

    return ass_content


def format_timestamp_readable(seconds: float) -> str:
    """초 → 읽기 쉬운 시간 형식 (M:SS)"""
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m}:{s:02d}"


def format_ass_time(seconds: float) -> str:
    """초 → ASS 시간 형식 (H:MM:SS.cc)"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int((seconds % 1) * 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


# ── API 엔드포인트 ──

@app.get("/")
async def index():
    return FileResponse(
        BASE_DIR / "static" / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
    )


@app.get("/api/styles")
async def get_styles():
    """사용 가능한 자막 스타일 목록"""
    return {k: {"name": v["name"]} for k, v in SUBTITLE_STYLES.items()}

@app.get("/api/status")
async def get_status():
    """시스템 상태 확인"""
    api_key = load_api_key()
    return {
        "whisper_available": is_whisper_available(),
        "api_key_set": bool(api_key),
        "highlight_available": bool(api_key) and is_whisper_available()
    }

@app.post("/api/set-api-key")
async def set_api_key(req: ApiKeyRequest):
    """Anthropic API 키 저장"""
    if not req.api_key.startswith("sk-ant-"):
        raise HTTPException(400, "올바른 Anthropic API 키 형식이 아닙니다 (sk-ant-...)")
    save_api_key(req.api_key)
    return {"message": "API 키가 저장되었습니다", "api_key_set": True}

@app.post("/api/analyze")
async def analyze_highlights(req: AnalyzeRequest):
    """전체 영상 STT → Claude Sonnet으로 하이라이트 구간 자동 추출"""
    video_id = re.sub(r'[^a-zA-Z0-9\-]', '', req.video_id)
    video_path = DOWNLOADS_DIR / f"{video_id}.mp4"

    if not video_path.exists():
        raise HTTPException(404, "영상을 찾을 수 없습니다")

    # 1) API 키 확인
    api_key = load_api_key()
    if not api_key:
        raise HTTPException(400, "Anthropic API 키가 설정되지 않았습니다. 설정에서 API 키를 입력해주세요.")

    # 2) Whisper 확인
    model = get_whisper_model()
    if model is None:
        raise HTTPException(400, "Whisper가 설치되어 있지 않습니다.")

    # 3) 전체 영상 STT
    audio_path = str(DOWNLOADS_DIR / f"{video_id}_full.wav")
    subprocess.run([
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
        audio_path
    ], capture_output=True)

    try:
        result = model.transcribe(audio_path, language="ko")
    except Exception as e:
        raise HTTPException(500, f"음성 인식 실패: {str(e)}")
    finally:
        if os.path.exists(audio_path):
            os.remove(audio_path)

    # 타임스탬프 포함 스크립트 구성
    transcript_lines = []
    for seg in result["segments"]:
        start_ts = format_timestamp_readable(seg["start"])
        end_ts = format_timestamp_readable(seg["end"])
        transcript_lines.append(f"[{start_ts} ~ {end_ts}] {seg['text'].strip()}")

    transcript_text = "\n".join(transcript_lines)
    duration = get_video_duration(str(video_path))

    # 4) Claude Sonnet으로 하이라이트 분석
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

        prompt = f"""다음은 유튜브 영상의 전체 스크립트입니다. 타임스탬프가 포함되어 있습니다.
영상 총 길이: {format_timestamp_readable(duration)}

---
{transcript_text}
---

이 영상에서 유튜브 쇼츠(60초 이내)로 만들기 좋은 하이라이트 구간을 최대 {req.max_highlights}개 추출해주세요.

선정 기준:
1. 시청자의 관심을 끌 수 있는 흥미로운 내용
2. 독립적으로 봐도 이해할 수 있는 완결된 내용
3. 감정적 반응을 유발하는 부분 (놀라움, 웃음, 감동 등)
4. 유용한 정보나 팁이 담긴 부분

반드시 아래 JSON 형식으로만 응답해주세요. 다른 텍스트 없이 JSON만:
[
  {{
    "start": 시작시간(초, 숫자),
    "end": 끝시간(초, 숫자),
    "title": "추천 쇼츠 제목 (클릭을 유도하는 매력적인 제목)",
    "reason": "선정 이유 (한 줄)"
  }}
]"""

        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}]
        )

        # JSON 파싱
        response_text = response.content[0].text.strip()
        # ```json ... ``` 블록이 있을 수 있으므로 제거
        if response_text.startswith("```"):
            response_text = re.sub(r'^```\w*\n?', '', response_text)
            response_text = re.sub(r'\n?```$', '', response_text)

        highlights = json.loads(response_text)

        # 유효성 검증
        validated = []
        for h in highlights:
            seg_duration = h["end"] - h["start"]
            if seg_duration > 0 and seg_duration <= 65 and h["start"] >= 0 and h["end"] <= duration + 1:
                validated.append({
                    "start": round(h["start"], 1),
                    "end": round(h["end"], 1),
                    "duration": round(seg_duration, 1),
                    "title": h["title"],
                    "reason": h.get("reason", "")
                })

        # 비용 추정 (참고용)
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
        cost_usd = (input_tokens * 0.003 + output_tokens * 0.015) / 1000
        cost_krw = round(cost_usd * 1350)

        return {
            "highlights": validated,
            "transcript_length": len(transcript_text),
            "total_segments": len(result["segments"]),
            "cost": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "estimated_usd": round(cost_usd, 4),
                "estimated_krw": cost_krw
            }
        }

    except ImportError:
        raise HTTPException(400, "anthropic 패키지가 설치되어 있지 않습니다. pip install anthropic")
    except json.JSONDecodeError as e:
        raise HTTPException(500, f"AI 응답 파싱 실패: {str(e)}")
    except Exception as e:
        error_msg = str(e)
        if "authentication" in error_msg.lower() or "api_key" in error_msg.lower():
            raise HTTPException(401, "API 키가 유효하지 않습니다. 설정에서 확인해주세요.")
        raise HTTPException(500, f"하이라이트 분석 실패: {error_msg}")


@app.post("/api/auto-title")
async def auto_generate_title(req: TranscribeRequest):
    """선택 구간의 음성을 분석해서 타이틀 자동 생성"""
    video_id = re.sub(r'[^a-zA-Z0-9\-]', '', req.video_id)
    video_path = DOWNLOADS_DIR / f"{video_id}.mp4"

    if not video_path.exists():
        raise HTTPException(404, "영상을 찾을 수 없습니다")

    api_key = load_api_key()
    if not api_key:
        raise HTTPException(400, "API 키가 설정되지 않았습니다")

    model = get_whisper_model()
    if model is None:
        raise HTTPException(400, "Whisper가 설치되어 있지 않습니다")

    # STT
    segment_path = str(DOWNLOADS_DIR / f"{video_id}_title_segment.wav")
    subprocess.run([
        "ffmpeg", "-y", "-i", str(video_path),
        "-ss", str(req.start), "-to", str(req.end),
        "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
        segment_path
    ], capture_output=True)

    try:
        result = model.transcribe(segment_path, language="ko")
        os.remove(segment_path)

        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=200,
            messages=[{"role": "user", "content": f"""다음은 유튜브 쇼츠의 스크립트입니다:

"{result['text']}"

이 내용으로 유튜브 쇼츠 제목을 3개 만들어주세요.
- 클릭을 유도하는 매력적인 제목
- 20자 이내
- 이모지 사용 금지 (영상에서 렌더링 불가)

JSON 배열로만 응답: ["제목1", "제목2", "제목3"]"""}]
        )

        text = response.content[0].text.strip()
        if text.startswith("```"):
            text = re.sub(r'^```\w*\n?', '', text)
            text = re.sub(r'\n?```$', '', text)
        titles = json.loads(text)

        return {"titles": titles, "transcript": result["text"]}

    except Exception as e:
        raise HTTPException(500, f"타이틀 생성 실패: {str(e)}")


@app.post("/api/download")
async def download_video(req: DownloadRequest):
    """YouTube 영상 다운로드"""
    video_id = str(uuid.uuid4())[:8]
    output_path = str(DOWNLOADS_DIR / f"{video_id}.mp4")

    try:
        cmd = [
            sys.executable, "-m", "yt_dlp",
            "--js-runtimes", "nodejs",
            "-f", "bv*[height<=1080]+ba/b[height<=1080]/b",
            "--merge-output-format", "mp4",
            "-o", output_path,
            req.url
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

        if result.returncode != 0:
            raise HTTPException(500, f"다운로드 실패: {result.stderr[:500]}")

        if not os.path.exists(output_path):
            # yt-dlp might add extension
            candidates = list(DOWNLOADS_DIR.glob(f"{video_id}.*"))
            if candidates:
                output_path = str(candidates[0])
            else:
                raise HTTPException(500, "다운로드된 파일을 찾을 수 없습니다")

        duration = get_video_duration(output_path)

        return {
            "video_id": video_id,
            "duration": duration,
            "path": output_path,
            "message": "다운로드 완료"
        }
    except subprocess.TimeoutExpired:
        raise HTTPException(500, "다운로드 시간 초과 (5분)")
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/video/{video_id}")
async def serve_video(video_id: str, request: Request):
    """다운로드된 영상 스트리밍 (Range 요청 지원 - 브라우저 seek용)"""
    video_id = re.sub(r'[^a-zA-Z0-9\-]', '', video_id)
    video_path = DOWNLOADS_DIR / f"{video_id}.mp4"
    if not video_path.exists():
        raise HTTPException(404, "영상을 찾을 수 없습니다")

    file_size = video_path.stat().st_size
    range_header = request.headers.get("range")

    if range_header:
        # Range: bytes=START-END
        range_spec = range_header.replace("bytes=", "")
        parts = range_spec.split("-")
        start = int(parts[0])
        end = int(parts[1]) if parts[1] else file_size - 1
        end = min(end, file_size - 1)
        length = end - start + 1

        def iter_file():
            with open(video_path, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(8192, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(
            iter_file(),
            status_code=206,
            media_type="video/mp4",
            headers={
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(length),
            },
        )

    return FileResponse(
        video_path, media_type="video/mp4",
        headers={"Accept-Ranges": "bytes"},
    )


@app.post("/api/transcribe")
async def transcribe_segment(req: TranscribeRequest):
    """선택 구간의 음성을 텍스트로 변환"""
    video_id = re.sub(r'[^a-zA-Z0-9\-]', '', req.video_id)
    video_path = DOWNLOADS_DIR / f"{video_id}.mp4"

    if not video_path.exists():
        raise HTTPException(404, "영상을 찾을 수 없습니다")

    # 선택 구간만 추출
    segment_path = str(DOWNLOADS_DIR / f"{video_id}_segment.wav")
    subprocess.run([
        "ffmpeg", "-y", "-i", str(video_path),
        "-ss", str(req.start), "-to", str(req.end),
        "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
        segment_path
    ], capture_output=True)

    try:
        model = get_whisper_model()
        if model is None:
            os.remove(segment_path)
            raise HTTPException(400, "Whisper가 설치되어 있지 않습니다. 터미널에서: pip install openai-whisper")

        result = model.transcribe(segment_path, language="ko")

        segments = []
        for seg in result["segments"]:
            segments.append({
                "start": round(seg["start"], 2),
                "end": round(seg["end"], 2),
                "text": seg["text"].strip()
            })

        # 임시 파일 정리
        os.remove(segment_path)

        return {
            "text": result["text"],
            "segments": segments,
            "language": result.get("language", "ko")
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"자막 생성 실패: {str(e)}")


@app.post("/api/generate")
async def generate_short(req: GenerateRequest):
    """쇼츠 영상 생성"""
    video_id = re.sub(r'[^a-zA-Z0-9\-]', '', req.video_id)
    video_path = DOWNLOADS_DIR / f"{video_id}.mp4"

    if not video_path.exists():
        raise HTTPException(404, "영상을 찾을 수 없습니다")

    output_id = str(uuid.uuid4())[:8]
    output_path = str(OUTPUTS_DIR / f"short_{output_id}.mp4")

    # 필터 체인 구성
    filters = []

    # 1) 1080x1340 콘텐츠 영역을 꽉 채우도록 확대
    #    원본 비율은 유지하고, 넘치는 부분은 중앙 기준으로 크롭
    filters.append(
        f"scale={SHORT_WIDTH}:{CONTENT_HEIGHT}:"
        "force_original_aspect_ratio=increase"
    )
    filters.append(f"crop={SHORT_WIDTH}:{CONTENT_HEIGHT}")

    # 2) 1080x1920 캔버스에 배치
    #    상단 200px / 하단 380px 검은 여백 유지
    filters.append(f"pad={SHORT_WIDTH}:{SHORT_HEIGHT}:0:{TOP_MARGIN}:black")

    # 3) 자동 자막 (ASS 방식 - 한글 폰트 + 스타일 지원)
    subtitle_path = None
    if req.enable_auto_subtitle and is_whisper_available():
        segment_path = str(DOWNLOADS_DIR / f"{video_id}_gen_segment.wav")
        subprocess.run([
            "ffmpeg", "-y", "-i", str(video_path),
            "-ss", str(req.start), "-to", str(req.end),
            "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
            segment_path
        ], capture_output=True)

        model = get_whisper_model()
        result = model.transcribe(segment_path, language="ko")
        os.remove(segment_path)

        # ASS 자막 파일 생성 (스타일 프리셋 적용)
        ass_content = generate_ass_subtitle(
            result["segments"], req.subtitle_style, SHORT_WIDTH, SHORT_HEIGHT
        )
        ass_path = str(SUBTITLES_DIR / f"{output_id}.ass")
        with open(ass_path, "w", encoding="utf-8") as f:
            f.write(ass_content)

        subtitle_path = ass_path
        escaped_ass = ass_path.replace(":", "\\:").replace("'", "\\'")
        filters.append(f"subtitles='{escaped_ass}'")

    # 한글 지원 폰트 경로
    ko_font_bold = str(BASE_DIR / "static" / "AppleSDGothicNeo-ExtraBold.otf")

    def _strip_emoji(text):
        """이모지 제거 (FFmpeg는 컬러 이모지 렌더링 미지원)"""
        return re.sub(
            r'[\U0001F300-\U0001FAFF\U00002702-\U000027B0'
            r'\U0000FE00-\U0000FE0F\U0000200D'
            r'\U00002600-\U000026FF\U00002700-\U000027BF]+',
            '', text
        ).strip()

    # 4) 타이틀 텍스트 오버레이
    if req.title:
        y_pos = {
            "top": "h*0.08",
            "center": "(h-th)/2",
            "bottom": "h*0.85"
        }.get(req.title_position, "h*0.08")

        title_size = req.title_fontsize * 2
        title_text = _strip_emoji(req.title)

        if title_text:
            # 긴 타이틀 자동 줄바꿈 (화면 폭 80% 기준)
            # 1080px * 0.8 = 864px, 한글 1글자 ≈ fontsize px
            max_chars_per_line = max(4, int(864 / title_size))
            if len(title_text) > max_chars_per_line:
                lines = []
                for i in range(0, len(title_text), max_chars_per_line):
                    lines.append(title_text[i:i+max_chars_per_line])
                title_text = '\n'.join(lines)

            escaped_title = title_text.replace("'", "'\\''").replace(":", "\\:")
            escaped_font_bold = ko_font_bold.replace(":", "\\:")
            filters.append(
                f"drawtext=text='{escaped_title}'"
                f":fontfile='{escaped_font_bold}'"
                f":fontsize={title_size}"
                f":fontcolor={req.title_color}"
                f":borderw=6:bordercolor=black"
                f":x=(w-tw)/2:y={y_pos}"
            )

    # 5) 서브타이틀 (타이틀의 50% 크기)
    if req.subtitle:
        sub_title_size = req.title_fontsize
        sub_text = _strip_emoji(req.subtitle)
        sub_y = {
            "top": "h*0.13",
            "center": "(h+th)/2+10",
            "bottom": "h*0.90"
        }.get(req.title_position, "h*0.13")

        if sub_text:
            escaped_sub = sub_text.replace("'", "'\\''").replace(":", "\\:")
            escaped_font_bold = ko_font_bold.replace(":", "\\:")
            filters.append(
                f"drawtext=text='{escaped_sub}'"
                f":fontfile='{escaped_font_bold}'"
                f":fontsize={sub_title_size}:fontcolor=white@0.8"
                f":borderw=3:bordercolor=black"
                f":x=(w-tw)/2:y={sub_y}"
            )

    filter_str = ",".join(filters)

    # FFmpeg 실행
    # -ss를 -i 앞에 배치: 프레임 타임스탬프가 0부터 시작하여 자막과 일치
    segment_duration = req.end - req.start
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(req.start),
        "-i", str(video_path),
        "-t", str(segment_duration),
        "-vf", filter_str,
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        output_path
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            raise HTTPException(500, f"영상 생성 실패: {result.stderr[-500:]}")

        # 자막 임시 파일 정리
        if subtitle_path and os.path.exists(subtitle_path):
            os.remove(subtitle_path)

        return {
            "output_id": output_id,
            "output_path": output_path,
            "message": "쇼츠 생성 완료!"
        }
    except subprocess.TimeoutExpired:
        raise HTTPException(500, "영상 생성 시간 초과")


@app.post("/api/batch-generate")
async def batch_generate(req: BatchGenerateRequest):
    """하이라이트 구간들을 일괄로 쇼츠 생성 (자막+타이틀 자동)"""
    video_id = re.sub(r'[^a-zA-Z0-9\-]', '', req.video_id)
    video_path = DOWNLOADS_DIR / f"{video_id}.mp4"

    if not video_path.exists():
        raise HTTPException(404, "영상을 찾을 수 없습니다")

    results = []
    total = len(req.highlights)

    for i, highlight in enumerate(req.highlights):
        try:
            # GenerateRequest 시뮬레이션
            gen_req = GenerateRequest(
                video_id=req.video_id,
                start=highlight["start"],
                end=highlight["end"],
                title=highlight.get("title", ""),
                subtitle=None,
                subtitle_style=req.subtitle_style,
                enable_auto_subtitle=True,
                title_position="top",
                title_fontsize=req.title_fontsize,
                title_color="white"
            )
            result = await generate_short(gen_req)
            results.append({
                "index": i + 1,
                "title": highlight.get("title", ""),
                "start": highlight["start"],
                "end": highlight["end"],
                "output_id": result["output_id"],
                "success": True,
            })
        except Exception as e:
            results.append({
                "index": i + 1,
                "title": highlight.get("title", ""),
                "start": highlight["start"],
                "end": highlight["end"],
                "error": str(e),
                "success": False,
            })

    success_count = sum(1 for r in results if r["success"])
    return {
        "total": total,
        "success": success_count,
        "failed": total - success_count,
        "results": results,
        "message": f"{success_count}/{total}개 쇼츠 생성 완료!"
    }


@app.get("/api/output/{output_id}")
async def serve_output(output_id: str):
    """생성된 쇼츠 다운로드"""
    output_id = re.sub(r'[^a-zA-Z0-9\-]', '', output_id)
    output_path = OUTPUTS_DIR / f"short_{output_id}.mp4"
    if not output_path.exists():
        raise HTTPException(404, "파일을 찾을 수 없습니다")
    return FileResponse(
        output_path,
        media_type="video/mp4",
        filename=f"short_{output_id}.mp4"
    )


# ── 정적 파일 서빙 ──
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

if __name__ == "__main__":
    import uvicorn
    print("🎬 Shortcut Studio 시작: http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)
