"""Fill an isolated copy of the original HWP without rebuilding its form."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import zlib

import olefile

from .startup_application import LABELS, application_view

TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "cuk-global-2026.hwp"
TEMPLATE_SHA256 = "de55703a39320f6c3d56ab058e1ca1df79beb822af98da9f84fc3df75c9601d1"
ENGINE = Path(__file__).with_name("hwp_engine") / "fill.mjs"
SUPPORTED = {"team_name", "name", "representative", "department", "phone", "email",
             "overview", "problem", "solution", "growth", "team", "images"}


class HwpExportUnavailable(RuntimeError):
    pass


def _docinfo_records(contents):
    raw, offset, records = zlib.decompress(contents, -15), 0, []
    while offset < len(raw):
        header, = struct.unpack_from('<I', raw, offset)
        offset += 4
        size = header >> 20
        if size == 4095:
            size, = struct.unpack_from('<I', raw, offset)
            offset += 4
        records.append((header & 1023, raw[offset:offset+size]))
        offset += size
    return records


def _verify_black_style_clones(before, after):
    original, updated = _docinfo_records(before), _docinfo_records(after)
    old_shapes = [value for tag, value in original if tag == 21]
    new_shapes = [value for tag, value in updated if tag == 21]
    if new_shapes[:len(old_shapes)] != old_shapes:
        raise ValueError('original character styles changed')
    extra = new_shapes[len(old_shapes):]
    for shape in extra:
        if len(shape) < 56 or shape[52:56] != bytes(4) or not any(
            shape[:52] == old[:52] and shape[56:] == old[56:] for old in old_shapes
        ):
            raise ValueError('unapproved style change')
    def normalized(records, increment):
        result = []
        for tag, value in records:
            if tag == 21:
                continue
            if tag == 17:
                value = bytearray(value)
                struct.pack_into('<I', value, 36, struct.unpack_from('<I', value, 36)[0] - increment)
                value = bytes(value)
            result.append((tag, value))
        return result
    if normalized(original, 0) != normalized(updated, len(extra)):
        raise ValueError('document styles changed beyond text color')


def _fixed_records(contents):
    raw = zlib.decompress(contents, -15)
    records, offset = [], 0
    while offset < len(raw):
        header, = struct.unpack_from('<I', raw, offset)
        offset += 4
        tag, size = header & 1023, header >> 20
        if size == 4095:
            size, = struct.unpack_from('<I', raw, offset)
            offset += 4
        value = raw[offset:offset + size]
        if len(value) != size:
            raise ValueError('truncated record')
        if tag in {71, 73, 74, 75, 76, 77}:
            records.append((tag, value))
        elif tag == 72:
            # A cell's paragraph count may change; its dimensions/flags may not.
            records.append((tag, value[4:]))
        offset += size
    return records


def _verify_paragraph_counts(contents):
    """Check record counts that permissive renderers otherwise ignore."""
    raw = zlib.decompress(contents, -15)
    records, offset = [], 0
    while offset < len(raw):
        header, = struct.unpack_from('<I', raw, offset)
        offset += 4
        size = header >> 20
        if size == 4095:
            size, = struct.unpack_from('<I', raw, offset)
            offset += 4
        value = raw[offset:offset + size]
        if len(value) != size:
            raise ValueError('truncated paragraph record')
        records.append((header & 1023, (header >> 10) & 1023, value))
        offset += size
    for i, (tag, level, value) in enumerate(records):
        if tag != 66:
            continue
        children = []
        for child_tag, child_level, child_value in records[i + 1:]:
            if child_level <= level:
                break
            if child_level == level + 1:
                children.append((child_tag, child_value))
        for child_tag, width, count_offset in ((68, 8, 12), (70, 12, 14), (69, 36, 16)):
            payloads = [body for kind, body in children if kind == child_tag]
            actual = sum(len(body) // width for body in payloads)
            if any(len(body) % width for body in payloads) or struct.unpack_from('<H', value, count_offset)[0] != actual:
                raise ValueError('paragraph header count does not match records')


def verify_original_preserved(source, result):
    """Only new black-color style copies and target text are permitted."""
    with olefile.OleFileIO(io.BytesIO(source)) as before, olefile.OleFileIO(io.BytesIO(result)) as after:
        if before.listdir() != after.listdir():
            raise ValueError('stream structure changed')
        for stream in before.listdir():
            a, b = before.openstream(stream).read(), after.openstream(stream).read()
            if stream == ['BodyText', 'Section0']:
                _verify_paragraph_counts(b)
                if _fixed_records(a) != _fixed_records(b):
                    raise ValueError('original layout or controls changed')
            elif stream == ['DocInfo']:
                _verify_black_style_clones(a, b)
            elif a != b:
                raise ValueError('untouched stream changed')


def export_hwp(plan):
    if not plan or not plan.application:
        raise ValueError("먼저 초안을 작성해 주세요.")
    source = TEMPLATE.read_bytes()
    if hashlib.sha256(source).hexdigest() != TEMPLATE_SHA256:
        raise HwpExportUnavailable("공식 양식 버전이 달라 자동 입력을 중단했어요.")
    app = plan.application
    values = {key: item.value.strip() for key, item in app.fields.items() if item.value.strip()}
    unsupported = set(values) - SUPPORTED
    if unsupported:
        labels = ', '.join(LABELS[key] for key in sorted(unsupported))
        raise ValueError(f"{labels}: 체크박스·참가자 표는 내려받은 HWP에서 직접 작성해 주세요. 해당 내용을 별도로 보관한 뒤 웹 문항을 비우면 다운로드할 수 있어요.")
    if any(application_view(plan).get(key) for key in values):
        raise ValueError("기초 정보가 바뀐 문항이 있어요. 해당 문항을 검토·저장한 후 내려받으세요.")
    for key, value in values.items():
        limit = 100 if key in {'name', 'team_name', 'representative', 'department', 'phone', 'email', 'images'} else 700
        if len(value) > limit:
            raise ValueError(f"{LABELS[key]}은 원본 칸의 가독성을 위해 {limit}자 이내로 정리해 주세요. 내용은 자동으로 잘라내지 않아요.")
        if any(ord(char) < 32 and char not in '\n\r\t' for char in value):
            raise ValueError("문항에 지원하지 않는 제어 문자가 있어요.")
    node = shutil.which(os.environ.get('CAREER_HWP_NODE', 'node'))
    if not node:
        raise HwpExportUnavailable("HWP 작성 서버에 Node.js 18 이상이 필요해요.")
    with TemporaryDirectory(prefix='cuk-hwp-') as directory:
        output = Path(directory) / 'draft.hwp'
        try:
            process = subprocess.run([node, str(ENGINE), str(TEMPLATE), str(output)],
                input=json.dumps(values, ensure_ascii=False).encode('utf-8'),
                capture_output=True, timeout=30, check=True)
            report = json.loads(process.stdout)
            if report['fields'] != len(values) or report['tables'] != 6:
                raise ValueError('incomplete filling')
            result = output.read_bytes()
            verify_original_preserved(source, result)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise HwpExportUnavailable("원본 HWP 검증을 통과하지 못했어요. 파일을 반환하지 않았으니 잠시 후 다시 시도해 주세요.") from error
    return result
