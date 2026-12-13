from streamlit.testing.v1 import AppTest

from dashboard import decision_cards


def _render():
    return AppTest.from_string(
        "from dashboard.decision_cards import render_decision_cards\nrender_decision_cards()"
    ).run()


def test_embeds_published_report_and_offers_original_downloads(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    app = _render()

    assert not app.exception
    assert app.get("iframe")[0].proto.srcdoc == decision_cards._REPORT.read_text(encoding="utf-8")
    buttons = [el.proto for el in app.get("download_button")]
    assert [b.label for b in buttons] == ["原版 HTML", "PDF 合集", "单股文件包"]
    assert all(not b.disabled and b.ignore_rerun for b in buttons)


def test_missing_interactive_report_leaves_available_pdf_download(monkeypatch, tmp_path):
    report = tmp_path / "portfolio-decision-cards.html"
    report.with_suffix(".pdf").touch()
    monkeypatch.setattr(decision_cards, "_REPORT", report)
    app = _render()

    assert not app.exception
    assert app.warning and not app.get("iframe")
    assert {el.proto.label for el in app.get("download_button") if not el.proto.disabled} == {"PDF 合集"}
