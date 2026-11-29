"""
High-Contrast SaaS Theme CSS (Light & Dark Mode) for Streamlit.

Explicitly overrides Streamlit CSS variables, widget backgrounds, input borders,
chat containers, sidebar items, expanders, tabs, and typography so text is
always crisp and legible regardless of OS/browser color-scheme settings.
"""

from __future__ import annotations


def get_theme_css(dark_mode: bool = False) -> str:
    """Return high-contrast Light Mode CSS, plus Dark Mode overrides when dark_mode=True."""
    if dark_mode:
        bg = "#0B1120"
        surface = "#111827"
        card_bg = "#1E293B"
        card_alt = "#172033"
        border = "#334155"
        text = "#F8FAFC"
        text_secondary = "#CBD5E1"
        muted = "#94A3B8"
        accent = "#3B82F6"
        accent_hover = "#2563EB"
        accent_text = "#FFFFFF"
        input_bg = "#0F172A"
        demo_bg = "#451A03"
        demo_fg = "#FDE68A"
        demo_border = "#92400E"
        user_bg = "#064E3B"
        user_fg = "#A7F3D0"
        user_border = "#047857"
        code_bg = "#0F172A"
    else:
        bg = "#F1F5F9"
        surface = "#FFFFFF"
        card_bg = "#FFFFFF"
        card_alt = "#F8FAFC"
        border = "#CBD5E1"
        text = "#0F172A"
        text_secondary = "#334155"
        muted = "#475569"
        accent = "#1D4ED8"
        accent_hover = "#1E40AF"
        accent_text = "#FFFFFF"
        input_bg = "#FFFFFF"
        demo_bg = "#FEF3C7"
        demo_fg = "#78350F"
        demo_border = "#F59E0B"
        user_bg = "#DCFCE7"
        user_fg = "#14532D"
        user_border = "#22C55E"
        code_bg = "#F8FAFC"

    base_css = f"""
    <style>
    :root {{
        --background-color: {bg};
        --secondary-background-color: {surface};
        --text-color: {text};
        --primary-color: {accent};
    }}

    /* App canvas & top header */
    html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
        background-color: {bg} !important;
        color: {text} !important;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    }}
    [data-testid="stHeader"] {{
        background-color: {bg} !important;
        border-bottom: 1px solid {border};
    }}
    [data-testid="stHeader"] * {{
        color: {text} !important;
    }}
    [data-testid="stBottom"], [data-testid="stBottom"] > div {{
        background-color: {bg} !important;
        border-top: 1px solid {border};
    }}

    /* Main content container breathing room */
    .block-container {{
        padding-top: 1.15rem !important;
        padding-bottom: 1.85rem !important;
        max-width: 1200px;
    }}

    /* Global typography high contrast */
    h1, h2, h3, h4, h5, h6 {{
        color: {text} !important;
        font-weight: 700 !important;
        letter-spacing: -0.015em;
    }}
    h1 {{
        font-size: 1.7rem !important;
        margin-top: 0 !important;
        margin-bottom: 0.3rem !important;
    }}
    h2 {{
        font-size: 1.35rem !important;
        margin-top: 1.1rem !important;
    }}
    h3 {{
        font-size: 1.12rem !important;
    }}
    p, li, td, th, label,
    [data-testid="stMarkdownContainer"],
    [data-testid="stMarkdownContainer"] p,
    [data-testid="stMarkdownContainer"] li,
    [data-testid="stText"] {{
        color: {text} !important;
        font-size: 0.97rem !important;
        line-height: 1.6 !important;
    }}
    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, small {{
        color: {muted} !important;
        font-size: 0.86rem !important;
        line-height: 1.45 !important;
    }}

    /* Sidebar styling */
    section[data-testid="stSidebar"] {{
        background-color: {surface} !important;
        border-right: 1px solid {border} !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {{
        padding-top: 1.1rem !important;
    }}
    section[data-testid="stSidebar"] * {{
        color: {text} !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {{
        color: {muted} !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"],
    section[data-testid="stSidebar"] [data-testid="stBaseButton-primary"] {{
        justify-content: flex-start !important;
        text-align: left !important;
        padding: 0.46rem 0.85rem !important;
        border-radius: 8px !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stBaseButton-primary"],
    section[data-testid="stSidebar"] [data-testid="stBaseButton-primary"] * {{
        background-color: {accent} !important;
        border-color: {accent} !important;
        color: {accent_text} !important;
    }}
    section[data-testid="stSidebar"] [data-testid="stBaseButton-primary"]:hover,
    section[data-testid="stSidebar"] [data-testid="stBaseButton-primary"]:hover * {{
        background-color: {accent_hover} !important;
        border-color: {accent_hover} !important;
        color: {accent_text} !important;
    }}

    /* SaaS Cards */
    .saas-card {{
        background-color: {card_bg};
        border: 1px solid {border};
        border-radius: 12px;
        padding: 0.85rem 1.05rem;
        margin-bottom: 0.65rem;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
        color: {text};
    }}
    .saas-card h4 {{
        margin: 0 0 0.4rem 0;
        font-size: 1rem !important;
        font-weight: 700 !important;
        color: {text} !important;
    }}
    .saas-card p {{
        margin: 0;
        color: {text_secondary} !important;
        font-size: 0.93rem !important;
        line-height: 1.55 !important;
    }}
    .saas-muted {{
        color: {muted} !important;
        font-size: 0.87rem !important;
        line-height: 1.45 !important;
    }}
    .kpi-value {{
        font-size: 1.5rem;
        font-weight: 700;
        color: {text} !important;
        line-height: 1.25;
        margin: 0.3rem 0;
        word-break: break-word;
    }}
    .kpi-label {{
        font-size: 0.76rem;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: {muted} !important;
        font-weight: 700;
    }}

    /* Badges */
    .badge-demo, .badge-user, .badge-accent {{
        display: inline-block;
        padding: 0.2rem 0.6rem;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 700;
        letter-spacing: 0.03em;
    }}
    .badge-demo {{
        background-color: {demo_bg};
        color: {demo_fg} !important;
        border: 1px solid {demo_border};
    }}
    .badge-user {{
        background-color: {user_bg};
        color: {user_fg} !important;
        border: 1px solid {user_border};
    }}
    .badge-accent {{
        background-color: {accent}1F;
        color: {accent} !important;
        border: 1px solid {accent}44;
    }}

    /* Inputs, Textareas, Selectboxes, Chat Input */
    input, textarea,
    [data-baseweb="input"] > div,
    [data-baseweb="textarea"] > div,
    [data-baseweb="select"] > div,
    [data-testid="stNumberInput"] input {{
        background-color: {input_bg} !important;
        color: {text} !important;
        border-color: {border} !important;
        border-radius: 8px !important;
    }}
    input::placeholder, textarea::placeholder {{
        color: {muted} !important;
        opacity: 1 !important;
    }}
    [data-baseweb="select"] span,
    [data-baseweb="select"] div,
    [data-baseweb="popover"] *,
    ul[role="listbox"] li {{
        color: {text} !important;
        background-color: {input_bg} !important;
    }}
    ul[role="listbox"] li:hover {{
        background-color: {card_alt} !important;
    }}
    [data-testid="stChatInput"] {{
        background-color: {surface} !important;
        border: 1px solid {border} !important;
        border-radius: 12px !important;
    }}
    [data-testid="stChatInput"] textarea {{
        color: {text} !important;
        background-color: {surface} !important;
    }}

    /* File Uploader */
    [data-testid="stFileUploaderDropzone"] {{
        background-color: {card_bg} !important;
        border: 1.5px dashed {border} !important;
        border-radius: 10px !important;
        color: {text} !important;
    }}
    [data-testid="stFileUploaderDropzone"] * {{
        color: {text} !important;
    }}

    /* Buttons */
    [data-testid="stBaseButton-secondary"],
    [data-testid="stDownloadButton"] button,
    [data-testid="stFormSubmitButton"] button {{
        background-color: {surface} !important;
        color: {text} !important;
        border: 1px solid {border} !important;
        border-radius: 8px !important;
        font-weight: 600 !important;
        font-size: 0.9rem !important;
        padding: 0.45rem 0.9rem !important;
    }}
    [data-testid="stBaseButton-secondary"]:hover,
    [data-testid="stDownloadButton"] button:hover {{
        border-color: {accent} !important;
        color: {accent} !important;
        background-color: {card_alt} !important;
    }}
    [data-testid="stBaseButton-primary"] {{
        background-color: {accent} !important;
        color: {accent_text} !important;
        border: 1px solid {accent} !important;
        border-radius: 8px !important;
        font-weight: 600 !important;
    }}
    [data-testid="stBaseButton-primary"]:hover {{
        background-color: {accent_hover} !important;
    }}
    [data-testid="stBaseButton-primary"] * {{
        color: {accent_text} !important;
    }}

    /* Chat messages */
    [data-testid="stChatMessage"] {{
        background-color: {card_bg} !important;
        border: 1px solid {border} !important;
        border-radius: 12px !important;
        padding: 1rem 1.15rem !important;
        margin-bottom: 0.85rem !important;
    }}

    /* Expanders & Tabs */
    div[data-testid="stExpander"] {{
        background-color: {card_bg} !important;
        border: 1px solid {border} !important;
        border-radius: 10px !important;
        margin-top: 0.5rem;
    }}
    div[data-testid="stExpander"] summary,
    div[data-testid="stExpander"] summary p {{
        color: {text} !important;
        font-weight: 600 !important;
    }}
    [data-baseweb="tab-list"] {{
        border-bottom: 1px solid {border} !important;
        gap: 0.4rem;
    }}
    [data-baseweb="tab"] {{
        color: {muted} !important;
        font-weight: 600 !important;
        padding: 0.5rem 0.9rem !important;
    }}
    [data-baseweb="tab"][aria-selected="true"] {{
        color: {accent} !important;
    }}

    /* Code blocks & inline code */
    code {{
        background-color: {code_bg} !important;
        color: {text} !important;
        border: 1px solid {border};
        border-radius: 5px;
        padding: 0.1rem 0.35rem;
        font-size: 0.88em !important;
    }}
    pre, [data-testid="stCode"] {{
        background-color: {code_bg} !important;
        border: 1px solid {border} !important;
        border-radius: 8px !important;
    }}
    pre code {{
        border: none !important;
        padding: 0 !important;
    }}

    /* Alerts */
    [data-testid="stAlert"] {{
        border-radius: 10px !important;
    }}
    [data-testid="stAlert"] p {{
        color: {text} !important;
    }}
    </style>
    """
    if not dark_mode:
        return base_css

    # Additional overrides solely for Dark Mode so native light-theme Streamlit widgets stay legible.
    dark_fixes = """
    <style>
    /* Alerts (st.info / st.warning / st.success / st.error) */
    [data-testid="stAlert"],
    [data-testid="stAlert"] > div,
    div[data-testid="stNotification"] {
        background-color: #1E293B !important;
        border: 1px solid #475569 !important;
        color: #F8FAFC !important;
    }
    [data-testid="stAlert"] *,
    div[data-testid="stNotification"] * {
        color: #F8FAFC !important;
    }

    /* Code blocks & Pygments syntax tokens inside st.code */
    [data-testid="stCode"],
    [data-testid="stCode"] > div,
    [data-testid="stCode"] pre,
    [data-testid="stCode"] code {
        background-color: #0F172A !important;
        color: #E2E8F0 !important;
    }
    [data-testid="stCode"] span {
        color: #E2E8F0 !important;
    }
    [data-testid="stCode"] span.k,
    [data-testid="stCode"] span.kd,
    [data-testid="stCode"] span.kn,
    [data-testid="stCode"] span.ow {
        color: #93C5FD !important;
    }
    [data-testid="stCode"] span.s,
    [data-testid="stCode"] span.s1,
    [data-testid="stCode"] span.s2 {
        color: #86EFAC !important;
    }
    [data-testid="stCode"] span.mi,
    [data-testid="stCode"] span.mf,
    [data-testid="stCode"] span.mh {
        color: #FCD34D !important;
    }
    [data-testid="stCode"] span.c,
    [data-testid="stCode"] span.c1,
    [data-testid="stCode"] span.cm {
        color: #94A3B8 !important;
    }

    /* JSON viewer (st.json) */
    [data-testid="stJson"],
    [data-testid="stJson"] > div {
        background-color: #0F172A !important;
        border: 1px solid #334155 !important;
        border-radius: 8px !important;
        padding: 0.6rem !important;
        color: #E2E8F0 !important;
    }
    [data-testid="stJson"] span,
    [data-testid="stJson"] div {
        color: #E2E8F0 !important;
    }

    /* Dividers */
    hr {
        border-color: #334155 !important;
    }

    /* Expander hover & chat input inner surface */
    div[data-testid="stExpander"] summary:hover {
        background-color: #172033 !important;
        color: #F8FAFC !important;
    }
    [data-testid="stChatInput"] > div,
    [data-testid="stChatInput"] [data-baseweb="textarea"] {
        background-color: #111827 !important;
        color: #F8FAFC !important;
    }

    /* Markdown tables in LLM answers */
    .stMarkdown table,
    .stMarkdown th,
    .stMarkdown td {
        border: 1px solid #334155 !important;
        color: #F8FAFC !important;
        background-color: #111827 !important;
    }
    .stMarkdown th {
        background-color: #1E293B !important;
    }

    /* Dataframes (Glide Data Grid canvas inversion for crisp dark surface) */
    [data-testid="stDataFrame"],
    [data-testid="stDataFrame"] > div {
        background-color: #141B2D !important;
        border: 1px solid #334155 !important;
        border-radius: 10px !important;
        overflow: hidden !important;
    }
    [data-testid="stDataFrame"] canvas {
        filter: invert(0.91) hue-rotate(180deg);
    }

    /* Icons outside Plotly charts */
    .stApp svg:not(.main-svg):not(.js-plotly-plot svg) {
        color: #CBD5E1 !important;
    }

    /* Selectbox dropdown portal & popover menus */
    [data-baseweb="popover"],
    [data-baseweb="popover"] > div,
    [data-baseweb="menu"],
    ul[role="listbox"],
    ul[role="listbox"] li,
    [role="option"] {
        background-color: #0F172A !important;
        color: #F8FAFC !important;
        border-color: #334155 !important;
    }
    ul[role="listbox"] li:hover,
    [role="option"]:hover,
    [aria-selected="true"][role="option"] {
        background-color: #1E293B !important;
        color: #FFFFFF !important;
    }

    /* Checkbox, Toggle, File Uploader Browse button & Chat send button */
    [data-testid="stCheckbox"] label span,
    [data-testid="stWidgetLabel"] p {
        color: #F8FAFC !important;
    }
    [data-testid="stFileUploaderDropzone"] button,
    [data-testid="stChatInputSubmitButton"],
    [data-testid="stPopover"] button {
        background-color: #1E293B !important;
        color: #F8FAFC !important;
        border: 1px solid #475569 !important;
    }
    [data-testid="stPopover"] button:hover {
        background-color: #172033 !important;
        border-color: #3B82F6 !important;
    }
    </style>
    """
    return base_css + dark_fixes
