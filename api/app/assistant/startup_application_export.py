"""신청서 초안을 학교 공식 HWP 서식으로 내보낸다.

원본 서식 파일과 HWP 채우기 구현은 아직 저장소에 올라오지 않았다. 그동안 내려받기 요청은
서버 오류 대신 '준비 중' 안내(503)로 답한다.
"""
from pathlib import Path

TEMPLATE = Path(__file__).with_name("templates") / "cuk-global-2026.hwp"
UNAVAILABLE = "HWP 내려받기를 준비 중이에요. 문항 내용은 화면에서 확인하고 수정할 수 있어요."


class HwpExportUnavailable(Exception):
    pass


def template_bytes() -> bytes:
    if not TEMPLATE.is_file():
        raise HwpExportUnavailable(UNAVAILABLE)
    return TEMPLATE.read_bytes()


def export_hwp(plan) -> bytes:
    if not plan or not plan.application:
        raise ValueError("저장된 초안이 없어요.")
    raise HwpExportUnavailable(UNAVAILABLE)
