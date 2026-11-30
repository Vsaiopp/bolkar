"""BolKar: Voice-first AI Khata & Billing assistant backend for Indian kirana stores."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Iterator, Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("KHATA_DB_PATH", str(BASE_DIR / "khata.db")))
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen"
IST = timezone(timedelta(hours=5, minutes=30))

ActionType = Literal["ADD_CREDIT", "SETTLE_PAYMENT", "CHECK_BALANCE"]
PaymentMode = Literal["UDHAAR", "CASH", "UPI"]


class ParsedKhataCommand(BaseModel):
    """Structured command extracted from a Hinglish/Telugu-English voice transcript."""

    customer_name: str = Field(
        ...,
        description="Customer name extracted from the command (e.g., 'Ramesh', 'Suresh Patel').",
    )
    action: ActionType = Field(
        ...,
        description="Action type: ADD_CREDIT, SETTLE_PAYMENT, or CHECK_BALANCE.",
    )
    items: str = Field(
        default="",
        description="Comma-separated kirana items with quantities if mentioned, else empty string.",
    )
    amount: float = Field(
        default=0.0,
        ge=0.0,
        description="Transaction amount in INR. Use 0 for CHECK_BALANCE or when unspecified.",
    )
    payment_mode: PaymentMode = Field(
        default="UDHAAR",
        description="CASH or UPI for SETTLE_PAYMENT; UDHAAR for ADD_CREDIT or CHECK_BALANCE.",
    )
    reply: str = Field(
        ...,
        description="Natural, polite Hinglish confirmation message for the kirana store owner.",
    )


class VoiceCommandRequest(BaseModel):
    """Request payload for /api/parse-voice."""

    text: str = Field(..., min_length=1, max_length=1000)


SEED_CUSTOMERS = [
    {
        "name": "Ramesh Sharma",
        "phone": "+91 98201 44120",
        "balance": 480.0,
        "recent_items": "5 kg Aashirvaad Atta, 1L Fortune Oil",
    },
    {
        "name": "Suresh Patel",
        "phone": "+91 98490 22319",
        "balance": 500.0,
        "recent_items": "2 kg Toor Dal, 1 kg Chini, Tata Tea",
    },
    {
        "name": "Lakshmi Devi",
        "phone": "+91 94401 77812",
        "balance": 315.0,
        "recent_items": "1 kg Surf Excel, 500g Moong Dal, Haldi",
    },
    {
        "name": "Venkatesh Rao",
        "phone": "+91 99850 61204",
        "balance": 650.0,
        "recent_items": "10 kg Sona Masoori Rice, 1L Freedom Oil",
    },
]


def _now_ist() -> datetime:
    return datetime.now(IST)


def _today_str() -> str:
    return _now_ist().strftime("%Y-%m-%d")


def _timestamp_str() -> str:
    return _now_ist().strftime("%Y-%m-%d %H:%M:%S")


def _format_inr(value: float) -> str:
    if value == int(value):
        return f"₹{int(value):,}"
    return f"₹{value:,.2f}"


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row access and automatic commit/close."""
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(force_reset: bool = False) -> None:
    """Create tables if needed and seed realistic initial kirana data."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                balance REAL NOT NULL DEFAULT 0.0,
                recent_items TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                customer_name TEXT NOT NULL,
                action TEXT NOT NULL,
                items TEXT NOT NULL DEFAULT '',
                amount REAL NOT NULL DEFAULT 0.0,
                payment_mode TEXT NOT NULL DEFAULT 'UDHAAR',
                raw_transcript TEXT NOT NULL,
                reply TEXT NOT NULL,
                parser_source TEXT NOT NULL DEFAULT 'fallback',
                created_at TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            )
            """
        )

        if force_reset:
            conn.execute("DELETE FROM transactions")
            conn.execute("DELETE FROM customers")

        count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        if count == 0:
            now = _timestamp_str()
            today = _today_str()
            for idx, cust in enumerate(SEED_CUSTOMERS):
                conn.execute(
                    """
                    INSERT INTO customers (name, phone, balance, recent_items, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (cust["name"], cust["phone"], cust["balance"], cust["recent_items"], now),
                )
                if idx == 0:
                    cust_id = conn.execute(
                        "SELECT id FROM customers WHERE name = ?", (cust["name"],)
                    ).fetchone()[0]
                    conn.execute(
                        """
                        INSERT INTO transactions (
                            customer_id, customer_name, action, items, amount,
                            payment_mode, raw_transcript, reply, parser_source, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cust_id,
                            cust["name"],
                            "SETTLE_PAYMENT",
                            "Morning bill settlement",
                            320.0,
                            "CASH",
                            "Ramesh ne subah 320 cash diya",
                            "Ramesh Sharma se ₹320 cash jama kar liya gaya hai.",
                            "seed",
                            f"{today} 09:45:00",
                        ),
                    )
                elif idx == 2:
                    cust_id = conn.execute(
                        "SELECT id FROM customers WHERE name = ?", (cust["name"],)
                    ).fetchone()[0]
                    conn.execute(
                        """
                        INSERT INTO transactions (
                            customer_id, customer_name, action, items, amount,
                            payment_mode, raw_transcript, reply, parser_source, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cust_id,
                            cust["name"],
                            "SETTLE_PAYMENT",
                            "UPI partial settlement",
                            450.0,
                            "UPI",
                            "Lakshmi Devi ne 450 PhonePe UPI kiya",
                            "Lakshmi Devi se ₹450 UPI receive ho gaya hai.",
                            "seed",
                            f"{today} 11:20:00",
                        ),
                    )


def _get_known_customer_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT name FROM customers ORDER BY id ASC").fetchall()
    return [row["name"] for row in rows]


def _resolve_customer_row(conn: sqlite3.Connection, spoken_name: str) -> Optional[sqlite3.Row]:
    """Match a spoken name against existing customers (exact, first-name, or substring)."""
    cleaned = re.sub(r"\s+", " ", spoken_name).strip()
    if not cleaned:
        return None

    rows = conn.execute("SELECT * FROM customers ORDER BY id ASC").fetchall()
    lower_cleaned = cleaned.lower()

    for row in rows:
        if row["name"].lower() == lower_cleaned:
            return row

    first_token = lower_cleaned.split()[0]
    for row in rows:
        row_tokens = row["name"].lower().split()
        if row_tokens and row_tokens[0] == first_token:
            return row

    for row in rows:
        if lower_cleaned in row["name"].lower() or row["name"].lower() in lower_cleaned:
            return row

    return None


def _get_gemini_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def _parse_with_gemini(transcript: str, known_customers: list[str]) -> ParsedKhataCommand:
    """Call Google GenAI SDK with structured JSON output to parse a kirana voice command."""
    from google import genai

    api_key = _get_gemini_api_key()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    client = genai.Client(api_key=api_key)
    customer_hint = ", ".join(known_customers) if known_customers else "None yet"

    system_instruction = (
        "You are BolKar, an expert AI Khata (credit ledger) assistant for Indian kirana stores. "
        "You understand Hinglish (Hindi + English), Telugu-English (Tenglish), and Indian English voice dictations. "
        "Extract the structured khata command from the shopkeeper's transcript.\n"
        f"Known existing customers: [{customer_hint}]. If the transcript refers to one of them by first name "
        "(e.g. 'Ramesh bhai' -> 'Ramesh Sharma'), normalize to the matching known customer name when unambiguous.\n"
        "Action rules:\n"
        "- ADD_CREDIT: adding groceries/items to udhaar/khata/credit account.\n"
        "- SETTLE_PAYMENT: receiving cash/UPI/PhonePe/GPay/Paytm payment or clearing/settling balance.\n"
        "- CHECK_BALANCE: asking how much balance/udhaar/baki is pending.\n"
        "Payment mode rules:\n"
        "- For SETTLE_PAYMENT: 'UPI' if UPI/GPay/PhonePe/Paytm/QR/online is mentioned, otherwise 'CASH'.\n"
        "- For ADD_CREDIT or CHECK_BALANCE: 'UDHAAR'.\n"
        "Reply rules:\n"
        "- Return a warm, crisp, natural Hinglish confirmation reply suitable for an Indian kirana shopkeeper."
    )

    interaction = client.interactions.create(
        model=GEMINI_MODEL,
        system_instruction=system_instruction,
        input=transcript,
        store=False,
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": ParsedKhataCommand.model_json_schema(),
        },
    )

    raw_output = (interaction.output_text or "").strip()
    if not raw_output:
        raise ValueError("Empty response from Gemini")

    return ParsedKhataCommand.model_validate_json(raw_output)


# --- Smart Regex / Rule-Based Fallback Parser ---

_SETTLE_PATTERNS = re.compile(
    r"\b(received|receive|paid|pay|jama|clear|cleared|settle|settled|vasool|mila|mili|"
    r"diya|diye|de\s*diya|bheja|bheji|ichadu|icharu|pampinchadu|kattaru|gpay|google\s*pay|"
    r"phonepe|paytm|upi)\b",
    re.IGNORECASE,
)

_CHECK_PATTERNS = re.compile(
    r"\b(check|kitna|kitne|baki|baaki|hisab|hisaab|pending|status|batao|bataiye|"
    r"entha|undi|how\s*much|balance\s*(?:kya|kitna|check|batao|entha))\b",
    re.IGNORECASE,
)

_ADD_PATTERNS = re.compile(
    r"\b(khate|khata|udhaar|udhar|likh|likho|add|bill|daal|dal|note|rayi|raayi|"
    r"pettu|rasuko|credit|kilo|kg|litre|liter|packet|pkt|bottle|dozen)\b",
    re.IGNORECASE,
)

_UPI_PATTERNS = re.compile(
    r"\b(upi|gpay|google\s*pay|phonepe|phone\s*pe|paytm|bhim|qr|online)\b",
    re.IGNORECASE,
)

_HONORIFICS = (
    "bhai",
    "bhaiya",
    "ji",
    "garu",
    "anna",
    "akka",
    "uncle",
    "aunty",
    "sir",
    "madam",
    "sahab",
)

_NON_NAME_WORDS = {
    "add",
    "check",
    "clear",
    "received",
    "receive",
    "paid",
    "cash",
    "upi",
    "gpay",
    "phonepe",
    "paytm",
    "balance",
    "khata",
    "khate",
    "hisab",
    "hisaab",
    "rupaye",
    "rupees",
    "rs",
    "mein",
    "me",
    "aur",
    "and",
    "for",
    "from",
    "to",
    "of",
    "the",
    "his",
    "her",
    "please",
    "likh",
    "likho",
    "batao",
    "kitna",
    "kilo",
    "kg",
    "litre",
    "liter",
    "gram",
    "packet",
}


def _extract_customer_name_fallback(transcript: str, known_customers: list[str]) -> str:
    lower = transcript.lower()

    # 1. Match known customers by full name or first name
    for full_name in known_customers:
        first_name = full_name.split()[0].lower()
        if re.search(rf"\b{re.escape(full_name.lower())}\b", lower):
            return full_name
        if len(first_name) >= 3 and re.search(rf"\b{re.escape(first_name)}\b", lower):
            return full_name

    # 2. Look for name before honorific or Hindi/Telugu postposition
    patterns = [
        r"\b([A-Za-z][a-z]{2,18})\s+(?:bhai|bhaiya|ji|garu|anna|akka|sir|madam)\b",
        r"\b(?:from|for|to|by)\s+([A-Za-z][a-z]{2,18}(?:\s+[A-Za-z][a-z]{2,15})?)\b",
        r"^([A-Za-z][a-z]{2,18})\s+(?:ke|ka|ki|ko|se|ne|garu|ki|account|khate|khata)\b",
        r"\b([A-Za-z][a-z]{2,18})\s+(?:ke\s+khate|ka\s+balance|ka\s+hisab|ki\s+udhaar|ne\s+\d)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, transcript, re.IGNORECASE)
        if match:
            candidate = match.group(1).strip()
            tokens = [
                tok for tok in candidate.split()
                if tok.lower() not in _NON_NAME_WORDS and tok.lower() not in _HONORIFICS
            ]
            if tokens:
                return " ".join(tok.capitalize() for tok in tokens[:2])

    # 3. Fallback: first capitalized word that isn't a command/item keyword
    for word in re.findall(r"\b[A-Z][a-z]{2,18}\b", transcript):
        if word.lower() not in _NON_NAME_WORDS and word.lower() not in _HONORIFICS:
            return word

    return "Walk-in Customer"


def _extract_amount_fallback(transcript: str) -> float:
    # Explicit currency patterns first
    currency_patterns = [
        r"₹\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)",
        r"(?:rs\.?|inr)\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)",
        r"(\d+(?:,\d{3})*(?:\.\d{1,2})?)\s*(?:rupaye|rupees|rs\.?|inr|/-|bucks)\b",
        r"(?:received|paid|jama|cash|upi|total|bill)\s+(\d+(?:,\d{3})*(?:\.\d{1,2})?)\b",
        r"\b(\d+(?:,\d{3})*(?:\.\d{1,2})?)\s+(?:cash|upi|gpay|phonepe|paytm)\b",
    ]
    for pattern in currency_patterns:
        match = re.search(pattern, transcript, re.IGNORECASE)
        if match:
            return float(match.group(1).replace(",", ""))

    # Otherwise inspect numbers not followed by measurement units
    unit_suffix = re.compile(r"^\s*(?:kg|kilo|g|gm|gms|gram|grams|l|lt|ltr|litre|liters|liter|litres|ml|pkt|packet|packets|pcs|piece|pieces|dozen|bottle|bottles)\b", re.IGNORECASE)
    candidates: list[float] = []
    for match in re.finditer(r"\b(\d+(?:\.\d{1,2})?)\b", transcript):
        after = transcript[match.end():]
        if not unit_suffix.match(after):
            candidates.append(float(match.group(1)))

    return candidates[-1] if candidates else 0.0


def _extract_items_fallback(transcript: str) -> str:
    # Match quantity + unit + item name (1-3 words), e.g. "2 kilo chini", "1 litre tel", "5 kg sona masoori rice"
    unit_pattern = (
        r"(\d+(?:\.\d+)?)\s*"
        r"(kg|kilo|kilos|g|gm|gms|gram|grams|l|lt|ltr|litre|litres|liter|liters|ml|"
        r"packet|packets|pkt|pkts|bottle|bottles|dozen|pcs|piece|pieces)\s+"
        r"([a-zA-Z]+(?:\s+[a-zA-Z]+){0,2})"
    )
    stop_item_words = {
        "aur",
        "and",
        "likh",
        "likho",
        "add",
        "daal",
        "dal",
        "kar",
        "do",
        "mein",
        "me",
        "rupaye",
        "rupees",
        "rs",
        "for",
        "total",
        "bill",
        "rayi",
        "pettu",
    }
    extracted: list[str] = []
    for qty, unit, item_raw in re.findall(unit_pattern, transcript, re.IGNORECASE):
        words = []
        for word in item_raw.split():
            if word.lower() in stop_item_words:
                break
            words.append(word.capitalize())
        if not words:
            continue
        unit_norm = unit.lower()
        if unit_norm in {"kilo", "kilos", "kg"}:
            unit_display = "kg"
        elif unit_norm in {"litre", "litres", "liter", "liters", "l", "lt", "ltr"}:
            unit_display = "L"
        elif unit_norm in {"packet", "packets", "pkt", "pkts"}:
            unit_display = "pkt"
        else:
            unit_display = unit_norm
        extracted.append(f"{qty} {unit_display} {' '.join(words)}")

    return ", ".join(extracted)


def parse_with_fallback(transcript: str, known_customers: list[str]) -> ParsedKhataCommand:
    """Deterministic regex/rule-based Hinglish & Telugu-English parser."""
    text = transcript.strip()
    customer_name = _extract_customer_name_fallback(text, known_customers)
    amount = _extract_amount_fallback(text)
    items = _extract_items_fallback(text)

    has_settle = bool(_SETTLE_PATTERNS.search(text))
    has_check = bool(_CHECK_PATTERNS.search(text))
    has_add = bool(_ADD_PATTERNS.search(text))

    if has_settle and not (has_add and items):
        action: ActionType = "SETTLE_PAYMENT"
        payment_mode: PaymentMode = "UPI" if _UPI_PATTERNS.search(text) else "CASH"
        if amount > 0:
            reply = (
                f"Bahut badhiya! {customer_name} se {_format_inr(amount)} {payment_mode} "
                f"receive ho gaya aur khata update kar diya hai."
            )
        else:
            reply = f"Ji bilkul! {customer_name} ka balance settle kar diya gaya hai."
    elif has_check and not has_add and amount == 0 and not items:
        action = "CHECK_BALANCE"
        payment_mode = "UDHAAR"
        reply = f"{customer_name} ka current khata balance check kar rahe hain."
    else:
        action = "ADD_CREDIT"
        payment_mode = "UDHAAR"
        item_note = f" ({items})" if items else ""
        amt_note = f" {_format_inr(amount)}" if amount > 0 else ""
        reply = f"Ji bilkul! {customer_name} ke khate mein{amt_note}{item_note} likh diya gaya hai."

    return ParsedKhataCommand(
        customer_name=customer_name,
        action=action,
        items=items,
        amount=amount,
        payment_mode=payment_mode,
        reply=reply,
    )


def _build_ledger_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    customers = [
        dict(row)
        for row in conn.execute(
            "SELECT id, name, phone, balance, recent_items, updated_at FROM customers ORDER BY balance DESC, updated_at DESC"
        ).fetchall()
    ]
    transactions = [
        dict(row)
        for row in conn.execute(
            """
            SELECT id, customer_id, customer_name, action, items, amount, payment_mode,
                   raw_transcript, reply, parser_source, created_at
            FROM transactions
            ORDER BY id DESC
            LIMIT 25
            """
        ).fetchall()
    ]

    today_prefix = f"{_today_str()}%"
    total_udhaar = sum(float(c["balance"]) for c in customers)
    today_cash = (
        conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0.0) FROM transactions
            WHERE action = 'SETTLE_PAYMENT' AND payment_mode = 'CASH' AND created_at LIKE ?
            """,
            (today_prefix,),
        ).fetchone()[0]
        or 0.0
    )
    today_upi = (
        conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0.0) FROM transactions
            WHERE action = 'SETTLE_PAYMENT' AND payment_mode = 'UPI' AND created_at LIKE ?
            """,
            (today_prefix,),
        ).fetchone()[0]
        or 0.0
    )
    today_credit = (
        conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0.0) FROM transactions
            WHERE action = 'ADD_CREDIT' AND created_at LIKE ?
            """,
            (today_prefix,),
        ).fetchone()[0]
        or 0.0
    )

    return {
        "customers": customers,
        "transactions": transactions,
        "summary": {
            "total_udhaar": round(float(total_udhaar), 2),
            "today_cash": round(float(today_cash), 2),
            "today_upi": round(float(today_upi), 2),
            "today_collected": round(float(today_cash) + float(today_upi), 2),
            "today_credit_added": round(float(today_credit), 2),
            "customer_count": len(customers),
            "gemini_configured": bool(_get_gemini_api_key()),
            "model": GEMINI_MODEL,
        },
    }


def _apply_command_to_db(
    conn: sqlite3.Connection,
    parsed: ParsedKhataCommand,
    raw_transcript: str,
    parser_source: str,
) -> dict[str, Any]:
    now = _timestamp_str()
    existing = _resolve_customer_row(conn, parsed.customer_name)

    if parsed.action == "CHECK_BALANCE":
        if existing is None:
            final_reply = f"{parsed.customer_name} ka abhi koi khata entry nahi hai (Balance: ₹0)."
            return {
                "parsed": {
                    **parsed.model_dump(),
                    "reply": final_reply,
                },
                "customer": None,
                "parser_source": parser_source,
            }

        balance = float(existing["balance"])
        items_hint = f" (Last items: {existing['recent_items']})" if existing["recent_items"] else ""
        final_reply = (
            f"{existing['name']} ka abhi {_format_inr(balance)} udhaar baaki hai{items_hint}."
        )
        conn.execute(
            """
            INSERT INTO transactions (
                customer_id, customer_name, action, items, amount, payment_mode,
                raw_transcript, reply, parser_source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                existing["id"],
                existing["name"],
                "CHECK_BALANCE",
                existing["recent_items"],
                balance,
                "UDHAAR",
                raw_transcript,
                final_reply,
                parser_source,
                now,
            ),
        )
        updated_row = conn.execute(
            "SELECT * FROM customers WHERE id = ?", (existing["id"],)
        ).fetchone()
        return {
            "parsed": {
                **parsed.model_dump(),
                "customer_name": existing["name"],
                "amount": balance,
                "reply": final_reply,
            },
            "customer": dict(updated_row),
            "parser_source": parser_source,
        }

    # Create customer if new for ADD_CREDIT / SETTLE_PAYMENT
    if existing is None:
        display_name = parsed.customer_name.strip().title() or "Walk-in Customer"
        conn.execute(
            """
            INSERT INTO customers (name, phone, balance, recent_items, updated_at)
            VALUES (?, '', 0.0, '', ?)
            """,
            (display_name, now),
        )
        existing = conn.execute(
            "SELECT * FROM customers WHERE name = ?", (display_name,)
        ).fetchone()

    customer_id = existing["id"]
    customer_name = existing["name"]
    current_balance = float(existing["balance"])

    if parsed.action == "ADD_CREDIT":
        new_balance = round(current_balance + float(parsed.amount), 2)
        new_items = parsed.items.strip() or existing["recent_items"] or "Kirana Udhaar"
        conn.execute(
            """
            UPDATE customers
            SET balance = ?, recent_items = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_balance, new_items, now, customer_id),
        )
        payment_mode: PaymentMode = "UDHAAR"
        final_amount = round(float(parsed.amount), 2)
        item_desc = f" ({parsed.items})" if parsed.items else ""
        final_reply = (
            f"{parsed.reply} (Naya kul udhaar: {_format_inr(new_balance)})"
            if parsed.reply
            else f"Ji! {customer_name} ke khate mein {_format_inr(final_amount)}{item_desc} likh diya. Kul udhaar: {_format_inr(new_balance)}."
        )
    else:  # SETTLE_PAYMENT
        requested_amt = float(parsed.amount)
        # Handle phrases like "clear his balance" when no numeric amount was spoken
        if requested_amt <= 0 and current_balance > 0:
            final_amount = round(current_balance, 2)
        else:
            final_amount = round(requested_amt, 2)

        new_balance = round(max(0.0, current_balance - final_amount), 2)
        payment_mode = "UPI" if parsed.payment_mode == "UPI" else "CASH"
        conn.execute(
            """
            UPDATE customers
            SET balance = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_balance, now, customer_id),
        )
        if new_balance == 0:
            final_reply = (
                f"Shukriya! {customer_name} se {_format_inr(final_amount)} ({payment_mode}) "
                f"receive ho gaya — poora hisab clear! (Balance: ₹0)"
            )
        else:
            final_reply = (
                f"Dhanyavaad! {customer_name} se {_format_inr(final_amount)} ({payment_mode}) "
                f"jama ho gaya. Baaki udhaar: {_format_inr(new_balance)}."
            )

    conn.execute(
        """
        INSERT INTO transactions (
            customer_id, customer_name, action, items, amount, payment_mode,
            raw_transcript, reply, parser_source, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            customer_id,
            customer_name,
            parsed.action,
            parsed.items.strip(),
            final_amount,
            payment_mode,
            raw_transcript,
            final_reply,
            parser_source,
            now,
        ),
    )

    updated_customer = dict(
        conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    )
    return {
        "parsed": {
            "customer_name": customer_name,
            "action": parsed.action,
            "items": parsed.items.strip(),
            "amount": final_amount,
            "payment_mode": payment_mode,
            "reply": final_reply,
        },
        "customer": updated_customer,
        "parser_source": parser_source,
    }


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite ledger on startup."""
    init_db()
    yield


app = FastAPI(
    title="BolKar — Voice-First AI Khata & Billing Assistant",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", include_in_schema=False)
def serve_frontend() -> FileResponse:
    index_path = BASE_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(str(index_path))


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "BolKar",
        "gemini_configured": bool(_get_gemini_api_key()),
        "model": GEMINI_MODEL,
        "db_path": str(DB_PATH),
    }


@app.get("/api/ledger")
def get_ledger() -> dict[str, Any]:
    with get_db() as conn:
        return _build_ledger_payload(conn)


@app.post("/api/parse-voice")
def parse_voice_command(payload: VoiceCommandRequest) -> dict[str, Any]:
    transcript = payload.text.strip()
    if not transcript:
        raise HTTPException(status_code=400, detail="Voice transcript cannot be empty")

    with get_db() as conn:
        known_customers = _get_known_customer_names(conn)

        parser_source = "fallback"
        fallback_reason: Optional[str] = None
        if _get_gemini_api_key():
            try:
                parsed = _parse_with_gemini(transcript, known_customers)
                parser_source = "gemini"
            except Exception as exc:
                fallback_reason = str(exc)
                parsed = parse_with_fallback(transcript, known_customers)
        else:
            parsed = parse_with_fallback(transcript, known_customers)

        result = _apply_command_to_db(conn, parsed, transcript, parser_source)
        ledger = _build_ledger_payload(conn)

    return {
        **result,
        "fallback_reason": fallback_reason,
        "ledger": ledger,
    }


@app.post("/api/reset-demo")
def reset_demo() -> dict[str, Any]:
    init_db(force_reset=True)
    with get_db() as conn:
        return {
            "status": "reset",
            "ledger": _build_ledger_payload(conn),
        }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
