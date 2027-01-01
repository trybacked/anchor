# Incident report: sign-up page errors during partner webinar

Date of incident: 14 May 2025. Duration: 22 minutes, 13:40 to 14:02 CET. Severity: medium. Prepared by: Marketing Operations, reviewed by the Support Lead.

## Summary

For 22 minutes the sign-up page for the Nordlicht demo webinar showed a security warning instead of the form. Visitors arriving from the invitation email could not register. Roughly 60 people reached the page; we know from the form log that at least 19 gave up. The webinar itself was not affected, because attendees joined through the meeting link.

## Timeline

- 13:38: the first partner e-mailed the Partner Marketing lead to say the form was broken.
- 13:41: the Support Lead opened the incident channel and asked Marketing Operations to check the landing page subdomain.
- 13:52: the certificate on the subdomain was found to have expired at 13:40. The renewal had been set up on a personal account that the team could no longer reach.
- 14:02: the renewed certificate was installed and the page was confirmed working in two browsers.

## Causes

The certificate for the landing page subdomain was not on the shared renewal list. It was bought in 2023 by an engineer who has since moved teams, and the reminder email went to that person's old address.

## What we changed

- All certificates for public Ferrowick subdomains now sit on one list with a named owner, and the owner is the team, not a person.
- A reminder goes to the shared Marketing Operations mailbox 45 days before expiry.
- The partner webinar template now includes a test of the sign-up page the morning of the event.

## Impact on partners

The Nordlicht team was told by phone at 14:10 that the page was back, and asked us to send the sign-up link again to their prospects. Partner Marketing sent it at 14:20 with a short apology. No registrations were lost once the page recovered, but the partner was right to ask for a written account, and this report is that account.

Follow-up owner: Marketing Operations. Review date for the new list: 30 June 2025.
