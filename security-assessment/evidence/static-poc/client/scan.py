import re,sys
SAFE=re.compile(r'^\s*(esc|escapeHtml|_esc|_cpEsc|jsArg|safeHref|_e|E|h|_faEsc|_rcEsc|_reEsc|crvEsc|_crvEsc|_idEsc|escAttr|_escAttr|fmtDate|formatElapsed|formatFileSize|Number|Math\.|parseInt|_pct|pct|stChip|_pdCapFirst)\b')
LIKELYNUM=re.compile(r'(\.length|count|Count|total|Total|_pct|pct|\bid\b|\.id\b|Id\b|idx|\bi\b|\bn\b|score|Score|percent|\?\s*[\'"`]|\.toFixed|color|Color|cls|Cls|icon|Icon|width|style|Style|bg|Bg|svg|SVG|html|Html|HTML|rows|Rows|cards|Cards|chips|Chips|badge|Badge|btn|Btn|\.join\(|\.map\()')
for f in sys.argv[1:]:
    for ln,line in enumerate(open(f,encoding='utf8'),1):
        if '<' not in line: continue
        for m in re.finditer(r'\$\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}',line):
            e=m.group(1)
            if SAFE.match(e) or LIKELYNUM.search(e): continue
            print(f"{f}:{ln}: ${{{e.strip()[:90]}}}")
