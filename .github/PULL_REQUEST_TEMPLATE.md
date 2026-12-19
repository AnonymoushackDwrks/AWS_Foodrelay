## Phase & Progress Tracker *(Required)*

- **Phase / Block:** `[ ] Block A (Phase 1 — Core + UI + AWS Skeleton)` · `[ ] Block B (Phase 2 — Live AWS + Race Proof + Benchmark)` · `[ ] Block C (Phase 3 — Bonus AWS + Polish + Demo)`
- **Stage Progress:** `Stage X / Y` — **`__%`** *(example: `Stage 2 / 3 — 67%`)*
- **Role:** `[ ] core` · `[ ] ui` · `[ ] aws` · `[ ] master`
- **Linked Issue:** `Closes #`
- **AWS Integration Started?:** `[ ] No (Local-First)` · `[ ] In Progress (SAM/Mock)` · `[ ] Yes (Live AWS)` — **AWS Readiness Rating:** `___ / 5 ★`

---

## Summary of Changes
- 

---

## Mandatory Merge Check Output
Paste the output of `python tools/merge_check.py --role <your-role>`:
```text
MERGE SCORE   : ___ / 100
VERDICT       : PASS / WARN / BLOCK
```

## Checklist
- [ ] Only edited files inside my role's owned paths (`RULES.md`)
- [ ] No hardcoded secrets / AWS keys (`AKIA...`) / `.env` files
- [ ] Privacy invariants preserved (no raw order counts, contacts hidden until accept, OTP Receiver-only)
- [ ] All tests passing (`python -m unittest discover -s tests`)
