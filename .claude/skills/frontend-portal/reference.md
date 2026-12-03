# frontend-portal: supporting reference

Loaded on demand from SKILL.md.

## Removed Features (do not re-add)

- `page-fundamental` / Nifty 500 Research — removed entirely, was a separate product
- All `/api/fundamental/*` routes — removed from `app.py`
- `.score-pill`, `.badge-sector` CSS — removed from `style.css`

---

## Common Pitfalls

- `escapeHtml()` — always use for user content in innerHTML (XSS prevention)
- `_apiFetch` — never bypass for authenticated routes, even for GET
- `navigateTo()` — don't manipulate `.hidden` class directly, use `navigateTo()` (it also handles the running-job navigation warning)
- Page `init` functions fire every time the page is shown — guard expensive operations with a flag if needed
