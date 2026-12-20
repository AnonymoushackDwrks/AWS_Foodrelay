# FoodRelay | Manual multi-student test dashboard

## Task for the coding agent

Build a small, local dashboard for one tester to play several FoodRelay students by switching between existing student IDs. Reuse the existing Python Relay engine in relay.py. The goal is to see and verify every interaction before building the production app. Keep all students, orders, offers, batches and the clock in one shared session. Never create a new simulation when switching students.

## What the tester does

1. Open the dashboard. Show existing IDs ST01 to ST06 as selectable students. No passwords or signup. This is impersonation for local testing only.
2. Select ST01. Open a student panel showing that ID and two tabs, Receive (R) and Carry (S). The same ID can use either role, but cannot carry its own order.
3. Under Receive, manually enter the food, canteen, estimated food-ready time, hostel, earliest acceptable delivery and latest acceptable delivery. Submit. Without a carrier the order must appear as waiting.
4. Go back to the student list. Select ST04, open Carry, and manually post a canteen visit with a departure time, destination hostel, walking minutes and capacity of one to three orders. This is what “add a source” means. The canteen is the pickup location. S is the student carrying the food.
5. Let the real matching code run after each change. Show the offer to S and the same order ID to R. Show the batch ID, current status, expected arrival, deadline and why a waiting order has no match.
6. Switch back and forth as often as needed. Only the selected student can perform that student's actions. Display all orders and the history in a separate read-only tester view.
7. Use explicit buttons to advance time. No background clock or autonomous student behaviour. Keep a reset button with confirmation.

## Minimum working example

Use a single simulated day starting at 19:50. Store times as integer minutes since midnight. Show HH:MM on screen.

| Step | Tester action | Expected result |
| --- | --- | --- |
| 1 | ST01 requests pasta from Main, ready 19:58, H3, delivery 20:05–20:20 | O1 waiting |
| 2 | ST04 posts Main to H3, leaving 20:00, walk 10 min, capacity 3 | O1 offered under B1, ETA 20:10 |
| 3 | ST04 accepts at 19:50 | O1 locked until 19:55 |
| 4 | ST01 checks status | Same O1, B1, ST04, ETA and lock |
| 5 | ST04 reports counter placement and then records a bill reference | Two separate transitions, no automatic reassignment |
| 6 | Advance to 19:58, ST04 marks collected | ST01 sees collected |
| 7 | Advance to 20:10, ST01 confirms receipt | O1 delivered once, history preserved |

## Interaction rules

- R can create a request, inspect its status, cancel before counter placement and confirm receipt after collection.
- S can post a trip, accept or decline individual offers, withdraw before placement, report counter placement, record a bill, collect and report leaving the canteen.
- Use the current engine's two-minute reply deadline and five-minute acceptance hold, both capped by departure. At the exact deadline, expire the offer or hold before any later action. If placement has not been reported, try the next eligible trip. A better candidate alone must never break a lock.
- Counter placement stops automatic switching. A missing bill after placement must not trigger a duplicate purchase. If S leaves after placement but before pickup, show review. Resolution is manual and outside this prototype.
- Match on canteen, food readiness, available capacity, destination and delivery window. Keep one pickup and one shared hostel per trip for this version. Preserve the existing rank and tie-break logic. Offer the best feasible trip. A withdrawn or timed-out trip cannot receive the same order again.
- Multiple compatible orders share a batch ID. Every order keeps its own receiver, item, state, deadlines, bill reference and history. Releasing one order must not cancel its neighbours.
- Show action-by-action history with virtual time, actor, action, order, batch and state changes. Keep failed actions visible and leave the state unchanged. Capture intermediate timeout and rematch events even if both happen within one clock jump.
- Back and ID switching must preserve shared state. Refresh should recover the running session. Reset clears the session and restores default students and clock. Server restart may clear everything.

## Manual checks before accepting the build

1. Reproduce the seven-step example above. Try posting S first, then R.
2. Add ST02 and ST03 orders to B1. Confirm they have different IDs. Cancel ST02 only. Verify the others remain assigned.
3. Post ST05 as backup with a later feasible arrival. Leave ST04's offer unanswered. Advance two minutes. Confirm the same order moves to ST05.
4. Repeat after ST04 accepts. At +4 minutes keep ST04. At +5 minutes reoffer if placement is still missing.
5. Place the order before the timeout, then leave the canteen. Verify review instead of reassignment. Check that cancellation after billing is blocked.
6. Try a wrong hostel, a food-ready time after departure, a full batch, and a window ending before arrival. Verify the reason for waiting.
7. Try an invalid delivery window. Show an error without adding an order.

## Engineering boundaries

Use one local process and one in-memory engine. A small Python standard-library server and browser interface are sufficient. No real login, GPS, money, AWS deployment, synthetic population, random traffic, AI predictions, analytics suite or concurrency testing. Keep the business rules in relay.py. The dashboard drives those rules and explains outcomes. This tests sequential interactions between multiple identities. Real simultaneous requests and database races need separate tests later.

Deliver the dashboard, launch instructions, and repeatable tests for the shared session and timeout paths. Keep the existing core tests passing.
