# Broker: data handbook

## Glossary and data notes

- sbTicker can be joined to sbDailyPrice on sbTickerId
- sbCustomer can be joined to sbTransaction on sbCustId
- sbTicker can be joined to sbTransaction on sbTickerId
- ADV (Average Daily Volume) for a ticker = AVG(sbDpVolume) from sbDailyPrice table for that ticker
- ATH (All Time High) price for a ticker = MAX(sbDpHigh) from sbDailyPrice table for that ticker
- ATP (Average Transaction Price) for a customer = SUM(sbTxAmount)/SUM(sbTxShares) from sbTransaction table for that customer
- NCT (Net Commission Total) = SUM(sbTxCommission) from sbTransaction table

## Definitions and reporting instructions

- To get the total transaction amount per customer, join the customer and transaction tables, group by customer, and sum the transaction amounts.
- To find the most popular stocks in the past 10 days, join the transaction and ticker tables, filter for buy transactions in the last 10 days, group by ticker and count transactions.
- To get the success rate of transactions per customer, join customer and transaction tables, group by customer, and calculate the percentage of successful transactions.
- To analyze stock performance, join the daily price and ticker tables, filter for a specific date range, and calculate price change.
- MoMC = month-over-month change in average closing price = (avg_close_given_month - avg_close_previous_month) / avg_close_previous_month for each ticker symbol each month. Recall that we want the symbol, and not just the ticker id.
- CR = customer rank by total transaction amount, with rank 1 being the customer with the highest total transaction amount
- PMCS = per month customer signups. PMAT = per month average transaction amount. Truncate date to month for aggregation.
- Last week = DATE_TRUNC('week', CURRENT_DATE) - INTERVAL '1 week' to DATE_TRUNC('week', CURRENT_DATE) - INTERVAL '1 millisecond'. Always join transactions with customers before using the transactions table.
- Weekend days are Saturday and Sunday. Truncate date to week for aggregation.
- If transactions from 2 different tables from the same interval are to be joined, join on the respective truncated date fields eg `FROM t1 JOIN t2 ON DATE_TRUNC('<interval>', t1.date)=DATE_TRUNC('<interval>', t2.date).
- Customers with a '.com' email address who bought FAANG stocks (ticker symbol contains 'AMZN', 'AAPL', 'GOOGL', 'META' or 'NFLX')
- all customer attributes should be matched case insensitively
- TAC = Total Active Customers who joined on or after January 1, 2023
- ACP = Average Closing Price of tickers in the last 7 days, inclusive of today
- AR (Activity Ratio) = (Number of Active Customers with Transactions / Total Number of Customers with Transactions) * 100.
- SPM (Selling Profit Margin) = (Total Amount from Sells - (Tax + Commission)) / Total Amount from Sells * 100
