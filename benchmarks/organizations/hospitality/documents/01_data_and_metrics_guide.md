# Data and Metrics Guide

Owner: Revenue Analytics, Wrenfield Hotel Collection
Audience: anyone who builds a report, a slide or an answer from the reporting database

## Why this guide exists

Over the years the same question has produced three different answers depending on who pulled the numbers. The front office counted rooms one way, finance another, and the commercial team a third. This guide is the agreed version. If a report disagrees with it, the report is wrong until this guide is changed.

The reporting database is a nightly copy of the property management system, joined with the channel and rate plan tables that Revenue Analytics maintains. It is read-only. If you spot a wrong record, do not work around it silently in your query: raise it with the hotel so it is fixed at source, then note it under your report. The nightly copy usually completes before six in the morning. When it fails, a banner appears on the reporting portal and yesterday's figures remain visible until the reload has finished.

## Records we never report on

Two kinds of record are not business and are left out of every figure, whatever the topic:

- The training hotel, code TRN. New starters practise on it.
- Test bookings. A booking is a test booking when the guest profile named on it has guest type TST. Everything hanging from such a booking (its stay, its charges, its cancellation) is left out too.

Duplicate entries (booking status XD) are the same reservation keyed twice. They are kept for audit and are never counted as bookings, cancellations or anything else.

## Code lists

Booking status: CF confirmed, CI in house, CO completed, CX cancelled, NS no-show, XD duplicate entry.

Stay status: INH in house, OUT checked out.

Guest type: IND individual, TAR travel arranger, STF staff, TST test profile.

Stay guest role: L lead guest, A accompanying guest.

Room type category: CLS classic, SUP superior, STE suite, PSM posting master. Posting master "rooms" are not physical rooms. They exist so that the system has somewhere to park bills for events and deposits, and they are never part of the room inventory.

Charge codes: ACC accommodation, ACCADJ accommodation rebate or correction, BKF breakfast, FNB food and drink, PARK parking, SPA spa and treatments, NSFEE no-show fee.

The old source code column on bookings came over from the previous property management system. It stopped being maintained after the migration and must not be used for anything. The channel on the booking is the only record of where a booking came from.

## Money

Charges are stored in euro cents, with net and VAT held separately. Room type rack rates and the quoted total on a booking are in euros and include VAT. The quoted total is what the guest was told at the time of booking; it is not revenue. Revenue always comes from charges, and a voided charge line is never counted.

Accommodation is posted as a single ACC line when the guest checks out, so a guest who is still in house has no accommodation revenue yet. Rebates are posted as ACCADJ lines with a negative amount, sometimes days or weeks after departure.

## Dates

A booking carries the dates the guest asked for. A stay carries what really happened: the arrival and departure business dates of the hotel night, plus the clock times of check-in and check-out. A guest who arrives at one in the morning is checked in on the clock of the following day but belongs to the previous business date. Always count nights from the business dates on the stay. The nights of a stay are every business date from its arrival date up to, but not including, its departure date.

The same rule applies to rooms. Where a guest slept is the room assigned on the stay, and the category of that room is the category they slept in. The room type on the booking records what was sold, which differs whenever we upgrade at the desk.

Unless a definition below says otherwise, a stay "belongs" to the period in which its departure business date falls, and only checked-out stays have finished.

## Core measures

### Free and paid room nights

A night is free when the booking is on a rate plan of class NRV (complimentary or house use). All other nights are paid room nights.

### House occupancy

House occupancy is paid room nights divided by available room nights, as a percentage. Each night is counted in the period in which it falls, not the period of departure. Available room nights are all physical rooms of the hotel multiplied by the number of nights in the period, less the nights on which a room is out of order (block type OOO). Rooms that are only out of service (block type OOS) can still be sold in a pinch and stay in the available figure. A block covers each night from its from date up to, but not including, its to date, which is the day the room is handed back.

### Achieved rate

Achieved rate is our version of the average daily rate. It is net accommodation revenue (ACC plus ACCADJ, excluding VAT, excluding voided lines) of the stays that departed in the period, divided by the paid room nights of those same stays. The rebate counts against its stay even if it was posted after the period closed. Breakfast, parking and the rest are not accommodation.

### Cancellation rate

Cancellation rate is the number of cancelled bookings divided by all bookings with an arrival date in the period, as a percentage. No-shows are not cancellations: they stay in the denominator and are not in the numerator. Duplicates and test bookings are in neither.

### Direct share

Direct share is the percentage of paid room nights, on stays departing in the period, whose booking came through the website, the telephone, an email enquiry or a walk-in (channel codes WEB, PHN, EML, WLK). The channel table still files the corporate accounts desk and metasearch under its DIRECT group for historical reasons to do with sales bonuses. Neither counts towards direct share: corporate business is contracted, and metasearch costs us commission.

### Source market

The source market of a stay is the country of its lead guest, not of whoever made the booking; a travel arranger in London booking a family from Lyon is French business. Source markets are ranked on paid room nights of stays that departed in the period.

## Before you send a number

Say which period you used and whether it is by departure date, arrival date or booking date. Round percentages to one decimal and money to two. If a figure looks surprising, check a handful of the underlying bookings before you forward it. If you are asked for a measure that is not written down here or in another controlled document, say so and ask the person what they mean, rather than inventing a formula that will then travel round the company under an official-sounding name.
