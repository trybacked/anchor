# Support handbook

Owner: Support Lead. Current version: April 2025.

## How requests reach us

Customers write by email, use the web form inside the product or start a chat. Our monitoring also opens tickets on its own when a workspace throws errors (source MON). These are useful signals but nobody wrote to us. Sources are EML, WEB, CHT and MON.

## Priorities and first-response targets

| Priority | Meaning | First response within |
|---|---|---|
| P1 | Product unusable or data at risk | 1 hour |
| P2 | Major feature broken, no workaround | 4 hours |
| P3 | Minor fault or question | 24 hours |
| P4 | Suggestions and nice-to-haves | 72 hours |

Targets run in calendar time, day and night. The on-call engineer covers P1 and P2 outside office hours.

## Ticket status

OPN open, PEN waiting on the customer, RES resolved, CLS closed, DUP duplicate of another ticket. Mark duplicates promptly and link them to the original; all further work happens on the original.

## Response attainment

We report **response attainment** per priority: the percentage of qualifying tickets opened in the period whose first response came within the target for their priority. Qualifying tickets are those raised for customers, excluding duplicates and monitoring tickets. A qualifying ticket that never received a first response counts as missed. Internal and test accounts are not customers.

## Writing to customers

Open with what you understood, then what you will do and when they will hear from you again. Avoid "as per my last message". If you do not know the answer yet, say so and give a time. Screenshots help, but blur other people's names before sending. Never ask a customer for their password, and never accept one if it is offered; send a reset link instead. When a fix needs an engineer, say that it has been passed on, not who is at fault.

Close a ticket only when the customer has confirmed or after five working days of silence following a proposed fix. A short, honest closing note is better than a template that thanks them for their patience three times.

## Handover and on-call

At the end of a shift, leave a handover note on every P1 and P2 you still hold: state, next step, promise made. The on-call rota is published a month ahead; swaps are fine if both people record them. Anyone woken at night may start later the next day and should tell the Support Lead. Incidents affecting more than one customer get an incident channel, a single named coordinator and a status page update at least every thirty minutes until the service is stable. A written review follows within a week, focused on what allowed the problem rather than on who typed the command.

## Knowledge base

If you answer the same question twice, write an article. Articles are reviewed by a second engineer before publishing and revisited twice a year. Delete advice that no longer matches the product; stale instructions generate more tickets than missing ones.
