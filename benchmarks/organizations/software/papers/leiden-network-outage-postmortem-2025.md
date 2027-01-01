# Post-mortem: Leiden network outage during the office move, 18 November 2025

Prepared by: ENG network delegate
Review meeting: 25 November 2025
Format: blameless. The aim is to find what allowed the failure, not who ran the command.

Summary

On Tuesday 18 November 2025 the Leiden office lost its internet link from 09:12 to 12:47, a little over three and a half hours. The cause was a routing table on the old link that still sent the Wi-Fi network to the decommissioned port. The replacement firewall had been configured in the new building, but the change was not applied to the old one before traffic moved.

Impact

Forty-six staff lost access to shared drives and the internet. Calls to the Leiden office were routed to the Hamburg backup line, which worked. No customer-facing service was affected.

Timeline

09:12 Link drops. The status board shows the outage at 09:20.
09:40 Network delegate finds the old routing table pointing at the wrong port.
10:30 Traffic is moved to the new firewall, but the Wi-Fi network still fails authentication.
12:47 Full service restored after the Wi-Fi VLAN mapping is corrected.

Contributing factors

- The cutover runbook said to verify the VLAN mapping but did not name the person to check it, so no second engineer signed it off.
- The cutover was moved two days later because the movers were delayed, and the old routing table was not re-checked after the move.
- The status page notice was not updated after the first hour.

What went well

Floor representatives relayed updates to colleagues within twenty minutes. The Hamburg backup line was used without delay, and the drop-in sessions had prepared staff for a possible outage.

Actions

- ENG network team: add a named second checker to the VLAN step of the runbook by 31 January 2026.
- ENG network team: test failover before any future office move, and record the result in the project folder.
- Operations administration: add a status page update template with a fixed interval for planned and unplanned outages.
