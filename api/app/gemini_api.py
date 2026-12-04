"""Gemini 연결 설정을 한곳에 둔다: 주소, 기본 모델 이름, 그리고 일괄 작업용 호출.

Gemini를 부르는 길은 둘이다.
- generate_json (이 파일): 수집·정리처럼 사람이 기다리지 않는 일괄 작업. 한도에 걸리면 오래 쉬고 다시 보낸다.
- assistant.model.GeminiModel: 사용자가 기다리는 비서 대화. 짧은 시간 제한과 오류 분류·로그가 있다.
임베딩(career.embeddings)은 같은 주소와 키를 쓰지만 모델이 따로다.
"""
import json
import os
import time
import urllib.error
import urllib.request

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODEL = "gemini-3.1-flash-lite"


def model_name() -> str:
    """글 생성에 쓰는 모델. 환경변수 GEMINI_MODEL이 없거나 비어 있으면 기본 모델."""
    return os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL


def generate_json(text: str, schema: dict):
    req = urllib.request.Request(
        f"{ENDPOINT}/{model_name()}:generateContent",
        data=json.dumps(
            {
                "contents": [{"parts": [{"text": text}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema, "temperature": 0},
            }
        ).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                out = json.load(r)
            break
        except urllib.error.HTTPError as e:  # 무료 등급 분당 한도·일시 과부하: 잠시 쉬고 다시
            if e.code not in (429, 503) or attempt == 2:
                raise
            time.sleep(40)
    return json.loads("".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"]))
