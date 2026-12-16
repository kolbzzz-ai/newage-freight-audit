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

# Liftgate is allowed on these delivery types. NewAge delivers to homes, which have no
# loading dock, so a liftgate is expected on curbside as well as white-glove orders.
# NewAge's note on INV-88002 ("White-glove order - liftgate expected") confirms white-glove.
LIFTGATE_ALLOWED_ON = ["Curbside", "White-Glove"]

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

# --- Scaling up ----------------------------------------------------------------

# Why the cost recommendations show sample $ and %, not yearly $: 13 invoices are too few
# to project, and NewAge built the sample to contain errors.
SCALE_NOTE = ("Not projected to a year: 13 invoices are too few, and the sample was built to contain errors, "
              "so real rates are likely lower. Re-estimate on a full month of invoices.")

# Time for a person to audit one invoice by hand (minutes). ASSUMPTION, editable in the app.
MANUAL_MINUTES_PER_INVOICE = 5

# --- Owners (from the team in NewAge's brief) --------------------------------

CLAIMS_OWNER = "Exceptions Team Lead (Claims Coordinators)"
CARRIER_OWNER = "Senior Transportation Manager (Transportation Coordinators)"
RETURNS_OWNER = "Returns Team Lead, with the warehouse"

# --- Recommended actions (plain text shown in the app; edit freely) ----------
# Each action has an owner and a measure checked at 30 days.

LATE_CARRIER_ACTION = (
    "Put {carrier} on a performance plan for {delivery_type} with a 30-day "
    "on-time target, and qualify a second {delivery_type} carrier."
)
LATE_CARRIER_OWNER = CARRIER_OWNER
LATE_CARRIER_MEASURE = "{delivery_type} on-time rate for {carrier}: target 90% or better within 30 days."

DAMAGE_SKU_ACTION = (
    "Review packing and palletizing at the warehouse for {skus} first, and "
    "add photo-at-pickup to carrier terms."
)
DAMAGE_SKU_OWNER = RETURNS_OWNER
DAMAGE_SKU_MEASURE = "Damage rate on these SKUs, tracked monthly: target half of today's rate within 90 days."

TOP_OVERBILLER_ACTION = (
    "Dispute the {count} flagged {carrier} invoices, get the white-glove service charge written "
    "into the contract at an agreed rate, and rebid the lane if it isn't resolved within 30 days."
)
TOP_OVERBILLER_OWNER = CLAIMS_OWNER + " for disputes; " + CARRIER_OWNER + " for the contract"
TOP_OVERBILLER_MEASURE = "{carrier} $ over contract per invoice: target $0 within 60 days; credits recovered on flagged invoices."

MINIMUM_CHARGE_ACTION = (
    "Use the ${best_cost:,.2f} that {best_carrier} charges for a light curbside shipment as the "
    "benchmark to renegotiate the minimum charge with the other LTL carriers. Don't simply move volume to "
    "{best_carrier}: check its billing and damage record first."
)
MINIMUM_CHARGE_OWNER = CARRIER_OWNER
MINIMUM_CHARGE_MEASURE = "Contract cost of a light curbside shipment (minimum + fuel) at each LTL carrier."

LEAKAGE_ACTION = (
    "Run this audit on every invoice before payment: hold duplicates and disallowed accessorials "
    "automatically, and have a coordinator approve each dispute before it's sent."
)
LEAKAGE_OWNER = CLAIMS_OWNER
LEAKAGE_MEASURE = "Duplicates and invalid accessorials paid: target $0; share caught before payment: 100%."

# --- AI usage -----------------------------------------------------------------

# Most Claude requests one browser session can make. The app link may be shared, and
# every request is billed to the team's API key, so this caps what one visitor can spend.
AI_CALLS_PER_SESSION = 25
