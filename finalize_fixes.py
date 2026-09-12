from pathlib import Path
root=Path(r'C:\Users\usuario\Documents\Codex\2026-09-12\coi\outputs\edgebet-superagent')
p=root/'frontend/src/components/Dashboard.tsx'
p.write_text(p.read_text(encoding='utf-8').replace('</option value="1X2">','</option><option value="1X2">'),encoding='utf-8')
p=root/'backend/app/services/pipeline.py'
s=p.read_text(encoding='utf-8').replace('from sqlalchemy import select, delete','from sqlalchemy import select, delete, update')
s=s.replace("        opportunity.data=data\n        opportunity.report=report.model_dump()\n        opportunity.status=report.action\n        await session.commit()", "        changed=await session.execute(update(Opportunity).where(Opportunity.id==oid, Opportunity.updated_at==stamp, Opportunity.status!='EXPIRADA').values(data=data, report=report.model_dump(), status=report.action))\n        if changed.rowcount != 1:\n            await session.rollback()\n            raise ValueError('Cotação alterada; parecer descartado')\n        await session.commit()")
p.write_text(s,encoding='utf-8')
print('Corrections applied')
