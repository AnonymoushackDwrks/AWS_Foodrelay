# SantaRelay • Ratings, cancellations and delivery credits

**Design proposal for FoodRelay | Winter Hacks | 20 December 2026**

One verified delivery earns one credit. A credit pays for one future delivery. When a carrier chooses **Become Santa**, they waive that reward for this wish. The student pays for the item separately.

## 1. What students see

| Public carrier card | Private wallet |
|---|---|
| Arjun · ★ 4.6/5 · Reliability 95.0% | 2 available · 1 reserved |
| Going to H3 Gate · ETA 8:10 pm | Gift a credit · Sponsor a delivery |

Use three separate records. Stars answer “How was the experience?” Reliability answers “Did they follow through?” Credits answer “How many deliveries can I request?” Only the owner sees their balance. A donation, large balance or Santa badge gives no ranking advantage.

Keep separate profiles for the same student as a carrier (S) and a requester (R). A student's punctuality when collecting food from the gate says little about their ability to deliver it. A person can use the same wallet in either role.

**The festive idea scores 8.5/10 in my assessment.** Its strongest moment is a student turning a delivery they earned today into someone else's free delivery tomorrow. The original 11-credit price and 9-credit payout make that story harder to demonstrate. After helping once, a new carrier still cannot sponsor one delivery. With a one-credit price and payout, they can.

## 2. Delivery economics

| Mode selected for one wish | Reserve on acceptance | Settle at verified handoff | Carrier's spendable gain |
|---|---|---|---:|
| Accept & Earn | 1 from the requester | Transfer that credit to the carrier | +1 |
| Sponsored | 1 from the community pool | Transfer that credit to the carrier | +1 |
| Become Santa | Nothing | Record one volunteer handoff and a thank-you | 0 |
| Cancelled or expired | Release any hold | No delivery payment | 0 |

A volunteer waives the one-credit delivery charge. No one has to fund the waiver. If the carrier must receive +1 while the requester pays zero, use **Sponsored**. The pool must have a real credit available. Otherwise, offer to wait for a volunteer. Never silently charge the requester.

**Working example.** Meera's ₹30 coffee is volunteered, Ravi's ₹60 sandwich and Nila's ₹40 chocolate are regular deliveries. The ₹130 item bill remains separate. Arjun receives 2 credits, donates 1 and keeps 1. The next sponsored handoff moves the donated credit to its carrier. A gifted delivery never implies a gifted item.

| Step | Meera | Ravi | Nila | Arjun | Pool | Next carrier | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| Opening balances for the demo | 0 | 1 | 1 | 0 | 0 | 0 | 2 |
| Three handoffs complete | 0 | 0 | 0 | 2 | 0 | 0 | 2 |
| Arjun sponsors one delivery | 0 | 0 | 0 | 1 | 1 | 0 | 2 |
| Next sponsored delivery completes | 0 | 0 | 0 | 1 | 0 | 1 | 2 |

**Starting supply.** For a pilot, grant one non-cash welcome credit once per verified student. Record the grant against an opening allocation. Use fixed sample balances for the simulator. A person with zero credits can still carry an order, receive a gift or request a sponsored or volunteer delivery. No fees, cash conversion, bonus for a third order or credit deductions for poor feedback.

**Wallet invariant.** Available balance equals posted balance minus active holds. A hold reduces what can be spent without moving the credit. Settlement releases the hold and transfers the same credit in a single operation. The sum of posted balances including the pool remains equal to the opening supply plus authorized grants. Never count holds a second time.

## 3. Reviews and stars

1. Unlock one review per direction after an OTP-confirmed handoff or a coordinator-confirmed delivery. The donor has no extra vote. Self-reviews and reviews of cancelled orders are ineligible.
2. Ask for integer stars from 1 to 5 and an optional comment. Rate delivery and communication. Keep shop quality feedback separate. A written comment adds context and never generates a second score.
3. Hide each vote until both participants submit or 24 hours have elapsed since completion. An unanswered review invitation adds no stars. The state, logs and peer API must all respect the delay.
4. Use the latest released vote from each of the 20 most recent distinct reviewers in that role. A friend ordering repeatedly has one vote. Show **New** until the third distinct reviewer, then display the arithmetic mean to one decimal. Keep raw counts private.

### Internal quality estimate

Let N be the number of eligible reviewers and T the sum of their stars.

    Displayed stars = T / N                  when N ≥ 3
    Q = (20 + T) / (5 + N)                  for matching only

The 20 in the numerator represents five starting reviews at four stars. These are a calculation aid and never appear as submitted reviews. One five-star review produces Q = 4.17. Five reviews of 5, 5, 4, 5 and 4 produce Q = 4.30 and a displayed 4.6. This reduces the advantage of getting one perfect review.

## 4. Cancellations and reliability

Use the server's order state, timing and verified responsibility. The other student can report a problem. They cannot choose a deduction. A complaint alone changes no score.

| Event | Reliability effect | Wallet and order action |
|---|---|---|
| Offer declined or not answered before acceptance | Neutral | Offer to someone else |
| Withdrawal during the first minute after acceptance, before purchase | Neutral | Release hold and slot |
| Confirmed avoidable withdrawal after the first minute, before purchase | 0.5 fault to the responsible role | Release hold. Rematch only if the requester still wants the order |
| Carrier accepts and disappears through the five-minute timer without a valid update | 1 fault to S once responsibility is established | Release and reoffer only before purchase |
| Shop closed, out of stock, verified emergency, app outage or mutual no-fault cancellation | Neutral | Release when cancellation is final |
| Cancellation requested after purchase | Pending | Keep the hold, stop reassignment and wait for resolution |
| Cancellation request reverted | Neutral | Resume the existing order and hold with the existing OTP |
| Confirmed no-show or prank after commitment | 1 fault to the responsible role | Resolve the bill separately. Release the hold on confirmed non-delivery |
| Correct handoff, including a volunteer delivery | 1 success for each role | Settle the chosen mode once |
| Bad review after completed delivery | Stars only | Preserve the earned credit and completed outcome |

A two-minute offer timeout and a five-minute accepted-order timeout are different events. For a promised billing time, use a finite deadline and check for a shop delay before assigning blame. A user must never get both an automatic fault and a second penalty for the same incident.

Use a single incident ID for an entire trip failure. If three wishes are affected by one carrier breakdown, record at most one carrier fault. Separate successful wishes remain independent. When S1 withdraws and S2 takes over, track different attempt IDs. Only S2 can settle the order. Keep the requester neutral until the final outcome.

### Internal reliability estimate

Retain the last 20 scored outcomes for the relevant role. Ignore neutral and disputed events. Count at most one success with the same counterparty per campus calendar day for reliability. Each legitimate delivery still settles separately. Use campus-local day boundaries. Confirmed faults count once per incident.

    C = eligible successes
    F = 0.5 × confirmed late withdrawals + 1 × confirmed abandonments
    R = (9 + C) / (10 + C + F)
    Displayed reliability = 100 × R percent after five scored outcomes

The starting estimate is 90% internally. The public label stays **New** until there is enough evidence. Label the percentage as an estimate. It is different from the raw completion rate. Old incidents eventually leave the 20-outcome window. For a successful appeal, void the specific fault with a linked correction and recompute from history.

### Matching

Filter pickup, available slots, route feasibility and deadline first. Prefer a better time and location match. For otherwise equivalent options, rank by Q × R, highest first. Break exact ties by longest waiting time. Never use wallet balance, gifts or a student's willingness to volunteer to buy priority.

| Same carrier, same five reviews | C | F | Public stars | Reliability estimate | Private Q × R |
|---|---:|---:|---:|---:|---:|
| Ten eligible deliveries | 10 | 0 | 4.6 | 95.0% | 4.09 |
| Then the shop runs out | 10 | 0 | 4.6 | 95.0% | 4.09 |
| Then one confirmed no-show | 10 | 1 | 4.6 | 90.5% | 3.89 |

Keep full precision for ranking. The priors, windows, thresholds and fault weights are suggested pilot defaults. Check them against real cancellation reasons, time-to-match for newcomers and upheld appeals before using them for restrictions.

## 5. Implementation handoff

Reviewed [FoodRelay main at 4b4a751](https://github.com/AnonymoushackDwrks/AWS_Foodrelay/tree/4b4a751cdf1a3906f49ac7bdff45a70b27ce92eb). This is a design and standalone calculation model. No repository changes are included.

| Current code | Recommended change |
|---|---|
| `relay.py` — `Student.avg_rating`, `honor_score`, `public_profile` | Introduce role-specific projections and New labels. Store review timestamps, reviewer, order and role. Preserve legacy history separately if attribution is missing. |
| `submit_rating` | Enforce the two-way review window. Exclude Boolean values as stars. Add optional review text. |
| `submit_cancel_penalty_rating` and the cancellation penalty buttons | Replace the 0–10 deduction with structured reason reporting and a dispute outcome. Remove the wallet mutation from this route. |
| `accept_order`, withdrawal, timeout and cancellation paths | Create one hold per funded assignment. Release on final cancellation or pre-purchase reassignment. A volunteer conversion releases the exact existing hold. |
| `verify_otp_and_complete`, `resolve_manual_review`, `_award_completion_rewards` | Use one common settlement function. Replace +10 and the +5 bonus with a funded +1 per completed wish. Remove legacy rewards from demand estimates and UI messages. |
| `server.py`, `lambda_handler.py`, `aws_store.py` | Share the policy across both backends. Commit order, hold, transfer, outcome and replay result together under a conditional version check. Reload before retrying conflicts. |
| `web/app.js`, Source, Receiver, Monitor | Show role-specific stars, reliability, private available and reserved balances, and a clear receipt. Avoid exposing pending reviews or private balances through shared pages. |

Keep legacy points distinct from spendable credits. No conversion of existing negative penalties into credit debt. Use unique order and assignment IDs across sessions. Use one permanent handoff key per order, one attempt key per assignment and one transfer key per gift. A repeated confirmation returns the stored receipt. Block changed payloads on reused keys.

**Pilot scope.** The current main branch allows one active wish per carrier. Demonstrate one regular delivery, donate the credit, then fulfill another student's sponsored request. Three simultaneous wishes need the batching branch or a tested integration. Each wish still has one bill, one OTP and its own settlement.

**Test scope.** The companion Python file includes a four-handoff example and 18 checks. It models decisions sequentially with trusted inputs. The application must provide authentication, actual OTP verification, moderation, durable storage, concurrent-write protection, the purchase lock and customer consent. For a field pilot, verify that two simultaneous requests for the last pool credit produce exactly one hold and that a retry after a lost response cannot transfer a second credit.
