# SantaRelay 🎅
## FoodRelay’s festive transformation for Winter Hacks

> **Stay warm. Make a wish. Someone heading your way can help.**

It’s 7:45 pm. Meera is revising in her hostel and wants a hot coffee. Two other students in her block need a sandwich and a bar of chocolate. Arjun is already at the canteen and plans to walk back at 8 pm.

Arjun can pick up all three orders on one trip. He chooses to earn credits on two deliveries and give Meera the third delivery for free. Meera sees a message on her phone.

> 🎁 Arjun gifted you the delivery. Your coffee costs ₹30. Delivery costs 0 credits.

**That last choice makes Arjun Santa.** He gives Meera his time and saves her a trip. He can do that without buying her coffee out of his own pocket.

## 1. What changes for winter?

FoodRelay matches students who need food with someone already returning from the canteen. SantaRelay extends that idea to other campus errands and lets students gift a delivery, share credits or buy a surprise for a friend.

| FoodRelay | SantaRelay |
| --- | --- |
| Receiver (R) places an order | A **Wisher** names an item, a pickup point and a delivery window. |
| Source (S) posts a return trip | A **Relay partner** shares where they are, when they’re leaving and where they’re going. |
| One source can carry grouped orders | **Santa’s sack** shows up to three students’ wishes on one trip. Each keeps a separate bill and handoff. |
| Source earns a delivery reward | The partner can choose **Accept & Earn** or **Become Santa** for each wish. |
| Credits reward the person delivering | Earned credits can fund a future delivery, go to a friend or enter a community pool. |
| Order tracking | A winter map shows progress and an ETA. Gifted deliveries get Santa messages. |

### What can someone wish for?

| Campus pickup point | Example wishes |
| --- | --- |
| Canteen or café | Hot coffee, a sandwich, soup or a snack |
| Stationery shop or print centre | A notebook, pens or a prepaid print order |
| Campus store | Toothpaste, soap or other small essentials |
| Gift counter | Chocolates, a card or a wrapped present for a friend |

Start with small, permitted items at one pickup point per trip. The same matching system can support each shop independently.

## 2. What exactly is the gift?

The partner chooses how to handle each delivery. The checkout screen always shows **item cost in rupees** and **delivery cost in credits** separately.

| Partner’s choice | Who pays for the item? | Who covers delivery? | What does the partner receive? |
| --- | --- | --- | --- |
| **Accept & Earn** | The requester | The requester pays credits. | The agreed reward after the platform fee. |
| **Become Santa** | The requester | The partner volunteers. The platform waives both fees. | A thank-you and a Santa badge. No credits. |

A student can also give a gift without leaving the hostel.

- **Gift credits to a friend.** Transfer 11 credits to a friend’s wallet. They decide when to spend them.
- **Sponsor a delivery.** Donate 11 credits to the community pool. The pool can cover one student’s regular delivery at the example rate. The partner still earns credits. For the demo, give the first student who requests sponsorship the next available 11 credits. Keep the donor anonymous to the recipient.
- **Send a Secret Santa gift.** Choose a friend, pay for the item and cover any delivery charge. The friend receives the present and owes nothing. Let them accept a pickup location without revealing the surprise.

**Use the right message for each gift.** If the partner volunteers, say “Your Santa gifted the delivery.” If a donor covers a paid delivery, say “A Secret Santa covered your delivery.” Only say “Your gift is fully paid for” when someone has covered the item too.

## 3. Follow the credits on one trip

For the prototype, use virtual credits with no cash withdrawal. Give demo accounts a visible starting balance. Simulate item reimbursement separately using the bill.

The following example uses a **10-credit delivery reward** and a **10% platform fee on each side**. These are adjustable demo values.

- The requester pays 10 credits plus 1 credit in fees, for a total of **11**.
- The partner earns 10 credits less 1 credit in fees, for a total of **9**.
- The platform keeps **2** credits. The transaction balances because **11 = 9 + 2**.
- A volunteer delivery puts **0** in all three columns. The item price stays the same.

### Arjun’s walk back to the hostel

| Wish | Item bill | Arjun’s choice | Wisher spends | Arjun earns | Platform keeps |
| --- | ---: | --- | ---: | ---: | ---: |
| Meera’s coffee | ₹30 | Become Santa | 0 | 0 | 0 |
| Ravi’s sandwich | ₹60 | Accept & Earn | 11 | 9 | 2 |
| Nila’s chocolate | ₹40 | Accept & Earn | 11 | 9 | 2 |
| **Trip total** | **₹130** | **3 handoffs** | **22 credits** | **18 credits** | **4 credits** |

If Arjun paid ₹130 at the counter, the three students reimburse ₹30, ₹60 and ₹40 respectively. That returns his purchase cost. His reward is the separate 18-credit wallet entry.

### What happens to those 18 credits?

Arjun taps **Sponsor someone’s next delivery**. He donates 11 credits and keeps **7**. Tomorrow, a student ordering a notebook chooses an available sponsored delivery. The student pays for the notebook. When the handoff is confirmed, the pool spends 11 credits, the next partner earns 9 and the platform keeps 2.

If the next partner volunteers instead, release the reserved 11 credits back to the pool. A wish should never consume a sponsorship and a volunteer gift together.

| If Arjun changes his choices | Total delivery credits spent | Arjun earns | Platform keeps |
| --- | ---: | ---: | ---: |
| All three deliveries earn rewards | 33 | 27 | 6 |
| Two earn rewards, one is gifted | 22 | 18 | 4 |
| All three are gifted | 0 | 0 | 0 |

The ₹130 item bill stays the same in every case. The platform earns credits only on rewarded deliveries. These virtual fees do not establish cash revenue.

## 4. The winter experience

### Inside the hostel

Show a warm room, a glowing window and gentle falling snow outside. Keep the item search and cost breakdown easy to read. Snow is a festive illustration that can be switched off.

> **What would make your evening warmer?**  
> Choose a campus shop, add your wish and tell us when you need it.

The Wisher sets the item, quantity, spending limit, hostel collection point and latest arrival time. Offer **Request a delivery** and **Send a gift**. Show who will cover each cost before confirmation.

### At the canteen

> **Heading back to Block A at 8 pm?**  
> Two wishes are in your sack. You have room for one more.

On each wish card, show the pickup point, destination, deadline and expected detour. Put both choices side by side.

| Accept & Earn | 🎅 Become Santa |
| --- | --- |
| You earn **9 credits**. | You earn **0 credits**. |
| Delivery costs **11 credits**. | You gift the delivery. Both platform fees are waived. |

At **3/3**, close the trip to new requests. Let the partner leave with one or two wishes if departure time arrives.

### On the way

Use a short Santa typing animation when a real order update arrives. Keep the status visible after the animation. Use the partner’s name for regular deliveries.

| Actual event | Gifted delivery message |
| --- | --- |
| Searching for a match | “Looking for someone heading your way…” |
| A partner volunteers | “Arjun is your Santa tonight! Delivery is free.” |
| Counter order confirmed | “Santa placed your order. Your coffee is being made.” |
| Bill attached | “Your coffee came to ₹30. View the bill.” |
| Partner departs | “Santa is on the way. Meet at the Block A entrance in about 8 minutes.” |
| Recipient confirms handoff | “Wish fulfilled! Send Arjun a thank-you.” |

Use a sleigh marker for a volunteer trip and an ETA for each recipient. If the demo simulates movement, label it **Simulated route**. Each student sees only their own order details.

## 5. Keep FoodRelay’s matching and handoff rules

1. **Sign in.** Use distinct student accounts. For the demo, use sample IDs and separate partner and Wisher panels.
2. **Match the route.** Filter by shop, departure time, expected arrival and free slots. Prefer the same hostel and block, then the shortest detour. A fourth wish waits for another partner.
3. **Reserve a slot.** Give each accepted wish a short timer. Reserve the quoted credits from one payer. Release them immediately if the partner volunteers.
4. **Handle silence.** If the timer expires before purchase and the partner hasn’t responded, free the slot and offer the wish again. Never turn a free delivery into a paid one without the Wisher’s approval.
5. **Confirm the purchase.** Record “Order placed” first, then attach the bill. Stop automatic reassignment once the counter accepts the order. Allow cancellation before placement, check with the shop after placement and close cancellation once billed. Ask before exceeding the spending limit.
6. **Track the group.** Give the trip one ID and each wish its own ID, bill, status and confirmation code. If one item is unavailable, release only that wish’s reserved credits.
7. **Complete each handoff.** The recipient confirms with a code. Settle that wish once, show the wallet receipt and offer a thank-you. A repeated tap must never pay twice.

## 6. A 90-second hackathon demo

Before the demo, give each Wisher 30 credits. Start Arjun and the pool at zero. Queue Ravi’s and Nila’s wishes, then introduce a fourth request once Arjun has accepted three.

| Time | What to show |
| --- | --- |
| 0–15 seconds | Open Meera’s hostel screen. Request a ₹30 coffee. Show the regular 11-credit delivery estimate. |
| 15–30 seconds | Switch to Arjun at the canteen. Match three wishes bound for Block A. Show the three open wish cards. |
| 30–45 seconds | Choose **Accept & Earn** twice. Tap **Become Santa** for Meera. Meera sees delivery drop from 11 to 0 while the coffee stays ₹30. A fourth wish waits at 3/3. |
| 45–65 seconds | Confirm the counter order, attach the bill and start the simulated trip. Show the Santa typing animation and ETA. |
| 65–80 seconds | Confirm all three handoffs. Show Arjun earning 18 credits and the platform receiving 4. |
| 80–90 seconds | Donate 11 credits. Show Arjun’s remaining 7 and a sponsored delivery becoming available on another student’s screen. |

**First build the core trip.** Support three students, a choice for each wish, a bill, tracking, handoff confirmation and a working wallet. Include one community sponsorship so judges can follow a gift from one trip to the next. Direct friend transfers, surprise purchases and live GPS can follow.

## 7. Pitch to the judges

> It’s a cold evening. Three students in one hostel want something from the canteen. A fourth is already there and walking back. SantaRelay brings those three wishes onto one trip. The student making the trip can earn credits, gift a delivery or use today’s earnings to sponsor someone tomorrow. Even a student who stays inside can be someone’s Santa.

**After the holidays**, keep Relay running with the same campus shops, grouped trips and wallet. Rename “Become Santa” to “Gift this delivery” and keep the community pool open all year.
