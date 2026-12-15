NEWAGE PRODUCTS — DIRECTOR OF TRANSPORTATION PROJECT
Sample Data Pack (synthetic — not real company data)

This pack gives you a representative, NewAge-shaped starting point for Part 2 of the
project brief. All carriers, SKUs, orders, and figures are invented for this exercise.
You are welcome to supplement or restructure this data however your tool needs it,
and to generate additional synthetic data if useful — the goal is a working tool, not
a specific file format.

Files included:

1. carrier_rate_table.csv
   Rate logic for 5 representative carriers across LTL and parcel modes, including
   base rates, fuel surcharge, and accessorial fees (oversize, residential, liftgate).

2. invoices.csv
   A batch of carrier invoices tied to the orders in shipments.csv. Several invoices
   contain intentional discrepancies for your tool to surface — duplicate billing,
   an accessorial charge that shouldn't have applied, and billed amounts that don't
   match what the rate table would calculate. We have not flagged which ones in the
   data itself in every case — finding them is part of the exercise, though a few
   "Notes" fields hint at known issues to help you calibrate.

3. shipments.csv
   Order-level tracking with promised vs. actual delivery dates, delivery type
   (Curbside vs. White-Glove), and exception flags (late delivery, damage on
   arrival). One carrier shows a repeated late-delivery pattern on White-Glove
   orders specifically — worth noticing.

4. sku_master_returns.csv
   A SKU-level view of shipment and return volume, return reason, and damage rate,
   covering big & bulky categories (fire pits, patio furniture, gazebos, sheds,
   grills) and two smaller non-bulky items for contrast.

Order_ID is the common key linking invoices.csv and shipments.csv.
SKU is the common key linking shipments.csv and sku_master_returns.csv.

This is intentionally a small sample — enough to build and demonstrate real logic,
not a production-scale dataset. Your tool should be able to explain what it would
do differently at full scale (all current carriers, full order volume).
