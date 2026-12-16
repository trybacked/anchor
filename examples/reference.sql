-- Expected: one row, one numeric value (140.00).
WITH refunded AS (
    SELECT payment_id, sum(amount) AS amount
    FROM refunds
    GROUP BY payment_id
)
SELECT sum(p.amount - coalesce(r.amount, 0)) AS net_revenue
FROM orders AS o
JOIN payments AS p USING (order_id)
LEFT JOIN refunded AS r USING (payment_id)
WHERE o.status = 'completed';
