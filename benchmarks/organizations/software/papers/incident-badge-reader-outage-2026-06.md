# Incident report: badge reader outage, 9 June 2026

Reported by Sanne Bakker. Customer impact: none. Internal impact: staff could not enter the rack room by the main door for forty minutes. Status: closed 12 June 2026.

## Summary

At 07:52 the badge reader on the rack room door panel stopped accepting badges. The reader's screen showed a network error. Staff who had arrived for the early shift could not get in. The night desk lead was still on site and opened the door from inside using the manual key kept in the desk cupboard.

## Timeline

07:52 reader stops accepting badges; screen shows a network error.
07:55 early shift lead reports the fault in the operations channel.
08:05 facilities checks the network switch in the corridor and finds it has rebooted.
08:20 switch comes back up; reader still refuses badges.
08:32 facilities resets the reader from its own console; badges accepted again.

## Impact on the logs

The door panel log has a gap between 07:52 and 08:32. Entries made by the manual key are written on the sheet by the night desk lead, with the time and the word manual. Facilities has added a note to the log export so that the gap is not mistaken for a missing entry.

## What worked

The manual key was in the cupboard and the night desk lead knew where it was. The fault was reported within three minutes.

## What did not

The reader and the switch were on the same power branch, so the switch reboot took the reader offline as well. Nobody had written down that the two were linked.

## Changes

The reader moves to its own power branch by the end of July 2026. The manual key is listed on the wall card in the rack room. Facilities will test the manual key once a quarter.

The engineer who attended the reader fault noted that the reader firmware was two versions behind the supplier's current release. The upgrade is scheduled for the same visit as the power branch change, so that the reader is down only once.
