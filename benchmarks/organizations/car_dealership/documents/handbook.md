# Car dealership: data handbook

## Glossary and data notes

- `cars.id` can be joined with `car_id` from `sales` and `inventory_snapshots` tables
- `salespersons.id` can be joined with `salesperson_id` from `sales` table
- `customers.id` can be joined with `customer_id` from `sales` table
- `sales.id` can be joined with `sale_id` from `payments_received` table
- Total Sales = SUM(sale_price) from `sales` table
- Total Payments Received = SUM(payment_amount) from `payments_received` table
- Total Payments Made = SUM(payment_amount) from `payments_made` table
- Profit = Total Sales - Total Payments Made
- Always use sales.sale_date instead of sales.crtd_ts when getting date of sales.

## Definitions and reporting instructions

- When getting duration between sale and payment date for each sale, get the latest payment for sale by aggregating over the payments_received table first.
- When getting a car's inventory status, always take the latest status from the inventory_snapshots table
- To get the total sales amount per salesperson, join the salespersons and sales tables, group by salesperson, and sum the sale_price. Always order results with NULLS last.
- To get the number of sales made by each salesperson in the past 30 days, join the salespersons and sales tables and filter for sales in the last 30 days.
- SR = sales rank of each salesperson ordered by their total sales amount descending
- MoM change = (current month value - prev month value). Return all months in your answer, including those where there were no payments.
- PMSPS = per month salesperson sales count. PMSR = per month sales revenue in dollars. Truncate date to month for aggregation.
- Last 30 days = CURRENT_DATE - INTERVAL '30 days' to CURRENT_DATE. Always join sales with cars before using the sales table.
- Weekend days are Saturday (6) and Sunday (0). Truncate date to week for aggregation.
- If inventory snapshots and sales from the same day are to be joined, join on the truncated date fields eg FROM inventory_snapshots i JOIN sales s ON DATE_TRUNC('day', i.snapshot_date) = DATE_TRUNC('day', s.sale_date).
- When using car makes, model names, engine_type and vin_number, match case-insensitively and allow partial matches using LIKE with wildcards.
- TSC = Total Sales Count.
- ASP = Average Sale Price in the first quarter of 2023.
- ASP (average selling price) = total sales amount / number of sales
- GPM (gross profit margin) = (total revenue - total cost) / total cost * 100
