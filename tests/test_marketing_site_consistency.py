"""Marketing site consistency fixes (tracker 2026-11-25/26): one Resources list in header and footer, a page address that matches its
name, no repeated sitemap entries, home page and Case Studies in the same order, no shrinking page titles."""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "static" / "marketing" / "oracle-ai-site"


def _html(slug):
    return (SITE / slug / "index.html").read_text(encoding="utf-8") if slug else (SITE / "index.html").read_text(encoding="utf-8")


def _menu_labels(html, group_index):
    block = re.search(rf'id="navmenu-{group_index}">(.*?)</div></div>|id="navmenu-{group_index}">(.*?)</div>\s*</div>', html, re.S)
    return re.findall(r'class="nmi-t">([^<]+)<', block.group(0))


def _footer_column(html, title):
    m = re.search(rf'footer-col-title">{title}</div>\s*<div class="footer-links">(.*?)</div>', html, re.S)
    return [re.sub(r"&amp;", "&", t) for t in re.findall(r">([^<]+)</a>", m.group(1))]


def test_resources_dropdown_and_footer_list_the_same_pages():
    html = _html("")
    assert _menu_labels(html, 1) == _footer_column(html, "Resources")
    assert "ROI Analysis" not in _footer_column(html, "Solutions")


def test_fusion_testing_page_is_served_at_its_own_name_and_old_address_redirects():
    assert (SITE / "fusion-testing" / "index.html").exists()
    assert not (SITE / "implementation-testing").exists()
    for slug in ("", "approach", "sitemap"):
        assert "implementation-testing" not in _html(slug)
    from starlette.testclient import TestClient
    import app as portal
    client = TestClient(portal.app)
    assert client.get("/fusion-testing/").status_code == 200
    old = client.get("/implementation-testing/", follow_redirects=False)
    assert old.status_code == 301 and old.headers["location"] == "/fusion-testing/"


def test_sitemap_lists_each_page_once():
    links = re.findall(r'class="inline-link">([^<]+)</a>', _html("sitemap"))
    hrefs = re.findall(r'href="\.\./([^"]*)" class="inline-link"', _html("sitemap"))
    assert len(hrefs) == len(set(hrefs)), hrefs
    assert "26D Release Advisory" in links and links.count("Security") == 1


def test_home_page_lists_case_studies_in_case_studies_order():
    home = [int(n) for n in re.findall(r'case-studies/#case-(\d)', _html(""))]
    firsts = list(dict.fromkeys(home))
    assert firsts == sorted(firsts), firsts


def test_page_titles_keep_one_size():
    js = (SITE / "assets" / "nav.js").read_text(encoding="utf-8")
    assert "el.style.fontSize = size" not in js
