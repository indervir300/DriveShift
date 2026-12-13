"""Design tokens (colour, type, radius) and the application style sheet.

Neutral surfaces with a single accent colour; colour is reserved for state
(success / warning / danger). Sizes follow a 4 px grid.
"""

from __future__ import annotations

from dataclasses import dataclass

FONT = '"Segoe UI Variable", "Segoe UI", sans-serif'


@dataclass(frozen=True)
class Palette:
    name: str
    base: str            # content background
    sidebar: str
    surface: str         # cards, inputs, tables
    hover: str
    active: str
    border: str
    border_strong: str
    text: str
    text2: str           # secondary
    text3: str           # tertiary / placeholder
    accent: str
    accent_hover: str
    accent_text: str     # accent used as text on base/surface
    on_accent: str
    success: str
    warning: str
    danger: str
    track: str


DARK = Palette(
    name="dark", base="#111113", sidebar="#17171a", surface="#1a1a1d", hover="#222226", active="#2a2a2f",
    border="#2a2a30", border_strong="#3b3b42", text="#ededf0", text2="#a3a3ad", text3="#6f6f79",
    accent="#3b82f6", accent_hover="#5593f7", accent_text="#78a9ff", on_accent="#ffffff",
    success="#3fb950", warning="#d9a23a", danger="#f26a62", track="#2a2a30")

LIGHT = Palette(
    name="light", base="#f8f8f9", sidebar="#f1f1f3", surface="#ffffff", hover="#f2f2f4", active="#e9e9ec",
    border="#e4e4e8", border_strong="#d1d1d7", text="#18181b", text2="#55555e", text3="#8c8c96",
    accent="#2563eb", accent_hover="#1d4fd8", accent_text="#2563eb", on_accent="#ffffff",
    success="#1a7f37", warning="#a06a00", danger="#cf222e", track="#e6e6ea")

_current = DARK


def current() -> Palette:
    return _current


def set_current(p: Palette) -> None:
    global _current
    _current = p


def by_name(name: str) -> Palette:
    return LIGHT if name == "light" else DARK


def rgba(color: str, alpha: float) -> str:
    c = color.lstrip("#")
    return f"rgba({int(c[0:2], 16)}, {int(c[2:4], 16)}, {int(c[4:6], 16)}, {alpha})"


def _rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha})"


def state_color(state: str) -> str:
    p = current()
    return {"ok": p.success, "success": p.success, "warn": p.warning, "warning": p.warning,
            "danger": p.danger, "error": p.danger, "info": p.accent_text, "muted": p.text3}.get(state, p.text2)


def stylesheet(p: Palette) -> str:
    from .icons import icon_file

    check = icon_file("check", p.on_accent, 2.5)
    chevron = icon_file("chevron-down", p.text2, 2.0)
    return f"""
* {{ font-family: {FONT}; font-size: 13px; color: {p.text}; outline: none; }}
QMainWindow, QDialog {{ background: {p.base}; }}
QWidget#Content, QWidget#Page, QStackedWidget#Pages {{ background: {p.base}; }}
QToolTip {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border_strong}; padding: 5px 8px;
            border-radius: 6px; }}

/* ---- sidebar ---- */
#Sidebar {{ background: {p.sidebar}; border-right: 1px solid {p.border}; }}
#Sidebar[collapsed="true"] {{ border-right: 1px solid {p.border}; }}
#AppName {{ font-size: 14px; font-weight: 600; }}
#NavSection {{ color: {p.text3}; font-size: 11px; font-weight: 600; padding: 14px 10px 4px 10px; }}
QPushButton#Nav {{
    text-align: left; padding: 0 10px; min-height: 34px; border: none; border-radius: 6px;
    background: transparent; color: {p.text2}; font-size: 13px;
}}
QPushButton#Nav[sidebar_collapsed="true"] {{ text-align: center; padding: 0; }}
QPushButton#Nav:hover {{ background: {p.hover}; color: {p.text}; }}
QPushButton#Nav:checked {{ background: {p.active}; color: {p.text}; font-weight: 600; }}
QPushButton#Nav:focus {{ border: 1px solid {p.accent}; padding: 0 9px; }}
#SidebarFooter {{ border-top: 1px solid {p.border}; }}

/* ---- typography ---- */
QLabel[role="title"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="subtitle"] {{ color: {p.text2}; font-size: 13px; }}
QLabel[role="section"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="label"] {{ color: {p.text2}; font-size: 12px; font-weight: 500; }}
QLabel[role="caption"] {{ color: {p.text3}; font-size: 12px; }}
QLabel[role="secondary"] {{ color: {p.text2}; }}
QLabel[role="value"] {{ font-size: 26px; font-weight: 600; }}
QLabel[role="title2"] {{ font-size: 16px; font-weight: 600; }}
QLabel[role="herohead"] {{ font-size: 14px; font-weight: 600; background: transparent; }}
QLabel[role="metriccap"] {{ color: {p.text2}; font-size: 12px; background: transparent; }}
QLabel[role="metricval"] {{ font-size: 14px; font-weight: 600; background: transparent; }}
QLabel[role="size"] {{ font-size: 13px; font-weight: 600; }}
QLabel[role="strong"] {{ font-weight: 600; }}
QLabel[role="th"] {{ color: {p.text3}; font-size: 11px; font-weight: 600; }}
QLabel a {{ color: {p.accent_text}; }}

/* ---- surfaces ---- */
QFrame#Card {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
QFrame#HeroCard {{ border: 1px solid {p.border}; border-radius: 12px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {_rgba(p.accent, 0.13)}, stop:0.55 {p.surface},
                                stop:1 {p.surface}); }}
QFrame#HeroCard QLabel {{ background: transparent; }}
QFrame#PageSummary {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 10px; }}
QFrame#PageSummary QLabel {{ background: transparent; }}
QFrame#SummaryMetric {{ background: transparent; border: none; }}
QFrame#StatChip {{ background: {p.hover}; border: 1px solid {p.border}; border-radius: 10px; }}
QFrame#StatChip QLabel {{ background: transparent; }}
QFrame#SettingRow {{ background: transparent; border: none; }}
QFrame#Divider {{ background: {p.border}; border: none; max-height: 1px; min-height: 1px; }}
QFrame#Row {{ background: transparent; border: none; border-radius: 6px; }}
QFrame#Row:hover {{ background: {p.hover}; }}
QFrame#Row[selected="true"] {{ background: {p.active}; }}
QFrame#Callout {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px; }}
QFrame#Inspector {{ background: {p.surface}; border-left: 1px solid {p.border}; }}
QFrame#Footer {{ background: {p.base}; border-top: 1px solid {p.border}; }}
QFrame#Toast {{ background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 8px; }}

/* ---- buttons ---- */
QPushButton {{
    background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 6px;
    padding: 0 12px; min-height: 30px; font-weight: 500;
}}
QPushButton:hover {{ background: {p.hover}; }}
QPushButton:pressed {{ background: {p.active}; }}
QPushButton:focus {{ border-color: {p.accent}; }}
QPushButton:disabled {{ color: {p.text3}; background: transparent; border-color: {p.border}; }}
QPushButton[variant="primary"] {{ background: {p.accent}; border: 1px solid {p.accent}; color: {p.on_accent}; }}
QPushButton[variant="primary"]:hover {{ background: {p.accent_hover}; border-color: {p.accent_hover}; }}
QPushButton[variant="primary"]:disabled {{ background: {p.active}; border-color: {p.active}; color: {p.text3}; }}
QPushButton[variant="danger"] {{ background: {p.danger}; border: 1px solid {p.danger}; color: #ffffff; }}
QPushButton[variant="danger"]:hover {{ background: {rgba(p.danger, 0.88)}; }}
QPushButton[variant="danger"]:disabled {{ background: {p.active}; border-color: {p.active}; color: {p.text3}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; color: {p.text2}; }}
QPushButton[variant="ghost"]:hover {{ background: {p.hover}; color: {p.text}; }}
QPushButton[variant="ghost"]:disabled {{ color: {p.text3}; }}
QPushButton[variant="link"] {{ background: transparent; border: none; color: {p.accent_text}; padding: 0;
                               min-height: 20px; }}
QPushButton[variant="link"]:hover {{ text-decoration: underline; }}
QPushButton[iconOnly="true"] {{ padding: 0; min-width: 30px; max-width: 30px; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#GameRow {{ background: transparent; border: 1px solid transparent; border-radius: 8px;
                       padding: 0; min-height: 54px; }}
QPushButton#GameRow:hover {{ background: {p.hover}; }}
QPushButton#GameRow[selected="true"], QPushButton#GameRow:pressed {{
    background: {p.active}; border-color: {p.border_strong};
}}
QPushButton#GameRow:focus {{ border-color: {p.accent}; }}

/* ---- inputs ---- */
QLineEdit, QSpinBox, QComboBox {{
    background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 6px;
    padding: 0 10px; min-height: 30px; selection-background-color: {rgba(p.accent, 0.35)};
    selection-color: {p.text};
}}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover {{ border-color: {p.text3}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {p.accent}; }}
QLineEdit[search="true"] {{ padding-left: 30px; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url({chevron}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 6px; padding: 4px;
    selection-background-color: {p.active}; selection-color: {p.text}; outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {p.border_strong};
                        background: {p.surface}; }}
QCheckBox::indicator:hover {{ border-color: {p.text3}; }}
QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; image: url({check}); }}
QPlainTextEdit {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px; padding: 8px;
                  font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; color: {p.text2}; }}

/* ---- progress ---- */
QProgressBar {{ background: {p.track}; border: none; border-radius: 2px; max-height: 4px; min-height: 4px;
                color: transparent; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 2px; }}
QProgressBar#Thin {{ background: transparent; max-height: 2px; min-height: 2px; border-radius: 0; }}
QProgressBar#Thin::chunk {{ border-radius: 0; }}

/* ---- scroll ---- */
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 2px 2px 0; }}
QScrollBar::handle:vertical {{ background: {p.border_strong}; border-radius: 3px; min-height: 32px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {p.text3}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0 2px 2px 2px; }}
QScrollBar::handle:horizontal {{ background: {p.border_strong}; border-radius: 3px; min-width: 32px; margin: 2px 0; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ width: 0; height: 0;
    background: none; }}

/* ---- tables ---- */
QTableWidget {{
    background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px; gridline-color: transparent;
    selection-background-color: {p.active}; selection-color: {p.text};
}}
QTableWidget::item {{ padding: 0 10px; border-bottom: 1px solid {p.border}; }}
QTableWidget::item:hover {{ background: {p.hover}; }}
QTableWidget::item:selected {{ background: {p.active}; color: {p.text}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {p.surface}; color: {p.text3}; border: none; border-bottom: 1px solid {p.border};
    padding: 0 10px; height: 34px; font-size: 11px; font-weight: 600; text-align: left;
}}
QTableCornerButton::section {{ background: {p.surface}; border: none; }}

/* ---- grid view cards ---- */
QFrame#Card[flat="true"] {{ background: transparent; border: none; }}
QFrame#Tile {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
QFrame#Tile:hover {{ border-color: {p.border_strong}; background: {p.hover}; }}
QFrame#Tile[selected="true"] {{ background: {p.active}; border: 1px solid {p.accent}; }}
QFrame#Tile QLabel {{ background: transparent; }}
QFrame#InfoTile {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
QFrame#InfoTile:hover {{ border-color: {p.border_strong}; background: {p.hover}; }}
QFrame#InfoTile QLabel {{ background: transparent; }}
QLabel[role="metric"] {{ font-size: 20px; font-weight: 600; }}
QPushButton#GameTile {{ background: {p.base}; border: 1px solid {p.border}; border-radius: 10px; text-align: left;
    padding: 0; min-height: 196px; max-height: 196px; }}
QPushButton#GameTile:hover {{ background: {p.hover}; border-color: {p.border_strong}; }}
QPushButton#GameTile[selected="true"], QPushButton#GameTile:pressed {{ background: {p.active};
    border-color: {p.accent}; }}
QPushButton#GameTile:focus {{ border-color: {p.accent}; }}
QPushButton#GameTile QLabel {{ background: transparent; }}

/* ---- drives page: borderless like File Explorer, highlight only on hover / selection ---- */
QFrame#DriveTile {{ background: transparent; border: none; border-radius: 8px; }}
QFrame#DriveTile:hover {{ background: {p.hover}; }}
QFrame#DriveTile:focus {{ background: {p.hover}; }}
QFrame#DriveTile[selected="true"] {{ background: {p.active}; }}
QFrame#DriveTile QLabel {{ background: transparent; }}

/* ---- background activity ---- */
QPushButton#ActivityPill {{ background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 17px;
    min-height: 34px; max-height: 34px; padding: 0; }}
QPushButton#ActivityPill:hover {{ background: {p.hover}; }}
QLabel#ActivityPillText {{ font-weight: 600; background: transparent; }}
QFrame#ActivityPanel {{ background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 10px; }}
QFrame#ActivityPanel QLabel {{ background: transparent; }}

/* ---- sidebar extras ---- */
QScrollArea#NavScroll, QWidget#NavHost {{ background: transparent; }}
QFrame#NavRule {{ background: {p.border}; border: none; min-height: 1px; max-height: 1px; margin: 8px 12px; }}
QTreeWidget#SizeTree {{
    background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px; outline: none;
    selection-background-color: {p.active}; selection-color: {p.text};
}}
QTreeWidget#SizeTree::item {{ height: 28px; border-bottom: 1px solid {p.border}; }}
QTreeWidget#SizeTree::item:hover {{ background: {p.hover}; }}
QTreeWidget#SizeTree::item:selected {{ background: {p.active}; color: {p.text}; }}

/* ---- menus ---- */
QMenu {{ background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 16px 6px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: {p.hover}; }}
QMenu::item:disabled {{ color: {p.text3}; }}
QMenu::separator {{ height: 1px; background: {p.border}; margin: 4px 6px; }}
QMenu::icon {{ padding-left: 6px; }}
"""
