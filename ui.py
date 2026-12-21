"""Shared look & feel: Chaand Mart dark-blue/gold theme, chat bubbles, small widgets.

All customer and model text goes through html.escape before it is put into HTML.
"""

import html
import re
from datetime import datetime

import streamlit as st

GOLD = "#D4AF37"
NAVY = "#0B1F3A"

LOGO_SVG = (
    '<svg viewBox="0 0 64 64" width="{s}" height="{s}" aria-hidden="true">'
    '<defs><linearGradient id="cmg" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#F3DE95"/><stop offset="1" stop-color="#C79A1E"/></linearGradient>'
    '<mask id="cmm"><rect width="64" height="64" fill="#fff"/><circle cx="41" cy="25" r="20" fill="#000"/></mask></defs>'
    '<circle cx="32" cy="32" r="24" fill="url(#cmg)" mask="url(#cmm)"/>'
    '<circle cx="47" cy="15" r="2.2" fill="#F3DE95"/><circle cx="53" cy="26" r="1.4" fill="#F3DE95"/>'
    '</svg>'
)


def logo(size: int = 40) -> str:
    return LOGO_SVG.format(s=size)


CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@600;700&family=Manrope:wght@400;500;600;700&display=swap');

:root {
  --navy-950: #050E1E; --navy-900: #081730; --navy-800: #0B1F3A; --navy-700: #122A4E;
  --navy-600: #1A3A68; --navy-500: #24497F;
  --gold-600: #B8901F; --gold-500: #D4AF37; --gold-400: #E4C566; --gold-200: #F5E7B8;
  --ink: #EEE7D5; --muted: #9DB0CF; --danger: #F08A7E; --ok: #7ED3A6;
}

.stApp {
  background:
    radial-gradient(1200px 500px at 85% -10%, rgba(212,175,55,0.10), transparent 60%),
    radial-gradient(900px 600px at -10% 110%, rgba(36,73,127,0.45), transparent 60%),
    linear-gradient(180deg, var(--navy-900), var(--navy-950));
  font-family: 'Manrope', sans-serif;
}
[data-testid="stHeader"] { background: transparent; }
[data-testid="stSidebar"] {
  background: linear-gradient(180deg, #0A1C38, #06122A);
  border-right: 1px solid rgba(212,175,55,0.18);
}
[data-testid="stBottom"] > div, [data-testid="stBottomBlockContainer"] { background: transparent; }
h1, h2, h3 { font-family: 'Cormorant Garamond', serif !important; letter-spacing: .3px; }

/* ---------- brand header ---------- */
.cm-hero {
  display: flex; align-items: center; gap: 16px; padding: 18px 22px; margin-bottom: 14px;
  border-radius: 18px; border: 1px solid rgba(212,175,55,0.28);
  background: linear-gradient(135deg, rgba(18,42,78,0.95), rgba(8,23,48,0.95));
  box-shadow: 0 10px 30px rgba(0,0,0,0.35), inset 0 1px 0 rgba(245,231,184,0.06);
}
.cm-hero .cm-title { font-family: 'Cormorant Garamond', serif; font-size: 1.9rem; font-weight: 700;
  color: var(--gold-400); line-height: 1.05; }
.cm-hero .cm-sub { color: var(--muted); font-size: .92rem; margin-top: 2px; }
.cm-hero .cm-right { margin-left: auto; text-align: right; }

.cm-pill { display: inline-flex; align-items: center; gap: 6px; padding: 4px 11px; border-radius: 999px;
  font-size: .76rem; font-weight: 600; letter-spacing: .2px; white-space: nowrap; }
.cm-pill-ai { background: rgba(212,175,55,0.14); color: var(--gold-400); border: 1px solid rgba(212,175,55,0.45); }
.cm-pill-live::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--ok);
  box-shadow: 0 0 0 0 rgba(126,211,166,.7); animation: cm-pulse 2s infinite; }
@keyframes cm-pulse { 0% { box-shadow: 0 0 0 0 rgba(126,211,166,.6);} 70% { box-shadow: 0 0 0 8px rgba(126,211,166,0);} 100% { box-shadow: 0 0 0 0 rgba(126,211,166,0);} }

.cm-notice { font-size: .84rem; color: var(--muted); border-left: 3px solid var(--gold-500);
  padding: 8px 12px; background: rgba(212,175,55,0.06); border-radius: 0 10px 10px 0; margin: 4px 0 14px; }
.cm-notice b { color: var(--gold-200); }
.cm-footnote { margin-top: 48px; padding-top: 12px; border-top: 1px solid rgba(212,175,55,0.15);
  font-size: .74rem; color: var(--muted); text-align: center; }

/* ---------- chat ---------- */
.cm-row { display: flex; align-items: flex-end; gap: 10px; margin: 12px 0; animation: cm-in .28s ease-out both; }
.cm-row.cm-user { flex-direction: row-reverse; }
@keyframes cm-in { from { opacity: 0; transform: translateY(6px);} to { opacity: 1; transform: none;} }
.cm-avatar { flex: 0 0 38px; height: 38px; border-radius: 50%; display: grid; place-items: center;
  font-weight: 700; font-size: .9rem; }
.cm-ai .cm-avatar { background: radial-gradient(circle at 30% 30%, #183764, #0A1B36);
  border: 1px solid rgba(212,175,55,0.55); }
.cm-user .cm-avatar { background: linear-gradient(135deg, var(--gold-400), var(--gold-600)); color: var(--navy-800); }
.cm-col { max-width: min(74%, 640px); display: flex; flex-direction: column; }
.cm-user .cm-col { align-items: flex-end; }
.cm-meta { font-size: .72rem; color: var(--muted); margin: 0 6px 4px; display: flex; gap: 6px; align-items: center; }
.cm-tag { font-size: .62rem; font-weight: 800; letter-spacing: .6px; padding: 1px 6px; border-radius: 6px;
  background: var(--gold-500); color: var(--navy-800); }
.cm-bubble { padding: 11px 15px; border-radius: 16px; line-height: 1.55; font-size: .95rem; word-wrap: break-word; }
.cm-bubble p { margin: 0 0 6px; } .cm-bubble p:last-child { margin-bottom: 0; }
.cm-bubble ul, .cm-bubble ol { margin: 4px 0 6px 18px; padding: 0; }
.cm-bubble a { color: var(--gold-400); font-weight: 600; }
.cm-ai .cm-bubble { background: linear-gradient(180deg, #16325C, #112848); color: var(--ink);
  border: 1px solid rgba(212,175,55,0.22); border-bottom-left-radius: 4px; }
.cm-user .cm-bubble { background: linear-gradient(135deg, #E9CB6B, #CFA632); color: #0B1F3A;
  border-bottom-right-radius: 4px; font-weight: 500; }
.cm-bubble.cm-err { background: rgba(240,138,126,0.08); border: 1px dashed rgba(240,138,126,0.6); }
.cm-steps { margin: 6px 6px 0; font-size: .78rem; color: var(--muted); }
.cm-steps summary { cursor: pointer; color: var(--gold-400); list-style: none; }
.cm-steps summary::-webkit-details-marker { display: none; }
.cm-steps summary::before { content: "✦ "; }
.cm-steps ul { margin: 4px 0 0 14px; padding: 0; }
.cm-adminnote { font-size: .74rem; color: var(--danger); margin: 4px 6px 0; font-family: monospace; }
.cm-cursor { display: inline-block; width: 7px; height: 1em; background: var(--gold-400); margin-left: 2px;
  vertical-align: -2px; animation: cm-blink 1s steps(2) infinite; }
@keyframes cm-blink { 50% { opacity: 0; } }
.cm-typing { display: inline-flex; gap: 4px; padding: 4px 2px; }
.cm-typing span { width: 7px; height: 7px; border-radius: 50%; background: var(--gold-400); opacity: .4;
  animation: cm-dot 1.2s infinite ease-in-out; }
.cm-typing span:nth-child(2) { animation-delay: .15s; } .cm-typing span:nth-child(3) { animation-delay: .3s; }
@keyframes cm-dot { 0%, 80%, 100% { opacity: .25; transform: translateY(0);} 40% { opacity: 1; transform: translateY(-4px);} }

/* status widget ("Chaand Assistant is checking...") lines up with the AI column */
[data-testid="stExpander"] details { border-radius: 14px !important; border: 1px solid rgba(212,175,55,0.3) !important;
  background: rgba(18,42,78,0.6); }

/* ---------- admin ---------- */
.cm-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(128px, 1fr)); gap: 12px; margin: 6px 0 16px; }
.cm-kpi { padding: 14px 16px; border-radius: 14px; background: linear-gradient(160deg, #132C52, #0B1F3A);
  border: 1px solid rgba(212,175,55,0.2); position: relative; overflow: hidden; }
.cm-kpi::after { content: ""; position: absolute; inset: 0 0 auto 0; height: 3px;
  background: linear-gradient(90deg, var(--gold-500), transparent); }
.cm-kpi.cm-hot { border-color: rgba(212,175,55,0.7); box-shadow: 0 0 0 1px rgba(212,175,55,0.25), 0 8px 24px rgba(212,175,55,0.08); }
.cm-kpi .v { font-family: 'Manrope', sans-serif; font-variant-numeric: lining-nums tabular-nums; font-size: 1.9rem; font-weight: 700; color: var(--gold-400); line-height: 1; }
.cm-kpi .l { font-size: .78rem; color: var(--muted); margin-top: 6px; }
.cm-badge { display: inline-block; font-size: .64rem; font-weight: 800; letter-spacing: .5px; padding: 2px 7px;
  border-radius: 6px; margin-left: 6px; vertical-align: middle; }
.cm-b-new { background: var(--gold-500); color: var(--navy-800); }
.cm-b-unread { background: rgba(212,175,55,0.18); color: var(--gold-400); border: 1px solid rgba(212,175,55,0.5); }
.cm-b-err { background: rgba(240,138,126,0.15); color: var(--danger); border: 1px solid rgba(240,138,126,0.5); }
.cm-b-ok { background: rgba(126,211,166,0.12); color: var(--ok); border: 1px solid rgba(126,211,166,0.45); }
.cm-b-muted { background: rgba(157,176,207,0.12); color: var(--muted); border: 1px solid rgba(157,176,207,0.35); }
.cm-card { padding: 14px 16px; border-radius: 14px; background: rgba(18,42,78,0.55);
  border: 1px solid rgba(212,175,55,0.18); margin-bottom: 4px; }
.cm-card .t { font-weight: 700; color: var(--ink); } .cm-card .s { font-size: .82rem; color: var(--muted); margin-top: 3px; }
.cm-chathead { padding: 10px 14px; border-radius: 12px; background: rgba(212,175,55,0.07);
  border: 1px solid rgba(212,175,55,0.25); margin-bottom: 6px; font-size: .86rem; color: var(--muted); }
.cm-chathead b { color: var(--gold-200); }

.stButton > button[kind="primary"] { color: #0B1F3A; font-weight: 700; }

@media (max-width: 640px) {
  .cm-col { max-width: 86%; }
  .cm-hero { flex-wrap: wrap; } .cm-hero .cm-right { margin-left: 0; text-align: left; }
}
</style>
"""


def inject_theme() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def hero(title: str, subtitle: str, right_html: str = "") -> None:
    st.markdown(
        f'<div class="cm-hero">{logo(46)}<div><div class="cm-title">{html.escape(title)}</div>'
        f'<div class="cm-sub">{html.escape(subtitle)}</div></div>'
        f'<div class="cm-right">{right_html}</div></div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------- safe mini-markdown

_EMAIL = re.compile(r"([\w.+-]+@[\w-]+\.[\w.]+)")


def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return _EMAIL.sub(r'<a href="mailto:\1">\1</a>', text)


def md_to_html(text: str) -> str:
    """Tiny, escape-first markdown: paragraphs, bullet/numbered lists, bold, italics, emails."""
    out, open_list = [], None
    for raw in (text or "").strip().splitlines():
        line = raw.strip()
        bullet = re.match(r"^[-*•]\s+(.*)", line)
        number = re.match(r"^\d+[.)]\s+(.*)", line)
        if bullet or number:
            tag = "ul" if bullet else "ol"
            if open_list != tag:
                if open_list:
                    out.append(f"</{open_list}>")
                out.append(f"<{tag}>")
                open_list = tag
            out.append(f"<li>{_inline((bullet or number).group(1))}</li>")
            continue
        if open_list:
            out.append(f"</{open_list}>")
            open_list = None
        if line:
            out.append(f"<p>{_inline(line)}</p>")
    if open_list:
        out.append(f"</{open_list}>")
    return "".join(out)


def _clock(ts: str) -> str:
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").strftime("%H:%M")
    except (TypeError, ValueError):
        return ""


def bubble(role: str, text: str, ts: str = "", customer_name: str = "You", steps=None,
           error: bool = False, admin_note: str = "", typing: bool = False, cursor: bool = False,
           admin_view: bool = False) -> str:
    """HTML for one chat row. role = 'assistant' (left) or 'customer' (right)."""
    is_ai = role == "assistant"
    if is_ai:
        avatar = logo(26)
        who = 'Chaand Assistant <span class="cm-tag">AI</span>'
    else:
        initial = html.escape((customer_name.strip()[:1] or "Y").upper())
        avatar = initial
        who = html.escape(customer_name if admin_view else "You")
    meta = f'<div class="cm-meta">{who}<span>·</span><span>{_clock(ts)}</span></div>' if ts or is_ai else ""

    if typing:
        body = '<div class="cm-typing"><span></span><span></span><span></span></div>'
    else:
        body = md_to_html(text) + ('<span class="cm-cursor"></span>' if cursor else "")
    cls = "cm-bubble cm-err" if error else "cm-bubble"

    extra = ""
    if steps:
        items = "".join(f"<li>{html.escape(s)}</li>" for s in steps)
        extra += (f'<details class="cm-steps"><summary>What I checked ({len(steps)})</summary>'
                  f"<ul>{items}</ul></details>")
    if admin_note:
        extra += f'<div class="cm-adminnote">⚠ {html.escape(admin_note)}</div>'

    side = "cm-ai" if is_ai else "cm-user"
    return (f'<div class="cm-row {side}"><div class="cm-avatar">{avatar}</div>'
            f'<div class="cm-col">{meta}<div class="{cls}">{body}</div>{extra}</div></div>')


def kpis(items: list[tuple[str, int | str, bool]]) -> None:
    cards = "".join(
        f'<div class="cm-kpi{" cm-hot" if hot else ""}"><div class="v">{html.escape(str(v))}</div>'
        f'<div class="l">{html.escape(label)}</div></div>'
        for label, v, hot in items
    )
    st.markdown(f'<div class="cm-kpis">{cards}</div>', unsafe_allow_html=True)


def badge(text: str, kind: str) -> str:
    return f'<span class="cm-badge cm-b-{kind}">{html.escape(text)}</span>'
