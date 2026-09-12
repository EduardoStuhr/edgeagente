from pathlib import Path
import json
import sqlite3
import zipfile

workspace=Path(r'C:\Users\usuario\Documents\Codex\2026-09-12\coi')
source=workspace/'outputs/edgebet-superagent'
connection=sqlite3.connect(workspace/'work/migration-test.db')
assert connection.execute('select version_num from alembic_version').fetchone()[0]=='0001'
tables={r[0] for r in connection.execute('select name from sqlite_master')}
assert {'fixtures','model_states','teams','odds','opportunities'}.issubset(tables)
connection.close()
lock=json.loads((source/'frontend/package-lock.json').read_text(encoding='utf-8'))
assert lock['packages']['node_modules/next']['version']=='15.5.24'
assert all(tuple(int(n) for n in v['version'].split('.')) >= (8,5,23) for k,v in lock['packages'].items() if k.endswith('/postcss'))
skip={'node_modules','.next','__pycache__','.pytest_cache','.venv','.runtime','.git'}
files=[]
with zipfile.ZipFile(workspace/'outputs/edgebet-superagent.zip','w',zipfile.ZIP_DEFLATED) as archive:
    for p in source.rglob('*'):
        relative=p.relative_to(source)
        if not p.is_file() or any(part in skip for part in relative.parts):
            continue
        if p.name in {'.env','.env.local'} or p.suffix in {'.db','.pyc','.tsbuildinfo','.log'} or '.db-' in p.name:
            continue
        archive.write(p,Path('edgebet-superagent')/relative)
        files.append(str(relative))
print(json.dumps({'archive_files':len(files),'migration':'0001 verified','archive_bytes':(workspace/'outputs/edgebet-superagent.zip').stat().st_size}))
