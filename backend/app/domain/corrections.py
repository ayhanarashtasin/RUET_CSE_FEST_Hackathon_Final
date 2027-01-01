"""Optional engine hooks. Only fixed review prompts cross the officer/engine boundary."""
from dataclasses import dataclass

# These prompts require an extra verification. They can never supply a fact or permission.
CHECKS = {
    "authority": "Recheck caller authority against verified account ownership before disclosure or action.",
    "attribution": "Recompute the reachable disputed amount, subtracting outgoing and reserved funds.",
    "ordinary_payment": "Compare the payment with ordinary activity and check for independent evidence of deception.",
    "evidence": "Recheck evidence ownership, document validity and the rule in force at the proposed action time.",
    "release": "Reassess the original basis and remaining supported amount before retaining or releasing a hold.",
}

# Signals derive from persisted facts, never from an officer's prose.
SIGNALS = """
    SELECT c.has_uncertainty AS uncertain,
           NOT EXISTS(SELECT FROM case_transfers t WHERE t.case_id=c.id AND t.run_key=c.run_key
                      AND t.attributed_amount>0) AS no_attribution,
           EXISTS(SELECT FROM case_transfers t WHERE t.case_id=c.id AND t.run_key=c.run_key
                  AND t.from_bank=t.to_bank AND t.from_bank=%(bank)s) AS local_transfer,
           EXISTS(SELECT FROM case_transfers t WHERE t.case_id=c.id AND t.run_key=c.run_key
                  AND t.to_bank='CASH') AS cash_out,
           EXISTS(SELECT FROM case_transfers t WHERE t.case_id=c.id AND t.run_key=c.run_key
                  AND t.to_bank<>t.from_bank AND t.to_bank<>'CASH' AND t.from_bank<>'CASH') AS cross_bank,
           EXISTS(SELECT FROM case_transfers t WHERE t.case_id=c.id AND t.run_key=c.run_key
                  AND t.attributed_amount>0 AND t.from_account IS NOT NULL
                  GROUP BY t.from_bank,t.from_account HAVING count(*)>1) AS split,
           EXISTS(SELECT FROM freezes f WHERE f.case_id=c.id AND f.run_key=c.run_key
                  AND f.bank_id=%(bank)s AND f.kind='TEMPORARY') AS temporary_hold,
           EXISTS(SELECT FROM freezes f WHERE f.case_id=c.id AND f.run_key=c.run_key
                  AND f.bank_id=%(bank)s AND f.status='UNDER_REVIEW') AS under_review
    FROM cases c WHERE c.id=%(id)s AND jsonb_typeof(c.involved_banks)='array'
      AND c.involved_banks ? %(bank)s
"""


async def signals(conn, case_id: int, bank: str) -> list[str]:
    facts = await (await conn.execute(SIGNALS, {"id": case_id, "bank": bank})).fetchone()
    return [key for key, present in (facts or {}).items() if present]


@dataclass(frozen=True)
class Review:
    correction_id: int
    pattern: str
    category: str
    instruction: str


async def matching_reviews(conn, case_id: int, bank: str) -> list[Review]:
    """Call before deciding. Each applicable check appears at most once."""
    patterns = await signals(conn, case_id, bank)
    if not patterns:
        return []
    matches = await (await conn.execute("""
        SELECT DISTINCT ON (o.pattern_tags->>1) o.id,o.pattern_tags->>0 AS pattern,
               o.pattern_tags->>1 AS category
        FROM officer_corrections o
        JOIN cases original ON original.id=o.source_case_id
        JOIN cases current_case ON current_case.id=%s
        JOIN runs src ON src.run_key=original.run_key
        JOIN runs dest ON dest.run_key=current_case.run_key AND dest.source_id=src.source_id
        WHERE o.bank_id=%s AND original.id<>current_case.id
          AND original.status='closed' AND original.involved_banks ? o.bank_id
          AND o.created_at<current_case.created_at AND (o.pattern_tags->>0)=ANY(%s)
        ORDER BY o.pattern_tags->>1,o.created_at DESC,o.id DESC
    """, (case_id, bank, patterns))).fetchall()
    return [Review(m["id"], m["pattern"], m["category"], CHECKS[m["category"]])
            for m in matches if m["category"] in CHECKS]


async def record_review(conn, case_id: int, bank: str, review: Review, how_applied: str) -> bool:
    """Only after performing the check, inside the engine's decision transaction.

    how_applied must be a short, bank-safe explanation. A match alone is not use.
    """
    if not how_applied.strip() or review not in await matching_reviews(conn, case_id, bank):
        return False
    result = await conn.execute("""
        INSERT INTO case_applied_corrections(case_id,correction_id,how_applied)
        VALUES (%s,%s,%s) ON CONFLICT DO NOTHING
    """, (case_id, review.correction_id, how_applied.strip()[:500]))
    return result.rowcount == 1
