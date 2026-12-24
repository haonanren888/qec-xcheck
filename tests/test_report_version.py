"""Saved HTML reports should keep the exact version that generated them."""
import xcheck
from xcheck.audit_schedule import render_schedule_html


def test_schedule_engine_version():
    assert f"qec-xcheck v{xcheck.__version__} · " in render_schedule_html({})


def test_schedule_table_has_bounded_keyboard_scroll_area():
    html = render_schedule_html({})
    assert 'class="history-scroll" role="region" aria-label="Fault histories" tabindex="0"><table>' in html
    assert '.history-scroll{max-width:100%;overflow-x:auto}' in html
    assert '</tbody></table></div></div>' in html
