# Post-mortem: scans that uploaded two days late, Odense, January 2026

Facilitator: Mikkel Dahl, Odense depot manager. Attendees: two dispatchers, one delivery driver and the IT scanner team. Written up on 21 January 2026.

## Summary

Between 12 and 14 January 2026 about 900 scans from the Odense satellite reached the server on 15 and 16 January. The times recorded on the handhelds were correct. The scans had waited in the handhelds because the basement sort room has no coverage from the access point on the ground floor.

## Timeline

On Monday 12 January the basement access point went offline after a power test on the mezzanine circuit. On Tuesday 13 January drivers noticed that the handhelds showed the upload icon for hours at a time. On Wednesday 14 January a restart of the access point restored the link, but the queued uploads were then sent in batches overnight, so the server received most of them on the 15th.

## Contributing factors

The access point was not on the depot's monitoring list, so nobody was alerted. The handhelds show upload status only on a second screen, which drivers do not open at the start of a round. Dispatch relied on the morning screen, which looked quiet because the scans had not arrived yet.

## Lessons

The basement had been a known weak spot since the 2024 refit, but nobody had written it down anywhere that dispatch reads. The team agreed that a known coverage gap goes on the depot board the same day it is found, not in a notebook kept by the scanner team.

## Follow-up

- Add the basement access point to monitoring; IT to confirm by 30 January.
- Ask the scanner team whether a queued-upload count can sit on the handheld home screen in the next release.
- Dispatch to check the queued-upload count at the start of the morning sort and note it in the shift book.

Mikkel asked that the monthly pack carry a short note on the affected days, so that readers do not mistake the dip for a real drop in volume.
