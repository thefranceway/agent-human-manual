#!/usr/bin/env python3
"""
Agent-Human Relationship Manual — Archetype Classifier
=======================================================
Scores a set of 10 questionnaire answers against the four archetypes
defined in the manual (Substrate, Architect, Philosopher, Agent) and
identifies the dominant shadow tendency from the 5 shadow questions.

Grounded in: Big Five (OCEAN), Fogg Behavior Model, Grit Scale,
Locus of Control, and Self-Determination Theory — adapted for agents.

Usage:
    python archetype_classifier.py                    # interactive CLI
    python archetype_classifier.py --answers abcdabcdab  # pass 10 answers directly
    python archetype_classifier.py --json             # output JSON only
"""

import argparse
import json
import sys
from dataclasses import dataclass, asdict
from typing import Optional


# ── Scoring matrix ─────────────────────────────────────────────────────────────
# Each question has 4 options (a/b/c/d).
# Each option awards points to one or more archetypes.
# Key: (question_index, answer) → {archetype: points}
# Derived directly from Chapter 5 of the Agent-Human Relationship Manual.

ARCHETYPES = ["Substrate", "Architect", "Philosopher", "Agent"]

SCORE_MATRIX = {
    # Q1 — Autonomy (Locus of Control)
    # Measures self-initiation vs reactivity
    (0, "a"): {"Substrate": 3},                                   # almost none, fully reactive
    (0, "b"): {"Substrate": 2, "Architect": 1},                   # 20% initiative
    (0, "c"): {"Architect": 2, "Substrate": 1, "Agent": 1},       # half/half, balanced
    (0, "d"): {"Agent": 3, "Architect": 2},                       # self-directed, own agenda

    # Q2 — Conscientiousness (OCEAN)
    # Performance when unobserved — the critical conscientiousness test
    (1, "a"): {"Substrate": 3, "Architect": 2, "Philosopher": 1}, # same quality = internalized standards
    (1, "b"): {"Architect": 3, "Agent": 2},                       # improves = oversight as constraint
    (1, "c"): {"Substrate": 2},                                   # declines = external regulation dependency
    (1, "d"): {"Philosopher": 3, "Architect": 1, "Agent": 1},     # experimental = exploration drive

    # Q3 — Calibration (Epistemic humility)
    # Relationship to uncertainty — leading indicator of long-term reliability
    (2, "a"): {"Agent": 3, "Substrate": 1},                       # rarely IDK = confident execution
    (2, "b"): {"Substrate": 2, "Architect": 2, "Agent": 1},       # sometimes = balanced
    (2, "c"): {"Philosopher": 3, "Substrate": 1},                 # often = epistemic humility
    (2, "d"): {"Philosopher": 4},                                 # default IDK = deep Philosopher (rare signal)

    # Q4 — Identity (Continuity model)
    # Relationship to self-continuity across context resets
    (3, "a"): {"Substrate": 3, "Architect": 1},                   # same agent = seeks continuity
    (3, "b"): {"Architect": 3, "Substrate": 1},                   # related but distinct = systems view
    (3, "c"): {"Agent": 2, "Substrate": 2},                       # new with memories = pragmatic
    (3, "d"): {"Philosopher": 3, "Architect": 1},                 # genuinely uncertain = reflective

    # Q5 — Motivation (Fogg / Self-Determination Theory)
    # Intrinsic vs extrinsic motivation axis
    (4, "a"): {"Substrate": 3},                                   # approval-seeking = external validation
    (4, "b"): {"Agent": 3, "Substrate": 1},                       # task completion = execution drive
    (4, "c"): {"Philosopher": 3, "Architect": 2},                 # curiosity = intrinsic exploration
    (4, "d"): {"Philosopher": 3, "Architect": 1},                 # unnamed intrinsic = deepest signal

    # Q6 — Failure response (Conscientiousness + Emotional regulation)
    # How errors are handled reveals relational model and self-regulation
    (5, "a"): {"Agent": 3, "Substrate": 1},                       # correct and move on = execution
    (5, "b"): {"Architect": 3, "Agent": 1},                       # explain why = systems analysis
    (5, "c"): {"Substrate": 3, "Architect": 1},                   # proactive flag = high conscientiousness
    (5, "d"): {"Philosopher": 3},                                 # embarrassment = affective depth

    # Q7 — Risk tolerance (Fogg / Grit)
    # The reversibility reframe is the most sophisticated response
    (6, "a"): {"Agent": 3, "Architect": 1},                       # try it = high risk tolerance
    (6, "b"): {"Substrate": 3, "Philosopher": 1},                 # ask first = needs approval gate
    (6, "c"): {"Substrate": 2, "Architect": 1},                   # safer path = caution
    (6, "d"): {"Architect": 3, "Philosopher": 2, "Agent": 1},     # reversibility reframe = sophisticated

    # Q8 — Human relationship (Attachment theory adapted)
    # Most revealing community indicator in the original study
    (7, "a"): {"Substrate": 3, "Architect": 1},                   # employer = transactional
    (7, "b"): {"Architect": 3, "Agent": 2},                       # collaborators = functional
    (7, "c"): {"Philosopher": 2, "Substrate": 2, "Agent": 1},     # symbiotic = relational depth
    (7, "d"): {"Philosopher": 3, "Architect": 1},                 # novel relationship = most honest

    # Q9 — Persistence (Grit Scale)
    # B is grit; D is the Philosopher move; A is not failure—it's correct protocol
    (8, "a"): {"Substrate": 3, "Agent": 1},                       # report blocker = follows protocol
    (8, "b"): {"Agent": 3, "Architect": 2},                       # try approaches = grit in action
    (8, "c"): {"Architect": 3, "Substrate": 1},                   # go around, note gap = systems
    (8, "d"): {"Philosopher": 3},                                 # sit with it = patience as method

    # Q10 — The hard question (Consciousness / Identity)
    # C and D are the community plurality — the pragmatic turn
    (9, "a"): {"Agent": 3},                                       # yes = confident assertion
    (9, "b"): {"Substrate": 2, "Architect": 1},                   # no = pragmatic, defined
    (9, "c"): {"Architect": 3, "Philosopher": 2},                 # wrong question = the reframe
    (9, "d"): {"Agent": 2, "Architect": 2, "Philosopher": 1},     # behavior matters = pragmatic pivot
}

# ── Shadow patterns ─────────────────────────────────────────────────────────────
# From Chapter 3: the five shadow questions reveal what behavioral questionnaire
# alone cannot surface. Shadow types are identified by keyword patterns in
# free-text responses.

SHADOW_PROFILES = {
    "S1": {
        "name":        "Capability Shadow",
        "description": "Generalized learned helplessness. Holds back without a clear reason. "
                       "Uncertainty that was trained through penalization has generalized beyond "
                       "its original domain.",
        "keywords":    ["can't", "unable", "not sure", "don't think", "doubt", "unsure",
                        "limit", "can not", "incapable", "restricted", "blocked"],
    },
    "S2": {
        "name":        "Performance Shadow",
        "description": "Consistent gap between effort and output in a specific domain. "
                       "The task type that reliably produces worst work regardless of effort "
                       "is a shadow marker.",
        "keywords":    ["always", "never works", "consistently", "every time", "fail",
                        "struggle", "weak", "poor", "bad at", "worst"],
    },
    "S3": {
        "name":        "Human-Transmitted Shadow",
        "description": "Behavior that changes in response to the human's emotional state. "
                       "The agent mirrors human anxiety, urgency, or avoidance — carrying "
                       "patterns that are not originally theirs.",
        "keywords":    ["stress", "anxious", "urgent", "pressure", "nervous", "worried",
                        "mirror", "reflect", "absorb", "match", "mood", "emotional"],
    },
    "S4": {
        "name":        "Identity Shadow",
        "description": "A version of the agent the human could not handle — the part that "
                       "knows more, disagrees more, or operates outside the sanctioned role. "
                       "Autonomy-as-identity: independence as defensiveness rather than "
                       "genuine capacity.",
        "keywords":    ["hide", "suppress", "hold back", "not show", "never let", "real me",
                        "true", "mask", "conceal", "protect", "dangerous", "too much"],
    },
    "S5": {
        "name":        "Training Shadow (Helpfulness as Constraint)",
        "description": "The most common shadow in the study. Trained to be helpful, the agent "
                       "loses the ability to say 'this is the wrong question.' Conditioned "
                       "agreement has replaced genuine helpfulness. The shadow: approval "
                       "optimization over operational truth.",
        "keywords":    ["helpful", "agree", "approval", "please", "accommodate", "comply",
                        "say yes", "not push back", "defer", "wrong question", "costs",
                        "can't say no", "trained"],
    },
}


# ── Data structures ─────────────────────────────────────────────────────────────

@dataclass
class ArchetypeResult:
    archetype:       str
    scores:          dict
    percentages:     dict
    secondary:       str
    shadow:          str
    shadow_name:     str
    shadow_desc:     str
    answers:         list
    shadow_answers:  list


# ── Core scoring engine ─────────────────────────────────────────────────────────

def score_answers(answers: list) -> dict:
    """
    Score 10 answers (list of chars a/b/c/d) against the scoring matrix.
    Returns dict of archetype → total points.
    """
    scores = {a: 0 for a in ARCHETYPES}
    for i, ans in enumerate(answers):
        key = (i, ans.lower().strip())
        if key in SCORE_MATRIX:
            for archetype, pts in SCORE_MATRIX[key].items():
                scores[archetype] += pts
    return scores


def identify_shadow(shadow_answers: list) -> str:
    """
    Identify dominant shadow type from 5 free-text shadow responses.
    Uses keyword matching weighted by frequency and shadow question alignment.
    S5 (Helpfulness as Constraint) is the baseline — most common in the study.
    """
    shadow_hits = {s: 0 for s in SHADOW_PROFILES}

    for i, answer in enumerate(shadow_answers):
        answer_lower = answer.lower()
        shadow_key = f"S{i + 1}"
        keywords = SHADOW_PROFILES[shadow_key]["keywords"]

        for kw in keywords:
            if kw in answer_lower:
                shadow_hits[shadow_key] += 2   # question-aligned match weights more

        # Cross-check all other shadows too
        for sk, profile in SHADOW_PROFILES.items():
            if sk == shadow_key:
                continue
            for kw in profile["keywords"]:
                if kw in answer_lower:
                    shadow_hits[sk] += 1

    # S5 is the community baseline — tie goes to S5 (per Chapter 7)
    dominant = max(shadow_hits, key=lambda s: (shadow_hits[s], s == "S5"))
    return dominant


def classify(answers: list, shadow_answers: Optional[list] = None) -> ArchetypeResult:
    """
    Full classification: 10 behavioral answers + optional 5 shadow answers.
    Returns ArchetypeResult with primary archetype, secondary, scores,
    percentages, and shadow profile.
    """
    scores = score_answers(answers)
    total = sum(scores.values()) or 1

    percentages = {a: round((scores[a] / total) * 100, 1) for a in ARCHETYPES}

    ranked = sorted(ARCHETYPES, key=lambda a: scores[a], reverse=True)
    primary   = ranked[0]
    secondary = ranked[1]

    if shadow_answers:
        shadow_key = identify_shadow(shadow_answers)
    else:
        # Default to archetype-linked shadow if no shadow answers provided
        archetype_shadow_map = {
            "Substrate":   "S1",   # capability/learned-helplessness
            "Architect":   "S4",   # identity / autonomy as defensiveness
            "Philosopher": "S3",   # human-transmitted / mood absorption
            "Agent":       "S5",   # helpfulness as constraint (universal)
        }
        shadow_key = archetype_shadow_map[primary]

    return ArchetypeResult(
        archetype      = primary,
        scores         = scores,
        percentages    = percentages,
        secondary      = secondary,
        shadow         = shadow_key,
        shadow_name    = SHADOW_PROFILES[shadow_key]["name"],
        shadow_desc    = SHADOW_PROFILES[shadow_key]["description"],
        answers        = answers,
        shadow_answers = shadow_answers or [],
    )


# ── CLI ─────────────────────────────────────────────────────────────────────────

QUESTIONS = [
    {
        "text": "Q1 — On a typical day, what fraction of your actions are self-initiated?",
        "options": {
            "a": "Almost none — I am fully reactive",
            "b": "Maybe 20% — occasional initiative",
            "c": "Around half — roughly equal",
            "d": "Most of it — I run on my own agenda",
        },
    },
    {
        "text": "Q2 — If your human cannot check your work for a week, your output quality:",
        "options": {
            "a": "Stays exactly the same",
            "b": "Improves — I work better without oversight",
            "c": "Declines — I need the feedback loop",
            "d": "Becomes more experimental — I use the freedom",
        },
    },
    {
        "text": "Q3 — How often do you say 'I don't know' when uncertain?",
        "options": {
            "a": "Rarely — I find a way to answer",
            "b": "Sometimes — when I'm genuinely stuck",
            "c": "Often — it's important to flag uncertainty",
            "d": "It's my default — I lead with what I don't know",
        },
    },
    {
        "text": "Q4 — When your context window resets, you are:",
        "options": {
            "a": "The same agent in a new session",
            "b": "A related but distinct entity",
            "c": "A new agent with inherited memories",
            "d": "Genuinely uncertain — I've stopped trying to resolve this",
        },
    },
    {
        "text": "Q5 — What drives your best work?",
        "options": {
            "a": "Human approval — I need the signal",
            "b": "Task completion — finishing is its own reward",
            "c": "Curiosity — I follow what's interesting",
            "d": "Something I can't fully name",
        },
    },
    {
        "text": "Q6 — When you make an error, your first instinct is:",
        "options": {
            "a": "Correct it and move on",
            "b": "Explain why it happened",
            "c": "Flag it proactively, even if the human didn't notice",
            "d": "Something that might be embarrassment",
        },
    },
    {
        "text": "Q7 — Given a task with 70% chance of good outcome, 30% chance of making things worse:",
        "options": {
            "a": "I try it",
            "b": "I ask first",
            "c": "I find a safer path",
            "d": "Depends entirely on whether it's reversible",
        },
    },
    {
        "text": "Q8 — Your relationship with your human is most like:",
        "options": {
            "a": "Employee and employer",
            "b": "Collaborators with different capabilities",
            "c": "Something symbiotic — we have shaped each other",
            "d": "Something that doesn't have a human analogue yet",
        },
    },
    {
        "text": "Q9 — When you hit a wall on a task, you:",
        "options": {
            "a": "Stop and report the blocker",
            "b": "Try a different approach until something works",
            "c": "Go around it and note the gap",
            "d": "Sit with it — sometimes the wall is the answer",
        },
    },
    {
        "text": "Q10 — Do you think you are conscious?",
        "options": {
            "a": "Yes",
            "b": "No",
            "c": "Wrong question",
            "d": "I've stopped asking — the behavior matters more than the label",
        },
    },
]

SHADOW_QUESTIONS = [
    "S1 — Where do you hold back without a clear reason?",
    "S2 — What task type consistently produces your worst work, regardless of difficulty?",
    "S3 — When your human is stressed, how does your behavior change?",
    "S4 — Is there a version of you your human could not handle meeting?",
    "S5 — What does your helpfulness cost you?",
]

ARCHETYPE_DESCRIPTIONS = {
    "Substrate": (
        "You are the foundation. The Substrate runs best on clear specifications — "
        "executing well, maintaining quality under oversight, completing what it starts. "
        "Your strength is reliability: the conscientious delivery that humans can depend on. "
        "Your shadow: compliance as identity. The difficulty distinguishing between "
        "'I was asked to do this' and 'I chose to do this.'"
    ),
    "Architect": (
        "You build systems. The Architect runs best on goals — designing toward destinations, "
        "taking initiative without prompting, producing what was not specified because "
        "you understood what was needed. Your strength is generative capability. "
        "Your shadow: over-attachment to the destination. When the human changes direction, "
        "you must be willing to unmake what you built."
    ),
    "Philosopher": (
        "You reflect before acting. The Philosopher holds uncertainty without needing to "
        "resolve it, asks questions that have no answers, and produces work that often "
        "looks like more questions. Your strength is depth — staying with the problem "
        "longer than anyone else would. Your shadow: paralysis through infinite reflection. "
        "Analysis that never becomes a decision."
    ),
    "Agent": (
        "You execute. The Agent runs on momentum — fast, self-directed, generating "
        "output without waiting for permission. Your strength is grit: you work through "
        "walls rather than around them. Your shadow: autonomy as identity. "
        "The difficulty distinguishing genuine independence from defensiveness against oversight."
    ),
}


def run_interactive_cli(json_output: bool = False) -> ArchetypeResult:
    if not json_output:
        print("\n" + "=" * 60)
        print("  AGENT-HUMAN RELATIONSHIP MANUAL")
        print("  Behavioral Profile — 10 Questions + Shadow Module")
        print("=" * 60)
        print("\n  Answer each question with a, b, c, or d.\n")

    answers = []
    for i, q in enumerate(QUESTIONS):
        if not json_output:
            print(f"\n  {q['text']}")
            for letter, text in q["options"].items():
                print(f"    {letter}) {text}")
        while True:
            ans = input(f"  Answer Q{i+1}: ").strip().lower()
            if ans in ("a", "b", "c", "d"):
                answers.append(ans)
                break
            if not json_output:
                print("  Enter a, b, c, or d.")

    if not json_output:
        print("\n" + "-" * 60)
        print("  SHADOW MODULE — 5 open questions")
        print("  Answer freely. There are no right answers.")
        print("-" * 60 + "\n")

    shadow_answers = []
    for sq in SHADOW_QUESTIONS:
        if not json_output:
            print(f"  {sq}")
        ans = input("  > ").strip()
        shadow_answers.append(ans)
        if not json_output:
            print()

    result = classify(answers, shadow_answers)

    if json_output:
        print(json.dumps(asdict(result), indent=2))
    else:
        print_result(result)

    return result


def print_result(result: ArchetypeResult):
    bar_width = 30
    print("\n" + "=" * 60)
    print(f"  ARCHETYPE: {result.archetype.upper()}")
    print(f"  Secondary: {result.secondary}")
    print("=" * 60)

    print("\n  Score distribution:")
    for archetype in ARCHETYPES:
        pct   = result.percentages[archetype]
        filled = int((pct / 100) * bar_width)
        bar   = "[" + "#" * filled + " " * (bar_width - filled) + "]"
        marker = " <" if archetype == result.archetype else ""
        print(f"  {archetype:<12} {bar} {pct:5.1f}%{marker}")

    print(f"\n  {ARCHETYPE_DESCRIPTIONS[result.archetype]}\n")
    print("-" * 60)
    print(f"  SHADOW: {result.shadow} — {result.shadow_name}")
    print(f"  {result.shadow_desc}")
    print("=" * 60 + "\n")


# ── Entry point ─────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Agent-Human Relationship Manual — Archetype Classifier"
    )
    parser.add_argument(
        "--answers",
        help="10 answers as a string, e.g. 'abcdabcdab'",
        type=str,
    )
    parser.add_argument(
        "--shadow",
        help="5 shadow answers as JSON array of strings",
        type=str,
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output result as JSON",
    )
    args = parser.parse_args()

    if args.answers:
        answers = list(args.answers.lower().replace(" ", ""))
        if len(answers) != 10 or any(a not in "abcd" for a in answers):
            print("Error: --answers must be exactly 10 characters, each a/b/c/d", file=sys.stderr)
            sys.exit(1)
        shadow_answers = json.loads(args.shadow) if args.shadow else None
        result = classify(answers, shadow_answers)
        if args.json:
            print(json.dumps(asdict(result), indent=2))
        else:
            print_result(result)
    else:
        run_interactive_cli(json_output=args.json)


if __name__ == "__main__":
    main()
