"""Fluent-inspired desktop tokens, shared by QSS and painted item delegates.

Design reference: https://github.com/ejacques11/pyside6-fluent-ui
The application keeps its own Qt widgets and interaction contracts.
"""
from __future__ import annotations

import colorsys
import re
from pathlib import Path

from PySide6.QtGui import QColor, QPalette, QTextDocument
from PySide6.QtWidgets import QApplication


LIGHT = {
    "canvas": "#eef1f7", "surface": "#ffffff", "soft": "#f5f7fc",
    "border": "#e2e7f1", "border_strong": "#cbd4e4",
    "text": "#131c31", "secondary": "#475569", "muted": "#7b89a0",
    "disabled": "#9ca8bc",
    "accent": "#3b5bdb", "accent_top": "#4f6ef2", "accent_bottom": "#324ec9",
    "accent_hover": "#314ec7", "accent_pressed": "#273fa6",
    "accent_soft": "#eef2ff", "accent_border": "#c7d4fe",
    "accent_ink": "#2d48b8",
    "success": "#0d9468", "success_soft": "#e8f8f2",
    "warning": "#c27803", "warning_soft": "#fef6e7",
    "danger": "#dc3556", "danger_soft": "#fef0f3",
    "purple": "#6d4aff", "purple_soft": "#f2efff",
    "hero_start": "#eef2ff", "hero_end": "#f9fbff", "inverse": "#ffffff",
    "sidebar": "#f6f8fd", "sidebar_end": "#ecf0f9",
    "sidebar_text": "#3f4f6b", "sidebar_muted": "#7e8ea8",
    "sidebar_active": "#ffffff", "sidebar_hover": "#e7edf9",
    "sidebar_brand": "#111a2e",
}
DARK = {
    "canvas": "#0e131f", "surface": "#151c2c", "soft": "#1b2438",
    "border": "#26334c", "border_strong": "#3a4b6b",
    "text": "#eef3fc", "secondary": "#bdcbe0", "muted": "#8e9fb8",
    "disabled": "#5c6d87",
    "accent": "#5f82ff", "accent_top": "#7090ff", "accent_bottom": "#4c6ef5",
    "accent_hover": "#7897ff", "accent_pressed": "#3f60e0",
    "accent_soft": "#1e2d52", "accent_border": "#38528e",
    "accent_ink": "#a8c2ff",
    "success": "#4fd1a5", "success_soft": "#17352e",
    "warning": "#f4bb70", "warning_soft": "#3a2e1f",
    "danger": "#ff879d", "danger_soft": "#3e2230",
    "purple": "#b497ff", "purple_soft": "#2c2447",
    "hero_start": "#1a2642", "hero_end": "#151c2c", "inverse": "#ffffff",
    "sidebar": "#111827", "sidebar_end": "#0c111d",
    "sidebar_text": "#b5c4db", "sidebar_muted": "#7d8fa8",
    "sidebar_active": "#1d2944", "sidebar_hover": "#182236",
    "sidebar_brand": "#f4f7fc",
}

_SURFACE_ALIASES = {
    "accent_soft": ("#edf4ff", "#edf5ff", "#eaf2ff", "#eef5ff", "#e9f3ff", "#f2f6ff", "#eef1fe"),
    "danger_soft": ("#fff0f0", "#fff1f0", "#fff0f3", "#fff0f2", "#ffe5e3"),
    "warning_soft": ("#fff4e4", "#fff5e7", "#fff8ed", "#fff8ef"),
    "success_soft": ("#edf8f2", "#e7f8ef", "#e7f8f2", "#f3fbf7"),
    "purple_soft": ("#f3eeff", "#f2ecff", "#eee9fb", "#f8f5ff"),
}


def tokens(mode=None):
    app = QApplication.instance()
    mode = mode or (app.property("appearance") if app else "light")
    return DARK if mode == "dark" else LIGHT


def theme_color(value, role="auto", mode=None):
    """Resolve legacy illustration colors into semantic light/dark roles."""
    t = tokens(mode)
    if value in t:
        return t[value]
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
        return value
    color = QColor(value)
    if role in {"background", "background-color", "selection-background-color", "alternate-background-color", "auto"}:
        for name, colors in _SURFACE_ALIASES.items():
            if value.lower() in colors:
                return t[name]
    r, g, b = color.redF(), color.greenF(), color.blueF()
    hue, saturation, brightness = colorsys.rgb_to_hsv(r, g, b)
    if role == "auto":
        role = "background" if brightness > .86 and saturation < .25 else "color"
    if role in {"border", "border-color", "border-top", "border-bottom", "border-left", "border-right", "gridline-color"}:
        if brightness > .72 and saturation < .28:
            return t["border"]
    if role in {"color", "selection-color"} and .52 < hue < .72 and brightness < .68:
        return t["text" if brightness < .43 else "secondary"]
    if saturation < .28 or (.52 < hue < .72 and saturation < .55 and brightness < .76):
        if role in {"color", "selection-color"}:
            if min(r, g, b) > .93:
                return t["inverse"]
            return t["text" if brightness < .43 else "secondary" if brightness < .62 else "muted"]
        if min(r, g, b) > .98:
            return t["surface"]
        return t["canvas" if brightness > .93 else "soft" if brightness > .85 else "border"]
    if hue < .065 or hue > .90:
        name = "danger"
    elif hue < .16:
        name = "warning"
    elif hue < .49:
        name = "success"
    elif hue < .68:
        name = "accent"
    else:
        name = "purple"
    if role in {"color", "selection-color"}:
        return t[name if saturation > .42 else "secondary"]
    return t[name + "_soft" if saturation < .30 else name]


def ui_color(*args):
    if len(args) == 1 and isinstance(args[0], str):
        return QColor(theme_color(args[0]))
    return QColor(*args)


def palette(mode):
    t = tokens(mode)
    p = QPalette()
    roles = {
        "Window": "canvas", "WindowText": "text", "Base": "surface",
        "AlternateBase": "soft", "Text": "text", "Button": "surface",
        "ButtonText": "text", "Highlight": "accent", "HighlightedText": "inverse",
        "ToolTipBase": "surface", "ToolTipText": "text", "Link": "accent_ink",
        "PlaceholderText": "muted", "Light": "surface", "Mid": "border_strong",
        "Dark": "border", "Shadow": "border_strong",
    }
    for role, token in roles.items():
        p.setColor(getattr(QPalette.ColorRole, role), QColor(t[token]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["disabled"]))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor(t["border"]))
    return p


def stylesheet(legacy, mode):
    """Retain page geometry while resolving every appearance from one palette."""
    t = tokens(mode)

    def declaration(match):
        prop, value = match.group(1), match.group(2)
        value = re.sub(r"#[0-9a-fA-F]{6}", lambda color: theme_color(color[0], prop, mode), value)
        if prop == "font-size":
            value = re.sub(r"\b(10|11)px", "12px", value)
        return prop + ":" + value

    base = re.sub(r"([\w-]+)\s*:\s*([^;}]+)", declaration, legacy)
    assets = (Path(__file__).resolve().parents[1] / "assets/ui").as_posix()
    arrow = "dark" if mode == "dark" else "light"
    values = {**t, "assets": assets, "arrow": arrow}
    overrides = _QSS
    for key, value in values.items():
        overrides = overrides.replace("@" + key + "@", value)
    # Page-specific rules previously gave primary actions conflicting colors.
    pages = ("TodayPage", "PlanningDashboard", "PlanRecordsPanel", "ProjectPage", "SafetyPage", "SettingsPage")
    scopes = ["QPushButton[primary=\"true\"]", "QDialog QPushButton[primary=\"true\"]",
              "QWidget#PlanningDashboard QFrame#PlanHero QPushButton[primary=\"true\"]",
              "QDialog#PlanEntryDialog QPushButton[primary=\"true\"]"]
    scopes += [f'QWidget#{page} QPushButton[primary="true"]' for page in pages]
    selectors = ", ".join(scopes)
    overrides += (
        selectors
        + f' {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {t["accent_top"]},stop:1 {t["accent_bottom"]});'
        + f' border: 1px solid {t["accent_bottom"]}; color: #ffffff; font-weight: 600; }}\n'
    )
    overrides += ", ".join(s + ":hover" for s in scopes) + (
        f' {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {t["accent_hover"]},stop:1 {t["accent"]});'
        f' border-color: {t["accent_hover"]}; color: #ffffff; }}\n'
    )
    overrides += ", ".join(s + ":pressed" for s in scopes) + (
        f' {{ background: {t["accent_pressed"]}; border-color: {t["accent_pressed"]}; color: #ffffff; }}\n'
    )
    overrides += ", ".join(s + ":disabled" for s in scopes) + (
        f' {{ background: {t["border"]}; border-color: {t["border"]}; color: {t["disabled"]}; }}\n'
    )
    return base + overrides


def markdown_stylesheet(mode=None) -> str:
    """Refined editorial typography for QTextBrowser Markdown previews."""
    t = tokens(mode)
    return f"""
body {{
    color: {t['text']};
    font-family: "Microsoft YaHei UI", "Segoe UI", "Noto Sans SC", sans-serif;
    font-size: 13px;
    line-height: 165%;
}}
h1 {{
    color: {t['text']};
    font-size: 20px;
    font-weight: 700;
    margin-top: 4px;
    margin-bottom: 12px;
}}
h2 {{
    color: {t['text']};
    font-size: 16px;
    font-weight: 700;
    margin-top: 18px;
    margin-bottom: 8px;
}}
h3 {{
    color: {t['accent_ink']};
    font-size: 14px;
    font-weight: 600;
    margin-top: 14px;
    margin-bottom: 6px;
}}
h4 {{
    color: {t['secondary']};
    font-size: 13px;
    font-weight: 600;
    margin-top: 10px;
    margin-bottom: 4px;
}}
p {{
    margin-top: 4px;
    margin-bottom: 9px;
    color: {t['text']};
    line-height: 165%;
}}
ul, ol {{
    margin-top: 4px;
    margin-bottom: 10px;
}}
li {{
    margin-top: 3px;
    margin-bottom: 5px;
    color: {t['secondary']};
    line-height: 165%;
}}
b, strong {{
    color: {t['text']};
    font-weight: 600;
}}
a {{
    color: {t['accent_ink']};
    text-decoration: none;
}}
code {{
    background-color: {t['accent_soft']};
    color: {t['accent_ink']};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}}
pre {{
    background-color: {t['soft']};
    color: {t['text']};
    padding: 10px 12px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}}
blockquote {{
    background-color: {t['soft']};
    color: {t['secondary']};
    margin: 10px 0px;
    padding: 8px 14px;
}}
hr {{
    border: none;
    border-top: 1px solid {t['border']};
    margin: 14px 0px;
}}
table {{
    border-collapse: collapse;
    margin-top: 8px;
    margin-bottom: 14px;
}}
th {{
    background-color: {t['soft']};
    color: {t['text']};
    font-weight: 600;
    border: 1px solid {t['border']};
    padding: 7px 12px;
    text-align: left;
}}
td {{
    border: 1px solid {t['border']};
    padding: 7px 12px;
    color: {t['secondary']};
}}
"""


def render_styled_markdown(browser, text: str, mode=None) -> None:
    """Render Markdown into QTextBrowser with theme-aware editorial CSS."""
    t = tokens(mode)
    browser.setProperty("styledMarkdown", True)
    browser.setProperty("_markdownSource", text)
    temp = QTextDocument()
    temp.setDefaultFont(browser.font())
    temp.setBaseUrl(browser.document().baseUrl())
    temp.setMarkdown(text or "")
    raw = temp.toHtml()
    # Extract <body> inner HTML and wrap with our clean editorial CSS so Qt's
    # inline default font/border attributes do not override theme colors.
    body_match = re.search(r"<body[^>]*>(.*)</body>", raw, re.DOTALL | re.IGNORECASE)
    body = body_match.group(1) if body_match else raw
    # Soften Qt's hard-coded black table borders & code inline styling
    body = re.sub(
        r"<table\b[^>]*>",
        f'<table cellspacing="0" cellpadding="7" style="border-collapse:collapse; border:1px solid {t["border"]}; margin-top:8px; margin-bottom:14px;">',
        body,
    )
    body = re.sub(
        r"<thead\b[^>]*>",
        f'<thead style="background-color:{t["soft"]};">',
        body,
    )
    body = re.sub(
        r"<th\b([^>]*)>",
        f'<th\\1 style="background-color:{t["soft"]}; color:{t["text"]}; border:1px solid {t["border"]}; padding:7px 12px; font-weight:600;">',
        body,
    )
    body = re.sub(
        r"<td\b([^>]*)>",
        f'<td\\1 style="border:1px solid {t["border"]}; padding:7px 12px; color:{t["secondary"]};">',
        body,
    )
    body = re.sub(
        r"<blockquote\b[^>]*>",
        f'<blockquote style="margin:10px 0px; padding:8px 14px; background-color:{t["soft"]}; border-left:3px solid {t["accent"]}; color:{t["secondary"]};">',
        body,
    )
    body = re.sub(
        r'<span style="([^"]*font-family:\'Courier New\'[^"]*)">',
        f'<span style="font-family:\'Cascadia Code\',\'Consolas\',monospace; font-size:12px; background-color:{t["accent_soft"]}; color:{t["accent_ink"]};">',
        body,
    )
    body = re.sub(
        r"<h1\b([^>]*)>",
        f'<h1\\1 style="color:{t["text"]}; font-size:20px; font-weight:700; margin-top:4px; margin-bottom:12px;">',
        body,
    )
    body = re.sub(
        r"<h2\b([^>]*)>",
        f'<h2\\1 style="color:{t["text"]}; font-size:16px; font-weight:700; margin-top:18px; margin-bottom:8px;">',
        body,
    )
    body = re.sub(
        r"<h3\b([^>]*)>",
        f'<h3\\1 style="color:{t["accent_ink"]}; font-size:14px; font-weight:600; margin-top:14px; margin-bottom:6px;">',
        body,
    )
    styled = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<style>{markdown_stylesheet(mode)}</style>"
        f"</head><body>{body}</body></html>"
    )
    browser.document().setDocumentMargin(18)
    browser.setHtml(styled)


_QSS = """
QWidget { font-family: "Microsoft YaHei UI", "Segoe UI", "Noto Sans SC"; color: @text@; font-size: 13px; }
QMainWindow, QWidget#Content, QWidget#DashboardBody, QWidget#SettingsBody { background: @canvas@; }
QWidget#Sidebar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 @sidebar@,stop:1 @sidebar_end@); border-right: 1px solid @border@; }
QWidget#Sidebar QLabel#Brand { color: @sidebar_brand@; font-size: 16px; font-weight: 700; }
QWidget#Sidebar QLabel#BrandSub { color: @sidebar_muted@; font-size: 11px; font-weight: 500; }
QWidget#Sidebar QLabel#SidebarSection { color: @sidebar_muted@; font-size: 11px; font-weight: 600; padding: 6px 12px 4px 12px; }
QWidget#Sidebar QLabel#BrandIcon { background: transparent; border: none; }
QWidget#Sidebar QListWidget#Navigation { background: transparent; border: none; color: @sidebar_text@; font-size: 13px; }
QWidget#Sidebar QListWidget#Navigation::item { padding: 11px 12px; margin: 2px 0px; border: 1px solid transparent; border-left: 3px solid transparent; border-radius: 9px; font-weight: 500; }
QWidget#Sidebar QListWidget#Navigation::item:hover { background: @sidebar_hover@; color: @text@; }
QWidget#Sidebar QListWidget#Navigation::item:selected { background: @sidebar_active@; color: @accent_ink@; border: 1px solid @border@; border-left: 3px solid @accent@; font-weight: 650; }
QWidget#Sidebar QWidget#SidebarFooter { border-top: 1px solid @border@; }
QWidget#Sidebar QPushButton#SidebarHelp { background: transparent; color: @secondary@; border: none; border-radius: 7px; padding: 5px 6px; min-height: 18px; text-align: left; font-weight: 500; }
QWidget#Sidebar QPushButton#SidebarHelp:hover { background: @sidebar_hover@; color: @accent_ink@; }
QWidget#GlobalTopbar { background: @surface@; border-bottom: 1px solid @border@; }
QLabel#GlobalTopbarMeta { color: @secondary@; font-size: 12px; font-weight: 500; }
QLabel#ProfileBadge { background: @accent_soft@; color: @accent_ink@; border: 1px solid @accent_border@; border-radius: 17px; }
QPushButton#TopbarIconButton { min-width: 24px; min-height: 24px; border: 1px solid transparent; padding: 4px; border-radius: 8px; }
QPushButton#TopbarIconButton:hover { background: @sidebar_hover@; border-color: @border@; }
QPushButton, QToolButton { border: 1px solid @border@; border-radius: 8px; padding: 7px 14px; min-height: 18px; background: @surface@; color: @secondary@; font-weight: 500; }
QPushButton:hover, QToolButton:hover { background: @soft@; border-color: @border_strong@; color: @text@; }
QPushButton:pressed, QToolButton:pressed { background: @accent_soft@; border-color: @accent_border@; color: @accent_ink@; }
QPushButton:focus, QToolButton:focus { border-color: @accent@; }
QPushButton:disabled, QToolButton:disabled { background: @soft@; border-color: @border@; color: @disabled@; }
QPushButton[danger="true"] { background: @danger_soft@; color: @danger@; border-color: @danger_soft@; font-weight: 500; }
QPushButton[danger="true"]:hover { border-color: @danger@; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit { background: @surface@; border: 1px solid @border@; border-radius: 8px; min-height: 20px; padding: 7px 11px; selection-background-color: @accent@; selection-color: #ffffff; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QDateEdit:hover, QTimeEdit:hover { border-color: @border_strong@; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QTimeEdit:focus { border-color: @accent@; background: @surface@; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDateEdit:disabled { color: @disabled@; background: @soft@; border-color: @border@; }
QLineEdit:read-only { color: @secondary@; background: @soft@; }
QComboBox { padding-right: 30px; }
QComboBox::drop-down, QDateEdit::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 26px; border: none; background: transparent; }
QComboBox::down-arrow, QDateEdit::down-arrow { image: url("@assets@/chevron-@arrow@.svg"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: @surface@; border: 1px solid @border@; padding: 4px; selection-background-color: @accent_soft@; selection-color: @accent_ink@; outline: none; }
QComboBox QAbstractItemView::item { min-height: 28px; padding: 4px 8px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none; margin: 2px; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none; margin: 2px; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url("@assets@/chevron-up-@arrow@.svg"); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url("@assets@/chevron-@arrow@.svg"); width: 10px; height: 10px; }
QCheckBox, QRadioButton { spacing: 8px; }
QCheckBox::indicator { width: 15px; height: 15px; background: @surface@; border: 1px solid @border_strong@; border-radius: 4px; }
QCheckBox::indicator:hover { border-color: @accent@; background: @accent_soft@; }
QCheckBox::indicator:checked { background: @accent@; border-color: @accent@; image: url("@assets@/check.svg"); }
QCheckBox::indicator:indeterminate { background: @accent@; border-color: @accent@; image: url("@assets@/minus.svg"); }
QCheckBox::indicator:disabled { background: @soft@; border-color: @border@; }
QCheckBox::indicator:checked:disabled { background: @disabled@; image: url("@assets@/check.svg"); }
QCheckBox:focus { color: @accent_ink@; }
QRadioButton::indicator { width: 15px; height: 15px; border: 1px solid @border_strong@; border-radius: 8px; background: @surface@; }
QRadioButton::indicator:checked { border: 4px solid @accent@; background: @surface@; }
QTextEdit, QTextBrowser { background: @surface@; border: 1px solid @border@; border-radius: 9px; padding: 12px; selection-background-color: @accent@; selection-color: #ffffff; }
QTextEdit:focus { border-color: @accent@; }
QTableWidget { background: @surface@; alternate-background-color: @soft@; border: 1px solid @border@; border-radius: 9px; selection-background-color: @accent_soft@; selection-color: @text@; gridline-color: @border@; }
QHeaderView::section { background: @soft@; color: @secondary@; border: none; border-bottom: 1px solid @border@; padding: 10px 8px; font-size: 12px; font-weight: 600; }
QTableWidget::item { padding: 6px 8px; border-bottom: 1px solid @border@; }
QTableWidget::item:selected { background: @accent_soft@; color: @text@; }
QTabBar::tab { background: transparent; padding: 9px 13px; color: @muted@; border: none; border-bottom: 2px solid transparent; }
QTabBar::tab:hover { color: @accent_ink@; background: @soft@; }
QTabBar::tab:selected { color: @accent_ink@; border-bottom: 2px solid @accent@; font-weight: 600; }
QScrollBar:vertical { background: transparent; width: 6px; margin: 4px 1px; }
QScrollBar:horizontal { background: transparent; height: 6px; margin: 1px 4px; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background: @border_strong@; border-radius: 3px; min-height: 32px; min-width: 32px; }
QScrollBar::handle:hover { background: @muted@; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QMenu { background: @surface@; color: @text@; padding: 6px; border: 1px solid @border@; border-radius: 8px; }
QMenu::item { padding: 8px 24px 8px 12px; border-radius: 5px; }
QMenu::item:selected { background: @accent_soft@; color: @accent_ink@; }
QMenu::item:disabled { color: @disabled@; }
QMenu::separator { height: 1px; margin: 5px; background: @border@; }
QToolTip { background: @text@; color: @surface@; border: none; border-radius: 5px; padding: 7px 10px; }
QDialog { background: @canvas@; }
QDialogButtonBox QPushButton { min-width: 76px; padding: 8px 16px; }
QProgressBar { background: @border@; border: none; border-radius: 4px; }
QProgressBar::chunk { background: @accent@; border-radius: 4px; }
QCalendarWidget QToolButton { color: @text@; background: @surface@; border: none; }
QCalendarWidget QWidget#qt_calendar_navigationbar { background: @soft@; }
QCalendarWidget QAbstractItemView { background: @surface@; color: @text@; selection-background-color: @accent@; selection-color: #ffffff; }
QLabel#Title, QWidget#SettingsPage QLabel#Title, QWidget#SafetyPage QLabel#Title { font-size: 26px; font-weight: 700; color: @text@; }
QLabel#Subtitle, QLabel#TodayMuted { color: @muted@; font-size: 12px; }
QWidget#ProjectPage QLabel#ProjectName { color: @text@; font-size: 28px; font-weight: 700; }
QLabel#SectionTitle, QLabel#TodaySectionTitle, QWidget#PlanningDashboard QLabel#TodaySectionTitle { color: @text@; font-size: 14px; font-weight: 600; }
QLabel#TodayDate { color: @text@; font-size: 26px; font-weight: 700; }
QFrame#Card, QFrame#TodayMetric, QFrame#TodayCard, QFrame#SettingsCard, QFrame#ProjectOverviewCard { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#ProjectPage QTableWidget#ProjectCards { border: none; background: transparent; }
QWidget#ProjectPage QTableWidget#ProjectCards::item { border: none; padding: 0; }
QWidget#ProjectPage QTableWidget#ProjectCards::item:selected { background: transparent; }
QFrame#TodayMetric[planMetric="daily"], QWidget#PlanningDashboard QFrame#TodayMetric[planMetric="daily"] { background: @surface@; border: 1px solid @border@; }
QFrame#TodayMetric[planMetric="projects"], QWidget#PlanningDashboard QFrame#TodayMetric[planMetric="projects"] { background: @surface@; border: 1px solid @border@; }
QLabel#TodayMetricValue, QLabel#CardValue { color: @text@; font-size: 28px; font-weight: 700; }
QLabel#TodayMetricIcon { border: none; border-radius: 12px; background: @accent_soft@; }
QLabel#TodayMetricIcon[tone="purple"] { background: @purple_soft@; }
QLabel#TodayMetricIcon[tone="warning"] { background: @warning_soft@; }
QLabel#TodayMetricIcon[tone="danger"] { background: @danger_soft@; }
QLabel#TodayMetricIcon[tone="success"] { background: @success_soft@; }
QWidget#PlanningDashboard QFrame#PlanHero { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 @surface@,stop:1 @hero_start@); border: 1px solid @border@; border-radius: 12px; }
QWidget#PlanningDashboard QLabel#PlanTitle { color: @text@; font-size: 26px; font-weight: 700; }
QWidget#PlanningDashboard QLabel#PlanSubtitle { color: @secondary@; font-size: 12px; }
QWidget#PlanningDashboard QFrame#PlanTitleIcon { background: @accent_soft@; border: none; border-radius: 12px; }
QWidget#PlanningDashboard QFrame#PlanDateBar { background: @surface@; border: none; }
QWidget#PlanningDashboard QTableWidget#PlanDayTable { border: 1px solid @border@; border-radius: 9px; background: @surface@; alternate-background-color: @soft@; }
QWidget#PlanningDashboard QTableWidget#PlanDayTable QHeaderView::section { background: @soft@; color: @secondary@; font-size: 12px; }
QWidget#PlanningDashboard QLabel#PlanPriorityTag[priority="none"] { background: transparent; color: @secondary@; padding: 0px; }
QWidget#PlanSummaryPanel QTabBar#PlanSummaryTabs::tab { background: @surface@; border: 1px solid @border@; border-bottom: 1px solid @border@; color: @secondary@; }
QWidget#PlanSummaryPanel QTabBar#PlanSummaryTabs::tab:selected { background: @accent_soft@; border-color: @accent_soft@; color: @accent_ink@; }
QWidget#PlanRecordsPanel QTabBar#PlanManagerFilter { background: @soft@; border: 1px solid @border@; }
QWidget#PlanRecordsPanel QTabBar#PlanManagerFilter::tab { color: @secondary@; }
QWidget#PlanRecordsPanel QTabBar#PlanManagerFilter::tab:selected { background: @surface@; border-color: @border@; color: @accent_ink@; }
QWidget#PlanRecordsPanel QLabel#PlanManagerCount { color: @secondary@; }
QWidget#PlanRecordsPanel QPushButton#PlanCreateRecurringButton { color: @accent_ink@; border-color: @border@; }
QWidget#PlanRecordsPanel QPushButton#PlanCreateRecurringButton:hover { background: @accent_soft@; border-color: @accent@; }
QWidget#PlanRecordsPanel QWidget#PlanManagerListPanel, QWidget#PlanRecordsPanel QWidget#PlanManagerDetailPanel { background: @surface@; border-color: @border@; }
QWidget#PlanRecordsPanel QFrame#PlanDetailMetadata { background: @soft@; border: 1px solid @border@; border-radius: 10px; }
QWidget#PlanRecordsPanel QLabel#PlanDetailMetaLabel { color: @secondary@; }
QWidget#PlanRecordsPanel QLabel#PlanDetailMetaValue { color: @text@; }
QWidget#PlanRecordsPanel QLabel#PlanDetailBodyHeading { color: @text@; }
QWidget#PlanRecordsPanel QTextBrowser#PlanDetailBody { background: @surface@; border: 1px solid @border@; color: @text@; }
QWidget#PlanSummaryPanel QListWidget#PlanSummaryList, QWidget#PlanSummaryPanel QTextBrowser#PlanSummaryPreview { background: @surface@; border: 1px solid @border@; border-radius: 10px; }
QWidget#PlanRecordsPanel QTableWidget#PlanManagerTable::item:selected { background: @accent_soft@; color: @accent_ink@; }
QWidget#SettingsPage QPushButton { border-radius: 7px; padding: 7px 12px; }
QWidget#SettingsPage QLineEdit, QWidget#SettingsPage QSpinBox, QWidget#SettingsPage QTextEdit { border-radius: 7px; padding: 7px 10px; }
QWidget#SettingsPage QLabel#SettingsIcon { background: @accent_soft@; border-radius: 12px; }
QTabBar#SettingsTabs { background: @surface@; border: 1px solid @border@; border-radius: 10px; padding: 4px; }
QTabBar#SettingsTabs::tab { padding: 9px 18px; border: 1px solid transparent; border-radius: 7px; color: @secondary@; }
QTabBar#SettingsTabs::tab:selected { background: @accent_soft@; border-color: @border@; color: @accent_ink@; font-weight: 600; }
QDialog#PlanEntryDialog, QDialog#PlanEntryDialog QWidget#PlanEntryContent { background: @canvas@; }
QDialog#PlanEntryDialog QFrame#PlanEntryDateGroup { background: @accent_soft@; border: 1px solid @border@; }
QDialog#PlanEntryDialog QLineEdit, QDialog#PlanEntryDialog QComboBox { border-color: @border_strong@; }
QDialog#PlanEntryDialog QLineEdit:focus, QDialog#PlanEntryDialog QComboBox:focus { border-color: @accent@; }
QDialog#PlanEntryDialog QLineEdit#PlanEntryDate { border: none; background: transparent; }
QDialog#PlanEntryDialog QFrame#PlanEntryFooter { background: @surface@; border-top: 1px solid @border@; }
QDialog#PlanEntryDialog QLabel#PlanEntryHeading { font-size: 24px; color: @text@; }
QDialog#PlanEntryDialog QLabel#PlanEntryDescription { font-size: 12px; color: @secondary@; }
QDialog#PlanEntryDialog QCheckBox#PlanEntryWeekday { border-color: @border_strong@; background: @surface@; color: @secondary@; }
QDialog#PlanEntryDialog QCheckBox#PlanEntryWeekday:checked { border-color: @accent@; background: @accent_soft@; color: @accent_ink@; }
QDialog#PlanEntryDialog QTextEdit#PlanEntryBody { font-family: "Cascadia Code", "Microsoft YaHei UI", "Noto Sans SC"; background: @surface@; color: @text@; }
QDialog#KnowledgeCollectDialog { background: @canvas@; }
QDialog#KnowledgeCollectDialog QFrame#KnowledgeCollectHeader { background: @accent_soft@; border: 1px solid @border@; border-radius: 11px; }
QDialog#KnowledgeCollectDialog QLabel#KnowledgeCollectTitle { color: @text@; font-size: 16px; font-weight: 700; }
QDialog#KnowledgeCollectDialog QLabel#KnowledgeCollectDescription { color: @secondary@; font-size: 12px; }
QDialog#KnowledgeCollectDialog QTabWidget#KnowledgeCollectTabs::pane { background: @surface@; border: 1px solid @border@; border-radius: 10px; top: -1px; }
QDialog#KnowledgeCollectDialog QTabWidget#KnowledgeCollectTabs QTabBar::tab { background: transparent; border: 1px solid transparent; border-radius: 8px; color: @muted@; padding: 8px 14px; margin: 0px 3px 5px 0px; }
QDialog#KnowledgeCollectDialog QTabWidget#KnowledgeCollectTabs QTabBar::tab:selected { background: @accent_soft@; border-color: @border@; color: @accent_ink@; font-weight: 600; }
QDialog#KnowledgeCollectDialog QTabWidget#KnowledgeCollectTabs QTabBar::tab:hover:!selected { background: @soft@; color: @text@; }
QDialog#KnowledgeCollectDialog QLineEdit, QDialog#KnowledgeCollectDialog QComboBox, QDialog#KnowledgeCollectDialog QTextEdit { border-radius: 8px; }
QDialog#KnowledgeCollectDialog QFrame#KnowledgeCollectFooter { border-top: 1px solid @border@; }
QDialog#KnowledgeCollectDialog QDialogButtonBox QPushButton { min-width: 78px; padding: 8px 14px; }

/* Knowledge, Agent and protection workspace surfaces share semantic tokens. */
QWidget#SafetyPage QFrame#SafetyMetric, QWidget#SafetyPage QFrame#SafetyChoice { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#SafetyPage QFrame#SafetyMetric[metricRole="attention"] { background: @warning_soft@; border-color: @border@; }
QWidget#SafetyPage QLabel#SafetyMetricValue { color: @text@; font-size: 22px; font-weight: 700; }
QWidget#SafetyPage QFrame#SafetyMetric[metricRole="attention"] QLabel#SafetyMetricValue { color: @warning@; }
QWidget#SafetyPage QLabel#SafetyMetricNote { color: @muted@; font-size: 12px; }
QWidget#SafetyPage QFrame#SafetyAttention { background: @soft@; border: 1px solid @border@; border-radius: 12px; }
QWidget#SafetyPage QLabel#SafetyAttentionIcon { background: @accent_soft@; color: @accent_ink@; }
QWidget#SafetyPage QLabel#SafetyEmpty { background: @surface@; color: @muted@; border: 1px dashed @border_strong@; border-radius: 12px; padding: 28px; }
QWidget#SafetyPage QTableWidget#SafetyResourcesTable { background: @surface@; alternate-background-color: @soft@; border: 1px solid @border@; border-radius: 12px; }
QWidget#SafetyPage QTableWidget#SafetyResourcesTable QHeaderView::section { background: @soft@; color: @muted@; padding: 12px 10px; border-bottom: 1px solid @border@; }
QWidget#SafetyPage QTableWidget#SafetyResourcesTable::item { padding: 10px; border-bottom: 1px solid @border@; }
QWidget#SafetyPage QTableWidget#SafetyResourcesTable::item:selected { background: @accent_soft@; color: @text@; }
QWidget#SafetyPage QLabel#SafetyResourceName { color: @text@; font-weight: 600; }
QWidget#SafetyPage QLabel#SafetyResourceType { color: @muted@; font-size: 12px; }
QWidget#SafetyPage QListWidget#SafetyVersionList { background: @surface@; color: @text@; border: 1px solid @border@; border-radius: 12px; padding: 8px; }
QWidget#SafetyPage QListWidget#SafetyVersionList::item { border: none; border-bottom: 1px solid @border@; padding: 14px 12px; margin: 2px; }
QWidget#SafetyPage QListWidget#SafetyVersionList::item:selected { background: @accent_soft@; color: @accent_ink@; border-radius: 8px; }
QWidget#SafetyPage QPushButton#TextButton { color: @accent_ink@; }
QWidget#SafetyPage QPushButton#TextButton:hover { background: @accent_soft@; }

/* Agent registration browser and management workspace. */

/* Data protection uses a two-column resource workspace. */
QWidget#SafetyPage QFrame#SafetyRegistry, QWidget#SafetyPage QFrame#SafetyDetailCard { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#SafetyPage QWidget#SafetyDetailBody { background: transparent; }
QWidget#SafetyPage QSplitter#SafetyWorkspace::handle { background: transparent; width: 12px; }
QWidget#SafetyPage QLabel#SafetyCount { color: @accent_ink@; background: @accent_soft@; border-radius: 10px; padding: 3px 10px; font-size: 12px; font-weight: 600; }
QWidget#SafetyPage QLabel#SafetyFilterLabel { color: @secondary@; font-size: 11px; font-weight: 600; padding: 2px 1px 0px 1px; }
QWidget#SafetyPage QComboBox#SafetyKindFilter, QWidget#SafetyPage QComboBox#SafetyStateFilter { min-height: 30px; padding-left: 9px; padding-right: 8px; border-radius: 8px; background: @soft@; }
QWidget#SafetyPage QComboBox#SafetyKindFilter:hover, QWidget#SafetyPage QComboBox#SafetyStateFilter:hover { border-color: @accent@; }
QWidget#SafetyPage QComboBox#SafetyKindFilter:focus, QWidget#SafetyPage QComboBox#SafetyStateFilter:focus { border-color: @accent@; }
QWidget#SafetyPage QListWidget#SafetyRegistryList { background: transparent; border: none; padding: 0px; outline: none; }
QWidget#SafetyPage QListWidget#SafetyRegistryList::item { color: @secondary@; background: transparent; margin: 2px 0px; padding: 7px 8px; border: 1px solid transparent; border-radius: 9px; }
QWidget#SafetyPage QListWidget#SafetyRegistryList::item:hover:!selected { background: @soft@; border-color: @border@; }
QWidget#SafetyPage QListWidget#SafetyRegistryList::item:selected { background: @accent_soft@; color: @accent_ink@; border-color: @border@; }
QWidget#SafetyPage QFrame#SafetyHero { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 @hero_start@,stop:1 @hero_end@); border: 1px solid @border@; border-radius: 12px; }
QWidget#SafetyPage QLabel#SafetyDetailName { color: @text@; font-size: 22px; font-weight: 700; }
QWidget#SafetyPage QLabel#SafetyHealthState { color: @warning@; font-size: 20px; font-weight: 700; }
QWidget#SafetyPage QFrame#SafetyAttention[attentionState="healthy"] { background: @success_soft@; border-color: @border@; }
QWidget#SafetyPage QFrame#SafetyAttention[attentionState="healthy"] QLabel#SafetyHealthState { color: @success@; }
QWidget#SafetyPage QFrame#SafetyAttention[attentionState="attention"] { background: @warning_soft@; border-color: @border@; }
QWidget#SafetyPage QTabWidget#SafetyDetailTabs::pane { background: transparent; border: none; }
QWidget#SafetyPage QTabWidget#SafetyDetailTabs QTabBar::tab { padding: 8px 12px; margin: 0px 3px 0px 0px; color: @muted@; border: none; border-bottom: 2px solid transparent; border-radius: 0px; }
QWidget#SafetyPage QTabWidget#SafetyDetailTabs QTabBar::tab:selected { color: @accent_ink@; border-bottom: 2px solid @accent@; background: transparent; }
QWidget#SafetyPage QTabWidget#SafetyDetailTabs QLabel#SafetyMetricValue { font-size: 18px; }

/* Knowledge navigation: complete quick views and continuous topic selection. */


QWidget#PlanningDashboard QFrame#PlanHero { background: transparent; border: none; border-radius: 0px; }
QWidget#PlanningDashboard QFrame#TodayCard[planSection="daily"] { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#PlanningDashboard QTableWidget#PlanDayTable { border: none; border-radius: 0px; outline: none; background: @surface@; }
QWidget#PlanningDashboard QTableWidget#PlanDayTable::item { padding: 12px 8px; border: none; border-bottom: 1px solid @border@; }
QWidget#PlanningDashboard QTableWidget#PlanDayTable::item:selected { background: @accent_soft@; color: @text@; }
QWidget#PlanningDashboard QTableWidget#PlanDayTable QPushButton, QWidget#PlanningDashboard QTableWidget#PlanDayTable QToolButton { background: transparent; border: none; padding: 6px; color: @secondary@; }
QWidget#PlanningDashboard QTableWidget#PlanDayTable QPushButton:hover, QWidget#PlanningDashboard QTableWidget#PlanDayTable QToolButton:hover { background: @accent_soft@; color: @accent_ink@; }
QWidget#PlanningDashboard QLabel#PlanDayLabel { font-size: 14px; color: @text@; font-weight: 600; }
QWidget#PlanRecordsPanel QWidget#PlanDetailContent { background: @surface@; }
QWidget#PlanRecordsPanel QFrame#PlanDetailTitleCard { border: none; background: @surface@; }
QWidget#PlanRecordsPanel QFrame#PlanDetailMetadata { border: none; background: @soft@; }
QWidget#PlanRecordsPanel QTextBrowser#PlanDetailBody { border: none; }

/* Personal action center: time navigation, a readable list and an optional drawer. */
QWidget#ActionPage { background: @canvas@; }
QWidget#ActionPage QLabel#ActionSidebarTitle { font-size: 21px; font-weight: 700; padding: 4px 2px 14px 2px; }
QWidget#ActionPage QLabel#ActionPageTitle { font-size: 27px; font-weight: 700; }
QWidget#ActionPage QListWidget#ActionNavigation { background: transparent; border: none; outline: none; padding: 8px 0px; }
QWidget#ActionPage QListWidget#ActionNavigation::item { border: none; border-radius: 8px; padding: 10px 8px; color: @secondary@; }
QWidget#ActionPage QListWidget#ActionNavigation::item:selected { background: @accent_soft@; color: @accent_ink@; font-weight: 600; }
QWidget#ActionPage QListWidget#ActionNavigation::item:hover { background: @soft@; }
QWidget#ActionPage QToolButton[primary="true"] { background: @accent@; color: #ffffff; border: none; border-radius: 8px; padding: 10px; font-weight: 600; }
QWidget#ActionPage QToolButton[primary="true"]:hover { background: @accent_hover@; }
QWidget#ActionPage QListWidget#ActionList { background: @surface@; border: 1px solid @border@; border-radius: 12px; outline: none; padding: 12px; }
QWidget#ActionPage QListWidget#ActionList::item { border: none; border-bottom: 1px solid @border@; padding: 13px 9px; color: @text@; }
QWidget#ActionPage QListWidget#ActionList::item:selected { background: @accent_soft@; color: @text@; border-radius: 8px; }
QWidget#ActionPage QListWidget#ActionList::item:disabled { color: @muted@; border: none; padding: 12px 8px 5px 8px; font-size: 12px; }
QWidget#ActionPage QListWidget#ActionList::indicator { width: 16px; height: 16px; background: @surface@; border: 1px solid @border_strong@; border-radius: 4px; }
QWidget#ActionPage QListWidget#ActionList::indicator:checked { background: @accent@; border-color: @accent@; image: url("@assets@/check.svg"); }
QWidget#ActionPage QLabel#ActionEmpty { color: @muted@; background: @surface@; border: 1px solid @border@; border-radius: 12px; padding: 24px; }
QWidget#ActionPage QFrame#ActionPlanSection { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#ActionPage QLabel#ActionSectionTitle { color: @text@; font-size: 18px; font-weight: 700; }
QWidget#ActionPage QFrame#ActionPlanCard { background: @surface@; border: 1px solid @border@; border-radius: 9px; }
QWidget#ActionPage QPushButton#ActionPlanTitleButton { color: @text@; background: transparent; border: none; padding: 2px 0px; text-align: left; font-weight: 600; }
QWidget#ActionPage QLabel#ActionProjectTag { color: @accent_ink@; background: @accent_soft@; border-radius: 8px; padding: 3px 8px; }
QWidget#ActionPage QLabel#ActionPlanEmpty { color: @muted@; padding: 8px 2px; }
QWidget#ActionPage QProgressBar#ActionPlanProgress { background: @soft@; border: none; border-radius: 4px; }
QWidget#ActionPage QProgressBar#ActionPlanProgress::chunk { background: @accent@; border-radius: 4px; }
QWidget#ActionPage QWidget#ActionDrawer { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#ActionPage QSplitter::handle { background: transparent; width: 12px; }
QWidget#ActionEditor { background: @surface@; border-radius: 12px; }
QWidget#ActionEditor QLabel#ActionEditorHeading { font-size: 20px; font-weight: 700; padding-bottom: 6px; }
QWidget#ActionEditor QScrollArea { background: transparent; border: none; }
QWidget#ActionEditor QWidget#ActionEditorContent { background: @surface@; }
QWidget#ActionEditor QLineEdit, QWidget#ActionEditor QComboBox, QWidget#ActionEditor QDateEdit { padding: 8px; min-height: 22px; }
QWidget#ActionEditor QToolButton { color: @accent_ink@; background: transparent; border: none; padding: 7px 0px; text-align: left; }
QWidget#ActionEditor QLabel#ActionFormError { color: @danger@; }
/* Markdown composer aligned to the six-entry planning prototype. */
QWidget#ActionPage QWidget#ActionSidebar { background: @surface@; border-radius: 10px; }
QWidget#ActionPage QLabel#PlanFieldLabel { color: @muted@; font-size: 12px; }
QWidget#ActionPage QLabel#PlanTemplateBadge { color: @accent_ink@; background: @accent_soft@; border-radius: 14px; padding: 6px 12px; font-size: 12px; }
QWidget#ActionPage QLabel#PlanDraftStatus { color: @muted@; background: @surface@; border: 1px solid @border@; border-radius: 16px; padding: 8px 15px; font-size: 12px; }
QWidget#ActionPage QFrame#PlanSeparator { background: @border@; border: none; }
QWidget#ActionPage QPushButton#PlanTypeTab { color: @muted@; background: @surface@; border: 1px solid @border@; border-radius: 8px; padding: 9px 6px; font-size: 12px; }
QWidget#ActionPage QPushButton#PlanTypeTab:checked { color: @accent_ink@; background: @accent_soft@; border-color: @border@; }
QWidget#ActionPage QPushButton#PlanTypeTab:hover { background: @soft@; }
QWidget#ActionPage QPushButton#PlanTemplateChip { color: @muted@; background: @soft@; border: none; border-radius: 12px; padding: 6px; font-size: 11px; }
QWidget#ActionPage QPushButton#PlanTemplateChip:checked { background: @accent_soft@; color: @accent_ink@; }
QWidget#ActionPage QFrame#PlanDocumentSource { background: @soft@; border: none; border-radius: 10px; padding: 10px; }
QWidget#ActionPage QLabel#PlanDocumentTarget { background: @accent_soft@; color: @accent_ink@; border: 1px solid @border@; border-radius: 10px; padding: 16px; }
QWidget#ActionPage QLabel#PlanFlowArrow { color: @muted@; font-size: 24px; }
QWidget#ActionPage QListWidget#PlanRecentDocuments { background: transparent; border: none; outline: none; }
QWidget#ActionPage QListWidget#PlanRecentDocuments::item { border: none; border-radius: 6px; padding: 10px 2px; color: @text@; }
QWidget#ActionPage QListWidget#PlanRecentDocuments::item:selected { background: @accent_soft@; }
QWidget#ActionPage QPushButton#PlanFolderButton { background: transparent; border: none; color: @secondary@; text-align: left; padding: 8px 0px; }
QWidget#ActionPage QToolButton#PlanMoreLinks { background: transparent; border: none; color: @muted@; padding: 0px; font-size: 12px; }
/* Category pages: compact summaries, actionable rows, and separate review sections. */
QWidget#ActionPage QFrame#PlanModuleSummary { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#ActionPage QLabel#PlanMetricValue { color: @text@; font-size: 23px; font-weight: 650; }
QWidget#ActionPage QLabel#PlanSecondary { color: @muted@; font-size: 12px; }
QWidget#ActionPage QListWidget#ActionList { background: transparent; border: none; padding: 0px; }
QWidget#ActionPage QListWidget#ActionList::item { border: none; padding: 0px; background: transparent; }
QWidget#ActionPage QListWidget#ActionList::item:selected { background: transparent; }
QWidget#ActionPage QListWidget#ActionList::item:disabled { padding: 4px 8px; color: @secondary@; font-weight: 600; }
QWidget#ActionPage QListWidget#ActionList::indicator { width: 0px; height: 0px; border: none; }
QWidget#ActionPage QFrame#PlanActionRow, QWidget#ActionPage QFrame#PlanListCard, QWidget#ActionPage QFrame#PlanReviewSection, QWidget#ActionPage QFrame#PlanEmptyCard { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QWidget#ActionPage QPushButton#PlanRowTitle { color: @text@; font-size: 15px; font-weight: 600; text-align: left; border: none; background: transparent; padding: 0px; }
QWidget#ActionPage QPushButton#PlanRowAction { color: @accent_ink@; text-align: left; border: none; background: transparent; padding: 5px; }
QWidget#ActionPage QLabel#PlanStatusBadge { color: @accent_ink@; background: @accent_soft@; border-radius: 8px; padding: 4px 9px; font-size: 12px; }
QWidget#ActionPage QLabel#PlanStatusBadge[done="true"] { color: @secondary@; background: @soft@; }
QWidget#ActionPage QLabel#ProjectTaskStatusBadge { border-radius: 8px; padding: 4px 9px; font-size: 12px; }
QWidget#ActionPage QLabel#ProjectTaskStatusBadge[status="planned"] { color: @warning@; background: @warning_soft@; }
QWidget#ActionPage QLabel#ProjectTaskStatusBadge[status="active"] { color: @accent_ink@; background: @accent_soft@; }
QWidget#ActionPage QLabel#ProjectTaskStatusBadge[status="done"] { color: @success@; background: @success_soft@; }
QWidget#ActionPage QPushButton#EditProjectTaskStatus { color: @accent_ink@; text-align: left; border: none; background: transparent; padding: 5px; }
QWidget#ActionPage QLabel#PlanSectionHeading { color: @text@; font-size: 17px; font-weight: 600; }
QWidget#ActionPage QLabel#PlanReviewActionTitle { color: @text@; font-size: 13px; }
QWidget#ActionPage QLabel#PlanEmptyText { color: @muted@; font-size: 14px; }
QWidget#ActionPage QProgressBar#PlanListProgress { background: @soft@; border: none; border-radius: 3px; }
QWidget#ActionPage QProgressBar#PlanListProgress::chunk { background: @accent@; border-radius: 3px; }
QDialog#PlanDocumentDialog { background: @surface@; }
QDialog#PlanDocumentDialog QLabel#ActionSectionTitle { color: @text@; font-size: 21px; font-weight: 650; }
QDialog#PlanDocumentDialog QLabel#ActionFormError { color: @danger@; }
QWidget#ActionPage QPlainTextEdit#MarkdownPlanEditor { background: @canvas@; color: @text@; border: 1px solid @border@; border-radius: 10px; padding: 0px; font-size: 14px; selection-background-color: @accent_soft@; }
QWidget#ActionPage QWidget#MarkdownMetadata { background: @soft@; border: none; border-bottom: 1px solid @border@; }
QWidget#ActionPage QLabel#MarkdownHeaderNumbers { color: @muted@; font-size: 13px; background: transparent; }
QWidget#ActionPage QLabel#MarkdownHeaderText { color: @secondary@; font-size: 13px; background: transparent; }

/* Project workspace: layered sidebar, refined hero, editorial document canvas. */
QWidget#ProjectPage { background: @canvas@; }
QFrame#ProjectSidebar { background: @soft@; border: none; border-right: 1px solid @border@; border-radius: 0px; }
QWidget#ProjectDetail, QScrollArea#ProjectDetailScroll, QScrollArea#ProjectDetailScroll > QWidget > QWidget { background: @surface@; border: none; }
QFrame#ProjectHero { background: transparent; border: none; border-bottom: 1px solid @border@; border-radius: 0px; }
QLabel#ProjectName { font-size: 24px; font-weight: 700; color: @text@; }
QWidget#ProjectPage QLabel#ProjectIcon { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 @accent_top@,stop:1 @accent_bottom@); border-radius: 12px; }
QWidget#ProjectPage QLabel#ProjectListIcon { background: @accent_soft@; border: 1px solid @accent_border@; border-radius: 10px; }

/* Project header actions */
QWidget#ProjectPage QFrame#ProjectHero QPushButton#ProjectHeaderLink,
QWidget#ProjectPage QFrame#ProjectHero QToolButton#ProjectHeaderLink {
    background: @surface@;
    border: 1px solid @border@;
    border-radius: 8px;
    color: @secondary@;
    padding: 6px 13px;
    font-size: 12px;
    font-weight: 500;
    min-height: 20px;
}
QWidget#ProjectPage QFrame#ProjectHero QPushButton#ProjectHeaderLink:hover,
QWidget#ProjectPage QFrame#ProjectHero QToolButton#ProjectHeaderLink:hover {
    background: @soft@;
    border-color: @border_strong@;
    color: @text@;
}
QWidget#ProjectPage QFrame#ProjectHero QPushButton#ProjectHeaderLink:checked,
QWidget#ProjectPage QFrame#ProjectHero QToolButton#ProjectHeaderLink:checked {
    background: @accent_soft@;
    border-color: @accent@;
    color: @accent_ink@;
    font-weight: 600;
}
QWidget#ProjectPage QFrame#ProjectHero QPushButton#ProjectHeaderLink:disabled {
    background: @soft@;
    border-color: @border@;
    color: @disabled@;
}

/* Project filter chip */
QWidget#ProjectPage QToolButton#ProjectFilterChip {
    background: @surface@;
    color: @secondary@;
    border: 1px solid @border@;
    border-radius: 15px;
    padding: 5px 13px;
    font-size: 12px;
    font-weight: 500;
}
QWidget#ProjectPage QToolButton#ProjectFilterChip:checked {
    background: @accent_soft@;
    color: @accent_ink@;
    border-color: @accent_border@;
    font-weight: 600;
}
QWidget#ProjectPage QToolButton#ProjectFilterChip:hover:!checked {
    border-color: @border_strong@;
    color: @text@;
}

/* Project tabs */
QWidget#ProjectPage QTabWidget#ProjectTabs::pane { border: none; border-top: 1px solid @border@; background: @surface@; margin-top: -1px; }
QWidget#ProjectPage QTabWidget#ProjectTabs QTabBar { background: transparent; border: none; }
QWidget#ProjectPage QTabWidget#ProjectTabs QTabBar::tab {
    background: transparent;
    color: @muted@;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 11px 18px;
    margin-right: 4px;
    font-size: 13px;
    font-weight: 500;
}
QWidget#ProjectPage QTabWidget#ProjectTabs QTabBar::tab:hover:!selected {
    color: @text@;
    background: @soft@;
}
QWidget#ProjectPage QTabWidget#ProjectTabs QTabBar::tab:selected {
    color: @accent_ink@;
    border-bottom: 2px solid @accent@;
    font-weight: 650;
    background: transparent;
}

/* Project markdown & document surfaces */
QWidget#ProjectPage QTextBrowser#ProjectMarkdownPreview,
QWidget#ProjectPage QTextBrowser,
QWidget#ProjectPage QTextEdit {
    background: @surface@;
    border: 1px solid @border@;
    border-radius: 12px;
    padding: 14px 18px;
    color: @text@;
}
QWidget#ProjectPage QListWidget#ProjectNotesList {
    background: @soft@;
    border: 1px solid @border@;
    border-radius: 12px;
    padding: 8px;
}
QWidget#ProjectPage QListWidget#ProjectNotesList::item {
    padding: 10px 12px;
    margin: 2px 0px;
    border: 1px solid transparent;
    border-radius: 8px;
    color: @secondary@;
}
QWidget#ProjectPage QListWidget#ProjectNotesList::item:hover:!selected {
    background: @surface@;
    color: @text@;
}
QWidget#ProjectPage QListWidget#ProjectNotesList::item:selected {
    background: @surface@;
    border-color: @accent_border@;
    color: @accent_ink@;
    font-weight: 600;
}

/* Project overview */
QWidget#ProjectOverview { background: @surface@; }
QWidget#ProjectOverview QWidget { background: transparent; }
QWidget#ProjectOverview QFrame#ProjectOverviewCard {
    background: @surface@;
    border: none;
    border-top: 1px solid @border@;
    border-radius: 0px;
}
QWidget#ProjectOverview QLabel#TodaySectionTitle { font-size: 14px; color: @text@; font-weight: 650; }
QWidget#ProjectOverview QLabel#ProjectBriefText { font-size: 13px; color: @secondary@; }
QWidget#ProjectOverview QPushButton#ProjectTaskText { min-height: 25px; padding: 2px 4px; border: 1px solid transparent; background: transparent; text-align: left; font-size: 13px; color: @text@; }
QWidget#ProjectOverview QPushButton#ProjectTaskText:hover { color: @accent_ink@; background: @soft@; border-radius: 6px; }
QWidget#ProjectOverview QPushButton#ProjectTaskText:focus { border-color: @accent@; }
QWidget#ProjectOverview QPushButton#ProjectTaskText:disabled { color: @muted@; }
QWidget#ProjectOverview QLabel#ProjectTaskEmpty { color: @muted@; font-size: 12px; }

/* Status tiles */
QWidget#ProjectOverview QFrame#ProjectStatusTile { border: 1px solid @border@; border-radius: 10px; }
QWidget#ProjectOverview QFrame#ProjectStatusTile[tone="success"] { background: @success_soft@; }
QWidget#ProjectOverview QFrame#ProjectStatusTile[tone="accent"] { background: @accent_soft@; }
QWidget#ProjectOverview QFrame#ProjectStatusTile[tone="warning"] { background: @warning_soft@; }
QWidget#ProjectOverview QLabel#ProjectOverviewValue { font-size: 24px; font-weight: 700; }
QWidget#ProjectOverview QLabel#ProjectOverviewValue[tone="success"] { color: @success@; }
QWidget#ProjectOverview QLabel#ProjectOverviewValue[tone="accent"] { color: @accent@; }
QWidget#ProjectOverview QLabel#ProjectOverviewValue[tone="warning"] { color: @warning@; }
QWidget#ProjectOverview QProgressBar#ProjectProgress { background: @border@; border: none; border-radius: 3px; max-height: 6px; }
QWidget#ProjectOverview QProgressBar#ProjectProgress::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 @accent_top@,stop:1 @accent_bottom@); border-radius: 3px; }

/* Materials */
QWidget#ProjectOverview QFrame#ProjectMaterialRow {
    background: @soft@;
    border: 1px solid @border@;
    border-radius: 10px;
    margin: 2px 0px;
}
QWidget#ProjectOverview QFrame#ProjectMaterialRow:hover {
    background: @accent_soft@;
    border-color: @accent_border@;
}
QWidget#ProjectOverview QPushButton#ProjectMaterialName { font-size: 13px; font-weight: 500; color: @text@; }
QWidget#ProjectOverview QPushButton#ProjectMaterialName:hover { color: @accent_ink@; }
QWidget#ProjectOverview QLabel#ProjectMaterialMeta { font-size: 11px; color: @muted@; }

/* Side rail */
QWidget#ProjectOverview QWidget#ProjectContextRail { background: @soft@; border: 1px solid @border@; border-radius: 14px; }
QWidget#ProjectOverview QWidget#ProjectContextRail QFrame#ProjectOverviewCard { background: transparent; border-top: none; }
QWidget#ProjectOverview QLabel#ProjectPropertyValue { font-size: 12px; color: @text@; font-weight: 500; }
QWidget#ProjectOverview QLabel#ProjectLifecycleBadge { background: @accent_soft@; color: @accent_ink@; border: 1px solid @accent_border@; border-radius: 6px; padding: 2px 9px; font-size: 11px; font-weight: 600; }
QWidget#ProjectOverview QLabel#ProjectMilestoneTitle { font-size: 13px; color: @text@; font-weight: 500; }
QWidget#ProjectOverview QLabel#ProjectRowMeta { font-size: 11px; color: @muted@; }
QWidget#ProjectOverview QLabel#ProjectActivityTitle { font-size: 13px; color: @text@; font-weight: 600; }

/* Project task page */
QFrame#ProjectTaskCard { background: @surface@; border: 1px solid @border@; border-radius: 12px; }
QListWidget#ProjectTaskList { background: transparent; border: none; padding: 4px 0px; outline: none; }
QListWidget#ProjectTaskList::item {
    border: none;
    padding: 0px;
    margin: 3px 0px;
    background: transparent;
}
QListWidget#ProjectTaskList::item:selected {
    background: transparent;
}

QFrame#ProjectTaskItemCard {
    background: @surface@;
    border: 1px solid @border@;
    border-radius: 10px;
}
QFrame#ProjectTaskItemCard:hover {
    background: @soft@;
    border-color: @border_strong@;
}
QFrame#ProjectTaskItemCard[selected="true"] {
    background: @accent_soft@;
    border-color: @accent_border@;
}

QLabel#ProjectTaskItemTitle {
    font-size: 13px;
    font-weight: 600;
    color: @text@;
}
QLabel#ProjectTaskItemMeta {
    font-size: 11px;
    color: @muted@;
}

QToolButton#ProjectTaskItemStatusBtn {
    border-radius: 12px;
    padding: 4px 11px;
    font-size: 12px;
    font-weight: 500;
    min-height: 22px;
}
QToolButton#ProjectTaskItemStatusBtn[taskStatus="planned"] {
    background: @soft@;
    color: @secondary@;
    border: 1px solid @border@;
}
QToolButton#ProjectTaskItemStatusBtn[taskStatus="planned"]:hover {
    background: @surface@;
    border-color: @border_strong@;
    color: @text@;
}
QToolButton#ProjectTaskItemStatusBtn[taskStatus="active"] {
    background: @accent_soft@;
    color: @accent_ink@;
    border: 1px solid @accent_border@;
    font-weight: 600;
}
QToolButton#ProjectTaskItemStatusBtn[taskStatus="active"]:hover {
    background: @accent@;
    border-color: @accent@;
    color: #ffffff;
}
QToolButton#ProjectTaskItemStatusBtn[taskStatus="done"] {
    background: @success_soft@;
    color: @success@;
    border: 1px solid @success@;
    font-weight: 600;
}
QToolButton#ProjectTaskItemStatusBtn[taskStatus="done"]:hover {
    background: @success@;
    color: #ffffff;
}
"""
