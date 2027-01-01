# Post-mortem: guest Wi-Fi outage at Cascais Bay, 9 July 2025

Prepared by the Technology team, 22 July 2025. Hotel: Cascais Bay. Duration: 4 hours 10 minutes, 14:20 to 18:30.

## Summary

Guest Wi-Fi and the staff Wi-Fi went down at 14:20 on 9 July. The cause was a firmware update to the core switch in the comms cabinet on the ground floor, applied at 14:05 by the external contractor. The switch lost its VLAN settings after restart. Guests lost internet access but the property management system kept running, because it sits on a separate wired link.

## Timeline

14:05: contractor applies firmware update to the core switch during the afternoon window. 14:20: first guest complaint at the desk. 14:35: Technology in Lisbon is called by the Duty Manager. 15:10: contractor on site and reverts the switch to the previous firmware. 16:40: VLAN settings restored by hand. 18:30: all guest and staff networks confirmed stable.

## Impact

Guests in the lobby and on floors one and two could not use the internet for four hours. The desk logged eleven complaints. Two guests asked for a room change because they were working. No booking was affected, and the card terminal stayed up.

## Causes

The update was applied in the afternoon, when the hotel is busy, rather than in the overnight window agreed with Technology. The contractor's checklist did not include a VLAN check after restart. The window was booked by phone and not recorded on the shared calendar, so the desk did not know it was coming.

## Actions

Firmware updates on the Cascais comms cabinet now take place on Sunday at 03:00 only. The contractor will add a VLAN check to the checklist. Windows must be entered in the shared Technology calendar at least five working days before the update. Owner: Technology team, with the Cascais General Manager as the local contact.

## Local terms

The comms cabinet is the grey cupboard on the ground floor where the network equipment sits. Tide is the team's name for a short Wi-Fi outage, and this one was the first Tide of the summer.
