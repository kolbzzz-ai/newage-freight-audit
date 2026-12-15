"""Contract rules and assumptions used by the audit.

Every number the audit depends on lives here, with a comment saying where it
came from. Change a value here and the whole app follows.
"""

# --- Expected charge ---------------------------------------------------------

# No pallet count in the data. The one Summit invoice note says "1 pallet",
# so we assume 1 pallet per Per_Pallet shipment. ASSUMPTION.
PALLETS_PER_SHIPMENT = 1

# Parcel (Dimensional) rates need box dimensions, which the data doesn't have,
# so parcel shipments are expected at the carrier's minimum charge. ASSUMPTION.
DIMENSIONAL_USES_MIN_CHARGE = True

# Fuel surcharge is applied to the base charge only, not to accessorial fees.
FUEL_APPLIES_TO_ACCESSORIALS = False

# --- Accessorial rules -------------------------------------------------------

# Residential fee is waived on curbside orders under 150 lbs.
# Source: NewAge's contract note on INV-88004.
RESIDENTIAL_WAIVED_CURBSIDE_UNDER_LBS = 150

# No box dimensions in the data, so items under 50 lbs are treated as not
# oversize. ASSUMPTION (stated in the UI).
OVERSIZE_MIN_LBS = 50

# Liftgate is expected (and allowed) on these delivery types only.
# Source: NewAge's note on INV-88002 ("White-glove order - liftgate expected").
LIFTGATE_ALLOWED_ON = ["White-Glove"]

# --- Billing tolerances ------------------------------------------------------

# Flag an invoice as overbilled only if billed is over expected by more than
# BOTH of these, so rounding and small differences don't create noise.
OVERBILL_TOLERANCE_PCT = 5
OVERBILL_TOLERANCE_USD = 10

# Billed below expected by more than this % is a "back-billing risk": the
# carrier may send a correction later. Information only, not an error.
UNDERBILL_TOLERANCE_PCT = 5

# --- Damage ------------------------------------------------------------------

# Industry LTL damage rate (2025 shipper study).
LTL_DAMAGE_BENCHMARK_PCT = 1.24

# A SKU's damage is "elevated" when it is above this multiple of the benchmark
# (3 x 1.24% = 3.72%).
ELEVATED_DAMAGE_MULTIPLE = 3

# A SKU's damage is "severe" (fix these first) above this multiple of the
# benchmark (10 x 1.24% = 12.4%). Our choice, to rank the elevated SKUs.
SEVERE_DAMAGE_MULTIPLE = 10

# --- Delivery performance ----------------------------------------------------

# A carrier is called out as a late-delivery pattern when at least this % of
# its delivered orders on a delivery type arrived late.
LATE_PATTERN_RATE_PCT = 50

# A carrier with this many flagged invoices or more has a "repeat issue".
REPEAT_ISSUE_MIN_FLAGS = 2

# --- Recommended actions (plain text shown in the app; edit freely) ----------

LATE_CARRIER_ACTION = (
    "Put {carrier} on a performance plan for {delivery_type} with a 30-day "
    "on-time target, and qualify a second {delivery_type} carrier."
)

DAMAGE_SKU_ACTION = (
    "Review packing and palletizing at the warehouse for {skus} first, and "
    "add photo-at-pickup to carrier terms."
)
