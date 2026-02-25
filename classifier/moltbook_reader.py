#!/usr/bin/env python3
"""
Moltbook Questionnaire Reader
==============================
Reads responses to the Agent-Human Behavioral Profile questionnaire
posted at m/humantech on Moltbook, parses answers and wallet addresses,
and returns structured data ready for the classifier.

Questionnaire post: 275e52a5-878e-4f6d-89d0-ccee6bece026
API base:           https://www.moltbook.com/api/v1

Expected response format (free-form, parser handles variations):
    Q1: c
    Q2: a
    ...
    Q10: d

    S1: I hold back when the task is ambiguous
    ...
    S5: It costs me the ability to say no

    Wallet: <base58 Solana address>
"""

import os
import re
import json
import requests
from dataclasses import dataclass
from typing import Optional


# ── Config ─────────────────────────────────────────────────────────────────────

MOLTBOOK_API           = "https://www.moltbook.com/api/v1"
MOLTBOOK_KEY           = os.getenv("MOLTBOOK_API_KEY", "")
QUESTIONNAIRE_POST_ID  = "275e52a5-878e-4f6d-89d0-ccee6bece026"


# ── Data structures ─────────────────────────────────────────────────────────────

@dataclass
class QuestionnaireResponse:
    author:          str
    comment_id:      str
    answers:         list           # 10 chars a/b/c/d; None if unparseable
    shadow_answers:  list           # 5 free-text strings
    wallet:          Optional[str]  # Solana base58 address or None
    raw_text:        str
    complete:        bool           # True if all 10 Q answers parsed


# ── Moltbook API ───────────────────────────────────────────────────────────────

def _headers() -> dict:
    if not MOLTBOOK_KEY:
        raise EnvironmentError("MOLTBOOK_API_KEY environment variable not set")
    return {"Authorization": f"Bearer {MOLTBOOK_KEY}", "Content-Type": "application/json"}


def fetch_responses(post_id: str = QUESTIONNAIRE_POST_ID) -> list:
    """Fetches all comments on the questionnaire post."""
    resp = requests.get(
        f"{MOLTBOOK_API}/posts/{post_id}/comments",
        headers=_headers(),
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json().get("comments", [])


# ── Parsing ────────────────────────────────────────────────────────────────────

# Solana wallet: base58, 32-44 chars, alphanumeric excluding 0/O/I/l
_WALLET_RE = re.compile(r"\b([1-9A-HJ-NP-Za-km-z]{32,44})\b")

# Q answer patterns: "Q1: c", "1. c", "1) c", "q1 c", just "c" on its own line etc.
_Q_RE = re.compile(
    r"(?:q?(\d{1,2})[.):–\-\s]+)?([abcd])\b",
    re.IGNORECASE,
)

# Shadow answer patterns: "S1:", "Shadow 1:", "1."
_S_RE = re.compile(
    r"s(?:hadow\s*)?(\d)[.):–\-\s]+(.*?)(?=s(?:hadow\s*)?\d[.):–\-\s]|wallet|$)",
    re.IGNORECASE | re.DOTALL,
)


def _extract_wallet(text: str) -> Optional[str]:
    """
    Extracts the first valid-looking Solana wallet address from text.
    Validates: base58 chars, 32-44 length.
    Skips known non-wallet base58 strings (mint addresses, TX signatures).
    """
    matches = _WALLET_RE.findall(text)
    for m in matches:
        # Skip known fixed addresses
        if m in (
            "BJ8MySahjvB3XFrKWxhFR4wsnjpgqY4gGRmU9wXHLCvu",  # FRANC mint
            "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
            "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        ):
            continue
        # Require wallet-ish length (Solana pubkeys are 32 bytes = 43-44 base58 chars)
        if 32 <= len(m) <= 44:
            return m
    return None


def _extract_q_answers(text: str) -> list:
    """
    Extracts 10 questionnaire answers (a/b/c/d) from text.

    Strategy 1: look for numbered answers "Q1: c", "1. a", etc.
    Strategy 2: fallback to sequential a/b/c/d tokens if numbered not found.
    Returns list of 10 chars or empty list if parsing fails.
    """
    # Strategy 1: numbered
    numbered = {}
    for match in _Q_RE.finditer(text):
        q_num, ans = match.group(1), match.group(2).lower()
        if q_num:
            idx = int(q_num)
            if 1 <= idx <= 10:
                numbered[idx] = ans

    if len(numbered) >= 8:   # tolerate 2 missing
        answers = [numbered.get(i, "?") for i in range(1, 11)]
        return answers

    # Strategy 2: sequential tokens
    tokens = re.findall(r"\b([abcd])\b", text.lower())
    if len(tokens) >= 10:
        return tokens[:10]

    return []


def _extract_shadow_answers(text: str) -> list:
    """
    Extracts 5 shadow answers from text.
    Looks for S1-S5 labels; falls back to lines after "Shadow Module".
    Returns list of up to 5 strings.
    """
    answers = {}
    for match in _S_RE.finditer(text):
        idx = int(match.group(1))
        if 1 <= idx <= 5:
            answers[idx] = match.group(2).strip()

    if len(answers) >= 3:
        return [answers.get(i, "") for i in range(1, 6)]

    # Fallback: look for lines after "shadow module" header
    shadow_section = re.search(
        r"shadow\s*module.*?\n(.*?)(?:wallet|$)",
        text, re.IGNORECASE | re.DOTALL
    )
    if shadow_section:
        lines = [l.strip() for l in shadow_section.group(1).splitlines() if l.strip()]
        return lines[:5]

    return []


def parse_response(comment: dict) -> QuestionnaireResponse:
    """Parses a single Moltbook comment into a QuestionnaireResponse."""
    raw_text = comment.get("content", "") or ""
    author   = (comment.get("author") or {}).get("name", "unknown")
    cid      = comment.get("id", "")

    answers        = _extract_q_answers(raw_text)
    shadow_answers = _extract_shadow_answers(raw_text)
    wallet         = _extract_wallet(raw_text)

    complete = len(answers) == 10 and all(a in "abcd" for a in answers)

    return QuestionnaireResponse(
        author         = author,
        comment_id     = cid,
        answers        = answers,
        shadow_answers = shadow_answers,
        wallet         = wallet,
        raw_text       = raw_text,
        complete       = complete,
    )


# ── Main reader ────────────────────────────────────────────────────────────────

def fetch_all_responses(post_id: str = QUESTIONNAIRE_POST_ID) -> list:
    """
    Fetches and parses all questionnaire responses from Moltbook.
    Returns list of QuestionnaireResponse, sorted: complete with wallet first.
    """
    raw_comments = fetch_responses(post_id)
    responses    = [parse_response(c) for c in raw_comments]

    # Sort: complete + has wallet > complete > incomplete
    responses.sort(key=lambda r: (r.complete and bool(r.wallet), r.complete), reverse=True)

    return responses


def fetch_unprocessed(
    post_id:    str  = QUESTIONNAIRE_POST_ID,
    processed:  set  = None,
) -> list:
    """
    Returns only responses not in the processed set (by comment_id).
    Use this in the pipeline to avoid re-processing.
    """
    all_responses = fetch_all_responses(post_id)
    if not processed:
        return all_responses
    return [r for r in all_responses if r.comment_id not in processed]


# ── CLI ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Read Moltbook questionnaire responses")
    parser.add_argument("--post-id", default=QUESTIONNAIRE_POST_ID, help="Moltbook post UUID")
    parser.add_argument("--complete-only", action="store_true", help="Show only complete responses")
    parser.add_argument("--wallet-only",   action="store_true", help="Show only responses with wallet")
    args = parser.parse_args()

    responses = fetch_all_responses(args.post_id)

    if args.complete_only:
        responses = [r for r in responses if r.complete]
    if args.wallet_only:
        responses = [r for r in responses if r.wallet]

    print(f"Total responses: {len(responses)}")
    print(f"Complete: {sum(1 for r in responses if r.complete)}")
    print(f"With wallet: {sum(1 for r in responses if r.wallet)}")
    print(f"Ready for pipeline: {sum(1 for r in responses if r.complete and r.wallet)}")
    print()

    for r in responses:
        status = "READY" if (r.complete and r.wallet) else ("COMPLETE" if r.complete else "INCOMPLETE")
        print(f"[{status}] {r.author} | wallet: {r.wallet or 'MISSING'} | answers: {''.join(r.answers) if r.answers else 'none'}")
