from build_project import put

put('backend/app/services/pipeline.py', '''
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, delete
from app.core.config import settings
from app.core.database import Session
from app.models.fixture import Fixture, ModelState
from app.models.team import Team
from app.models.odd import Odd
from app.models.opportunity import Opportunity
from app.services.ingestion.apifootball_client import APIFootballClient
from app.services.ingestion.oddspapi_client import OddsPapiClient, normalize_quotes
from app.services.ingestion.mapper import match_fixture
from app.services.quantitative.dixon_coles import DixonColes
from app.services.quantitative.devig import devig
from app.services.quantitative.ev_engine import expected_value
from app.services.agent.analyst_agent import analyze

logger = logging.getLogger(__name__)

def utc(dt):
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt

async def sync_fixtures():
    if settings.demo_mode:
        return {'mode':'demo', 'message':'Histórico sintético preservado'}
    now = datetime.now(timezone.utc)
    client = APIFootballClient(settings.api_football_key.get_secret_value())
    count=0
    try:
        async with Session() as session:
            for league in settings.leagues:
                historical=[]
                for season in [now.year-1, now.year]:
                    historical.extend(await client.fixtures(league, season, historical=True))
                rows=[{'home':x['teams']['home']['name'],'away':x['teams']['away']['name'],
                    'home_goals':x['goals']['home'],'away_goals':x['goals']['away'],'date':x['fixture']['date']}
                    for x in historical if x['goals']['home'] is not None and x['goals']['away'] is not None]
                try:
                    model = DixonColes()
                    state = await asyncio.to_thread(model.fit, rows, now)
                    await session.merge(ModelState(league_id=league, parameters=state, trained_at=now))
                except ValueError:
                    logger.warning('Modelo não atualizado para liga %s: histórico insuficiente ou ajuste inválido', league)
                upcoming = await client.fixtures(league, now.year)
                for x in upcoming:
                    for side in ('home','away'):
                        team=x['teams'][side]
                        await session.merge(Team(id=team['id'], name=team['name'], logo=team.get('logo')))
                    referee=x['fixture'].get('referee')
                    recent=[f for f in historical if referee and f['fixture'].get('referee')==referee]
                    await session.merge(Fixture(id=str(x['fixture']['id']), league=x['league']['name'],league_id=league,
                        home=x['teams']['home']['name'],away=x['teams']['away']['name'],
                        kickoff=datetime.fromisoformat(x['fixture']['date']), data={'referee':referee,
                        'home_logo':x['teams']['home'].get('logo'),'away_logo':x['teams']['away'].get('logo'),
                        'referee_history':sorted(recent,key=lambda f:f['fixture']['date'])[-20:]}))
                    count+=1
                await session.commit()
        return {'fixtures':count}
    finally:
        await client.close()

async def scan_odds():
    if settings.demo_mode:
        return {'mode':'demo', 'message':'Nenhuma chamada externa no modo demonstração', 'queued':[]}
    now=datetime.now(timezone.utc)
    client=OddsPapiClient(settings.oddspapi_key.get_secret_value())
    queued=[]
    try:
        catalog=await client.markets()
        async with Session() as session:
            candidates=list((await session.scalars(select(Fixture).where(Fixture.kickoff>now,Fixture.kickoff<now+timedelta(days=2)))).all())
            models={m.league_id:m for m in (await session.scalars(select(ModelState))).all()}
            provider_fixtures=[]
            for day in sorted({utc(f.kickoff).date().isoformat() for f in candidates}):
                provider_fixtures.extend(await client.fixtures(day))
                await asyncio.sleep(2)
            for external in provider_fixtures:
                fixture=match_fixture(external.get('participant1Name',''),external.get('participant2Name',''),datetime.fromisoformat(external['startTime'].replace('Z','+00:00')),candidates)
                if fixture is None or fixture.league_id not in models:
                    continue
                stored=models[fixture.league_id]
                if now-utc(stored.trained_at)>timedelta(days=2):
                    continue
                model=DixonColes()
                model.state=stored.parameters
                try:
                    predicted=model.predict(fixture.home,fixture.away)
                except ValueError:
                    continue
                payload=await client.odds(external['fixtureId'])
                quotes=normalize_quotes(payload,catalog)
                # Invalidate previously approved signals whenever the snapshot is refreshed.
                old=list((await session.scalars(select(Opportunity).where(Opportunity.fixture_id==fixture.id))).all())
                for item in old:
                    item.status='EXPIRADA'
                    item.report=None
                await session.execute(delete(Odd).where(Odd.fixture_id==fixture.id))
                fresh=[q for q in quotes if -5 <= (now-q.updated_at).total_seconds() <= settings.max_quote_age_seconds]
                for q in fresh:
                    session.add(Odd(**{**q.model_dump(), 'fixture_id':fixture.id}))
                for market,selections in [('1X2',['home','draw','away']),('TOTAL_2.5',['over','under'])]:
                    sharp={q.selection:q for q in fresh if q.market==market and q.bookmaker=='pinnacle'}
                    target={q.selection:q for q in fresh if q.market==market and q.bookmaker=='superbet.bet.br'}
                    if set(sharp)!=set(selections):
                        continue
                    timestamps=[q.updated_at for q in sharp.values()]
                    if (max(timestamps)-min(timestamps)).total_seconds()>120:
                        continue
                    try:
                        fair=devig([sharp[s].price for s in selections])
                    except ValueError:
                        continue
                    for index,selection in enumerate(selections):
                        if selection not in target:
                            continue
                        q=target[selection]
                        p=settings.model_weight*predicted[selection]+(1-settings.model_weight)*fair[index]
                        ev=expected_value(p,q.price)
                        if ev+1e-12<settings.min_ev:
                            continue
                        stamp=min([q.updated_at]+timestamps)
                        data={'home':fixture.home,'away':fixture.away,'league':fixture.league,'kickoff':utc(fixture.kickoff).isoformat(),
                            'market':market,'selection':selection,'price':q.price,'sharp_price':sharp[selection].price,
                            'probability':p,'model_probability':predicted[selection],'sharp_probability':fair[index],'fair_odds':1/p,
                            'prediction':predicted,'demo':False,'referee_cards':None,'referee_sample':0,
                            'home_logo':fixture.data.get('home_logo'),'away_logo':fixture.data.get('away_logo'),
                            'context':{'lineup_confirmed':False},'source':'Dixon–Coles + Shin'}
                        oid=f'{fixture.id}-{market}-{selection}'
                        await session.merge(Opportunity(id=oid, fixture_id=fixture.id,ev=ev,updated_at=stamp,data=data,status='PENDENTE',report=None))
                        if ev+1e-12>=settings.agent_ev:
                            queued.append(oid)
                await session.commit()
                await asyncio.sleep(1)
        return {'queued':queued}
    finally:
        await client.close()

async def audit_opportunity(oid):
    async with Session() as session:
        opportunity=await session.get(Opportunity,oid)
        if opportunity is None:
            raise ValueError('Oportunidade não encontrada')
        stamp=opportunity.updated_at
        now=datetime.now(timezone.utc)
        if opportunity.status=='EXPIRADA' or (not opportunity.data.get('demo') and ((now-utc(stamp)).total_seconds()>settings.max_quote_age_seconds or datetime.fromisoformat(opportunity.data['kickoff'])<=now)):
            raise ValueError('Cotação expirada; aguarde nova varredura')
        data=dict(opportunity.data)
        if not settings.demo_mode:
            client=APIFootballClient(settings.api_football_key.get_secret_value())
            try:
                fixture=await session.get(Fixture,opportunity.fixture_id)
                lineups=await client.lineups(opportunity.fixture_id)
                injuries=await client.injuries(opportunity.fixture_id)
                profile=await client.referee_profile(fixture.data.get('referee_history',[]))
                data['context']={'lineup_confirmed':len(lineups)==2 and all(len(x.get('startXI',[]))==11 for x in lineups),
                    'lineups':lineups,'injuries':injuries,'referee':profile,'news':'Feed de notícias não conectado', 'observed_at':now.isoformat()}
                data['referee_cards']=profile['yellow_cards']
                data['referee_sample']=profile['sample_size']
            finally:
                await client.close()
        report=await analyze(data)
        # Optimistic concurrency check: an LLM verdict must match the exact price snapshot.
        await session.refresh(opportunity)
        if opportunity.updated_at!=stamp:
            raise ValueError('Cotação mudou durante a análise; parecer descartado')
        if not settings.demo_mode and (datetime.now(timezone.utc)-utc(stamp)).total_seconds()>settings.max_quote_age_seconds:
            raise ValueError('Cotação expirou durante a análise')
        opportunity.data=data
        opportunity.report=report.model_dump()
        opportunity.status=report.action
        await session.commit()
        return report.model_dump()
''')

put('backend/app/api/v1/endpoints/opportunities.py', '''
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_session
from app.core.config import settings
from app.models.opportunity import Opportunity
from app.services.quantitative.kelly import kelly
from app.services.pipeline import utc

router=APIRouter()

@router.get('/opportunities')
async def opportunities(session: AsyncSession=Depends(get_session), bankroll: float=Query(10000,ge=0,le=1e9), min_ev:float=Query(.03,ge=0,le=1)):
    rows=(await session.scalars(select(Opportunity).where(Opportunity.ev>=max(min_ev,settings.min_ev)-1e-12).order_by(Opportunity.ev.desc()))).all()
    now=datetime.now(timezone.utc)
    result=[]
    for o in rows:
        if bool(o.data.get('demo'))!=settings.demo_mode:
            continue
        age=(now-utc(o.updated_at)).total_seconds()
        expired=o.status=='EXPIRADA' or (not settings.demo_mode and (age>settings.max_quote_age_seconds or datetime.fromisoformat(o.data['kickoff'])<=now))
        result.append({**o.data,'id':o.id,'ev':o.ev,'updated_at':utc(o.updated_at).isoformat(),
            'status':'EXPIRADA' if expired else o.status,'expired':expired,'report':None if expired else o.report,
            'kelly':kelly(o.data['probability'],o.data['price'],0 if expired else bankroll,settings.max_stake_fraction)})
    return {'items':result,'demo_mode':settings.demo_mode,'as_of':now.isoformat(),'min_ev':settings.min_ev}
''')
put('backend/app/api/v1/endpoints/fixtures.py', '''
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_session
from app.models.fixture import Fixture
router=APIRouter()

@router.get('/fixtures')
async def fixtures(session:AsyncSession=Depends(get_session)):
    rows=(await session.scalars(select(Fixture).order_by(Fixture.kickoff))).all()
    return [{'id':f.id,'home':f.home,'away':f.away,'league':f.league,'kickoff':f.kickoff} for f in rows]
''')
put('backend/app/api/v1/endpoints/analytics.py', '''
from fastapi import APIRouter,Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_session
from app.models.fixture import ModelState
from app.core.config import settings
from app.schemas.bet import KellyInput
from app.services.quantitative.kelly import kelly
router=APIRouter()

@router.post('/analytics/kelly')
async def calculate(body:KellyInput):
    return kelly(body.probability,body.odds,body.bankroll,settings.max_stake_fraction)

@router.get('/analytics')
async def analytics(session:AsyncSession=Depends(get_session)):
    models=(await session.scalars(select(ModelState))).all()
    return {'demo_mode':settings.demo_mode,'historical_hit_rate':None,'realized_profit':None,
        'note':'Não há apostas liquidadas nem validação fora da amostra. EV é uma estimativa.',
        'models':[{'league_id':m.league_id,**m.parameters} for m in models],
        'risk':{'kelly_fraction':.25,'max_stake_fraction':settings.max_stake_fraction,'min_ev':settings.min_ev,'agent_ev':settings.agent_ev}}
''')
put('backend/app/api/v1/endpoints/agent.py', '''
from fastapi import APIRouter, HTTPException
from app.core.config import settings
from app.services.pipeline import audit_opportunity
from app.services.ingestion.http_client import ProviderError
router=APIRouter()

@router.get('/agent/status')
async def status():
    return {'demo_mode':settings.demo_mode,'api_football':bool(settings.api_football_key.get_secret_value()),
        'oddspapi':bool(settings.oddspapi_key.get_secret_value()),'llm':bool(settings.openai_api_key.get_secret_value()),
        'execution_enabled':False,'mode':'Demonstração' if settings.demo_mode else 'Análise de mercado',
        'message':'Credenciais configuradas não significam conexão verificada.'}

@router.post('/agent/analyze/{oid}')
async def analyze(oid:str):
    try:
        return await audit_opportunity(oid)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None
    except ProviderError as exc:
        raise HTTPException(503,str(exc)) from None
    except Exception:
        raise HTTPException(503,'Auditoria indisponível; parecer não aprovado') from None

@router.post('/agent/scan')
async def scan():
    if settings.demo_mode:
        return {'mode':'demo','message':'Demonstração atualizada. Nenhum feed real consultado.'}
    try:
        from app.workers.tasks import scan_task
        task=scan_task.delay()
        return {'task_id':task.id,'message':'Varredura enviada para processamento.'}
    except Exception:
        raise HTTPException(503,'Processamento indisponível; verifique Redis e worker') from None
''')
put('backend/app/api/v1/api_router.py', '''
import secrets
from fastapi import APIRouter, Header, HTTPException, Depends
from app.core.config import settings
from app.api.v1.endpoints import opportunities,fixtures,analytics,agent

async def authenticate(authorization:str=Header(default='')):
    if settings.demo_mode:
        return
    token=settings.admin_token.get_secret_value()
    if not token or not secrets.compare_digest(authorization,'Bearer '+token):
        raise HTTPException(401,'Autenticação necessária')

api_router=APIRouter(dependencies=[Depends(authenticate)])
for module in [opportunities,fixtures,analytics,agent]:
    api_router.include_router(module.router)
''')
put('backend/app/main.py', '''
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.core.database import Base,engine,Session
from app.models import fixture,odd,opportunity,team
from app.api.v1.api_router import api_router

@asynccontextmanager
async def lifespan(app):
    if not settings.demo_mode and len(settings.admin_token.get_secret_value())<24:
        raise RuntimeError('Defina ADMIN_TOKEN com pelo menos 24 caracteres no modo real')
    if settings.demo_mode:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        from app.services.demo import seed
        async with Session() as session:
            await seed(session)
    yield
    await engine.dispose()

app=FastAPI(title='EdgeBet SuperAgent',version='1.0.0',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=settings.cors_origins,allow_methods=['GET','POST'],allow_headers=['Authorization','Content-Type'])
app.include_router(api_router,prefix='/api/v1')

@app.get('/health')
async def health():
    return {'status':'ok','demo_mode':settings.demo_mode,'version':'1.0.0'}
''')
put('backend/app/workers/celery_app.py', '''
from celery import Celery
from app.core.config import settings

celery_app=Celery('edgebet',broker=settings.redis_url,backend=settings.redis_url,include=['app.workers.tasks'])
celery_app.conf.update(timezone='UTC',task_serializer='json',result_serializer='json',accept_content=['json'],
    task_time_limit=900,task_soft_time_limit=840,worker_prefetch_multiplier=1,broker_connection_retry_on_startup=True,
    beat_schedule={'sync-six-hours':{'task':'edgebet.sync','schedule':21600},'scan-window':{'task':'edgebet.scan','schedule':180}})
''')
put('backend/app/workers/tasks.py', '''
import asyncio
from datetime import datetime,timezone,timedelta
from sqlalchemy import select
from app.workers.celery_app import celery_app
from app.core.database import Session
from app.core.redis import redis_client
from app.models.fixture import Fixture
from app.services.pipeline import sync_fixtures,scan_odds,audit_opportunity

@celery_app.task(name='edgebet.sync')
def sync_task():
    with redis_client().lock('edgebet:sync',timeout=950,blocking_timeout=1):
        return asyncio.run(sync_fixtures())

async def game_window():
    now=datetime.now(timezone.utc)
    async with Session() as session:
        return await session.scalar(select(Fixture.id).where(Fixture.kickoff>=now,Fixture.kickoff<=now+timedelta(hours=8)).limit(1)) is not None

@celery_app.task(name='edgebet.scan')
def scan_task():
    client=redis_client()
    with client.lock('edgebet:scan',timeout=950,blocking_timeout=1):
        interval=180 if asyncio.run(game_window()) else 900
        if not client.set('edgebet:scan-gate','1',nx=True,ex=interval):
            return {'skipped':'fora da janela de atualização'}
        result=asyncio.run(scan_odds())
        for oid in result.get('queued',[]):
            audit_task.delay(oid)
        return result

@celery_app.task(name='edgebet.audit')
def audit_task(oid):
    with redis_client().lock('edgebet:audit:'+oid,timeout=950,blocking_timeout=1):
        return asyncio.run(audit_opportunity(oid))
''')
put('backend/alembic.ini', '''
[alembic]
script_location = migrations
prepend_sys_path = .
''')
put('backend/migrations/env.py', '''
import asyncio
from alembic import context
from app.core.database import Base,engine
from app.models import fixture,odd,opportunity,team
from app.core.config import settings

def migrate(connection):
    context.configure(connection=connection,target_metadata=Base.metadata,compare_type=True)
    with context.begin_transaction():
        context.run_migrations()

async def online():
    async with engine.connect() as connection:
        await connection.run_sync(migrate)
    await engine.dispose()

if context.is_offline_mode():
    context.configure(url=settings.database_url,target_metadata=Base.metadata,literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(online())
''')
put('backend/migrations/versions/0001_initial.py', '''
from alembic import op
import sqlalchemy as sa

revision='0001'
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('teams',sa.Column('id',sa.Integer(),primary_key=True),sa.Column('name',sa.String(),nullable=False),sa.Column('logo',sa.String()))
    op.create_table('fixtures',sa.Column('id',sa.String(),primary_key=True),sa.Column('league',sa.String(),nullable=False),sa.Column('league_id',sa.Integer(),nullable=False),sa.Column('home',sa.String(),nullable=False),sa.Column('away',sa.String(),nullable=False),sa.Column('kickoff',sa.DateTime(timezone=True),nullable=False),sa.Column('data',sa.JSON(),nullable=False))
    op.create_table('model_states',sa.Column('league_id',sa.Integer(),primary_key=True),sa.Column('parameters',sa.JSON(),nullable=False),sa.Column('trained_at',sa.DateTime(timezone=True),nullable=False))
    op.create_table('odds',sa.Column('id',sa.Integer(),primary_key=True),sa.Column('fixture_id',sa.String(),nullable=False),sa.Column('bookmaker',sa.String(),nullable=False),sa.Column('market',sa.String(),nullable=False),sa.Column('selection',sa.String(),nullable=False),sa.Column('price',sa.Float(),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint('fixture_id','bookmaker','market','selection'))
    op.create_index('ix_odds_fixture_id','odds',['fixture_id'])
    op.create_table('opportunities',sa.Column('id',sa.String(),primary_key=True),sa.Column('fixture_id',sa.String(),nullable=False),sa.Column('ev',sa.Float(),nullable=False),sa.Column('status',sa.String(),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),sa.Column('data',sa.JSON(),nullable=False),sa.Column('report',sa.JSON()))
    op.create_index('ix_opportunities_fixture_id','opportunities',['fixture_id'])

def downgrade():
    for table in ['opportunities','odds','model_states','fixtures','teams']:
        op.drop_table(table)
''')
put('backend/Dockerfile', '''
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home app && chown -R app:app /app
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
''')
put('backend/.dockerignore', '''
.env
*.db
.venv
__pycache__
.pytest_cache
''')
print('Backend written')
