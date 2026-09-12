from build_project import put

put('docker-compose.yml', '''
name: edgebet-superagent
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: edgebet
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-local-development-only}
      POSTGRES_DB: edgebet
    volumes: [postgres_data:/var/lib/postgresql/data]
    healthcheck:
      test: [CMD-SHELL, pg_isready -U edgebet]
      interval: 5s
      retries: 15
  redis:
    image: redis:7-alpine
    command: [redis-server, --appendonly, 'yes']
    volumes: [redis_data:/data]
    healthcheck:
      test: [CMD, redis-cli, ping]
      interval: 5s
      retries: 15
  migrate:
    build: ./backend
    env_file: .env
    environment:
      DATABASE_URL: postgresql+asyncpg://edgebet:${POSTGRES_PASSWORD:-local-development-only}@postgres:5432/edgebet
      REDIS_URL: redis://redis:6379/0
    command: [alembic, upgrade, head]
    depends_on:
      postgres: {condition: service_healthy}
  api:
    build: ./backend
    env_file: .env
    environment:
      DATABASE_URL: postgresql+asyncpg://edgebet:${POSTGRES_PASSWORD:-local-development-only}@postgres:5432/edgebet
      REDIS_URL: redis://redis:6379/0
    ports: ['127.0.0.1:8000:8000']
    depends_on:
      migrate: {condition: service_completed_successfully}
      redis: {condition: service_healthy}
    healthcheck:
      test: [CMD, python, -c, "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 10s
      retries: 20
    restart: unless-stopped
  worker:
    build: ./backend
    env_file: .env
    environment:
      DATABASE_URL: postgresql+asyncpg://edgebet:${POSTGRES_PASSWORD:-local-development-only}@postgres:5432/edgebet
      REDIS_URL: redis://redis:6379/0
    command: [celery, -A, app.workers.celery_app.celery_app, worker, --loglevel=INFO, --concurrency=2]
    depends_on:
      api: {condition: service_healthy}
    restart: unless-stopped
  beat:
    build: ./backend
    env_file: .env
    environment:
      DATABASE_URL: postgresql+asyncpg://edgebet:${POSTGRES_PASSWORD:-local-development-only}@postgres:5432/edgebet
      REDIS_URL: redis://redis:6379/0
    command: [celery, -A, app.workers.celery_app.celery_app, beat, --loglevel=INFO, --schedule=/tmp/celerybeat-schedule]
    depends_on:
      api: {condition: service_healthy}
    restart: unless-stopped
  frontend:
    build: ./frontend
    ports: ['127.0.0.1:3000:3000']
    depends_on:
      api: {condition: service_healthy}
    restart: unless-stopped
volumes:
  postgres_data:
  redis_data:
''')
put('.env.example', '''
DEMO_MODE=true
POSTGRES_PASSWORD=local-development-only
API_FOOTBALL_KEY=
ODDSPAPI_KEY=
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o
ADMIN_TOKEN=
LEAGUES=[71,72,13,11]
MIN_EV=0.03
AGENT_EV=0.04
MODEL_WEIGHT=0.5
MAX_STAKE_FRACTION=0.02
MAX_QUOTE_AGE_SECONDS=300
''')
put('backend/.env.example', '''
DEMO_MODE=true
DATABASE_URL=sqlite+aiosqlite:///./edgebet.db
REDIS_URL=redis://localhost:6379/0
API_FOOTBALL_KEY=
ODDSPAPI_KEY=
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o
ADMIN_TOKEN=
''')
put('.gitignore', '''
.env
**/.env
**/.env.local
**/.venv/
**/__pycache__/
**/.pytest_cache/
**/*.db
**/*.db-*
**/node_modules/
**/.next/
**/*.tsbuildinfo
*.log
''')
put('INICIAR.ps1', '''
$ErrorActionPreference = 'Stop'
$edgeRoot = $PSScriptRoot
Set-Location -LiteralPath $edgeRoot
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host 'Docker Desktop não está instalado. Consulte README.md para a execução local com Python e Node.'
    exit 1
}
if (-not (Test-Path -LiteralPath (Join-Path $edgeRoot '.env'))) {
    Copy-Item -LiteralPath (Join-Path $edgeRoot '.env.example') -Destination (Join-Path $edgeRoot '.env')
}
docker compose up --build -d
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host 'EdgeBet iniciando em http://localhost:3000. A primeira compilação pode levar alguns minutos.'
''')
put('README.md', '''
# EdgeBet SuperAgent

Plataforma local de análise quantitativa de futebol com painel em português, API FastAPI, modelo Dixon–Coles, Shin, Kelly fracionário e auditoria contextual estruturada.

## Abrir a aplicação

Com Docker Desktop instalado, execute `INICIAR.ps1`, ou:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
```

Painel: http://localhost:3000 · Documentação da API: http://localhost:8000/docs

O modo padrão é demonstração. Jogos, cotações e estatísticas são sintéticos e identificados na interface. Não existe execução automática de apostas, envio de mensagens externas ou lucro realizado registrado.

## Execução local sem Docker

Python 3.11+ e Node 20+ são necessários. No diretório `backend`:

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Em outro terminal, no diretório `frontend`:

```powershell
npm ci
npm run dev
```

A demonstração usa SQLite persistente e dispensa Redis. PostgreSQL, Redis, worker e agendador estão integrados no Docker Compose. Celery deve ser executado em Linux/containers, pois Windows não é uma plataforma oficialmente suportada por Celery.

## Usar provedores reais

1. Preencha `API_FOOTBALL_KEY`, `ODDSPAPI_KEY` e `OPENAI_API_KEY` no `.env` da raiz para Docker, ou do backend para execução local. Não insira chaves dos provedores no navegador.
2. Defina `ADMIN_TOKEN` aleatório de pelo menos 24 caracteres. No painel, abra **Conexões** e informe esse token; ele fica apenas em memória.
3. Confirme que os planos contratados incluem as ligas, a Superbet Brasil, Pinnacle e dados contextuais necessários. Configuração de chave não equivale a uma conexão validada.
4. Use um banco separado para o ambiente real. Defina `DEMO_MODE=false`, execute as migrações e inicie os serviços.
5. Inicie a carga histórica: `docker compose exec worker celery -A app.workers.celery_app.celery_app call edgebet.sync`. A varredura subsequente usa os jogos sincronizados.

Os clientes foram implementados conforme a documentação pública; requisições autenticadas não foram verificadas sem credenciais. O feed de notícias e o clima não estão conectados. O agente recebe escalações, lesões e perfil de cartões calculado sobre eventos disponíveis. Falta de escalação mantém o parecer pendente. Saída `EXECUTAR` significa parecer analítico, sem envio de aposta.

## Interface

- Visão geral com sinais, banca ajustável, EV médio e estado das fontes.
- Cartões e tabela ordenável; busca de equipes e filtros de liga, mercado e EV.
- Exportação CSV dos sinais filtrados, com marcação de dados simulados.
- Detalhes com composição da probabilidade, mapa de placares e tese contextual.
- Banca salva somente neste navegador; sugestões recalculadas sem arredondamento para cima.
- Página do modelo com parâmetros, tamanho da amostra e data da calibração.
- Estados de carregamento, erro, vazio, autenticação, cotação expirada e auditoria pendente.

## Matemática e decisões de engenharia

O modelo usa `lambda = exp(ataque_casa + defesa_fora + mando)` e `mu = exp(ataque_fora + defesa_casa)`. A parametrização logarítmica usa soma dos ataques **zero** para identificabilidade. O documento original alterna soma e média iguais a 1; foi usada a restrição coerente com a parametrização aditiva.

As quatro correções tau são aplicadas, com restrições de positividade para todas as combinações de equipes. Com as fórmulas do documento, rho negativo aumenta 0–0 e 1–1; a afirmação de que rho positivo faz isso estava invertida. Tau vale 1 para todos os outros placares, inclusive 0–2 e 2–1.

Máxima verossimilhança ponderada por `exp(-0.0065 × dias)`, regularização leve e erro explícito de convergência. O parâmetro de decaimento é configurável na classe; não se presume que seja ótimo para toda liga. O suporte da distribuição é adaptativo para controlar a cauda; o painel mostra o recorte 0–10 gols e o mapa 0–4.

Shin usa `penaltyblog.implied.calculate_implied`. O método multiplicativo está disponível separadamente. Mercados sharp incompletos, inválidos, com underround ou sem convergência são descartados. Não há fallback silencioso de Shin para outra metodologia.

O consenso usa peso de 50% no modelo e 50% em Shin, configurável por `MODEL_WEIGHT`. EV mínimo é 3%; auditoria automática a partir de 4%. Esses limiares resolvem as três regras conflitantes do documento. Nenhum peso, EV ou confiança do LLM equivale a probabilidade comprovada.

Kelly = `max(0, 0.25 × (p × odd - 1) / (odd - 1))`, limitado a 2% da banca por sinal. O limite pode ser configurado. Kelly não elimina variância ou risco de ruína, e as sugestões não são uma alocação conjunta otimizada para apostas correlacionadas.

## Coleta e consistência

- OddsPapi v4: consulta `/markets` para descobrir os mercados e seleções, em vez de assumir o ID 102 como total de gols. `/odds` usa `bookmakers=superbet.bet.br,pinnacle`, odds decimais e valida estados ativos.
- API-Football: `/fixtures`, `/fixtures/lineups`, `/fixtures/players`, `/injuries`, `/fixtures/events`. Não foi criado um endpoint fictício `/referees`; o perfil é calculado usando cartões de jogos anteriores do árbitro.
- Correspondência de ambas as equipes com RapidFuzz ≥85, diferença de horário ≤30 minutos e rejeição de candidatos ambíguos. Nomes que não atingem o limiar precisam de curadoria antes de produzir sinais.
- Preços sem timestamp ou fora da janela de 300 segundos são descartados. O timestamp `changedAt` é usado conservadoramente: uma odd inalterada por mais tempo pode ser excluída mesmo após uma consulta recente. Confirmar a semântica de frescor com o provedor antes de ampliar essa janela.
- Persistência idempotente por jogo/mercado/seleção. Nova coleta invalida pareceres anteriores; uma análise só vale para a cotação que recebeu.
- Sincronização e treinamento a cada 6 horas. O agendador verifica a janela a cada 3 minutos e coleta em intervalos de 3 minutos quando há jogo nas próximas 8 horas, ou 15 minutos fora desse período. Locks Redis impedem sobreposição.
- Timeouts e tentativas limitadas em falhas transitórias; quota esgotada interrompe chamadas. Mensagens de erro não expõem URLs autenticadas.

## Validação

```powershell
# dentro de backend
python -m pytest tests -q
# dentro de frontend
npm run build
```

Os testes cobrem propriedades das probabilidades, decaimento e corte temporal, Shin, EV, Kelly, normalização, ambiguidade de partidas, API, persistência e parecer pendente na demonstração. Consulte `VALIDACAO.md` para os resultados desta entrega.

## Limites da entrega

É uma base funcional local, não uma estratégia validada de investimento. Não há registro de apostas, liquidação, backtest de rentabilidade, CLV, calibração fora da amostra, feed de notícias, player-props preditivos nem WebSocket ativo. A coleta implementada usa REST periódico. Antes de usar sinais reais, valide cobertura, mapeamentos e modelos em amostras posteriores ao treinamento.

Notificações externas não estão ativadas nem são enviadas. O documento menciona mensageria, mas destinatários e autorização de envio não foram fornecidos. Não existe integração com a conta do usuário na Superbet.

## Referências consultadas

- https://oddspapi.io/en/docs/get-markets
- https://oddspapi.io/en/docs/get-odds
- https://oddspapi.io/en/docs/get-fixtures
- https://www.api-football.com/news/post/how-to-get-started-with-api-football-the-complete-beginners-guide
- https://penaltyblog.readthedocs.io/en/latest/implied/implied.html
''')
put('backend/tests/test_quantitative.py', '''
from datetime import datetime,timezone,timedelta
import numpy as np
import pytest
from app.services.quantitative.dixon_coles import DixonColes,tau
from app.services.quantitative.ev_engine import expected_value,qualifies
from app.services.quantitative.kelly import kelly
from app.services.quantitative.devig import devig
from app.services.demo import history

@pytest.mark.parametrize('lam,mu,rho',[(1.5,1.2,-.1),(.1,.1,0),(4,3,-.1),(8,7,0)])
def test_probability_partition(lam,mu,rho):
    p=DixonColes.from_rates(lam,mu,rho)
    assert p['home']+p['draw']+p['away']==pytest.approx(1,abs=1e-10)
    assert p['over']+p['under']==pytest.approx(1,abs=1e-10)
    assert np.array(p['matrix']).min()>=0
    assert p['tail_mass']<1e-8

def test_negative_rho_increases_draws():
    assert DixonColes.from_rates(1.5,1.2,-.1)['draw']>DixonColes.from_rates(1.5,1.2,0)['draw']
    assert tau(0,2,1.5,1.2,-.1)==1
    assert tau(2,1,1.5,1.2,-.1)==1

def test_invalid_correlation_rejected():
    with pytest.raises(ValueError): DixonColes.from_rates(5,5,.2)

def test_fit_and_no_future_leakage():
    rows=history()
    cutoff=datetime.now(timezone.utc)
    model=DixonColes()
    state=model.fit(rows+[{'home':'Future Team','away':'Other','home_goals':99,'away_goals':0,'date':(cutoff+timedelta(days=1)).isoformat()}],cutoff)
    assert state['sample_size']==420
    assert 'Future Team' not in state['teams']
    assert sum(state['attack'])==pytest.approx(0,abs=1e-12)
    assert 0<model.predict('Flamengo','Palmeiras')['home']<1

def test_ev_boundary():
    assert expected_value(.55,2)==pytest.approx(.1)
    assert qualifies(.515,2)
    assert not qualifies(.5149,2)

def test_kelly():
    assert kelly(.6,2,10000)['stake']==200
    assert kelly(.6,2,10000)['capped']
    assert kelly(.53,2,10000)['fraction']==pytest.approx(.015)
    assert kelly(.4,2,10000)['stake']==0
    assert kelly(.53,2,0)['stake']==0

@pytest.mark.parametrize('p,odd,bank',[(1.1,2,100),(.5,1,100),(.5,2,-1),(float('nan'),2,1)])
def test_invalid_kelly(p,odd,bank):
    with pytest.raises(ValueError): kelly(p,odd,bank)

def test_shin_reference_and_multiplicative():
    assert devig([2.7,2.3,4.4])==pytest.approx([.35934391959159,.42324384818283,.21741223222459],abs=1e-8)
    assert sum(devig([1.9,1.9]))==pytest.approx(1)
    assert devig([2,2],'multiplicative')==[.5,.5]
    with pytest.raises(ValueError):devig([3,3])
''')
put('backend/tests/test_ingestion.py', '''
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
from app.services.ingestion.oddspapi_client import normalize_quotes
from app.services.ingestion.mapper import match_fixture

CATALOG=[{'marketId':101,'sportId':10,'period':'fulltime','marketType':'1x2','outcomes':[{'outcomeId':101,'outcomeName':'1'},{'outcomeId':102,'outcomeName':'X'},{'outcomeId':103,'outcomeName':'2'}]},
{'marketId':999,'sportId':10,'period':'fulltime','marketType':'totals','marketName':'Over Under Full Time','handicap':2.5,'outcomes':[{'outcomeId':900,'outcomeName':'Over'},{'outcomeId':901,'outcomeName':'Under'}]}]

def payload():
    return {'fixtureId':'external-1','bookmakerOdds':{'superbet.bet.br':{'bookmakerIsActive':True,'markets':{'101':{'outcomes':{'101':{'players':{'0':{'active':True,'price':2.1,'changedAt':'2026-09-12T12:00:00Z'}}}}},'999':{'outcomes':{'900':{'players':{'0':{'active':True,'price':1.95,'changedAt':'2026-09-12T12:00:00Z'}}}}}}}}}

def test_nested_payload_and_catalog_line():
    quotes=normalize_quotes(payload(),CATALOG)
    assert len(quotes)==2
    assert quotes[0].selection=='home'
    assert quotes[1].market=='TOTAL_2.5'
    assert quotes[1].selection=='over'

def test_suspended_and_missing_timestamp_excluded():
    p=payload();p['bookmakerOdds']['superbet.bet.br']['suspended']=True
    assert normalize_quotes(p,CATALOG)==[]
    p=payload();del p['bookmakerOdds']['superbet.bet.br']['markets']['101']['outcomes']['101']['players']['0']['changedAt']
    assert len(normalize_quotes(p,CATALOG))==1

def test_match_requires_both_teams_time_and_unique_candidate():
    now=datetime.now(timezone.utc)
    f=SimpleNamespace(home='São Paulo',away='Bahia',kickoff=now)
    assert match_fixture('Sao Paulo','Bahia',now,[f]) is f
    assert match_fixture('Sao Paulo','Bahia',now,[f,f]) is None
    assert match_fixture('Sao Paulo','Bahia',now+timedelta(hours=5),[f]) is None
    assert match_fixture('Bahia','Sao Paulo',now,[f]) is None
''')
put('backend/tests/test_api.py', '''
import os
import tempfile
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

@pytest.fixture(scope='module')
def client():
    import app.core.database as database
    from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
    from app.main import app
    import app.main as main
    import app.services.pipeline as pipeline
    with tempfile.TemporaryDirectory() as directory:
        engine=create_async_engine('sqlite+aiosqlite:///'+str(Path(directory)/'test.db'))
        factory=async_sessionmaker(engine,expire_on_commit=False)
        old_engine,old_session=main.engine,main.Session
        old_pipeline=pipeline.Session
        main.engine,main.Session=engine,factory
        pipeline.Session=factory
        async def session_override():
            async with factory() as session:yield session
        app.dependency_overrides[database.get_session]=session_override
        with TestClient(app) as test_client:yield test_client
        app.dependency_overrides.clear()
        main.engine,main.Session=old_engine,old_session
        pipeline.Session=old_pipeline

def test_demo_end_to_end(client):
    assert client.get('/health').status_code==200
    feed=client.get('/api/v1/opportunities').json()
    assert feed['demo_mode']
    assert len(feed['items'])==8
    item=feed['items'][0]
    assert item['ev']==pytest.approx(item['price']*item['probability']-1)
    assert item['demo'] and not item['report']['approved']
    result=client.post('/api/v1/agent/analyze/'+item['id'])
    assert result.status_code==200
    assert result.json()['action']=='AGUARDAR_LINEUP'
    assert not client.get('/api/v1/agent/status').json()['execution_enabled']

def test_bankroll_scales_and_input_is_validated(client):
    first=client.get('/api/v1/opportunities?bankroll=10000').json()['items'][0]
    second=client.get('/api/v1/opportunities?bankroll=20000').json()['items'][0]
    assert second['kelly']['stake']==pytest.approx(2*first['kelly']['stake'],abs=.02)
    assert client.post('/api/v1/analytics/kelly',json={'probability':.5,'odds':1,'bankroll':100}).status_code==422
    assert client.get('/api/v1/opportunities?bankroll=-1').status_code==422

def test_missing_audit_and_no_fabricated_profit(client):
    assert client.post('/api/v1/agent/analyze/missing').status_code==409
    assert client.get('/api/v1/analytics').json()['historical_hit_rate'] is None
    assert len(client.get('/api/v1/fixtures').json())==8

def test_live_auth_fail_closed(client):
    from app.core.config import settings
    from pydantic import SecretStr
    original_mode,original_token=settings.demo_mode,settings.admin_token
    try:
        settings.demo_mode=False
        settings.admin_token=SecretStr('a'*32)
        assert client.get('/api/v1/opportunities').status_code==401
        assert client.get('/api/v1/opportunities',headers={'Authorization':'Bearer '+'a'*32}).json()['items']==[]
    finally:
        settings.demo_mode,settings.admin_token=original_mode,original_token
''')
print('Delivery and tests written')
