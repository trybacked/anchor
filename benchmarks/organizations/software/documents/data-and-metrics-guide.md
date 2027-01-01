# Data and metrics guide

Owner: Revenue Operations. Last reviewed: 3 December 2026.

This guide says how Ferrowick counts things. If a dashboard and this page disagree, this page wins and the dashboard gets a ticket.

## Who we count

A **customer** is an organisation that uses our product: account type CUS. A reseller partner (PRT) sells and bills on our behalf but is not a customer. Internal tenants (INT) and test accounts (TST) exist so that we can demo, train and break things. Partners, internal tenants and test accounts are left out of every customer, revenue and billing figure.

The account on an invoice is whoever pays it, which for resold business is the partner. Revenue always belongs to the customer who holds the subscription the invoice was raised for, so attribute invoices and their amounts through the subscription.

## Subscriptions

Subscription status codes: TRL trial, ACT active, PDC active with cancellation requested, PAU paused, CHG replaced by a new subscription after a plan change, CAN ended. A trial keeps the code TRL after it is over; if the customer buys, a new subscription row is created.

A subscription is **in service** on a date if it has started on or before that date and its end date is either empty or not earlier than that date. The end date is the last day of service. A **paid** subscription is any subscription other than a trial.

Seats and unit price on a subscription are the current agreed values. The unit price is per seat per month, in cents, after any discount, and this is so for annual billing too.

The column `mrr_eur` on subscriptions came across from the old billing system. It has not been maintained since the migration and must not be used for anything.

## Measures

**MRR** on a date is seats multiplied by the agreed unit price, summed over paid subscriptions of customers that are in service on that date. Paused subscriptions contribute nothing while paused. Subscriptions with a cancellation requested still count until service stops. Overage and credits are not part of MRR. Plan families (Team, Business, Enterprise) come from the plan.

**Logo churn** for a period is a percentage. The base is the customers with a paid subscription in service on the last day before the period starts. The churned are those in the base with no paid subscription in service on the last day of the period. A plan change is therefore not churn, a paused customer is still a customer, and a cancellation counts in the period where service stops, not where it was requested. Customers who first bought during the period are in neither number.

**Net billings** for a month is the total of all invoices issued in that month, of every kind, leaving out drafts and voided invoices, minus the credits granted in that month. Written-off invoices stay in: we did bill them. Promotional credits (PRM) are not subtracted, because they are redeemed against add-on trials and never reduce what we bill. Net billings is not cash collected and not recognised revenue.

**Seats in use** for a customer is the number of distinct people who currently hold an admin (ADM) or member (MEM) role in any of that customer's live production workspaces. A workspace is live if it has not been deleted and is production if its environment code is PRD (SBX is a sandbox). Guests (GST), removed memberships, deactivated users and service accounts (user type S) do not use a seat. The home account on a user record is only where the login was first created. Consultants and agency staff keep their own home account while they occupy a seat in a client's workspace.

A customer is **over-seated** when seats in use are higher than the seats on its paid subscription in service today.

## Invoice codes

Kinds: SUB subscription fee, OVR usage overage. Statuses: DR draft, OP open, PD paid, VD voided, WO written off.

## Dashboards and refresh

The revenue dashboard refreshes overnight, usually by 06:30 CET. The support dashboard refreshes every fifteen minutes. Workspace usage (API calls, storage, automation runs) is aggregated once a month and is meant for capacity planning; please do not quote it to customers as a billing figure, since overage is calculated by the billing service from its own meters.

If you need a new cut of data, raise a request in the RevOps queue with the question you are trying to answer, the audience and the date you need it. "Can you pull everything about account X" takes three rounds of clarification; "which workspaces of account X ran automations in November" takes ten minutes. Exports containing personal data go to the requester only, are deleted after thirty days and are never attached to chat messages. Spreadsheet copies of dashboard numbers should carry the refresh date in the file name, because a figure without a date will be argued about later.
