# Post-mortem: guest Wi-Fi access point swap, Salzburg Linzergasse

Date of incident: 9 September 2026, 16:20 to 19:30.
Prepared by: Anja Hofer, Salzburg Linzergasse operations assistant, with input from the central service desk.
Status: final, reviewed 2 October 2026.

## Summary

Guest Wi-Fi and the card terminals on the ground floor went down for three hours and ten minutes during the evening check-in peak. Eleven arrivals were checked in on paper and the card terminal was run from the phone line. The fault was in the new access point firmware, which was installed as part of the planned upgrade of the building's twelve access points.

## Timeline

16:00: The first of the twelve access points was replaced in the stairwell cupboard.
16:20: The controller stopped seeing the replaced unit and the second floor lost signal.
16:45: The central service desk confirmed a firmware mismatch between the controller and the new access points.
17:30: The team rolled back the eleven remaining new units to the old image.
19:30: Service restored, and all twelve units were confirmed on the controller.

## What went well

The paper check-in sheet was already in the front desk drawer, so no arrival waited at the door. Anja Hofer called the two guests with late arrivals before they left home. The phone line for the card terminal worked as intended.

## What went badly

The upgrade was carried out on a Wednesday evening, which is the busiest check-in window in Salzburg. The firmware version had been tested in the training house only with a single access point, not with the full controller.

## Actions

- Future upgrades to be tested on the full controller setup in the training house before any unit in a live hotel is changed.
- Upgrades to be planned outside the check-in window.
- The paper check-in sheet to be kept in the front drawer and checked monthly.

## Lessons for other hotels

Other hotels using the same access point model should check the firmware version on their controller before any upgrade. The central service desk has the version list. Hotels with a late check-in peak should avoid planned work during that time.
