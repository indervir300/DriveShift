"""Dark / light palettes and the application style sheet."""

from __future__ import annotations

from dataclasses import dataclass

ICON_FONT = "Segoe Fluent Icons, Segoe MDL2 Assets"


class Glyph:
    """Segoe Fluent / MDL2 icon code points (present on Windows 10 and 11)."""
    HOME = ""
    SCAN = ""
    LINK = ""
    HISTORY = ""
    DELETE = ""
    SETTINGS = ""
    INFO = ""
    FOLDER = ""
    OPEN = ""
    MOVE = ""
    UNDO = ""
    REFRESH = ""
    SHIELD = ""
    WARNING = ""
    CHECK = ""
    ERROR = ""
    DRIVE = ""
    ADD = ""
    REPAIR = ""
    CANCEL = ""
    THEME = ""
    BLOCKED = ""
    ARROW = ""
    SPARKLE = ""


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    sidebar: str
    card: str
    card_hover: str
    input: str
    border: str
    text: str
    muted: str
    accent: str
    accent_hover: str
    accent_text: str
    success: str
    warning: str
    danger: str
    track: str


DARK = Palette(
    name="dark", bg="#0f1216", sidebar="#13171d", card="#191e26", card_hover="#1f2530", input="#12161c",
    border="#272e3a", text="#e7eaf0", muted="#8a93a5", accent="#5b8cff", accent_hover="#7aa2ff",
    accent_text="#ffffff", success="#3ccf8e", warning="#f2b544", danger="#f0616d", track="#262d39")

LIGHT = Palette(
    name="light", bg="#f3f5f9", sidebar="#ffffff", card="#ffffff", card_hover="#f6f8fc", input="#ffffff",
    border="#e1e6ee", text="#18202c", muted="#5f6b7f", accent="#3567f0", accent_hover="#2a56d4",
    accent_text="#ffffff", success="#14965f", warning="#c9860a", danger="#d6394a", track="#e6eaf1")

CATEGORY_COLORS = ["#5b8cff", "#3ccf8e", "#f2b544", "#c77dff", "#ff7a59", "#2ec5d3",
                   "#f0616d", "#9bbf3a", "#e58fd6", "#6f7dff", "#40b4ff", "#d4a373"]

_current = DARK


def current() -> Palette:
    return _current


def set_current(p: Palette) -> None:
    global _current
    _current = p


def by_name(name: str) -> Palette:
    return LIGHT if name == "light" else DARK


def category_color(key: str) -> str:
    return CATEGORY_COLORS[sum(map(ord, key)) % len(CATEGORY_COLORS)]


def rgba(color: str, alpha: int) -> str:
    """Qt style sheets read 8-digit hex as #AARRGGBB, so spell out rgba()."""
    c = color.lstrip("#")
    return f"rgba({int(c[0:2], 16)}, {int(c[2:4], 16)}, {int(c[4:6], 16)}, {alpha})"


def stylesheet(p: Palette) -> str:
    return f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif; font-size: 10pt; color: {p.text}; }}
QMainWindow, QDialog, #Page, QStackedWidget {{ background: {p.bg}; }}
QToolTip {{ background: {p.card}; color: {p.text}; border: 1px solid {p.border}; padding: 6px; }}
#Sidebar {{ background: {p.sidebar}; border-right: 1px solid {p.border}; }}
#Brand {{ font-size: 15pt; font-weight: 700; }}
#BrandSub {{ color: {p.muted}; font-size: 8.5pt; }}
QPushButton#Nav {{
    text-align: left; padding: 9px 12px; border: none; border-radius: 8px;
    background: transparent; color: {p.muted}; font-size: 10.5pt;
}}
QPushButton#Nav:hover {{ background: {p.card_hover}; color: {p.text}; }}
QPushButton#Nav:checked {{ background: {p.card}; color: {p.text}; font-weight: 600; border-left: 3px solid {p.accent}; }}
#PageTitle {{ font-size: 20pt; font-weight: 700; }}
#PageSubtitle {{ color: {p.muted}; font-size: 10pt; }}
#SectionTitle {{ font-size: 12pt; font-weight: 600; }}
#Muted, QLabel[muted="true"] {{ color: {p.muted}; }}
#Card {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 12px; }}
#Card:hover {{ border-color: {rgba(p.accent, 0x55)}; }}
#StatValue {{ font-size: 20pt; font-weight: 700; }}
#BigSize {{ font-size: 14pt; font-weight: 700; }}
#ItemTitle {{ font-size: 10.5pt; font-weight: 600; }}
#Banner {{ border-radius: 10px; padding: 10px 14px; }}
#Banner[kind="warn"] {{ background: {rgba(p.warning, 0x22)}; border: 1px solid {rgba(p.warning, 0x88)}; }}
#Banner[kind="danger"] {{ background: {rgba(p.danger, 0x1f)}; border: 1px solid {rgba(p.danger, 0x99)}; }}
#Banner[kind="info"] {{ background: {rgba(p.accent, 0x1c)}; border: 1px solid {rgba(p.accent, 0x66)}; }}
#Banner[kind="ok"] {{ background: {rgba(p.success, 0x1c)}; border: 1px solid {rgba(p.success, 0x77)}; }}
QPushButton {{
    background: {p.card_hover}; border: 1px solid {p.border}; border-radius: 8px;
    padding: 7px 14px; font-weight: 500;
}}
QPushButton:hover {{ border-color: {p.accent}; }}
QPushButton:pressed {{ background: {p.border}; }}
QPushButton:disabled {{ color: {p.muted}; background: {p.card}; border-color: {p.border}; }}
QPushButton[primary="true"] {{ background: {p.accent}; color: {p.accent_text}; border: 1px solid {p.accent}; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: {p.accent_hover}; }}
QPushButton[primary="true"]:disabled {{ background: {p.track}; color: {p.muted}; border-color: {p.track}; }}
QPushButton[danger="true"] {{ background: {p.danger}; color: #ffffff; border: 1px solid {p.danger}; font-weight: 600; }}
QPushButton[danger="true"]:disabled {{ background: {p.track}; color: {p.muted}; border-color: {p.track}; }}
QPushButton[flat="true"] {{ background: transparent; border: none; color: {p.accent}; padding: 4px 8px; }}
QPushButton[flat="true"]:hover {{ text-decoration: underline; }}
QPushButton::menu-indicator {{ width: 0; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {{
    background: {p.input}; border: 1px solid {p.border}; border-radius: 8px; padding: 6px 10px;
    selection-background-color: {p.accent};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {p.accent}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {p.card}; border: 1px solid {p.border}; selection-background-color: {p.accent}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {p.muted}; background: {p.input}; }}
QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; image: none; }}
QProgressBar {{ background: {p.track}; border: none; border-radius: 5px; height: 10px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 5px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p.muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p.border}; border-radius: 4px; min-width: 30px; }}
QTableWidget, QTreeWidget, QListWidget {{
    background: {p.card}; border: 1px solid {p.border}; border-radius: 10px; gridline-color: transparent;
    alternate-background-color: {p.card_hover}; selection-background-color: {rgba(p.accent, 0x44)}; selection-color: {p.text};
}}
QTableWidget::item, QTreeWidget::item {{ padding: 6px; border: none; }}
QHeaderView::section {{
    background: {p.card}; color: {p.muted}; border: none; border-bottom: 1px solid {p.border};
    padding: 8px 6px; font-weight: 600;
}}
QTableCornerButton::section {{ background: {p.card}; border: none; }}
QMenu {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 7px 22px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p.accent}; color: {p.accent_text}; }}
QMenu::item:disabled {{ color: {p.muted}; }}
#Chip {{ border-radius: 9px; padding: 1px 8px; font-size: 8.5pt; font-weight: 600; }}
#Glyph {{ font-family: {ICON_FONT}; }}
#StatusBar {{ background: {p.sidebar}; border-top: 1px solid {p.border}; color: {p.muted}; }}
"""
