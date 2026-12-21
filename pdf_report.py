"""
pdf_report.py — builds and encrypts the dual-balance financial report PDF.

Workflow
--------
1. reportlab writes the full PDF content to a temp file (plaintext).
2. load_pdf_config() reads password settings from:
      a. PDF_PASSWORD environment variable  (highest priority — Render)
      b. config/pdf_config.json             (local fallback)
3. If protection is enabled, pypdf clones the plaintext PDF into a new
   PdfWriter, calls writer.encrypt(password, algorithm="AES-256"), and
   writes the encrypted output to the final target path.
4. The encrypted file is opened again with PdfReader to verify:
      • reader.is_encrypted is True
      • the password successfully decrypts it
      • the page count matches the original
   If any check fails, every temp/output file is deleted and an exception
   is raised — an unencrypted PDF is NEVER silently delivered.
5. The plaintext temp file is deleted unconditionally.

AES-256 dependency
------------------
pypdf requires either the `cryptography` package (preferred) or
`pycryptodome` to perform AES encryption.  This is declared in
requirements.txt as `pypdf[crypto]`, which pulls in `cryptography`
automatically.  Without it, `writer.encrypt()` will raise an ImportError
at runtime.
"""

import json
import logging
import os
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
    """Raised when password protection is enabled but the password is invalid."""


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

    Returned dict always contains:
      "password_protection": bool
      "password":            str | None
      "encryption_level":    str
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
                "config/pdf_config.json is still the default placeholder. "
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
    Read the PDF at `src`, encrypt it with AES-256, write to `dest`,
    then verify the output is genuinely encrypted before returning.

    Uses the pypdf 4.x API:
        writer.encrypt(user_password, algorithm="AES-256")

    The `use_128bit` kwarg from the old PyPDF2 API is intentionally NOT
    used here — in pypdf 4.x it is silently ignored, causing the writer to
    fall back to RC4 (the insecure default) instead of AES-256.

    Requires the `cryptography` package (installed via pypdf[crypto]).

    Raises
    ------
    RuntimeError  — encryption failed or verification did not confirm
                    is_encrypted=True.  The password is never included in
                    the error message.
    """
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as exc:
        raise RuntimeError(
            "pypdf is not installed. Add 'pypdf[crypto]' to requirements.txt."
        ) from exc

    # ── Step 1: open the plaintext source ───────────────────────────────────
    try:
        reader = PdfReader(src)
    except Exception as exc:
        raise RuntimeError(
            f"Could not open source PDF for encryption: {type(exc).__name__}"
        ) from exc

    original_page_count = len(reader.pages)

    # ── Step 2: clone into a fresh writer ───────────────────────────────────
    # clone_from copies all pages and document structure in one call.
    try:
        writer = PdfWriter(clone_from=reader)
    except Exception as exc:
        raise RuntimeError(
            f"PdfWriter clone failed: {type(exc).__name__}"
        ) from exc

    # ── Step 3: apply AES-256 encryption ────────────────────────────────────
    # algorithm="AES-256" is the pypdf 4.x parameter — this is what actually
    # selects AES-256.  Passing use_128bit=False (old PyPDF2 API) is ignored
    # by pypdf 4.x and results in RC4 encryption instead.
    try:
        writer.encrypt(user_password=password, algorithm="AES-256")
    except Exception as exc:
        raise RuntimeError(
            f"writer.encrypt() failed: {type(exc).__name__}. "
            "Ensure pypdf[crypto] (the 'cryptography' package) is installed."
        ) from exc

    # ── Step 4: write encrypted output ──────────────────────────────────────
    try:
        with open(dest, "wb") as fh:
            writer.write(fh)
    except Exception as exc:
        raise RuntimeError(
            f"Could not write encrypted PDF: {type(exc).__name__}"
        ) from exc

    # ── Step 5: verify the output is genuinely encrypted ────────────────────
    # Do not trust that encrypt() succeeded — open the output file and
    # confirm is_encrypted, password acceptance, and page integrity.
    try:
        verify_reader = PdfReader(dest)

        if not verify_reader.is_encrypted:
            raise RuntimeError(
                "Verification failed: output PDF is NOT encrypted. "
                "Check that pypdf[crypto] is installed."
            )

        # decrypt() returns a DecryptionError / 0 on wrong password,
        # positive int on success.
        result = verify_reader.decrypt(password)
        if not result:
            raise RuntimeError(
                "Verification failed: encrypted PDF did not accept the password."
            )

        verified_pages = len(verify_reader.pages)
        if verified_pages != original_page_count:
            raise RuntimeError(
                f"Verification failed: page count mismatch "
                f"(original={original_page_count}, encrypted={verified_pages})."
            )

    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            f"Post-encryption verification error: {type(exc).__name__}"
        ) from exc

    logger.info(
        "PDF encrypted with AES-256 and verified (%d pages) → %s",
        original_page_count,
        dest,
    )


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
    config/pdf_config.json), the file is AES-256 encrypted and verified
    before this function returns.  If encryption or verification fails,
    all temp files and the target file are deleted, and an exception is
    raised — an unencrypted PDF is never silently delivered.

    Parameters
    ----------
    filepath : str  — destination path for the final (possibly encrypted) PDF.
    balance  : dict — from sheets_handler.get_balance().
    records  : list[dict] — transaction dicts, chronological order.

    Returns
    -------
    str — the filepath written (same as the `filepath` argument).
    """
    # Validate config up front — PdfConfigError raised here if the
    # placeholder password is still in place.
    cfg = load_pdf_config()

    if not cfg["password_protection"]:
        _build_pdf_content(filepath, balance, records)
        logger.info("PDF report written without encryption: %s", filepath)
        return filepath

    # Encryption path:
    #   plaintext → tmp_path  (reportlab output)
    #   tmp_path  → filepath  (AES-256 encrypted + verified)
    #   tmp_path  deleted unconditionally
    fd, tmp_path = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        _build_pdf_content(tmp_path, balance, records)
        _encrypt_pdf(tmp_path, filepath, cfg["password"])
    except Exception:
        # Ensure neither the plaintext temp nor a partial output reaches
        # the caller under any failure mode.
        for p in (tmp_path, filepath):
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    finally:
        # Always remove the plaintext temp file, even on success.
        try:
            os.remove(tmp_path)
        except OSError:
            pass

    return filepath
