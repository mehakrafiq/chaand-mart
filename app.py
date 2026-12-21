"""Chaand Mart Help Desk.  Run with:  uv run streamlit run app.py"""

import streamlit as st
from dotenv import load_dotenv

load_dotenv()  # ANTHROPIC_API_KEY, ADMIN_PASSCODE, optional CHAAND_TODAY / CLAUDE_MODEL

import ui  # noqa: E402  (after load_dotenv so modules see the env)

st.set_page_config(page_title="Chaand Mart Help Desk", page_icon="🌙", layout="wide")
ui.inject_theme()

with st.sidebar:
    st.markdown(f'<div style="display:flex;align-items:center;gap:10px;margin:4px 0 8px">{ui.logo(34)}'
                '<div style="font-family:Cormorant Garamond,serif;font-size:1.35rem;font-weight:700;'
                'color:#E4C566">Chaand Mart</div></div>', unsafe_allow_html=True)

page = st.navigation([
    st.Page("views/customer.py", title="Customer Help Desk", icon=":material/support_agent:", default=True),
    st.Page("views/admin.py", title="Admin Console", icon=":material/admin_panel_settings:"),
])
page.run()
