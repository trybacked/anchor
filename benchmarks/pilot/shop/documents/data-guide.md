# Data guide

Maintained by the Data team. Last review: March 2026.

## Measures

**Net sales** is the value of shipped and returned orders at the price paid: quantity times unit price minus the line discount, less every refund on those orders. Cancelled and open orders are not sales. Orders of test customers never count.

**Active customer**: a customer with at least two shipped orders in the last 180 days. One order is not enough, because promotions bring many one-off buyers.

**Return rate** is the number of returned orders divided by the number of orders that left the warehouse (shipped plus returned), as a percentage.

**Lead time** is the time between the order and its shipment, in hours. Orders not yet shipped have no lead time.

## Data notes

- Refund amounts are stored in cents.
- `mkt` orders come from marketplaces. We call them "third-party orders" in reports.
- The report month is the month of the order, not of the shipment.
