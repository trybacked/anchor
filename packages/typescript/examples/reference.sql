SELECT SUM(amount) - SUM(refund) AS net_eur
FROM public.orders WHERE status = 'completed';
