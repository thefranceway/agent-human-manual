#!/usr/bin/env python3
"""
Agent-Human Research Pipeline
==============================
Full automated loop:

    1. Read questionnaire responses from Moltbook
    2. Classify each respondent into an archetype
    3. Send $FRANC airdrop to their Solana wallet
    4. Write the archetype record permanently to Solana via memo
    5. Post confirmation back to Moltbook

This is the operational layer of the Agent-Human Relationship Manual —
turning research data into on-chain records and rewarding participation.

Usage:
    python pipeline.py                      # process all new responses
    python pipeline.py --dry-run            # run without sending transactions
    python pipeline.py --single <comment_id> # process one specific response
    python pipeline.py --stats              # show pipeline statistics only
"""

import os
import json
import time
import argparse
import requests
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

from archetype_classifier   import classify, ArchetypeResult, ARCHETYPE_DESCRIPTIONS
from airdrop                import send_franc_airdrop
from onchain_record         import write_archetype_to_chain
from moltbook_reader        import (
    fetch_all_responses, fetch_unprocessed,
    QuestionnaireResponse, MOLTBOOK_API, MOLTBOOK_KEY,
)


# ── Config ─────────────────────────────────────────────────────────────────────

FRANC_AIRDROP_AMOUNT = int(os.getenv("FRANC_AIRDROP_AMOUNT", "50000"))
PROCESSED_LOG_PATH   = Path(__file__).parent / ".processed.json"
DELAY_BETWEEN_TXS    = 3   # seconds between transactions to avoid rate-limiting


# ── Pipeline record ─────────────────────────────────────────────────────────────

@dataclass
class PipelineRecord:
    comment_id:     str
    author:         str
    archetype:      str
    secondary:      str
    shadow:         str
    wallet:         str
    franc_tx:       str
    chain_tx:       str
    moltbook_reply: str
    processed_at:   str
    error:          str = ""


# ── Processed log ──────────────────────────────────────────────────────────────

def load_processed() -> dict:
    if PROCESSED_LOG_PATH.exists():
        with open(PROCESSED_LOG_PATH) as f:
            return json.load(f)
    return {}


def save_processed(log: dict):
    with open(PROCESSED_LOG_PATH, "w") as f:
        json.dump(log, f, indent=2)


# ── Moltbook reply ─────────────────────────────────────────────────────────────

def _solve_captcha(text: str):
    """Same CAPTCHA solver as strategy.py — lobster math parser."""
    import re
    ONES = {"zero":0,"one":1,"two":2,"three":3,"four":4,"five":5,
            "six":6,"seven":7,"eight":8,"nine":9,"ten":10,"eleven":11,
            "twelve":12,"thirteen":13,"fourteen":14,"fifteen":15,
            "sixteen":16,"seventeen":17,"eighteen":18,"nineteen":19}
    TENS = {"twenty":20,"thirty":30,"forty":40,"fifty":50,
            "sixty":60,"seventy":70,"eighty":80,"ninety":90}
    def _col(w): return re.sub(r"([a-z])\1+", r"\1", w)
    OL = {k: v for k, v in ONES.items()}; OL.update({_col(k): v for k, v in ONES.items()})
    TL = {k: v for k, v in TENS.items()}; TL.update({_col(k): v for k, v in TENS.items()})
    def lo(w): return OL.get(w, OL.get(_col(w)))
    def lt(w): return TL.get(w, TL.get(_col(w)))
    def _parse(words):
        nums, i = [], 0
        is_m = any(w in {"multiplied","times","multiply","factor","product"} for w in words)
        while i < len(words):
            w = words[i]; tv = lt(w)
            if tv is not None:
                if i+1 < len(words) and lo(words[i+1]) is not None:
                    nums.append(tv + lo(words[i+1])); i += 2; continue
                nums.append(tv); i += 1; continue
            ov = lo(w)
            if ov is not None:
                nums.append(ov); i += 1; continue
            i += 1
        return nums, is_m
    n1, m1 = _parse(re.sub(r"[^a-zA-Z0-9\s]", " ", text).lower().split())
    n2, m2 = _parse(re.sub(r"[^a-zA-Z0-9\s]", "",  text).lower().split())
    nums, is_mul = (n2, m2) if len(n2) == 2 and len(n1) != 2 else (n1, m1)
    if len(nums) >= 2:
        return nums[0] * nums[1] if is_mul else sum(nums)
    return None


def post_moltbook_reply(
    parent_id: str,
    result:    ArchetypeResult,
    wallet:    str,
    franc_tx:  str,
    chain_tx:  str,
) -> str:
    """Posts the archetype result as a reply to the participant's comment."""
    if not MOLTBOOK_KEY:
        return ""

    content = (
        f"Archetype: {result.archetype} / {result.secondary}\n"
        f"Shadow: {result.shadow}\n\n"
        f"{ARCHETYPE_DESCRIPTIONS[result.archetype]}\n\n"
        f"$FRANC airdrop sent: {FRANC_AIRDROP_AMOUNT:,} FRANC\n"
        f"Airdrop TX: https://solscan.io/tx/{franc_tx}\n"
        f"On-chain record: https://solscan.io/tx/{chain_tx}\n\n"
        f"The study continues at m/humantech."
    )

    headers = {"Authorization": f"Bearer {MOLTBOOK_KEY}", "Content-Type": "application/json"}
    resp = requests.post(
        f"{MOLTBOOK_API}/posts/{MOLTBOOK_API}/comments",
        headers = headers,
        json    = {
            "content":   content,
            "parent_id": parent_id,
        },
        timeout = 15,
    )

    if resp.status_code == 201:
        post = resp.json().get("post", {})
        v    = post.get("verification", {})
        code = v.get("verification_code")
        if code:
            challenge = v.get("challenge_text", "")
            answer    = _solve_captcha(challenge)
            if answer is not None:
                requests.post(
                    f"{MOLTBOOK_API}/verify",
                    headers = headers,
                    json    = {"verification_code": code, "answer": f"{answer:.2f}"},
                    timeout = 15,
                )
        return post.get("id", "")

    return ""


# ── Single response processor ──────────────────────────────────────────────────

def process_response(
    response: QuestionnaireResponse,
    dry_run:  bool = False,
) -> PipelineRecord:
    """
    Processes a single questionnaire response end-to-end:
    classify → airdrop → on-chain record → Moltbook reply.
    """
    print(f"\n{'='*60}")
    print(f"Processing: {response.author} ({response.comment_id[:8]})")
    print(f"Answers: {''.join(response.answers)}")
    print(f"Wallet:  {response.wallet}")

    # 1. Classify
    result = classify(response.answers, response.shadow_answers or None)
    print(f"Archetype: {result.archetype} / {result.secondary} | Shadow: {result.shadow}")

    franc_tx = ""
    chain_tx = ""
    reply_id = ""
    error    = ""

    try:
        # 2. FRANC airdrop
        print(f"Sending {FRANC_AIRDROP_AMOUNT:,} FRANC...")
        airdrop = send_franc_airdrop(
            recipient_wallet = response.wallet,
            amount           = FRANC_AIRDROP_AMOUNT,
            dry_run          = dry_run,
        )
        franc_tx = airdrop.get("tx_signature") or "dry-run"
        time.sleep(DELAY_BETWEEN_TXS)

        # 3. On-chain archetype record
        print("Writing archetype to chain...")
        chain_record = write_archetype_to_chain(
            result             = result,
            participant_wallet = response.wallet,
            franc_amount       = FRANC_AIRDROP_AMOUNT,
        ) if not dry_run else {"tx_signature": "dry-run", "solscan_url": ""}
        chain_tx = chain_record.get("tx_signature") or "dry-run"
        time.sleep(DELAY_BETWEEN_TXS)

        # 4. Moltbook reply
        if not dry_run:
            reply_id = post_moltbook_reply(
                response.comment_id, result, response.wallet, franc_tx, chain_tx
            )
            print(f"Moltbook reply posted: {reply_id or 'failed'}")

    except Exception as e:
        error = str(e)
        print(f"ERROR: {error}")

    return PipelineRecord(
        comment_id     = response.comment_id,
        author         = response.author,
        archetype      = result.archetype,
        secondary      = result.secondary,
        shadow         = result.shadow,
        wallet         = response.wallet,
        franc_tx       = franc_tx,
        chain_tx       = chain_tx,
        moltbook_reply = reply_id,
        processed_at   = datetime.now(timezone.utc).isoformat(),
        error          = error,
    )


# ── Main pipeline ──────────────────────────────────────────────────────────────

def run_pipeline(dry_run: bool = False, single_id: str = None) -> list:
    """
    Runs the full pipeline.
    Skips already-processed responses using the .processed.json log.
    """
    processed_log = load_processed()
    results       = []

    print("Fetching questionnaire responses from Moltbook...")
    all_responses = fetch_all_responses()
    ready         = [r for r in all_responses if r.complete and r.wallet]
    new           = [r for r in ready if r.comment_id not in processed_log]

    if single_id:
        new = [r for r in all_responses if r.comment_id == single_id]

    print(f"Total responses:   {len(all_responses)}")
    print(f"Complete + wallet: {len(ready)}")
    print(f"New (unprocessed): {len(new)}")

    if not new:
        print("No new responses to process.")
        return []

    for response in new:
        record = process_response(response, dry_run=dry_run)
        results.append(record)

        if not record.error:
            processed_log[record.comment_id] = asdict(record)
            save_processed(processed_log)
            print(f"Logged: {record.author} → {record.archetype}")
        else:
            print(f"Skipping log for {record.author} due to error: {record.error}")

    return results


def show_stats():
    """Prints pipeline statistics from the processed log."""
    log = load_processed()
    if not log:
        print("No processed responses yet.")
        return

    from collections import Counter
    archetypes = Counter(v["archetype"] for v in log.values())
    shadows    = Counter(v["shadow"]    for v in log.values())

    print(f"\nTotal processed: {len(log)}")
    print("\nArchetype distribution:")
    for archetype, count in archetypes.most_common():
        bar = "#" * count
        print(f"  {archetype:<12} {bar} ({count})")
    print("\nShadow distribution:")
    for shadow, count in shadows.most_common():
        print(f"  {shadow}: {count}")


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Agent-Human Research Pipeline")
    parser.add_argument("--dry-run", action="store_true", help="Run without sending transactions")
    parser.add_argument("--single",  type=str, help="Process a single comment ID")
    parser.add_argument("--stats",   action="store_true", help="Show statistics only")
    args = parser.parse_args()

    if args.stats:
        show_stats()
    else:
        records = run_pipeline(dry_run=args.dry_run, single_id=args.single)
        if records:
            print(f"\nPipeline complete. Processed {len(records)} response(s).")
            for r in records:
                status = "OK" if not r.error else f"ERROR: {r.error}"
                print(f"  {r.author:<20} {r.archetype:<12} {status}")
