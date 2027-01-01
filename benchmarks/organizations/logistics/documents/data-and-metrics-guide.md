# Data and metrics guide

Owner: Business Intelligence (Rikke Sørensen). Last full review: March 2026.

This guide is for anyone who pulls figures from the reporting database. If your number differs from the one in the monthly pack, check this page before raising a ticket.

## Where the data comes from

The reporting database is a nightly copy of the transport management system (TMS), the handheld scanner platform, the claims desk tool and the billing module. It has grown in layers. The old TMS was switched off in autumn 2025, and a few of its fields were carried over so that the legacy BI export would keep running. The copy normally finishes around 04:00. If the morning dashboards look empty, check the job status page first; a late copy is by far the most common cause.

## Records that are not real business

Customers carry a type: `C` for a real customer, `I` for our own internal accounts (stores, workshop consignments), `T` for test accounts used by IT and by scanner training.

- Test accounts are excluded from every figure we report, operational or commercial.
- Internal accounts are included in volume counts (bookings, scans, runs, loads), because the depots really do handle those parcels. They are excluded from commercial and service measures: net freight revenue, active customers, OTD and claim frequency.

## Codes

Shipment status: `BK` booked, `IT` in transit, `DL` delivered, `RT` returned to sender, `CX` cancelled.

Service: `EXP` express, `STD` standard, `ECO` economy.

Handling: `ST` standard, `FR` fragile, `NC` non-conveyable, `DG` dangerous goods.

Scan types: `IND` taken in at a depot, `OFD` out for delivery, `DLV` delivered, `EXC` exception. Exception reasons on the consignee or sender side are `CNA` (consignee not available), `REF` (refused) and `BAD` (bad address). Reasons on our side are `MIS` (missort), `VEH` (vehicle breakdown) and `WTH` (weather).

Route type: `CL` collection, `DD` delivery, `TK` trunk.

Run status: `10` planned, `20` departed, `30` completed, `40` aborted, `90` cancelled.

Segment: `RTL` retail, `ECM` e-commerce, `IND` industrial, `PUB` public sector.

## Dates and times

All timestamps are local depot time. A scan has two of them: the moment the handheld read the label (`scanned_at`) and the moment the server received it (`uploaded_at`). Handhelds in poor coverage can upload a day or two late, so anything that asks when something happened uses the scan time. The delivery time on the shipment record (`delivered_at`) is the one to use for deliveries. The date-only field `dlv_date` came from the old TMS, was keyed by hand, often a day or more off, and must not be used for reporting.

## Planned versus actual

The load list that links runs to shipments is what dispatch intended to put on each run. Drivers regularly swap parcels between rounds at the dock and the list is not corrected afterwards. What a run or route actually carried is taken from the scans recorded against the run; for delivery work that means the out-for-delivery scan.

## Service measure: OTD

OTD (on-time delivery) is reported as a percentage per period.

- A shipment belongs to the period in which its promised date falls, not the period it was booked or delivered.
- Cancelled shipments are left out.
- Shipments carrying an exception with a consignee or sender side reason (`CNA`, `REF`, `BAD`) are left out altogether, whether or not they arrived in time. Exceptions on our side stay in.
- A shipment is on time when it was delivered on or before the promised date. Anything else in the population, including parcels not yet delivered or returned, counts as not on time.
- Test and internal accounts are left out.

## Commercial measure: net freight revenue

Net freight revenue is the base freight charge of delivered shipments, dated by delivery. Fuel and other surcharges are not part of it, and neither is VAT. It is built from shipment records. Invoices are billing documents: they include surcharges and VAT, follow the billing calendar and lag by up to a quarter, so they are not a source for revenue. Shipment charges are stored in euro cents; invoice and claim amounts are in euros.

## Quality measure: claim frequency

Claim frequency is the number of upheld damage claims per 1,000 delivered shipments.

- Only damage claims (`DMG`) count. Loss and delay claims are followed separately.
- Upheld means approved or paid. Open, under review, rejected, withdrawn and duplicate claims do not count.
- A claim is counted in the period in which its shipment was delivered, not the period the claim was opened or decided. The denominator is the shipments delivered in that same period.
- Test and internal accounts are left out of both parts.

## Customer measure: active customers

An active customer on a given date is a customer with at least three shipments booked in the 90 calendar days ending on that date (the date itself included), cancelled bookings not counted. Test and internal accounts are never active customers. The status letter on the customer record is a CRM and credit flag that sales sets by hand; it says nothing about activity and is not used for this measure.

## Account ownership

The account manager responsible for a customer is the name on that customer's contract in force. A contract is in force on a date when it is signed (status `S`), has started, and has not passed its end date; an empty end date means open-ended. Drafts (`D`) and terminated contracts (`T`) are never in force. The name on the customer record is whoever opened the account and has not been maintained since account reallocations began.

## Requesting new reports

Raise a ticket in the BI queue with the business question, the period, the audience and the date you need it. Small changes to existing dashboards are usually done within a week. New datasets take longer because they have to be added to the nightly copy and tested. Please do not build shared spreadsheets from one-off extracts; they go stale and we are then asked to reconcile them. Dashboard access is granted per role, and leavers are removed at the monthly access review.
