# FoodRelay — Stage 1 Doubts (`relay.py` + Manual Multi-Student Simulator)

> **How to reply:** Type your answer right after each `Answer:` line, save this file, and tell me when done.
> Stage 1 follows [Untitled-1.txt](../Untitled-1.txt) (core rules) and [FoodRelay-Manual-Simulator.md](FoodRelay-Manual-Simulator.md) (local manual test dashboard).
> I will **not** start coding `relay.py` or the simulator until you confirm these critical edge rules.

---

## Q1. Missing `relay.py` / `FoodRelay-Core.zip`
I checked `d:\AWS_Food_relay` and `d:\AWS_Food_relay\AWS_Foodrelay` — there is **no `relay.py` or `FoodRelay-Core.zip`** on disk right now.
- Should I build `relay.py` **fresh from scratch** using [Untitled-1.txt](../Untitled-1.txt) + [FoodRelay-Manual-Simulator.md](FoodRelay-Manual-Simulator.md)? (Or are you going to paste/extract `FoodRelay-Core.zip` first?)

**Answer:** 

---

## Q2. Matching, ETA & Food-Ready Rules
Confirm Stage 1 math (single day, integer minutes since midnight, starting at `19:50`):
- Eligibility: same canteen, same destination hostel, `available_capacity >= 1`, `food_ready_time <= trip.departure_time` (exact match allowed?), `earliest_delivery <= ETA <= latest_delivery` (inclusive?), `receiver_id != carrier_id`.
- `ETA = trip.departure_time + trip.walk_minutes` (no extra pickup/handoff buffer in Stage 1).
- Sorting order among eligible trips: (1) trip already carrying a compatible active batch (`B*`), (2) earlier `ETA`, (3) deterministic ID tie-break (`trip_id` / `student_id`).
- Any changes to this?

**Answer:** 

---

## Q3. Offer Timeout, Lock Deadline & Validation Edge Cases
- Confirm:
  - `offer_deadline = min(current_time + 2, trip.departure_time)`
  - `lock_deadline = min(accept_time + 5, trip.departure_time)`
  - At `current_time == deadline`, expire the offer or lock **before** processing any new action.
- For **invalid order creation**: reject without adding order if:
  - `earliest_delivery > latest_delivery`
  - `latest_delivery < current_time`
  - What about `food_ready_time < current_time`? *(Allow as "already ready" or reject?)*
  - What about `trip.departure_time < current_time`? *(Reject.)*
  - What about `capacity` outside `1..3` or `walk_minutes <= 0`? *(Reject.)*

**Answer:** 

---

## Q4. Batch Capacity & Adding New Orders to an Existing Batch (`B1`)
Suppose trip `T1` (`capacity=3`) already holds order `O1` under batch `B1`.
1. Which order states occupy a capacity slot on `T1`? *(Proposal: `OFFERED`, `ACCEPTED`, `PLACED`, `BILL_RECORDED`, `COLLECTED`, `DELIVERING` — all active non-terminal states so two offers never overbook capacity.)*
2. Can a new order `O2` still be **offered** onto `T1` (joining `B1`) **after `O1` is `PLACED` or `BILL_RECORDED`**, as long as `S` has **not** left the canteen yet and capacity remains? Or freeze `T1` from new offers as soon as any order is `PLACED`?

**Answer:** 

---

## Q5. Cancellation & Withdrawal Specifically in `PLACED` State (Before Billing)
Notice a slight difference between the two docs:
- [Untitled-1.txt](../Untitled-1.txt) says:
  - `PLACED` (order placed at counter, no bill yet): R cancel = **Manual review**, S withdraw = **Manual review**
  - `BILL_RECORDED` (bill received): R cancel = **Blocked**, S withdraw = **Blocked**
- [FoodRelay-Manual-Simulator.md](FoodRelay-Manual-Simulator.md) says: "cancel before counter placement" and "Check that cancellation after billing is blocked."
- Which behavior do you want for **`PLACED` (after placement, before bill)**:
  - **Option A:** Move order to `MANUAL_REVIEW` (never auto-reassign)
  - **Option B:** Block with an error message (state unchanged)

**Answer:** 

---

## Q6. Per-Order Actions (`Place Counter`, `Record Bill`, `Collect`, `Leave Canteen`, `Confirm Receipt`)
1. Should `place_at_counter`, `record_bill`, and `mark_collected` be **per-order** actions (so every order in `B1` keeps its own independent state, bill reference, and history)?
2. For `mark_collected`: require `bill_reference` to be recorded first AND `current_time >= food_ready_time`? (Or allow collecting without waiting for `food_ready_time`?)
3. For `confirm_receipt` (by `R`): allow anytime after `COLLECTED`, or only once `current_time >= ETA`?
4. When `S` clicks **Leave Canteen** on trip `T1`:
   - `OFFERED` / `ACCEPTED` orders (not yet placed) → release & try rematching to another eligible trip?
   - `PLACED` / `BILL_RECORDED` orders (not yet collected) → move to `MANUAL_REVIEW` (no auto-reassign)?
   - `COLLECTED` orders → move to `DELIVERING`?

**Answer:** 

---

## Q7. Exclusion After Decline / Timeout / Withdrawal
When an order leaves a trip `T1` because `S` **declined**, **withdrew**, **offer timed out**, or **lock expired**:
- Exclude that **`trip_id`** from ever receiving that same **`order_id`** again.
- Confirm: **per-trip** exclusion (so the same student could still carry it on a newly posted later trip `T2`), NOT permanent per-student exclusion.

**Answer:** 

---

## Q8. Stage 1 Simulator UI Details
Confirm the minimal Stage 1 UI layout:
- Landing view: selectable student IDs **`ST01`–`ST06`** (no login) + **Clock Bar** (starts `19:50`, buttons: `+1m`, `+2m`, `+4m`, `+5m`, `+10m`, custom `Jump to HH:MM`) + **Reset (with confirmation)** + **All Orders & History (read-only Tester View)**.
- Inside a selected student panel: two tabs — **`Receive (R)`** and **`Carry (S)`**.
- Keep all state in **one in-memory Python server session** (refresh recovers session; server restart clears it).
- Anything specific you want added or removed from Stage 1 UI?

**Answer:** 
