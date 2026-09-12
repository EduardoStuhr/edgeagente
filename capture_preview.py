from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(r'C:\Users\usuario\Documents\Codex\2026-09-12\coi\outputs')
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    desktop=browser.new_page(viewport={'width':1440,'height':1080})
    desktop.goto('http://127.0.0.1:3000',wait_until='networkidle')
    desktop.locator('.opportunity-card').first.wait_for()
    desktop.screenshot(path=str(root/'edgebet-preview.png'),animations='disabled')
    mobile=browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    mobile.goto('http://127.0.0.1:3000',wait_until='networkidle')
    mobile.locator('.opportunity-card').first.wait_for()
    mobile.screenshot(path=str(root/'edgebet-mobile.png'),animations='disabled')
    assert mobile.evaluate('document.documentElement.scrollWidth === window.innerWidth')
    desktop.goto('http://127.0.0.1:3000/screener',wait_until='networkidle')
    desktop.locator('tbody tr').first.wait_for()
    assert desktop.locator('tbody tr').count()==8
    browser.close()
print('Screenshots and direct screener route verified')
