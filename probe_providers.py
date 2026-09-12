import asyncio,json,sys,ssl
from pathlib import Path
import httpx
ROOT=Path(r'C:\Users\usuario\Documents\Codex\2026-09-12\coi')
config=dict(line.split('=',1) for line in (ROOT/'outputs/edgebet-superagent/backend/.env').read_text().splitlines() if '=' in line)
async def probe(name,url,params=None,headers=None):
    try:
        async with httpx.AsyncClient(timeout=30,verify=ssl.create_default_context()) as client:
            r=await client.get(url,params=params,headers=headers)
            payload=r.json()
            (ROOT/'work'/f'{name}-probe.json').write_text(json.dumps(payload),encoding='utf-8')
            info={'name':name,'http':r.status_code,'shape':list(payload)[:15] if isinstance(payload,dict) else 'list','count':len(payload) if isinstance(payload,list) else payload.get('results')}
            if name=='football-status': info['response']=payload.get('response'); info['errors']=payload.get('errors')
            elif isinstance(payload,dict): info['response']=payload
            result=json.dumps(info,ensure_ascii=False)
            for value in (config['API_FOOTBALL_KEY'],config['ODDSPAPI_KEY']):result=result.replace(value,'[REDACTED]')
            print(result[:5000])
    except Exception as e:
        print(json.dumps({'name':name,'error':type(e).__name__,'message':str(e)}))
async def main():
    await asyncio.gather(probe('odds-account','https://api.oddspapi.io/v4/account',{'apiKey':config['ODDSPAPI_KEY']}),probe('football-status','https://v3.football.api-sports.io/status',headers={'x-apisports-key':config['API_FOOTBALL_KEY']}))
asyncio.run(main())
