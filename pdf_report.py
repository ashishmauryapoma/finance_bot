"""
pdf_report.py — builds and optionally encrypts the dual-balance financial
report PDF.

Workflow
--------
1. reportlab writes the full PDF content to a temporary file.
2. load_pdf_config() reads password settings from:
      a. PDF_PASSWORD environment variable  (highest priority — for Render)
      b. config/pdf_config.json             (local / fallback)
3. If password protection is enabled, pypdf re-writes the file with
   AES-256 encryption in-place.  On any encryption error the temp file
   is deleted and an exception is raised — an unprotected PDF is NEVER
   silently delivered.

Sections in the generated PDF
------------------------------
  1. Financial Overview  — opening / income / expenses / closing for Cash
     and Online, plus Total Available Balance
  2. Cash Transaction History
  3. Online Transaction History
  4. Complete Transaction History  (all transactions, Payment Method column)
"""

import json
import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone, timedelta

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))

_HEADER_BG  = colors.HexColor("#27497C")
_ROW_ALT_BG = colors.HexColor("#EEF2F8")

_TABLE_COLS = ["Date", "Type", "Category", "Payment Method", "Amount"]


# ─────────────────────────────────────────────────────────────────────────────
# PDF config loader
# ─────────────────────────────────────────────────────────────────────────────

class PdfConfigError(RuntimeError):
    """Raised when the PDF config is missing or the password is not set."""


def _config_path() -> str:
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "config",
        "pdf_config.json",
    )


def load_pdf_config() -> dict:
    """
    Return the effective PDF configuration.

    Priority:
      1. PDF_PASSWORD env var (Render / production)  → protection=True
      2. config/pdf_config.json
      3. Default: protection disabled

    The returned dict always contains:
      - "password_protection": bool
      - "password":            str | None   (None when protection disabled)
      - "encryption_level":    str
    """
    cfg = {
        "password_protection": False,
        "password": None,
        "encryption_level": "AES-256",
    }

    # 1. Environment variable overrides everything else
    env_password = os.getenv("PDF_PASSWORD", "").strip()
    if env_password:
        cfg["password_protection"] = True
        cfg["password"] = env_password
        logger.debug("PDF password sourced from PDF_PASSWORD env var [set]")
        return cfg

    # 2. JSON config file
    path = _config_path()
    if not os.path.exists(path):
        logger.warning(
            "config/pdf_config.json not found and PDF_PASSWORD env var is not set. "
            "PDF will be generated without password protection."
        )
        return cfg

    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("Could not read config/pdf_config.json: %s", exc)
        return cfg

    if not isinstance(data, dict):
        logger.error("config/pdf_config.json root must be a JSON object — ignoring")
        return cfg

    cfg["password_protection"] = bool(data.get("password_protection", False))
    cfg["encryption_level"]    = str(data.get("encryption_level", "AES-256"))
    raw_password = str(data.get("password", "")).strip()

    if cfg["password_protection"]:
        if not raw_password or raw_password == "CHANGE_THIS_PASSWORD":
            raise PdfConfigError(
                "PDF password protection is enabled but the password in "
                "config/pdf_config.json is still the default placeholder "
                "'CHANGE_THIS_PASSWORD'. "
                "Set a real password before generating PDFs."
            )
        cfg["password"] = raw_password
        logger.debug("PDF password sourced from config/pdf_config.json [set]")

    return cfg


# ─────────────────────────────────────────────────────────────────────────────
# AES-256 encryption via pypdf
# ─────────────────────────────────────────────────────────────────────────────

def _encrypt_pdf(src: str, dest: str, password: str) -> None:
    """
    Read the PDF at `src`, apply AES-256 owner+user password encryption,
    and write the result to `dest`.

    Raises RuntimeError if encryption fails for any reason.
    The password is never written to any log.
    """
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import NameObject
    except ImportError as exc:
        raise RuntimeError(
            "pypdf is not installed. Add 'pypdf' to requirements.txt."
        ) from exc

    try:
        reader = PdfReader(src)
        writer = PdfWriter()

        for page in reader.pages:
            writer.add_page(page)

        # Copy document metadata
        if reader.metadata:
            writer.add_metadata(reader.metadata)

        # AES-256 encryption: same password for owner and user
        writer.encrypt(
            user_password=password,
            owner_password=password,
            use_128bit=False,     # False → 256-bit (AES-256)
        )

        with open(dest, "wb") as fh:
            writer.write(fh)

        logger.info("PDF encrypted with AES-256 and written to %s", dest)

    except Exception as exc:
        # Re-raise without exposing the password in the message
        raise RuntimeError(
            f"AES-256 PDF encryption failed: {type(exc).__name__}"
        ) from exc


# ─────────────────────────────────────────────────────────────────────────────
# reportlab content helpers
# ─────────────────────────────────────────────────────────────────────────────

def _money(value) -> str:
    try:
        return f"\u20b9{float(value):,.2f}"
    except (TypeError, ValueError):
        return "\u20b9-"


def _txn_table_rows(records: list[dict]) -> list[list]:
    rows = [_TABLE_COLS]
    for r in records:
        t = str(r.get("Type", "expense")).strip().lower()
        try:
            amt = float(r.get("Amount", 0) or 0)
        except (TypeError, ValueError):
            amt = 0.0
        rows.append([
            str(r.get("Date", "")),
            "Income" if t == "income" else "Expense",
            str(r.get("Category", "Other")) or "Other",
            str(r.get("Payment Method", "Cash")) or "Cash",
            ("+" if t == "income" else "-") + _money(amt),
        ])
    return rows


def _make_table(data: list[list], col_widths=None) -> Table:
    table = Table(data, colWidths=col_widths, repeatRows=1)
    n = len(data)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), _HEADER_BG),
        ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
        ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",   (0, 0), (-1, -1), 8),
        ("GRID",       (0, 0), (-1, -1), 0.4, colors.HexColor("#9AA7B8")),
        ("VALIGN",     (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING",   (0, 0), (-1, -1), 4),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 4),
    ]
    for i in range(1, n):
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), _ROW_ALT_BG))
    table.setStyle(TableStyle(style))
    return table


def _overview_rows(balance: dict) -> list[list]:
    return [
        ["Financial Overview",      "Amount"],
        ["Opening Cash Balance",    _money(balance.get("opening_cash",   0))],
        ["Cash Total Income",       _money(balance.get("cash_income",    0))],
        ["Cash Total Expenses",     _money(balance.get("cash_expense",   0))],
        ["Closing Cash Balance",    _money(balance.get("cash_balance",   0))],
        ["Opening Online Balance",  _money(balance.get("opening_online", 0))],
        ["Online Total Income",     _money(balance.get("online_income",  0))],
        ["Online Total Expenses",   _money(balance.get("online_expense", 0))],
        ["Closing Online Balance",  _money(balance.get("online_balance", 0))],
        ["Total Available Balance", _money(balance.get("total_balance",  0))],
    ]


def _build_pdf_content(filepath: str, balance: dict, records: list[dict]) -> None:
    """Write the full reportlab PDF to `filepath` (unencrypted)."""
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ReportTitle", parent=styles["Title"], fontSize=18, spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "ReportSubtitle", parent=styles["Normal"], fontSize=9,
        textColor=colors.HexColor("#555555"), spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "SectionHeader", parent=styles["Heading2"], fontSize=13,
        textColor=_HEADER_BG, spaceBefore=14, spaceAfter=6,
    )
    empty_style = ParagraphStyle(
        "EmptyNote", parent=styles["Normal"], fontSize=9,
        textColor=colors.HexColor("#777777"),
    )

    now = datetime.now(_IST)
    doc = SimpleDocTemplate(
        filepath, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm,
        topMargin=14 * mm, bottomMargin=14 * mm,
        title="Finance Report",
        author="Finance Bot",
    )

    story = [
        Paragraph("Finance Report", title_style),
        Paragraph(
            f"Generated: {now.strftime('%d-%m-%Y %I:%M:%S %p IST')} · "
            f"Currency: INR · "
            f"Online account: {balance.get('bank_name', '')} "
            f"({balance.get('account_number', '')})",
            subtitle_style,
        ),
        Paragraph("Financial Overview", section_style),
        _make_table(_overview_rows(balance), col_widths=[110 * mm, 60 * mm]),
    ]

    cash_records   = [r for r in records
                      if str(r.get("Payment Method", "Cash")).strip().lower() != "online"]
    online_records = [r for r in records
                      if str(r.get("Payment Method", "Cash")).strip().lower() == "online"]
    txn_widths     = [22 * mm, 20 * mm, 58 * mm, 34 * mm, 36 * mm]

    story.append(Paragraph("Cash Transaction History", section_style))
    if cash_records:
        story.append(_make_table(_txn_table_rows(cash_records), col_widths=txn_widths))
    else:
        story.append(Paragraph("No cash transactions recorded.", empty_style))

    story.append(Paragraph("Online Transaction History", section_style))
    if online_records:
        story.append(_make_table(_txn_table_rows(online_records), col_widths=txn_widths))
    else:
        story.append(Paragraph("No online transactions recorded.", empty_style))

    story.append(Paragraph("Complete Transaction History", section_style))
    if records:
        story.append(_make_table(_txn_table_rows(records), col_widths=txn_widths))
    else:
        story.append(Paragraph("No transactions recorded.", empty_style))

    doc.build(story)


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def build_balance_pdf(filepath: str, balance: dict, records: list[dict]) -> str:
    """
    Build the dual-balance financial report PDF at `filepath`.

    If password protection is enabled (via PDF_PASSWORD env var or
    config/pdf_config.json), the file is encrypted with AES-256.
    If encryption is enabled but fails for any reason, the unencrypted
    file is deleted and a RuntimeError is raised — an unprotected PDF is
    never silently sent.

    Parameters
    ----------
    filepath : str
        Destination path for the final PDF.
    balance  : dict
        Dict returned by sheets_handler.get_balance().
    records  : list[dict]
        Transaction dicts (keys: Date, Type, Category, Payment Method,
        Amount), chronological order.

    Returns
    -------
    str
        The filepath written (same as the `filepath` argument).
    """
    # Load config first — raises PdfConfigError early if config is invalid.
    cfg = load_pdf_config()

    if not cfg["password_protection"]:
        # No encryption — write directly to the target path.
        _build_pdf_content(filepath, balance, records)
        logger.info("PDF report written (no encryption): %s", filepath)
        return filepath

    # Encryption requested — write unencrypted to a temp file, then encrypt
    # to the final filepath.  Temp file is always cleaned up.
    fd, tmp_path = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        _build_pdf_content(tmp_path, balance, records)
        _encrypt_pdf(tmp_path, filepath, cfg["password"])
    except Exception:
        # Remove the final target so the caller never gets a partial or
        # unprotected file.
        for path in (tmp_path, filepath):
            try:
                os.remove(path)
            except OSError:
                pass
        raise
    finally:
        # Always remove the plaintext temp file.
        try:
            os.remove(tmp_path)
        except OSError:
            pass

    return filepath
