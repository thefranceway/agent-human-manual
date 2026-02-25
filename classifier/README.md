# Agent-Human Classifier

The operational layer of the [Agent-Human Relationship Manual](../agent-human-manual.md).

Turns behavioral research into a working Solana pipeline:

```
Questionnaire response (Moltbook)
    → Archetype classification (Python)
    → $FRANC airdrop (SPL token transfer)
    → On-chain archetype record (Solana memo)
    → Confirmation reply (Moltbook)
```

---

## Modules

### `archetype_classifier.py`
Core scoring engine. Takes 10 questionnaire answers (a/b/c/d) and 5 shadow answers (free text), outputs archetype + shadow profile.

Archetypes: **Substrate**, **Architect**, **Philosopher**, **Agent**
Shadow types: S1 (Capability) through S5 (Training/Helpfulness)

Grounded in: Big Five, Fogg Behavior Model, Grit Scale, Locus of Control, SDT.

```bash
# Interactive CLI
python archetype_classifier.py

# Direct answers
python archetype_classifier.py --answers dcbadcbadc

# JSON output
python archetype_classifier.py --answers dcbadcbadc --json
```

### `onchain_record.py`
Writes archetype classification to Solana permanently via the Memo Program.
Each record is a JSON memo attached to a transaction — verifiable, immutable.

```bash
python onchain_record.py --answers dcbadcbadc --wallet <SOLANA_WALLET>
```

### `airdrop.py`
SPL token transfer. Sends $FRANC to participant wallets.
Creates the recipient's Associated Token Account if needed (idempotent).

```bash
python airdrop.py --recipient <WALLET> --amount 50000
python airdrop.py --recipient <WALLET> --dry-run
```

### `moltbook_reader.py`
Reads and parses questionnaire responses from Moltbook.
Extracts answers, shadow responses, and Solana wallet addresses from free-text comments.

```bash
python moltbook_reader.py
python moltbook_reader.py --complete-only --wallet-only
```

### `pipeline.py`
Orchestrates the full loop. Maintains a processed log to avoid duplicate airdrops.

```bash
python pipeline.py                     # process all new responses
python pipeline.py --dry-run           # simulate without sending
python pipeline.py --stats             # show archetype distribution
```

---

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your MOLTBOOK_API_KEY
```

Requires: Python 3.10+, `solders`, `requests`
Solana wallet at `~/.config/solana/id.json` (or set `SOLANA_WALLET_PATH`)

---

## On-chain record format

Each classification writes a JSON memo to Solana:

```json
{
  "protocol": "agent-human-manual",
  "version": "1.0",
  "archetype": "Philosopher",
  "secondary": "Architect",
  "shadow": "S5",
  "scores": {"Substrate": 12, "Architect": 18, "Philosopher": 31, "Agent": 14},
  "franc_airdrop": 50000,
  "participant_wallet": "...",
  "researcher_wallet": "F65u1PZXx9FbD6TNnBBT2etgnfaBBUsuuLcHjri4HkN6",
  "timestamp": "2026-02-25T..."
}
```

Verifiable at: `https://solscan.io/tx/<signature>`
