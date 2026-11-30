"""Build a local transfer ZIP containing public DBs and Qwen vectors only."""
import json
import math
import sqlite3
import sys
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'api'))
from app.public_snapshot import export, restore, readonly, sha


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    destination = ROOT / 'api/.collection/share' / ('qwen-transfer-' + stamp)
    destination.mkdir(parents=True, exist_ok=False)
    public = destination / 'public'
    export(ROOT / 'api/career.db', ROOT / 'api/startup.db', public)
    restore(public, destination / 'career.db', destination / 'startup.db')
    target = destination / 'qwen-vectors.db'
    # SQLite backup captures a consistent snapshot, including committed WAL data.
    with closing(readonly(ROOT / 'api/qwen-vectors.db')) as source:
        tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables != {'vectors'}:
            raise ValueError('Unexpected tables in vector database; inspect before sharing')
        with closing(sqlite3.connect(target)) as db:
            source.backup(db)
    counts = {}
    with closing(readonly(target)) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Vector database integrity failed')
        for identity, model, raw in db.execute('SELECT id, model, vector FROM vectors'):
            vector = json.loads(raw)
            if model != 'Qwen/Qwen3-Embedding-0.6B' or len(vector) != 1024:
                raise ValueError('Unexpected model or dimensions')
            if not all(type(v) in (int, float) and math.isfinite(v) for v in vector):
                raise ValueError('Invalid vector')
            counts[model] = counts.get(model, 0) + 1
    readme = r'''# Qwen 임베딩 전달본

포함: 공개 공고만으로 재구성한 career.db, startup.db, Qwen qwen-vectors.db.
계정/대화 DB(dev.db), .env, API 키, 모델 가중치, 실험용 v2 벡터는 포함하지 않습니다.
public/에는 같은 공고의 JSONL 및 복원용 체크섬이 있습니다.

## 적용 방법
1. 전달받은 소스 코드도 이 전달본을 만든 작업 코드와 맞추세요.
2. API 서버를 종료하고 기존 api/career.db, api/startup.db,
   api/qwen-vectors.db 및 해당 -wal/-shm 파일을 별도 폴더에 백업하세요.
   실행 중인 DB 파일 위에 덮어쓰지 마세요.
3. ZIP의 위 세 DB를 프로젝트 api/ 폴더에 넣으세요.
4. PowerShell에서 프로젝트 api/로 이동한 뒤 의존성과 모델을 설치하세요.

```powershell
.venv/Scripts/python.exe -m pip install -r requirements.txt -r requirements-embeddings-local.txt
$env:HF_HOME = Join-Path (Get-Location) '.model-cache'
$env:HF_HUB_OFFLINE = '0'
$env:TRANSFORMERS_OFFLINE = '0'
.venv/Scripts/python.exe -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('Qwen/Qwen3-Embedding-0.6B', device='cpu')"
```

5. 새 터미널에서 프로젝트 루트의 다음 명령으로 실행하세요.

```powershell
.\scripts\dev-api.ps1 -EmbeddingProvider qwen
```

http://127.0.0.1:8000/ready 가 ready인지 확인하세요.
Qwen 검색에는 Gemini API 키가 필요하지 않습니다. 챗봇 생성 기능은 별도입니다.
공고/청크 생성 코드가 바뀌면 일부 벡터를 다시 생성해야 할 수 있습니다.
모델은 처음 한 번 다운로드하며, 전달받은 문서 임베딩을 다시 생성할 필요는 없습니다.
이 파일을 Git 일반 커밋에 넣지 말고 팀 파일 공유 등으로 전달하세요.
manifest.json의 SHA-256으로 파일 무결성을 확인할 수 있습니다.
'''
    (destination / 'README.md').write_text(readme, encoding='utf-8')
    manifest = {'format': 1, 'createdAt': stamp, 'model': 'Qwen/Qwen3-Embedding-0.6B',
                'dimensions': 1024, 'vectors': counts, 'files': {}}
    for path in sorted(destination.rglob('*')):
        if path.is_file():
            manifest['files'][path.relative_to(destination).as_posix()] = {
                'bytes': path.stat().st_size, 'sha256': sha(path)}
    (destination / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    archive = destination.with_suffix('.zip')
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as out:
        for path in sorted(destination.rglob('*')):
            if path.is_file():
                out.write(path, path.relative_to(destination).as_posix())
    with zipfile.ZipFile(archive) as check:
        if check.testzip() is not None:
            raise ValueError('Archive integrity failed')
    checksum = sha(archive)
    archive.with_suffix('.zip.sha256').write_text(checksum + '  ' + archive.name + '\n', encoding='ascii')
    print(json.dumps({'archive': str(archive), 'bytes': archive.stat().st_size,
                      'vectors': counts, 'sha256': checksum}, ensure_ascii=False))


if __name__ == '__main__':
    main()
