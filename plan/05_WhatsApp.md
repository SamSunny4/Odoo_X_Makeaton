# WhatsApp bot | Feasibility and 20-hour scope

## Recommendation

A WhatsApp bot can fit as a small stretch feature if the WhatsApp Business Platform account and developer setup already work. Keep it to course FAQs, enquiry capture and human handoff. The [Antigravity brief](03_Antigravity.md) owns this feature.

If you mean a chatbot on the driving school's website, that is easier and has no WhatsApp account or messaging-policy dependency. A WhatsApp bot receives and sends messages through Meta's WhatsApp Business Platform.

## Live integration requirements

Before spending implementation time, confirm you have:

- A Meta developer app with the WhatsApp product and a WhatsApp Business Account.
- A configured test number or business number that can send and receive messages.
- The phone number ID and an access token stored outside Git.
- A public HTTPS webhook endpoint. Meta requires HTTPS and webhook verification.
- Someone available to test from an allowed recipient number.

Meta's webhook setup requires a secure HTTPS endpoint and an App Dashboard subscription. See [Meta webhook setup](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/). The current WhatsApp policy allows free-form replies within the 24-hour customer service window. Business-initiated conversations require approved templates. See [WhatsApp Business messaging policy](https://whatsappbusiness.com/policy/).

## Demo behaviour

1. Learner sends a message such as 'courses', 'price', 'schedule' or 'talk to staff'.
2. Bot replies using a short set of reviewed course details from core.courses.COURSES.
3. If the learner asks to enrol or requests follow-up, collect a name, phone and course interest, then create an enquiry through the existing office service.
4. Reply with an honest acknowledgement and office contact option. The office sees the lead and handles the follow-up.

Do not collect identity documents, government ID numbers, payment details, learner licence numbers or sensitive progress information over this bot. Do not let it confirm bookings, payments, licence eligibility or RTO dates. Route unsupported questions to a person.

## Work estimate and fallback

| Availability | Deliverable | Budget |
|---|---|---:|
| Meta account, number, credentials and public HTTPS already work | Verify inbound webhook, handle a small FAQ menu, capture an enquiry, test handoff and protect the token | Up to 2 hours |
| Credentials exist but public HTTPS is unavailable | Build a local webhook simulator and a click-to-chat link | Up to 2 hours |
| Business account or number is not configured | Keep the course page and enquiry form. Add a click-to-chat link if time allows. Do not claim a live bot. | 0–30 minutes |

Take this time from manual callback tracking and owner-level collection totals. Do not cut role checks, booking conflict prevention, credit correctness or recovery from a vehicle breakdown.

## Acceptance checks

- FAQ requests return only reviewed course information.
- Unknown questions offer a human handoff.
- An enquiry becomes one office lead, even when Meta retries a webhook delivery.
- Invalid webhook signatures are rejected.
- No access token, message body, ID or payment secret appears in source, logs or user-visible errors.
- A failed or unavailable webhook does not create a lead or claim a message was sent.
