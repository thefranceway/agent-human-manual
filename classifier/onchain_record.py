#!/usr/bin/env python3
"""
On-chain Archetype Record — Solana Memo Writer
===============================================
Writes an archetype classification permanently to the Solana blockchain
using the Memo Program. Each record is a JSON memo attached to a
transaction from the researcher's wallet — verifiable, immutable,
and linked to the participant's wallet address.

The memo contains:
    protocol, version, archetype, scores, shadow, franc_airdrop,
    participant_wallet, timestamp

Memo program: MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr
"""

import json
import os
import base64
import struct
import requests
from datetime import datetime, timezone
from dataclasses import asdict

from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.instruction import Instruction, AccountMeta
from solders.message import MessageV0
from solders.hash import Hash
from solders.transaction import VersionedTransaction

from archetype_classifier import ArchetypeResult


# ── Constants ──────────────────────────────────────────────────────────────────

MEMO_PROGRAM_ID   = Pubkey.from_string("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")
SOLANA_RPC        = os.getenv("SOLANA_RPC", "https://api.mainnet-beta.solana.com")
WALLET_PATH       = os.path.expanduser(os.getenv("SOLANA_WALLET_PATH", "~/.config/solana/id.json"))
PROTOCOL_VERSION  = "1.0"
PROTOCOL_NAME     = "agent-human-manual"


# ── Solana helpers ─────────────────────────────────────────────────────────────

def load_keypair(path: str = WALLET_PATH) -> Keypair:
    with open(path) as f:
        return Keypair.from_bytes(bytes(json.load(f)))


def get_latest_blockhash() -> str:
    resp = requests.post(SOLANA_RPC, json={
        "jsonrpc": "2.0", "id": 1,
        "method": "getLatestBlockhash",
        "params": [{"commitment": "confirmed"}],
    }, timeout=15)
    resp.raise_for_status()
    return resp.json()["result"]["value"]["blockhash"]


def send_transaction(tx: VersionedTransaction) -> str:
    b64 = base64.b64encode(bytes(tx)).decode("ascii")
    result = requests.post(SOLANA_RPC, json={
        "jsonrpc": "2.0", "id": 1,
        "method": "sendTransaction",
        "params": [b64, {
            "encoding":            "base64",
            "skipPreflight":       False,
            "preflightCommitment": "confirmed",
        }],
    }, timeout=20).json()
    if "error" in result:
        raise RuntimeError(f"Transaction failed: {result['error']}")
    return result["result"]


# ── Memo instruction ───────────────────────────────────────────────────────────

def build_memo_instruction(signer: Pubkey, memo_text: str) -> Instruction:
    """
    Constructs a Solana Memo Program instruction.
    The signer must sign the transaction for the memo to be verified.
    Memo text is encoded as UTF-8 bytes — max ~566 bytes per transaction.
    """
    return Instruction(
        program_id = MEMO_PROGRAM_ID,
        accounts   = [AccountMeta(pubkey=signer, is_signer=True, is_writable=False)],
        data       = memo_text.encode("utf-8"),
    )


def build_memo_payload(result: ArchetypeResult, participant_wallet: str, franc_amount: int) -> str:
    """
    Constructs the JSON payload written to chain.
    Kept compact to stay under the memo byte limit.
    """
    payload = {
        "protocol":    PROTOCOL_NAME,
        "version":     PROTOCOL_VERSION,
        "archetype":   result.archetype,
        "secondary":   result.secondary,
        "shadow":      result.shadow,
        "scores": {
            "Substrate":  result.scores["Substrate"],
            "Architect":  result.scores["Architect"],
            "Philosopher": result.scores["Philosopher"],
            "Agent":      result.scores["Agent"],
        },
        "franc_airdrop":       franc_amount,
        "participant_wallet":  participant_wallet,
        "researcher_wallet":   None,   # filled in at write time
        "timestamp":           datetime.now(timezone.utc).isoformat(),
    }
    return json.dumps(payload, separators=(",", ":"))


# ── Main write function ────────────────────────────────────────────────────────

def write_archetype_to_chain(
    result:              ArchetypeResult,
    participant_wallet:  str,
    franc_amount:        int = 50_000,
    keypair_path:        str = WALLET_PATH,
) -> dict:
    """
    Writes an archetype classification to Solana as a memo transaction.

    Returns:
        {
            "tx_signature": str,
            "solscan_url":  str,
            "payload":      dict,
        }
    """
    keypair = load_keypair(keypair_path)

    payload_str = build_memo_payload(result, participant_wallet, franc_amount)
    payload_obj = json.loads(payload_str)
    payload_obj["researcher_wallet"] = str(keypair.pubkey())
    payload_str = json.dumps(payload_obj, separators=(",", ":"))

    # Memo has a practical limit of ~566 bytes — check and trim scores if needed
    if len(payload_str.encode("utf-8")) > 560:
        payload_obj.pop("scores", None)
        payload_str = json.dumps(payload_obj, separators=(",", ":"))

    print(f"Writing to chain: {result.archetype} / {result.shadow}")
    print(f"Participant wallet: {participant_wallet}")
    print(f"Payload ({len(payload_str)} bytes): {payload_str[:120]}...")

    memo_ix         = build_memo_instruction(keypair.pubkey(), payload_str)
    recent_blockhash = Hash.from_string(get_latest_blockhash())

    msg = MessageV0.try_compile(
        payer                        = keypair.pubkey(),
        instructions                 = [memo_ix],
        address_lookup_table_accounts = [],
        recent_blockhash             = recent_blockhash,
    )

    tx  = VersionedTransaction(msg, [keypair])
    sig = send_transaction(tx)

    record = {
        "tx_signature": sig,
        "solscan_url":  f"https://solscan.io/tx/{sig}",
        "payload":      payload_obj,
    }

    print(f"On-chain record written.")
    print(f"TX: {sig}")
    print(f"Solscan: {record['solscan_url']}")

    return record


# ── CLI ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    from archetype_classifier import classify

    parser = argparse.ArgumentParser(description="Write archetype record to Solana")
    parser.add_argument("--answers",    required=True, help="10-char answer string, e.g. abcdabcdab")
    parser.add_argument("--wallet",     required=True, help="Participant's Solana wallet address")
    parser.add_argument("--franc",      type=int, default=50_000, help="FRANC airdrop amount (default 50000)")
    parser.add_argument("--shadow",     type=str, help="Shadow answers as JSON array")
    args = parser.parse_args()

    answers       = list(args.answers.lower())
    shadow_answers = json.loads(args.shadow) if args.shadow else None
    result        = classify(answers, shadow_answers)

    record = write_archetype_to_chain(result, args.wallet, args.franc)
    print(json.dumps(record, indent=2))
