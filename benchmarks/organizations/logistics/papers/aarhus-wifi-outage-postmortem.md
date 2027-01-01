# Post-mortem: Aarhus office Wi-Fi outage, 2 February 2026

Author: Mikkel Dahl, IT service desk. Status: final. Blameless format.

## Summary

The office Wi-Fi was down for 2 hours and 10 minutes, from 08:20 to 10:30 on Monday 2 February. About 64 staff lost access to cloud printing and shared drives. Wired desks on floor 2 kept working, and the telephones were not affected.

## Timeline

- 08:15: the controller firmware update for the access points was pushed by the scheduled job.
- 08:20: the access points lost their configuration and dropped off the network.
- 08:41: the first help desk call came in from floor 3.
- 09:55: the desk identified the firmware update as the only change in the window.
- 10:25: the controller was rolled back to the previous build.
- 10:30: all access points reconnected and the service desk closed the incident.

## Contributing factors

The update was pushed to every access point at once. There was no test group, and the job ran in the morning when the office is busiest. The rollback steps were in an email thread rather than in a runbook, which is why the rollback took ten minutes longer than it should have.

## Actions

1. Create a canary group of five access points for every firmware release, owned by the IT service desk.
2. Move firmware update windows to 22:00 and later.
3. Write the controller rollback steps into a runbook on the IT wiki, and test it on the Odense lab controller.
4. Add a status banner to the Hub so staff know an outage is known before they phone the desk.

Actions 1 and 2 are due by 27 February 2026. Action 3 is due by 13 March 2026.

## What went well

The help desk logged the first call within 21 minutes. The service desk sent the status email to staff by 09:10, after agreeing the wording with facilities. Most staff on floor 2 moved to wired desks without being asked, which kept two meetings running. One engineer carried out the rollback over the console, and the team is grateful for that work.
