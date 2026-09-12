from pathlib import Path
import json
from playwright.sync_api import sync_playwright

root=Path(r'C:\Users\usuario\Documents\Codex\2026-09-12\coi')
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1100}, device_scale_factor=1)
    errors=[]
    page.on('pageerror',lambda error: errors.append(str(error)))
    page.goto('http://127.0.0.1:3000',wait_until='networkidle')
    page.locator('.opportunity-card').first.wait_for(timeout=60000)
    assert page.locator('.opportunity-card').count()==8
    page.screenshot(path=str(root/'outputs/edgebet-desktop.png'),full_page=True)
    page.get_by_role('textbox',name='Buscar equipe').fill('Flamengo')
    assert page.locator('.opportunity-card').count()==2
    page.get_by_role('button',name='Limpar busca').click()
    page.get_by_role('button',name='Visualização em tabela').click()
    assert page.locator('tbody tr').count()==8
    page.get_by_role('button',name='EV',exact=True).click()
    page.get_by_role('button',name='Ver tese').first.click()
    page.get_by_role('dialog').wait_for()
    assert page.locator('.matrix-grid>div').count()==25
    assert 'sintético' in page.locator('.thesis').inner_text()
    page.keyboard.press('Escape')
    page.get_by_role('button',name='Gestão de banca',exact=True).click()
    page.get_by_label('Banca de referência',exact=True).fill('20000')
    page.get_by_role('button',name='Aplicar banca').click()
    assert '20.000' in page.locator('.stats-grid').inner_text()
    with page.expect_download() as download:
        page.get_by_role('button',name='Exportar CSV').click()
    assert download.value.suggested_filename=='edgebet-oportunidades.csv'
    page.get_by_role('button',name='Motor quantitativo',exact=True).click()
    assert '420 partidas' in page.locator('.models-page').inner_text()
    page.get_by_role('button',name='Visão geral',exact=True).click()
    page.get_by_role('button',name='Visualização em cartões').click()
    page.get_by_role('textbox',name='Buscar equipe').fill('zzzzzz')
    assert page.get_by_text('Nenhum sinal neste recorte').is_visible()
    page.get_by_role('button',name='Limpar filtros').click()
    page.get_by_role('button',name='Atualizar análise',exact=True).click()
    page.get_by_role('status').wait_for()
    page.set_viewport_size({'width':390,'height':844})
    page.screenshot(path=str(root/'outputs/edgebet-mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.get_by_role('button',name='Abrir menu').click()
    page.get_by_role('button',name='Conexões',exact=True).click()
    page.get_by_role('dialog').wait_for()
    page.keyboard.press('Escape')
    assert not errors, errors
    browser.close()
    print(json.dumps({'desktop':True,'mobile':True,'cards':8,'checks':14,'page_errors':errors}))
