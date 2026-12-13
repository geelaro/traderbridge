"""Research tab for the published, offline simulated-holdings decision cards."""

from pathlib import Path

import streamlit as st


_REPORT = (Path(__file__).resolve().parents[1] / "docs" / "decision-cards"
           / "portfolio-decision-cards.html")


def render_decision_cards() -> None:
    st.subheader("持仓决策卡")
    st.caption("周线策略模拟持仓快照，不含 ETF 或实盘账户。行情和财务数据以卡内日期为准，不随侧栏日期更新。")

    with st.container(horizontal=True):
        for suffix, label, mime in (
            (".html", "原版 HTML", "text/html"),
            (".pdf", "PDF 合集", "application/pdf"),
            (".zip", "单股文件包", "application/zip"),
        ):
            path = _REPORT.with_suffix(suffix)
            available = path.is_file()
            st.download_button(
                label, data=path.read_bytes, file_name=path.name, mime=mime,
                icon=":material/download:", on_click="ignore", disabled=not available,
                help=None if available else "本期未提供此文件。",
            )

    try:
        html = _REPORT.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        st.warning("交互版决策卡暂时无法读取。")
        return

    st.iframe(html)
