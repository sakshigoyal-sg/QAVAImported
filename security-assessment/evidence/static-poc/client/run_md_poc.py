import sys, pathlib
from playwright.sync_api import sync_playwright
html = pathlib.Path(sys.argv[1]).read_text()
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.route("**/*", lambda r: r.abort())  # no network at all
    # Same CSP the portal sends for /app (script-src 'self' 'unsafe-inline').
    pg.set_content("<!doctype html><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'self'; script-src 'self' 'unsafe-inline'\"><title>before</title><div class='cp-msg-bubble'>" + html + "</div>")
    attrs = pg.evaluate("""() => [...document.querySelectorAll('a')].map(a => [...a.attributes].map(x => x.name + '=' + x.value))""")
    print("anchor attributes:", attrs)
    pg.hover("a")
    pg.wait_for_timeout(200)
    print("document.title after hover:", pg.title())
    b.close()
