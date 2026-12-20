# FoodRelay | Three dinners, one winter walk

**Recording plan · 2 min 45 s** including the end card. Read only the quoted lines. Prepare the terminal and browser tabs before recording. Cut typing and polling delays. Label the simulator footage **Local demo**.

## Set up off camera

From the repository root, run `python server.py` in a fresh terminal. Open these pages side by side.

- [Source ST04](http://127.0.0.1:8000/source?student=ST04) carries the batch.
- [Receiver ST01](http://127.0.0.1:8000/receiver?student=ST01) cancels **O1, soup**.
- [Receiver ST02](http://127.0.0.1:8000/receiver?student=ST02) receives **O2, pasta**.
- [Monitor](http://127.0.0.1:8000/monitor) shows the batch and audit result. Crop out the tester OTP column and contact details.

In a second PowerShell window, run this once on the empty local server. Keep the simulator clock at 19:50. Leave the Monitor scenario buttons alone because they reset the session.

```powershell
$api = 'http://127.0.0.1:8000/api'
function Send-RelayDemoPost($path, $payload) {
    Invoke-RestMethod "$api/$path" -Method Post -ContentType 'application/json' -Body ($payload | ConvertTo-Json)
}
Send-RelayDemoPost 'source/status' @{
    student_id='ST04'; active=$true; contact_number='9000000004'
    destination='H3 Gate'; capacity=3; approx_leave_time='20:00'; walk_minutes=10
}
1..3 | ForEach-Object {
    Send-RelayDemoPost 'orders' @{
        receiver_id="ST0$_"; contact_number="900000000$_"
        food=@('Soup','Pasta','Roll')[$_ - 1]; location='H3 Gate'
        earliest_delivery='20:05'; latest_delivery='20:25'
    }
}
```

Check for three open orders. O3 belongs to ST03 and stays in the batch. For another take, stop the local server with Ctrl+C, restart and repeat setup. Prepare the benchmark output and choose the AWS clip using the [evidence checklist](QA_CHECKLIST.md#aws-evidence). Never record credentials.

## Recording script

### 0:00–0:15 | The festival dinner rush

Show all three H3 Gate orders on Monitor and ST04's trip from Main Canteen.

> It's a cold evening after the campus festival. Three students want dinner at H3 Gate. A fourth is already walking back from the canteen. Can they share that trip and still handle a change of plans?

### 0:15–0:35 | Dispatch one offer

Run this in the setup window. Show O1 moving from `OPEN` to `OFFERED`, the 19:52 deadline, then click **Accept Offer** as ST04.

```powershell
Send-RelayDemoPost 'orders/dispatch' @{order_id='O1'}
```

> I trigger dispatch for the soup. FoodRelay ranks eligible carriers and offers it to ST04. They have two simulated minutes to respond. They accept.

### 0:35–0:55 | Three receivers and one carrier

On Source, click **Accept Order** for O2 and O3. Show B1 at 3/3. Open O2 chat as ST02 and send “Meet by the lights?” Reply as ST04, “Yes, H3 Gate.”

> The pasta and roll are going to the same gate. Now one carrier has three orders. The pasta receiver can arrange a meeting spot in their own order chat.

### 0:55–1:25 | O1 only · warmth and cancellation

On O1, enter 20:15 as the delivery ETA and click **Mark Billed**. Show the API result below. On ST01, choose **Request Cancellation**, enter “Staying at the concert” and confirm. Pause on `CANCEL_REQUESTED`. As ST04, **Approve** and confirm. Show `CANCELLED_MUTUAL`.

```powershell
(Invoke-RestMethod "$api/view/receiver?student_id=ST01").data.my_orders |
    Select-Object order_id,carry_minutes,warmth_budget_minutes,warmth_warning
```

> The soup's estimated carry time is 25 minutes. That exceeds our 20-minute warmth budget, so the app flags it. It's an estimate. When the concert runs late, the student asks to cancel. After billing, neither side can cancel alone. The carrier agrees. The pasta and roll stay active.

### 1:25–1:55 | O2 only · handoff

On O2, **Mark Billed** with ETA 20:10, then **Collected / Delivering**. Compare ST02's four-digit code with ST04's empty input. Try a different four-digit code first. At the simulated handoff, enter ST02's code and click **Verify OTP**. Show `DELIVERED` and the 10-point credit. On Monitor, click **Verify Audit Chain**.

> The carrier's screen hides the code. A wrong guess fails. At handoff the receiver shares the code, and the carrier earns ten non-cash points. The audit check verifies the current event chain.

### 1:55–2:15 | Synthetic benchmark

Show the two rows from `python benchmark.py`. Keep **Synthetic · 9 orders · 3 carriers** visible.

> In this simulation, three carriers completed three of nine orders with one slot each. With three slots each, they completed all nine in the same three trips. We haven't measured that effect on campus.

### 2:15–2:40 | AWS evidence · select one take

**Live race, pending verification.** Show the deployed API health response, both accept responses and the persisted carrier for a fresh test order. Use this line only after observing a 200 and a 409 with `CONCURRENCY_CONFLICT`.

> API Gateway sends both requests to Lambda. Both carriers tried to accept the same order. DynamoDB rejected the stale write. Here is the one carrier saved on the order.

**If the second response is 400**, show the actual error and saved assignment. Say “The second request saw an already assigned order and failed validation” only if the response confirms it. Omit the stale-write claim.

**Local alternative, pending evidence.** If using AWS SAM CLI locally, show an actual successful invocation of FoodRelay's Lambda handler and its response. With the in-memory backend, say “Here the AWS SAM CLI runs our Lambda locally. This run uses memory. Our separate offline tests simulate DynamoDB conflicts.” Label the clip **Local SAM**. If neither AWS path is verified, hold the recording for AWS evidence.

### 2:40–2:45 | Close

> FoodRelay. Share the walk home after the festival.
