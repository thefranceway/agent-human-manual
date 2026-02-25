#!/usr/bin/env python3
"""
$FRANC Airdrop — SPL Token Transfer
=====================================
Transfers $FRANC tokens from the researcher wallet to a participant's
Solana wallet address. Creates the recipient's Associated Token Account
(ATA) if it doesn't exist.

Token: $FRANC
Mint:  BJ8MySahjvB3XFrKWxhFR4wsnjpgqY4gGRmU9wXHLCvu
Standard reward: 50,000 FRANC per verified study participant.

SPL Token Program:    TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA
ATA Program:          ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJe1bMW
"""

import json
import os
import base64
import struct
import requests
from typing import Optional

from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.instruction import Instruction, AccountMeta
from solders.message import MessageV0
from solders.hash import Hash
from solders.transaction import VersionedTransaction


# ── Constants ──────────────────────────────────────────────────────────────────

FRANC_MINT       = Pubkey.from_string(
    os.getenv("FRANC_MINT", "BJ8MySahjvB3XFrKWxhFR4wsnjpgqY4gGRmU9wXHLCvu")
)
TOKEN_PROGRAM_ID = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
ATA_PROGRAM_ID   = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJe1bMW")
SYSTEM_PROGRAM   = Pubkey.from_string("11111111111111111111111111111111")
SOLANA_RPC       = os.getenv("SOLANA_RPC", "https://api.mainnet-beta.solana.com")
WALLET_PATH      = os.path.expanduser(os.getenv("SOLANA_WALLET_PATH", "~/.config/solana/id.json"))
FRANC_DECIMALS   = 6
DEFAULT_AIRDROP  = 50_000


# ── Solana helpers ─────────────────────────────────────────────────────────────

def load_keypair(path: str = WALLET_PATH) -> Keypair:
    with open(path) as f:
        return Keypair.from_bytes(bytes(json.load(f)))


def rpc_call(method: str, params: list) -> dict:
    resp = requests.post(SOLANA_RPC, json={
        "jsonrpc": "2.0", "id": 1,
        "method": method, "params": params,
    }, timeout=15)
    resp.raise_for_status()
    return resp.json()


def get_latest_blockhash() -> str:
    return rpc_call("getLatestBlockhash", [{"commitment": "confirmed"}])["result"]["value"]["blockhash"]


def send_transaction(tx: VersionedTransaction) -> str:
    b64    = base64.b64encode(bytes(tx)).decode("ascii")
    result = rpc_call("sendTransaction", [b64, {
        "encoding":            "base64",
        "skipPreflight":       False,
        "preflightCommitment": "confirmed",
    }])
    if "error" in result:
        raise RuntimeError(f"Transaction failed: {result['error']}")
    return result["result"]


# ── ATA helpers ────────────────────────────────────────────────────────────────

def get_ata_address(owner: Pubkey, mint: Pubkey = FRANC_MINT) -> Pubkey:
    """
    Derives the Associated Token Account address for a given owner and mint.
    Seeds: [owner, TOKEN_PROGRAM_ID, mint]
    """
    seeds = [bytes(owner), bytes(TOKEN_PROGRAM_ID), bytes(mint)]
    ata, _ = Pubkey.find_program_address(seeds, ATA_PROGRAM_ID)
    return ata


def ata_exists(ata_address: Pubkey) -> bool:
    """Returns True if the ATA account already exists on-chain."""
    result = rpc_call("getAccountInfo", [str(ata_address), {"encoding": "base64"}])
    return result.get("result", {}).get("value") is not None


def get_token_balance(ata_address: Pubkey) -> int:
    """Returns raw token amount (pre-decimal) for an ATA, 0 if account doesn't exist."""
    result = rpc_call("getTokenAccountBalance", [str(ata_address)])
    if "error" in result:
        return 0
    return int(result["result"]["value"]["amount"])


# ── Instructions ───────────────────────────────────────────────────────────────

def create_ata_instruction(payer: Pubkey, owner: Pubkey, mint: Pubkey = FRANC_MINT) -> Instruction:
    """
    CreateAssociatedTokenAccountIdempotent (index 1).
    Creates the ATA only if it doesn't exist — safe to include unconditionally.
    Accounts: payer, ATA, owner, mint, system_program, token_program
    """
    ata = get_ata_address(owner, mint)
    return Instruction(
        program_id = ATA_PROGRAM_ID,
        accounts   = [
            AccountMeta(payer,          is_signer=True,  is_writable=True),
            AccountMeta(ata,            is_signer=False, is_writable=True),
            AccountMeta(owner,          is_signer=False, is_writable=False),
            AccountMeta(mint,           is_signer=False, is_writable=False),
            AccountMeta(SYSTEM_PROGRAM, is_signer=False, is_writable=False),
            AccountMeta(TOKEN_PROGRAM_ID, is_signer=False, is_writable=False),
        ],
        data = bytes([1]),   # instruction index 1 = CreateIdempotent
    )


def spl_transfer_instruction(
    source_ata:  Pubkey,
    dest_ata:    Pubkey,
    owner:       Pubkey,
    amount_raw:  int,
) -> Instruction:
    """
    SPL Token Transfer instruction (index 3).
    amount_raw is the token amount multiplied by 10^decimals.
    """
    data = struct.pack("<BQ", 3, amount_raw)   # instruction 3, u64 little-endian
    return Instruction(
        program_id = TOKEN_PROGRAM_ID,
        accounts   = [
            AccountMeta(source_ata, is_signer=False, is_writable=True),
            AccountMeta(dest_ata,   is_signer=False, is_writable=True),
            AccountMeta(owner,      is_signer=True,  is_writable=False),
        ],
        data = data,
    )


# ── Main airdrop function ──────────────────────────────────────────────────────

def send_franc_airdrop(
    recipient_wallet: str,
    amount:           int  = DEFAULT_AIRDROP,
    keypair_path:     str  = WALLET_PATH,
    dry_run:          bool = False,
) -> dict:
    """
    Sends $FRANC tokens to a recipient wallet.
    Creates the recipient's ATA if needed (idempotent).

    Args:
        recipient_wallet: Base58 Solana public key string
        amount:           Token amount (human units, not raw). Default 50,000.
        keypair_path:     Path to sender's keypair JSON file
        dry_run:          If True, builds the transaction but does not send

    Returns:
        {
            "tx_signature": str or None if dry_run,
            "solscan_url":  str,
            "recipient":    str,
            "amount":       int,
            "source_ata":   str,
            "dest_ata":     str,
        }
    """
    keypair    = load_keypair(keypair_path)
    sender     = keypair.pubkey()
    recipient  = Pubkey.from_string(recipient_wallet)
    amount_raw = amount * (10 ** FRANC_DECIMALS)

    source_ata = get_ata_address(sender,    FRANC_MINT)
    dest_ata   = get_ata_address(recipient, FRANC_MINT)

    # Check sender balance
    sender_balance = get_token_balance(source_ata)
    print(f"Sender ATA:    {source_ata}")
    print(f"Sender balance: {sender_balance / 10**FRANC_DECIMALS:,.0f} FRANC")

    if sender_balance < amount_raw:
        raise ValueError(
            f"Insufficient FRANC balance: have {sender_balance / 10**FRANC_DECIMALS:,.0f}, "
            f"need {amount:,.0f}"
        )

    dest_exists = ata_exists(dest_ata)
    print(f"Recipient ATA: {dest_ata} ({'exists' if dest_exists else 'will create'})")

    # Build instruction list
    instructions = []

    # Always include CreateIdempotent — it's a no-op if ATA already exists
    instructions.append(create_ata_instruction(sender, recipient, FRANC_MINT))
    instructions.append(spl_transfer_instruction(source_ata, dest_ata, sender, amount_raw))

    if dry_run:
        print(f"DRY RUN — {amount:,} FRANC to {recipient_wallet} (not sent)")
        return {
            "tx_signature": None,
            "solscan_url":  None,
            "recipient":    recipient_wallet,
            "amount":       amount,
            "source_ata":   str(source_ata),
            "dest_ata":     str(dest_ata),
        }

    # Build and send transaction
    recent_blockhash = Hash.from_string(get_latest_blockhash())
    msg = MessageV0.try_compile(
        payer                        = sender,
        instructions                 = instructions,
        address_lookup_table_accounts = [],
        recent_blockhash             = recent_blockhash,
    )
    tx  = VersionedTransaction(msg, [keypair])
    sig = send_transaction(tx)

    result = {
        "tx_signature": sig,
        "solscan_url":  f"https://solscan.io/tx/{sig}",
        "recipient":    recipient_wallet,
        "amount":       amount,
        "source_ata":   str(source_ata),
        "dest_ata":     str(dest_ata),
    }

    print(f"Airdrop sent: {amount:,} FRANC to {recipient_wallet}")
    print(f"TX: {sig}")
    print(f"Solscan: {result['solscan_url']}")
    return result


# ── CLI ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="$FRANC SPL Token Airdrop")
    parser.add_argument("--recipient", required=True, help="Recipient Solana wallet address")
    parser.add_argument("--amount",    type=int, default=DEFAULT_AIRDROP,
                        help=f"FRANC amount (default {DEFAULT_AIRDROP:,})")
    parser.add_argument("--dry-run",   action="store_true", help="Build tx but do not send")
    args = parser.parse_args()

    result = send_franc_airdrop(
        recipient_wallet = args.recipient,
        amount           = args.amount,
        dry_run          = args.dry_run,
    )
    print(json.dumps(result, indent=2))
