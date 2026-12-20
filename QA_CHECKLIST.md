# FoodRelay | Winter Hacks submission checklist

**Submission on hold.** Local checks below were run on `feat/p3-demo-script` at `d33aa97` on 20 December 2026. Unchecked items still need evidence. Repeat the checks on the exact revision submitted.

## Event requirements

See the [Winter Hacks schedule](https://www.wemakedevs.org/aws/winter) and [official rules](https://www.wemakedevs.org/aws/winter/rules). The build window runs from 17 December 2026 at 08:00 IST through the end of 20 December IST. Confirm the form cutoff and submit before midnight. Stop development at the deadline.

- [ ] Confirm original work during the event, matching repository history, permitted licences and credits for reused material.
- [ ] Confirm each teammate is 18 or older, a university student in India, registered individually on WeMakeDevs, checked in for Winter Hacks and on one team only. Teams may have 1–4 people.
- [ ] Check each AWS Builder Center profile for mandatory student verification via SheerID. Verification may finish after submission. Track it privately.
  - [ ] Lead
  - [ ] Core
  - [ ] UI
  - [ ] AWS
- [x] [Public GitHub repository](https://github.com/AnonymoushackDwrks/AWS_Foodrelay) confirmed via GitHub CLI and an unauthenticated HTTP 200.
- [ ] Reopen the submitted revision signed out. Check setup instructions, licences and secrets before sharing.
- [ ] Prepare a short writeup explaining the winter festival problem, what the team built, where AWS runs and which AI coding tools were used, including Codex.
- [ ] Show actual AWS use in the recording. The event permits AWS open-source tools locally or AWS services. The live DynamoDB race is a FoodRelay demo goal. A hosted URL is a team check for a deployed entry.

## Local verification

Run from the repository root with Python and Node available for the UI tests.

```powershell
python -m unittest discover -s tests
python -m unittest discover -s tests -p test_phase1_trust.py -v
python -m unittest discover -s tests -p test_aws_store_mock.py -v
python benchmark.py
python benchmark_optimal.py
```

- [x] Full suite passed 76/76. The focused runs are subsets. All five trust tests passed, including audit tamper detection. All three offline AWS tests passed with a mocked store.
- [x] Rehearsed the [recording sequence](DEMO_SCRIPT.md) over local HTTP. Dispatched O1, accepted the offer, added O2 and O3, exchanged O2 chat messages, billed O1 and approved mutual cancellation. O2 rejected a wrong OTP with HTTP 400, then reached `DELIVERED` with 10 points. Audit returned `valid=true`.
- [x] Billing O1 at 19:50 with ETA 20:15 returned `carry_minutes=25`, `warmth_budget_minutes=20` and `warmth_warning=true`. The Monitor banner reads `thermal_warning`, so show the API fields. The estimate uses elapsed minutes and has no temperature sensor.
- [ ] Rehearse in the recording browser. Confirm the 19:52 offer deadline, B1 at 3/3, chat on O2 and O3 still accepted after O1 cancellation. Check ST04 cannot see the OTP before handoff. Crop Monitor's tester data. Use synthetic identities throughout.
- [ ] On a separate take, confirm unilateral cancellation and withdrawal fail after billing. Reject a mutual request to check `MANUAL_REVIEW`. Never reuse a cancelled order for delivery.

### Synthetic results reproduced locally

| Fixture | Baseline | Comparison |
| --- | --- | --- |
| Evening, 9 orders and 3 carriers | One slot each, 3/9 completed (33.3%), 3 trips, 30 points | Three slots each, 9/9 completed (100%), 3 trips, 105 points |
| H3/H4 greedy trap | Greedy matched 1/2 | Optimal matched 2/2 |
| Campus dinner rush | Greedy matched 4/6 | Optimal matched 6/6 |

The evening model estimates 60 walking minutes saved for batching using `(9 completed orders - 3 trips) × 10 minutes`. This compares with nine individual walks. Both benchmark modes used three trips. The matcher fixtures count assignments only. These runs provide no field measurements or live AWS performance data.

## AWS evidence

**Pending.** No verified deployment URL, live race capture or local SAM invocation was available for this review. The local server serializes accepts with a Python lock. Its race scenario and the mocked AWS tests cannot establish a live DynamoDB conflict.

- [ ] For the live path, record the deployed revision and stack outputs `ApiUrl`, `TableName` and `FunctionArn` from [template.yaml](template.yaml). Confirm the Lambda environment points `FOODRELAY_TABLE` at that table. Check budget alerts and assign a cleanup owner.
- [ ] Request `GET /api/health` on the deployed API. Require HTTP 200, `ok=true` and `backend=DynamoDBStore`. Check `GET /api/view/monitor` separately. The local Python server lacks the Lambda health route.
- [ ] Open the shared frontend URL signed out. Check the browser console, CORS and Network panel. Verify requests reach the intended API and a second client sees the saved state. The SAM template provisions the backend only.
- [ ] On an isolated test stack, create a fresh open order for ST01. Activate ST04 and ST05 with matching canteen, destination and free capacity. Leave the order undispatched. Send simultaneous `POST /api/orders/accept` requests with the same `order_id` and different `student_id` values. Omit idempotency keys or use distinct ones.
- [ ] Save both status codes and redacted bodies, then reload Monitor and verify exactly one persisted carrier matching the successful request. Record the time and order ID. Classify the result using the table.
- [ ] If using local AWS tooling instead, capture a successful AWS SAM CLI invocation of the actual handler, show its backend and label the clip accurately. Keep the live race pending.

| Observed result | What the recording may claim |
| --- | --- |
| One 200 and one 409 with `code=CONCURRENCY_CONFLICT`, one persisted winner on DynamoDB | A conditional write rejected a stale version in this run. |
| One 200 and one 400 | Read the error. An already-taken order indicates ordinary state validation. This provides no evidence of a conditional-write conflict. |
| Two successes, no winner, inconsistent saved state or unexpected errors | Stop the take and investigate. Do not claim a successful race. |

## Final handoff

- [ ] Time the exported [demo](DEMO_SCRIPT.md) including titles and credits. Target 2:45 and keep it strictly under 3:00. Check audio, legibility and AWS footage.
- [ ] Upload to YouTube as public or unlisted. Play it signed out and verify all shared links.
- [ ] Submit the public repository, YouTube link and writeup once per team on the Winter Hacks form. Save the confirmation privately.
