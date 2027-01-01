# Post-mortem: launch email sent to the wrong segment

Date of send: 8 October 2025. Written: 13 October 2025. Facilitator: Marketing lead. Attendees: Marketing, Support Lead, Head of Customer Success, RevOps.

## What happened

The launch email for the Forms module was meant for active Business accounts. It went out at 10:05 CET to 380 contacts in the Enterprise segment as well. Most of those accounts already had the module through their contract, so the email repeated an offer they could not use. Nine people replied to ask why they were being sold something they had. Two of them had an open ticket with Support on the same topic.

## Why it was possible

The segment was saved from an old copy of the audience definition, made in August for a different campaign. The preview count on the screen showed 1,140 contacts, which looked plausible because the Business segment was about that size. Nobody compared the preview with the expected number, and the template still carried the plan name of the earlier campaign in its footer.

## What allowed it

- There was no step where a second person looked at the audience before the send.
- The send button let the sender choose a segment that had been copied from an earlier campaign, with no warning that the copy was old.
- The team had sent the same email two weeks earlier, so the content felt routine and the audience was not rechecked.

## Actions

- From November 2025, every audience is confirmed by a second person, who compares the count against the expected number written on the launch plan.
- Segments copied from earlier campaigns are archived on copy and must be rebuilt.
- The apology went out on 9 October from the Head of Customer Success to the affected contacts, with a named contact for questions.

The send was not a data incident. No personal data left the company, and the segment was internal to Mailharbour.
