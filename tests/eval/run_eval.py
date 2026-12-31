"""
Evaluation script: runs all 40 labeled leads through the LLM classifier
and prints accuracy metrics + confusion matrix.

Usage:
    python -m tests.eval.run_eval

Requirements:
    - ANTHROPIC_API_KEY set in environment
    - No running DB needed (classifier called directly)

Output:
    - Per-lead result table
    - Confusion matrix
    - Overall accuracy
    - Accuracy by category
"""

import asyncio
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

DATASET_PATH = Path(__file__).parent / "dataset" / "leads_eval.json"
ACCEPTANCE_THRESHOLD = 0.85  # 85% required


async def run_evaluation() -> None:
    from app.core.config import get_settings
    from app.services.llm_classifier import AnthropicClassifier

    settings = get_settings()
    classifier = AnthropicClassifier()

    with open(DATASET_PATH) as f:
        dataset = json.load(f)

    print(f"\n{'='*60}")
    print(f"  Lead Qualification — Eval Dataset ({len(dataset)} leads)")
    print(f"  Model: {settings.llm_model}")
    print(f"{'='*60}\n")

    results: list[dict] = []
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for lead in dataset:
        lead_id = lead["id"]
        expected = lead["category"]
        text = lead["raw_text"]
        edge_case = lead.get("edge_case", "")
        note = lead.get("note", "")

        # For multi-turn leads (id 39, 40), we'd normally pass history.
        # For the eval script, we test single-message accuracy for simplicity.
        # Multi-turn tests are covered in integration tests.
        try:
            output, latency_ms = await classifier.classify(
                message=text,
                history=[],
            )
            predicted = output.category.value
            correct = predicted == expected
        except Exception as exc:
            predicted = "error"
            correct = False
            latency_ms = 0
            print(f"  ERROR on lead {lead_id}: {exc}")

        confusion[expected][predicted] += 1

        status_icon = "✅" if correct else "❌"
        results.append({
            "id": lead_id,
            "expected": expected,
            "predicted": predicted,
            "correct": correct,
            "latency_ms": latency_ms,
            "edge_case": edge_case,
        })

        print(
            f"  {status_icon} [{lead_id:02d}] "
            f"expected={expected:<5} predicted={predicted:<5} "
            f"({latency_ms}ms) — {edge_case}"
        )
        if note:
            print(f"       note: {note}")

    # ── Summary ────────────────────────────────────────────────────────────────
    total = len(results)
    correct_count = sum(1 for r in results if r["correct"])
    accuracy = correct_count / total

    print(f"\n{'='*60}")
    print(f"  OVERALL ACCURACY: {correct_count}/{total} = {accuracy:.1%}")
    print(f"  THRESHOLD:        {ACCEPTANCE_THRESHOLD:.0%}")
    status = "✅ PASS" if accuracy >= ACCEPTANCE_THRESHOLD else "❌ FAIL"
    print(f"  STATUS:           {status}")
    print(f"{'='*60}\n")

    # ── Accuracy by category ───────────────────────────────────────────────────
    print("  Accuracy by category:")
    categories = ["hot", "warm", "cold", "junk"]
    for cat in categories:
        cat_results = [r for r in results if r["expected"] == cat]
        if not cat_results:
            continue
        cat_correct = sum(1 for r in cat_results if r["correct"])
        cat_acc = cat_correct / len(cat_results)
        print(f"    {cat:<6} {cat_correct}/{len(cat_results)} = {cat_acc:.1%}")

    # ── Confusion matrix ───────────────────────────────────────────────────────
    print(f"\n  Confusion matrix (rows=expected, cols=predicted):")
    header = f"  {'':8}" + "".join(f"{c:>8}" for c in categories)
    print(header)
    for expected_cat in categories:
        row = f"  {expected_cat:<8}"
        for predicted_cat in categories:
            count = confusion[expected_cat][predicted_cat]
            row += f"{count:>8}"
        print(row)

    # ── Failures detail ───────────────────────────────────────────────────────
    failures = [r for r in results if not r["correct"]]
    if failures:
        print(f"\n  Failed leads ({len(failures)}):")
        for r in failures:
            print(
                f"    [{r['id']:02d}] expected={r['expected']} "
                f"predicted={r['predicted']} — {r['edge_case']}"
            )

    print()

    # Exit with error code if below threshold (useful for CI)
    if accuracy < ACCEPTANCE_THRESHOLD:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_evaluation())
