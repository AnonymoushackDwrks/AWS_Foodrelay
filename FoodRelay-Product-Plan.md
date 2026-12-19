# FoodRelay
## A campus delivery network built around trips students already plan to make

**Product plan · version 1 · Amrita Ettimadai as the proposed pilot**

A student posts, “I’m leaving Main Canteen at 8 PM for H3. I can bring three orders and spare five minutes.” FoodRelay finds compatible requests, checks when the kitchen can have them ready, and offers one trip with a clear route, workload and reward. Each customer sees whether their food is actually confirmed and when to meet the student.

The goal is to make this exchange reliable even when nobody is available, a kitchen runs late or two students try to collect the same order. All times, capacities, points, prices and campus labels below are illustrative design choices. Validate them on campus before rollout.

## 1. What to prove first

| Question | How to find out | What changes if the answer is no |
|---|---|---|
| Do customers need help often enough? | Ask about the last trip they made for food, the walk, usual alternatives and what they paid. | Concentrate on one high-demand meal period or stop expanding. |
| Will students declare a return trip before somebody asks? | Ask volunteers to post their next real trip and acceptable wait. Compare declared trips with trips actually completed. | Add a quick “leaving now” option and test fewer advance commitments. |
| Will a canteen coordinate pickup? | Walk through the order, confirmation and collection process with one operator during a busy period. | Begin with collection of existing prepaid orders that the operator allows a peer to collect. |
| Is the extra effort worth the reward? | Show extra minutes and reward before acceptance. Record declines and reasons. | Change the batch size, wait limit, meeting point or reward. |
| Is the service better than a group chat? | Record time to confirmation, messages needed, missed handoffs and extra walking under both methods. | Keep only the part of the workflow that provides a measurable improvement. |

Start with a single canteen, two approved hostel entrances and one dinner period. Invite students who would already walk that route. A campus-wide launch before there are enough overlapping trips risks showing everyone an empty screen.

## 2. One product with four views

Use a mobile-friendly web application. A verified student can switch between ordering and carrying. Canteen staff and support staff get separate permissions.

| View | Key screens and actions |
|---|---|
| Customer | Browse items, request a delivery window, set a maximum total, select a vendor or approved alternatives, review the quote, follow status, confirm receipt, tip, report a problem. |
| Student carrying food | Post a trip, specify capacity and detour limits, inspect a proposed batch, accept or decline, verify pickup, follow stop order, confirm handoffs, inspect points and earnings. |
| Canteen | Edit availability, accept or decline orders, set a ready time, view upcoming batches, mark individual packages ready, verify collection, flag delays. |
| Coordinator | Monitor unmatched requests, resolve failed handoffs, review disputed transactions, manage permitted locations, inspect aggregate performance. |

### Inputs that matter

- **Customer request.** Item, quantity, approved source options, price ceiling including delivery, public meeting point, earliest and latest acceptable receipt, last time to confirm and preferred fallback.
- **Student trip.** Pickup point, expected arrival, planned departure, latest possible departure, intended destination, acceptable extra time, carrying limits and minimum reward. A trip expires automatically.
- **Canteen offer.** Exact item, price, availability, preparation time, pickup point and latest acceptable pickup. The operator can revise estimates before commitment.
- **Campus map.** Walkable paths, walking times, open gates, accessible meeting points and restricted paths. Use measured walking times where possible. A hostel near another on a map may be separated by a locked gate.

## 3. Walk through a full evening

S will leave Main Canteen at 8 PM and walk to H3 in ten minutes. S can carry three ordinary packages, allow five extra minutes and make one other stop. The walk to H4 takes seven minutes, handing over there takes one minute, and the walk from H4 to H3 takes five. Allow one minute at H3 for the two prepared handoffs together.

| Request | Pickup | Receipt window | Decision |
|---|---|---|---|
| A, pasta | Main, ready 7:55 PM | H3, 8:10–8:20 PM | Include |
| B, sandwich | Main, ready 7:58 PM | H3, 8:10–8:25 PM | Include |
| C, juice | Main, ready 7:59 PM | H4, 8:05–8:10 PM | Include if the drink can be carried securely |
| D, rice | Main, ready 8:09 PM | H3, 8:10–8:20 PM | Seek another trip. The pickup misses S’s departure. |
| E, noodles | Main, ready 7:58 PM | H3, 8:00–8:08 PM | Seek an earlier trip. Even the direct walk arrives too late. |

S accepts A, B and C. S collects three labelled packages at 8 PM, reaches H4 at 8:07, completes C at 8:08, reaches H3 at 8:13 and finishes by 8:14. Extra time is 14 − 10 = **4 minutes**, inside the limit. The next order is never added silently.

**A useful failure test.** At 7:50 PM the canteen moves C’s ready time to 8:06. C cannot reach H4 by 8:10 even if S waits. Protect A and B, tell C immediately and look for a permitted alternative that can actually meet the deadline. If none exists, offer a later time, self-pickup or cancellation according to the disclosed policy. A revised time needs customer consent.

## 4. How booking works

1. **Either side can start.** A customer can request delivery before a trip exists. A student can post a future trip before anyone orders. Both entries have expiry times.
2. **Get a quote.** Check item availability, price, preparation time and the latest workable pickup. Show an estimated delivery fee, confirmation deadline and fallback. A request is still pending.
3. **Build a batch.** Find compatible trips, reserve the proposed capacity briefly and show the carrier pickup time, stop sequence, package count, extra minutes and guaranteed reward. Omit private customer details.
4. **Confirm the participants.** Obtain carrier acceptance, kitchen commitment and customer approval of final terms, including the agreed payment arrangement. Release holds that expire. A submitted request alone must never trigger cooking.
5. **Prepare and collect.** The kitchen confirms each package separately. A pickup code associates the correct carrier with the correct packages. A partial pickup changes only the affected orders.
6. **Track and hand over.** The customer sees their own progress and ETA. Each customer gives a separate handoff code at the meeting point. The carrier never sees all customers’ codes in advance.
7. **Settle and review.** Credit completed handoffs once, show the breakdown, accept optional tips, and record complaints or missing items against the specific order.

### Keep order status separate from trip status

| Record | Normal sequence | Exceptions |
|---|---|---|
| Order | Requested → Offered → Confirmed → Preparing → Ready → Collected → Delivered | Unmatched, expired, cancelled, disputed |
| Trip | Posted → Accepting offers → Locked → In progress → Completed | Withdrawn, delayed, interrupted |
| Assignment | Proposed → Held → Accepted → Collected → Handed over | Declined, timed out, released, failed handoff |
| Settlement | Pending → Earned → Settled | Under review, reversed, refunded |

An order can lose its assignment and return to matching while its food is already ready. Preserve kitchen state separately. A cancelled trip must never erase an existing payment or restore collected food to inventory.

## 5. The matching algorithm

**Operating principle.** Ask who can complete the delivery with the least extra effort while keeping every existing promise. A student's home block is a preference. Their declared journey today is stronger evidence.

### Step A · Eliminate impossible matches

- Check that the student is available and has opted in. Exclude self-delivery and conflicting trips.
- Confirm the vendor, item, price ceiling and preparation time. Use one pickup location per trip initially.
- Count package size, drinks and weight as well as the number of orders. Respect the student's carrying limits.
- Check every stop against its delivery window, including time spent waiting, collecting food and handing over earlier orders.
- Honour the student's latest departure, detour limit, maximum stops and reward floor. Never delay a confirmed order outside its window.

### Step B · Try different stop sequences

For each candidate route, move a simulated clock from pickup to the final destination. At each stop, add walking time, wait until the earliest permitted handoff and add handoff duration. Reject the route if any handoff finishes after its deadline. Include the remaining walk to the student's destination.

**Extra minutes = total minutes on the proposed trip − minutes on the original trip.** Measure both from the same starting time, including extra waiting caused by delivery.

For small batches, enumerate possible stop orders. With three distinct stops there are six sequences. Merge handoffs at one location while retaining individual windows. When volume grows, shortlist by pickup point and time, then test inserting one new order at each feasible position in an existing route.

### Step C · Choose across all students

1. Preserve accepted commitments and enforce all hard limits.
2. Maximise the number of requests completed inside their windows.
3. Prefer plans serving requests close to expiry and avoid repeatedly skipping the same customer.
4. Minimise extra walking and waiting, then customer fees. Use block proximity as a tie-breaker.

A simple initial approach processes urgent requests first and tries the cheapest feasible insertion. It can miss a better assignment. For small test cases, compare it with exhaustive search. Later, select among candidate batches with a constraint solver that allows each order and each trip to appear in at most one selected batch per planning round.

### A case that exposes greedy matching

S1 can deliver to H3 or H4. S2 can deliver only to H3. Both have one slot. A requests H3 and B requests H4. Assigning A to the closest student S1 first leaves B unserved. Assigning A to S2 and B to S1 serves both. Use this as an automated regression test.

## 6. Tracking, location and delivery estimates

- **First release.** Show status, last update time, the agreed window, current ETA range, number of stops ahead and a report-delay button. Refresh from stored events if the phone reconnects.
- **Finding people.** Start with volunteered canteen and departure information. A student can optionally check in near a pickup point. Only offer jobs during declared availability.
- **Optional live map.** Use explicit consent during an active delivery. Share only what the recipient needs. Hide other customers, hostel room numbers and full route history. Stop sharing at completion or withdrawal. Show the age of the last update when location is stale.
- **ETA.** Begin with the later of the planned departure and latest package ready time. Add pickup work, walking, previous stops and handoff buffers. Recalculate after delays. Distinguish kitchen waiting from student travel.
- **Personal statistics.** Show completed orders, median collection-to-handoff time, mean delivery time, on-time rate, sample size, extra minutes per trip and rewards. Separate kitchen delays and customer no-shows. Use route-level estimates until enough comparable trips exist.

## 7. Rewards, tips and accountability

Start with clearly labelled non-cash points. Show the full reward before a student accepts a batch. An illustrative rule is 10 points per completed handoff plus 5 points once for completing a batch of three. Three completed deliveries earn 35 points. Two credited deliveries earn 20 unless another agreed compensation rule applies.

- Keep item cost, delivery fee, carrier earnings, platform fee, points and optional tips in distinct fields. Do not treat points as money.
- For a real paid pilot, agree with the canteen who takes payment, who settles delivery fees and who handles reversals. Avoid asking the carrier to finance someone else's meal.
- Allow tips after verified delivery. Display what the carrier actually receives. A pending tip should never decide matching priority.
- Show customers the total price before confirmation. Authorise any changed vendor, price or timing. Preserve a carrier's accepted reward terms when a different customer cancels.
- Record earnings through an append-only ledger. Use unique event IDs to prevent double credit. Correct mistakes through linked reversal entries.

## 8. Failure handling

| Failure | System response |
|---|---|
| No student accepts | Expire at the promised cutoff and show self-pickup, a new window or cancellation. Keep the customer informed. |
| Two students accept simultaneously | Commit the first valid acceptance atomically. Release the second hold and refresh both screens. |
| Carrier withdraws before pickup | Reopen only affected assignments, check food status and retry within the remaining time. |
| Carrier cannot finish after collection | Contact support and the affected customers. Require a verified transfer or agreed return. Do not dispatch someone to collect the same package again. |
| Item is unavailable | Seek an approved substitute or release the order. Never change an item silently. |
| Customer misses the handoff | Use an agreed wait period and contact method, then escalate under the published handoff policy. Protect other deliveries. |
| Connection drops | Restore the last confirmed state and retry the same event once connectivity returns. Prevent duplicate handoffs and duplicate rewards. |
| Fake completion or disputed order | Preserve event records, hold disputed settlement, allow review and record the final decision. |

## 9. Suggested engineering design

Start with a responsive web client, a Python API, PostgreSQL and one background worker for matching, reminders and expiry. A single application with separate modules keeps the first release understandable. Add geospatial indexing or a separate matching service only if measurements justify it.

| Module | Main records | Responsibility |
|---|---|---|
| Identity and campus | users, roles, meeting_points, paths | Membership, permissions, walking estimates |
| Canteen | vendors, menu_items, availability, kitchen_tickets | Price snapshots, opening windows, preparation and collection |
| Booking | orders, order_items, approved_alternatives | Customer constraints, quote, confirmation, cancellation |
| Matching | trips, offers, batches, stops, assignments | Capacity, deadlines, route, accepted commitments |
| Tracking | order_events, trip_events, notifications | Status history, latest ETA, alerts and retries |
| Rewards | ledger_entries, tips, settlements | Credits, pending balances, corrections and refunds |
| Support | disputes, reports, audit_events | Issue handling, access review and resolutions |

**Database rules.** An order can have only one active assignment. Recheck capacity and route feasibility when accepting an offer. Commit assignment, capacity usage and the event together. Make retries safe using a unique request key. Keep historical prices and timestamps so a menu edit does not change earlier orders.

**Operations.** Publish service hours and canteen availability. The website can accept future requests when nobody is currently delivering. Monitor old pending orders, delayed notifications, failed matching jobs and unreconciled rewards. Test restoring a backup. Give the coordinator a way to pause new orders while existing deliveries finish.

## 10. Development sequence and stopping points

| Stage | Deliverable | Evidence needed before moving on |
|---|---|---|
| 0 · Observe | Map one real route, interview students and a canteen operator, agree on meeting points and handling of exceptions. | A real recurring problem and plausible volunteer supply. |
| 1 · Manual trial | Coordinate requests and posted trips manually with an opt-in group. Keep private details out of shared sheets. | Record completed and failed requests, waiting time, detours and willingness to repeat. |
| 2 · Basic service | Accounts, menu, order windows, student trips, manual acceptance, pickup, handoff and status. | Two phones can complete one order end to end. Duplicate acceptance and duplicate credit tests pass. |
| 3 · Scheduling | Automatic eligibility, same-route preference, multi-order scheduling and reward preview. | The worked evening produces a feasible batch. Impossible requests receive an explanation. |
| 4 · Pilot readiness | Canteen confirmations, tracking, failure recovery, points, support, service hours and operating procedures. | Rehearse delayed food, carrier withdrawal, failed pickup, no-show and offline recovery. |
| 5 · Expansion | Additional canteens, approved automatic source selection, optional location sharing and payment integration. | Evidence of repeated use, viable costs and partner agreement. |
| 6 · Learning from data | ETA prediction, offer acceptance and demand forecasting where useful. | Beat simple baselines on later unseen trips without worsening reliability for new users. |

**First meaningful stopping point.** Stage 2 proves that the exchange works. Stage 3 proves whether the algorithm improves it. Stage 4 is the proposed target for a supported campus pilot. Paid operations require separate arrangements for collection, settlement and disputes.

## 11. Validation and ownership

Compare manual coordination, nearest eligible student, simple first-fit scheduling and the proposed batch planner on the same requests. Include deadlines, insufficient capacity, simultaneous requests, delayed meals and zero available students. Keep synthetic tests separate from observed campus results.

| Measure | How to calculate it |
|---|---|
| On-time fulfilment | Requests completed within their window divided by all valid requests, including unmatched ones. Report customer withdrawals separately. |
| Supply coverage | Requests with at least one feasible willing carrier divided by all valid requests. |
| Carrier burden | Actual trip time minus estimated direct trip time. Report median and worst cases. |
| Confirmation speed | Time from request to accepted assignment. Report expired requests separately. |
| Batching benefit | Orders per completed trip and extra minutes per completed order. |
| Repeat participation | Share of customers and carriers who choose to use the service again during a later comparable period. |
| Operating cost | Rewards, support, payment and infrastructure expenses per completed order, tracked separately from food value. |

**Suggested three-person ownership.** One person designs the matcher, examples and benchmarks. One owns the database, booking, permissions and settlements. One owns the mobile screens, canteen workflow and user trials. Agree on a shared example order, trip, event sequence and failure response before splitting work.

**Decision after the trial.** If few students offer trips, focus on coverage and incentives. If offers exist but handoffs fail, fix timing and collection. If manual coordination succeeds but the planner adds no benefit, keep the simpler method. Expand only where the evidence supports it.
