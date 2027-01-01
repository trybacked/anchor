# E-wallet: data handbook

## Glossary and data notes

- sender_id and receiver_id can be joined with either users.uid or merchants.mid depending on the sender_type/receiver_type
- if a user applied a coupon to a purchase, there will be 2 rows in wallet_transactions_daily:
  - 1st row where coupon_id is NULL, amount = purchase value 
  - 2nd row where coupon_id is NOT NULL, amount = coupon value applied
  - the sender and receiver id will be the same for both rows, but they will have different txid's 
- when using coupons.code, wallet_transactions_daily.gateway_name, filter case insensitively
- Total Transaction Volume (TTV) = SUM(wallet_transactions_daily.amount)
- Total Coupon Discount Redeemed (TCDR) = SUM(wallet_transactions_daily.amount) WHERE coupon_id IS NOT NULL
- Session Density = COUNT(user_sessions.user_id) / COUNT(DISTINCT user_sessions.user_id)
- Active Merchants Percentage (APM) = COUNT(DISTINCT CASE WHEN sender_type = 1 THEN wallet_transactions_daily.sender_id WHEN receiver_type = 1 THEN wallet_transactions_daily.receiver_id ELSE NULL END) / COUNT(DISTINCT merchants.mid)

## Definitions and reporting instructions

- To get the total number of transactions per user, join the users and wallet_transactions_daily tables in a CTE, then aggregate by user_id and count the number of transactions
- To get coupon usage, join the coupons and wallet_transactions_daily on coupon_id
- To analyze user engagement, join the users and user_sessions tables in a CTE, then aggregate to calculate total session duration per user for a given date range. Remember to convert your answer into seconds, using EPOCH function
- To get any user's settings, only select the latest snapshot of user_setting_snapshot for each user
- LUB = Latest User Balance, which is the most recent balance for each user
- MRR = Merchant Revenue Rank, which ranks merchants based on amounts from successfully received transactions only. Filter receiver_type=1 in consumer_div.wallet_transactions_daily for merchants. Merchant with rank 1 has the highest revenue.
- Weekends are Saturdays and Sundays. Truncate created_at to week for aggregation.
- Last 7 days = CURRENT_DATE - INTERVAL '7 days' to CURRENT_DATE. Always join wallet_transactions_daily with users before using the wallet_transactions_daily table.
- If events from 2 different tables from the same interval are to be joined, join on the respective truncated date fields eg `FROM t1 JOIN t2 ON DATE_TRUNC('<interval>', t1.date)=DATE_TRUNC('<interval>', t2.date).
- PMDAU (Per Month Daily Active Users) = COUNT(DISTINCT(sender_id) ... WHERE t.sender_type = 0. Truncate created_at to month for aggregation.
- User country should be matched case-insensitively, e.g., LOWER(users.country) = 'us'. Notification type and status should be matched exactly.
- Merchant category should be matched case-insensitively with wildcards, e.g., LOWER(merchants.category) LIKE '%...%'.
- TUC = Total number of user sessions in the past month
- AMB = average balance per user (for the given time duration)
- CPUR (coupon usage rate) = number of distinct coupons used / number of distinct transactions
- STR (success transaction rate) = number of successful transactions / total number of transactions
