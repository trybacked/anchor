# Incident report: booking portal outage, 17 November 2026

Reported by Lukas Brandt on behalf of the commercial team. Written 17 November 2026, the same day. Incident owner in IT: Jana Weiss.

## Summary

The web booking portal was unavailable for customers and for shop integrations from 07:40 to 09:15. During that time 412 bookings failed at the first attempt. Most affected shops retried within the hour, and the portal was stable from 09:15.

## Timeline

- 07:40: the first failed bookings arrived from the Shopify and WooCommerce integrations.
- 07:52: the duty manager was called, and the commercial team was told by chat.
- 08:10: IT found that the security certificate on the API gateway had expired.
- 08:58: a renewed certificate was installed on the gateway.
- 09:15: bookings were confirmed working in the sandbox and then live.

## Customer communication

The web tracking page and the status line on the booking portal showed a notice from 07:55. Account managers were asked to call their top ten shops by 09:30. Sanne sent a short email to all shops booked in the last 30 days at 10:00, with an apology and the offer to resend failed bookings at no extra cost. Pelle at Nordvik was called directly because his team had booked a large batch at 07:45.

## Cause

The certificate was renewed by hand, and the reminder went to a mailbox that nobody reads since the reorganisation. No one was assigned to watch the expiry date.

## Actions

- Jana will move certificate renewals to the automated process by 15 December 2026.
- The reminder mailbox will be replaced by a shared queue watched by IT.
- Sanne will review the customer email with the account team before the next incident.

## Lessons

The notice went out later than it should. Next time the first message goes within twenty minutes of the first failure, even before the cause is known. The shops that retried were grateful for the short message and did not want a long explanation.
