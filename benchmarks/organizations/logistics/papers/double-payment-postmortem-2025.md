# Post-mortem: duplicate supplier payment, November 2025

Blameless review led by Finance with the accounts payable team. Written on 4 December 2025 by the accounts payable supervisor, Pia Lund.

## Summary

Invoice BL-25-1184 from Brightline Labels ApS was paid twice on 18 and 19 November 2025, a total of EUR 6,240. The second payment was caught on 27 November by the supplier statement check, and Brightline refunded the full amount on 2 December 2025.

## Timeline

- 11 November: the invoice was scanned at the Malmö depot and the supplier also e-mailed it to the shared accounts inbox.
- 18 November: the first invoice was paid in the normal payment run.
- 19 November: the second copy was keyed again with a different date format and a space in the invoice number, so the invoice-number check did not match it.
- 27 November: the statement check showed an open credit for Brightline.
- 2 December: Brightline refunded the full amount.

## Root cause

The payment system checks invoice numbers for exact matches only. A re-keyed number with a leading zero or a stray space passes the check as a new invoice. Nothing in the process compared the amounts and dates of the two entries.

## Actions

- Add a normalised invoice-number check before each payment run, so spaces and leading zeros are ignored. Owner: the accounts payable supervisor. Due 31 January 2026.
- Ask suppliers to send invoices to one inbox only, and state that in the supplier record.
- Run the statement check each week for the ten largest suppliers, instead of monthly.

## Lessons

The duplicate was caught by a supplier statement, not by a control. The team will keep the statement check and add the new control alongside it, not replace one with the other.

The next statement check will look at the four suppliers with the largest number of invoices in the last quarter. Brightline Labels has been asked to confirm in writing that no other invoice was paid twice in 2025, and the answer is to be filed with this post-mortem.
