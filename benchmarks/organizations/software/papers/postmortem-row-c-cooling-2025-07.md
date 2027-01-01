# Post-mortem: cooling loss in row C, 14 July 2025

Prepared by Daan Kuipers with input from the night desk and facilities. Date of event: 14 July 2025, 13:20 to 14:05.

## What happened

One of the two cooling units serving row C stopped at 13:20 after its condensate pump tripped. The second unit carried the load, but the cold aisle temperature rose by about four degrees in twenty minutes. Two servers in row C shut themselves down to protect their disks. The afternoon shift lead reset them from the console at 14:05, once the pump was reset and the temperature had come back below the alarm point.

## Why it happened

The condensate pump float switch had been painted over during the April redecoration of the corridor. The float stuck, the pump ran dry and tripped. Nothing in the amber board showed the pump state, only the unit's overall status, so the first person to notice was the afternoon shift lead, who saw the temperature on the cooling log.

## What the review found

The float switch fault was not on any checklist. The cooling log had a gap of forty minutes in the afternoon because the logger was reset during the same redecoration. Nobody was assigned to watch the second unit while the first was down, so the second unit ran close to its limit with no one looking at it.

## Actions

1. Add the condensate pump state to the amber board. Owner: Daan Kuipers. Done 2 September 2025.
2. Put a label on each float switch that says not to paint over it. Owner: Priya Raman. Done 31 July 2025.
3. When one cooling unit is down, the shift lead names a person to watch the other unit's readings on the hour. Owner: Yuki Okafor. In place from 1 August 2025.
4. Add a check of the cooling log's continuity to the night desk handover checklist. Owner: Tomasz Wilk. Done 18 October 2025.

## Notes

Servers that shut down to protect their disks came back without data loss. The affected workspaces were not counted as an outage for internal reporting, but the afternoon's slow responses were noted for the weekly review.
