# Incident report: room booking screen showed last week's bookings

Reported by Support Lead's team on 22 October 2026. Severity: P3, internal. Affected: staff using the meeting room booking screen on the Rotterdam and Dublin floors. No customer data involved.

## Summary

After the update of 19 October 2026, the room booking screen on the wall panels and in the staff web view showed the bookings of the previous week. Rooms that were free looked taken, and rooms that were booked looked free. Staff who relied on the screen walked into occupied rooms on the Rotterdam floor twice before anyone noticed.

## Timeline

The update went out at 06:00 on Monday 19 October. The first report arrived at 09:20 from a colleague in the east wing who had booked a room for a client call. Facilities checked the panel, found the stale data, and put a paper sign on the affected doors by 10:15. The vendor confirmed the fault at 13:40 and rolled back the sync job the same afternoon.

## Root cause

The sync job reads the booking calendar in pages. After the update, the page size was changed from 200 to 20, and the job stopped after the first page without raising an error. The job still reported success, so the fault was not visible on the supplier's status page.

## Impact

Nine meeting rooms were affected across two floors. Two client calls were moved to a different room. Nobody was harmed, and no bookings were lost, because the booking calendar itself was correct throughout.

## Follow-up

The vendor will add an alert when the sync job reads fewer records than the calendar holds. Facilities will check the wall panels against the calendar on the first working day after each update. The Head of Operations has raised the matter with the supplier, and will report back at the next operations meeting.

## Notes

The paper signs worked better than expected. Keep the same approach for the next update, and make sure the signs go on the doors, not only the panels, so that people approaching from the stairs see them first.
