import io

import pandas as pd
import streamlit as st

# ============================================================
# CONFIG
# ============================================================
st.set_page_config(page_title="FAOA 501(c)(3) Treasurer Tool", layout="wide")

st.title("FAOA Bank Statement → Form 990-EZ Classifier")

st.markdown("""
Upload a **CSV or Excel** bank statement and this tool will:

1. Tag each transaction with a **Form 990 revenue or expense line** (the detail used to prepare the 990-EZ)
2. Assign every expense a **functional category** — Program, M&G, or Fundraising
3. Roll each transaction up to its **Form 990-EZ Part I line**
4. Produce monthly summaries and a CSV for the annual report generator

**Assumptions:**
- Your file includes at least: `Description` and `Amount`
- Deposits are positive, withdrawals are negative
- Nothing is stored by the app — all processing is in-memory
""")

with st.expander("If your statement is a PDF – how to convert it to CSV with an AI assistant"):
    st.markdown("""
If your bank only provides a **PDF statement**, do this before using this tool:

1. Use an AI assistant that supports **file upload**.
2. Upload your **PDF bank statement**.
3. Use a prompt like:

> Extract all transaction rows and return a CSV with headers:
> `Date,Description,Amount`
> - One row per transaction
> - Amount numeric only (no `$` or commas)
> - Deposits positive, withdrawals negative
> - Do not include balances, account numbers, headers/footers

4. Save as `.csv` and upload here.
""")

# ============================================================
# PASSWORD GATE
# ============================================================
APP_PASSWORD = st.secrets.get("APP_PASSWORD", "")
if APP_PASSWORD:
    pwd = st.text_input("Enter FAOA treasurer password", type="password")
    if pwd != APP_PASSWORD:
        st.stop()

# ============================================================
# REPORT PERIOD
# ============================================================
st.markdown("### Report period")

MONTHS = [
    ("January", 1), ("February", 2), ("March", 3), ("April", 4),
    ("May", 5), ("June", 6), ("July", 7), ("August", 8),
    ("September", 9), ("October", 10), ("November", 11), ("December", 12),
]
month_name = st.selectbox("Report month", options=[m[0] for m in MONTHS], index=0)
month_number = dict(MONTHS)[month_name]

year = st.number_input("Report year", min_value=2000, max_value=2100, value=2026, step=1)

LARGE_SPONSOR_THRESHOLD = 500.0

# ============================================================
# CHIEF OF STAFF (part-time 1099-NEC contractor, paid monthly)
# Defaults below; Streamlit secrets override them if set:
#   CHIEF_OF_STAFF_KEYWORDS = "kate mcgrath"   # text as it appears on the bank statement (comma-separated)
#   CHIEF_OF_STAFF_PAYEE    = "Kate McGrath"   # legal name from the W-9 (goes on the 1099-NEC)
# ============================================================
CHIEF_OF_STAFF_KEYWORDS = [
    k.strip().lower() for k in str(st.secrets.get("CHIEF_OF_STAFF_KEYWORDS", "kate mcgrath")).split(",") if k.strip()
]
CHIEF_OF_STAFF_PAYEE = str(st.secrets.get("CHIEF_OF_STAFF_PAYEE", "Kate McGrath")).strip()

# 990-EZ line 12 includes compensation of officers (and key employees: anyone with
# responsibilities or powers similar to an officer's), including amounts reported on
# Form 1099. Line 13 is for outside contractors who aren't part of the organization.
# Board decision: the Chief of Staff is NOT an officer or key employee -> line 13,
# not listed in Part IV. Set True only if that changes.
CHIEF_OF_STAFF_IS_OFFICER_OR_KEY_EMPLOYEE = False

STATE_FILING_LABEL = "State filing fees – Virginia SCC"
BRIDGE_PROVIDER_LABEL = "FAO Bridge Program – Your Next Jump (Tim Lo)"

# Recurring vendors with a known treatment. Keywords are matched in lowercase against the
# bank description. payee_1099 is filled in only for non-card payments (card payments are
# reported by the card processor on Form 1099-K, not by FAOA on Form 1099-NEC).
# To automate another vendor, add an entry.
VENDOR_RULES = [
    # Commonwealth of Virginia nonprofit filing fee -> 990-EZ line 16, M&G
    {"keywords": ["virginiascc"], "expense": "24", "label": STATE_FILING_LABEL, "payee_1099": ""},
    # Career transition provider for the FAO Bridge Program (core program) -> 990-EZ line 13, Program
    {"keywords": ["your next jump"], "expense": "11g", "label": BRIDGE_PROVIDER_LABEL, "payee_1099": "Tim Lo (Your Next Jump)"},
]


# Deposits from known sources: (bank-description keywords, Form 990 revenue line, label).
REVENUE_VENDOR_RULES = [
    # 5K race registrations paid out by ChronoTrack (e.g. "ACH Paid From Chronotrack Payment") -> 990-EZ line 6b
    {"keywords": ["chronotrack"], "revenue": "8", "label": "Fundraising Event – 5/10K (registrations)"},
]


def is_card_payment(description) -> bool:
    d = str(description or "").lower()
    return any(k in d for k in ["pos debit", "debit card", "credit card", "paypal"])

CHIEF_OF_STAFF_LABEL = "Contractor – Chief of Staff (1099-NEC)"
SHINE_LABEL = "Grant – FAO Shine Spouse"
SHINE_KEYWORDS = ["fao shine", "shine grant", "shine spouse"]


def nec_threshold(year_val: int) -> float:
    """Form 1099-NEC filing threshold: $600 through 2025, $2,000 from 2026 (indexed for inflation from 2027)."""
    return 600.0 if year_val <= 2025 else 2000.0

# Professional Fees sub-labels (used as Itemization labels)
PF_IT    = "Professional Fees (IT Services)"
PF_ACCT  = "Professional Fees (Accounting Fees)"
PF_LEGAL = "Professional Fees (Legal Fees)"
PF_MKT   = "Professional Fees (Marketing/Advertising)"
PF_SERV  = "Professional Fees (Services)"

# ============================================================
# FORM 990 LINES (Part VIII revenue / Part IX expenses)
# Kept as the detailed tagging layer; each rolls up to a 990-EZ line.
# ============================================================
FORM990_REVENUE_OPTIONS = {
    "1a": "1a - Federated campaigns",
    "1b": "1b - Membership dues",
    "1c": "1c - Fundraising events (contributions reported on 1c)",
    "1d": "1d - Related organizations",
    "1e": "1e - Government grants (contributions)",
    "1f": "1f - All other contributions, gifts, grants, and similar amounts",
    "2":  "2 - Program service revenue",
    "3":  "3 - Investment income (dividends, interest, and other similar amounts)",
    "4":  "4 - Income from investment of tax-exempt bond proceeds",
    "5":  "5 - Royalties",
    "6":  "6 - Rental income (real/personal; net)",
    "7":  "7 - Net gain (loss) from sale of assets other than inventory",
    "8":  "8 - Net income (loss) from fundraising events (NOT contributions on 1c)",
    "9":  "9 - Net income (loss) from gaming activities",
    "10": "10 - Net income (loss) from sales of inventory",
    "11": "11 - All other revenue",
}
FORM990_REVENUE_LIST = [""] + list(FORM990_REVENUE_OPTIONS.values())

FORM990_EXPENSE_OPTIONS = {
    "1":  "1 - Grants and other assistance to domestic organizations and domestic governments",
    "2":  "2 - Grants and other assistance to domestic individuals",
    "3":  "3 - Grants and other assistance to foreign organizations, foreign governments, and foreign individuals",
    "4":  "4 - Benefits paid to or for members",
    "5":  "5 - Compensation of current officers, directors, trustees, and key employees",
    "6":  "6 - Compensation to disqualified persons and other persons described in section 4958(c)(3)(B)",
    "7":  "7 - Other salaries and wages",
    "8":  "8 - Pension plan accruals and contributions (including employer 401(k)/403(b))",
    "9":  "9 - Other employee benefits",
    "10": "10 - Payroll taxes",
    "11a": "11a - Fees for services (nonemployees): Management",
    "11b": "11b - Fees for services (nonemployees): Legal",
    "11c": "11c - Fees for services (nonemployees): Accounting",
    "11d": "11d - Fees for services (nonemployees): Lobbying",
    "11e": "11e - Fees for services (nonemployees): Professional fundraising services",
    "11f": "11f - Fees for services (nonemployees): Investment management fees",
    "11g": "11g - Fees for services (nonemployees): Other",
    "12": "12 - Advertising and promotion",
    "13": "13 - Office expenses",
    "14": "14 - Information technology",
    "15": "15 - Royalties",
    "16": "16 - Occupancy",
    "17": "17 - Travel",
    "18": "18 - Payments of travel or entertainment expenses for any federal, state, or local public officials",
    "19": "19 - Conferences, conventions, and meetings",
    "20": "20 - Interest",
    "21": "21 - Payments to affiliates",
    "22": "22 - Depreciation, depletion, and amortization",
    "23": "23 - Insurance",
    "24": "24 - Other expenses",
}
FORM990_EXPENSE_LIST = [""] + list(FORM990_EXPENSE_OPTIONS.values())

FORM990_FUNCTIONAL_CATEGORIES = ["", "Program", "M&G", "Fundraising"]

# ============================================================
# FORM 990-EZ PART I LINES (what is actually filed)
# ============================================================
FORM990EZ_LINES = {
    "1":  "1 - Contributions, gifts, grants, and similar amounts received",
    "2":  "2 - Program service revenue including government fees and contracts",
    "3":  "3 - Membership dues and assessments",
    "4":  "4 - Investment income",
    "5a": "5a - Gross amount from sale of assets other than inventory",
    "6a": "6a - Gaming (gross income)",
    "6b": "6b - Gross income from fundraising events",
    "6c": "6c - Less: direct expenses from gaming and fundraising events",
    "7a": "7a - Gross sales of inventory",
    "8":  "8 - Other revenue",
    "10": "10 - Grants and similar amounts paid",
    "11": "11 - Benefits paid to or for members",
    "12": "12 - Salaries, other compensation, and employee benefits",
    "13": "13 - Professional fees and other payments to independent contractors",
    "14": "14 - Occupancy, rent, utilities, and maintenance",
    "15": "15 - Printing, publications, postage, and shipping",
    "16": "16 - Other expenses",
    "20": "20 - Other changes in net assets (explain in Schedule O)",
}

# Deposits that aren't revenue but restore net assets from earlier years (990-EZ line 20).
# Instructions: adjustments to earlier years' activity go on line 20, explained in Schedule O.
# Stripe streams (see the STRIPE section further down)
STRIPE_MEMBERSHIP_LABEL = "Membership dues – Mighty Networks"
STRIPE_JOURNAL_LABEL = "Journal subscriptions"                 # FAOA Journal, sold on Substack
STRIPE_GALA_LABEL = "Fundraising Event – Gala (tickets)"       # Ticket Tailor
STRIPE_FEE_LABEL = "Payment processing & platform fees (Stripe)"
STRIPE_UNKNOWN_LABEL = "Stripe charge – source unknown"
# Gross charge amounts by stream. Update these if prices change.
MEMBERSHIP_PRICES = {60.0, 10.0}   # Mighty Networks: member $60, spouse $10 (2% platform fee)
JOURNAL_PRICES = {50.0, 5.0}       # Substack: annual $50, monthly $5 (10% platform fee)

OFFICER_REPAYMENT_LABEL = "Repayment of prior-year funds – former officer"
LINE20_LABELS = {OFFICER_REPAYMENT_LABEL}
# Drafted Schedule O wording, used in the report when Event Purpose is left blank
LINE20_SCHEDULE_O_DRAFT = {
    OFFICER_REPAYMENT_LABEL: (
        "Repayment by a former officer of association funds taken for personal use in prior years. "
        "The current board discovered the matter in 2026 and the former officer repaid the amount owed. "
        "[Add the years involved and the board's action.]"
    ),
}
FORM990EZ_ORDER = {label: i for i, label in enumerate(FORM990EZ_LINES.values())}

# Form 990 revenue line code -> 990-EZ line code.
# Note: 990-EZ line 3 is for dues where members receive benefits; dues that are
# really contributions belong on line 1. Override the 990 revenue line if needed.
REVENUE_990_TO_EZ = {
    "1a": "1", "1b": "3", "1c": "1", "1d": "1", "1e": "1", "1f": "1",
    "2": "2", "3": "4", "4": "4", "5": "4", "6": "4",
    "7": "5a", "8": "6b", "9": "6a", "10": "7a", "11": "8",
}

# Form 990 expense line code -> 990-EZ line code
EXPENSE_990_TO_EZ = {
    "1": "10", "2": "10", "3": "10", "4": "11",
    "5": "12", "6": "12", "7": "12", "8": "12", "9": "12", "10": "12",
    "11a": "13", "11b": "13", "11c": "13", "11d": "13", "11e": "13", "11f": "13", "11g": "13",
    "12": "16", "13": "16", "14": "16", "15": "16", "16": "14",
    "17": "16", "18": "16", "19": "16", "20": "16", "21": "16",
    "22": "16", "23": "16", "24": "16",
}

# ============================================================
# COMMON PRESETS (dropdown) — free text still allowed
# ============================================================
ITEMIZATION_PRESETS = [
    "",
    "Interest on Savings",
    STRIPE_MEMBERSHIP_LABEL,
    "Journal ads",
    "Journal subscriptions",
    "Misc reimbursements",
    OFFICER_REPAYMENT_LABEL,
    "Other revenue",
    "FAOA Journal Sales",
    "FAO Bridge Program Fees",
    "Program revenue – other",
    "Fundraising Event – Gala (tickets)",
    "Fundraising Event – Gala (sponsorship)",
    "Fundraising Event – 5/10K (registrations)",
    PF_IT, PF_ACCT, PF_LEGAL, PF_MKT, PF_SERV,
    CHIEF_OF_STAFF_LABEL,
    BRIDGE_PROVIDER_LABEL,
    "Travel",
    "Conference/Meeting",
    "Member networking event",
    "Chapter event",
    "PME Awards",
    "Fundraising Event – Gala (venue)",
    "Fundraising Event – Gala (catering)",
    "Fundraising Event – Gala (speaker fees)",
    "Fundraising Event – Gala (entertainment)",
    "Fundraising Event – Gala (centerpieces/decor)",
    "Fundraising Event – Gala (marketing)",
    "Fundraising Event – Gala (other)",
    "Fundraising Event – 5/10K (permits)",
    "Fundraising Event – 5/10K (shirts/medals)",
    "Fundraising Event – 5/10K (timing services)",
    "Fundraising Event – 5/10K (marketing)",
    "Fundraising Event – 5/10K (other)",
    "Bank fees",
    STRIPE_FEE_LABEL,
    STATE_FILING_LABEL,
    "Postage",
    "Printing – FAOA Journal",
    "Supplies",
    "Misc operating expense",
    "Grant – NDU",
    "Scholarship – AFIT",
    SHINE_LABEL,
    "Grant/assistance – other",
]

# Labels that imply a specific Form 990 line (applied when a preset/label is chosen)
LABEL_TO_REVENUE_LINE = {
    "Interest on Savings": "3",
    "Journal subscriptions": "2",
    "FAOA Journal Sales": "2",
    "FAO Bridge Program Fees": "2",
    "Program revenue – other": "2",
    "Other revenue": "11",
    "Misc reimbursements": "11",
    # Advertising in the Journal: not program service revenue; may be unrelated
    # business income (990-EZ line 35a asks about UBI of $1,000 or more)
    "Journal ads": "11",
    STRIPE_MEMBERSHIP_LABEL: "1b",
    STRIPE_UNKNOWN_LABEL: "11",
    # Event income: retail value of what attendees get -> 6b; anything paid above
    # that value is a contribution (line 1). Sponsorships are contributions.
    "Fundraising Event – Gala (tickets)": "8",
    "Fundraising Event – 5/10K (registrations)": "8",
    "Fundraising Event – Gala (sponsorship)": "1c",
}
LABEL_TO_EXPENSE_LINE = {
    PF_IT: "14",
    PF_ACCT: "11c",
    PF_LEGAL: "11b",
    PF_MKT: "12",
    PF_SERV: "11g",
    "Travel": "17",
    "Conference/Meeting": "19",
    "Member networking event": "19",
    "Chapter event": "19",
    "PME Awards": "2",
    "Scholarship – AFIT": "2",
    SHINE_LABEL: "2",
    "Grant – NDU": "1",
    # Officer/key employee comp -> 990 line 5 (990-EZ line 12); otherwise management fees -> 11a (990-EZ line 13)
    CHIEF_OF_STAFF_LABEL: "5" if CHIEF_OF_STAFF_IS_OFFICER_OR_KEY_EMPLOYEE else "11a",
    "Bank fees": "24",
    STATE_FILING_LABEL: "24",
    "Postage": "13",
    "Printing – FAOA Journal": "13",
    "Supplies": "13",
    "Misc operating expense": "24",
    STRIPE_FEE_LABEL: "24",
    # Event marketing solicits contributions: not a direct event cost (6c), so it
    # stays on the expense lines (990-EZ line 16)
    "Fundraising Event – Gala (marketing)": "12",
    "Fundraising Event – 5/10K (marketing)": "12",
}
for _rule in VENDOR_RULES:
    LABEL_TO_EXPENSE_LINE.setdefault(_rule["label"], _rule["expense"])

# Labels whose payee is known, so a hand-tagged (non-card) payment gets its 1099-NEC payee filled in
LABEL_TO_PAYEE = {r["label"]: r["payee_1099"] for r in VENDOR_RULES if r["payee_1099"]}
LABEL_TO_PAYEE[CHIEF_OF_STAFF_LABEL] = CHIEF_OF_STAFF_PAYEE

# Part III program services (990-EZ lines 28-31). 501(c)(3)s must report expenses
# and grants for each of their three largest programs. Rename to match how FAOA
# describes its programs on the return.
PROGRAM_SERVICES = [
    "",
    "FAOA Journal",
    "Scholarships & PME Awards",
    "FAO Shine Spouse Grants",
    "Chapter & Member Events",
    "FAO Bridge Program",
    "Member Outreach",
    "Other program services",
]

# ============================================================
# INGEST HELPERS
# ============================================================
def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    col_map = {}
    for c in df.columns:
        low = c.lower().strip()
        if low in ["desc", "description", "transaction description", "details", "memo"]:
            col_map[c] = "Description"
        elif low in ["amount", "amt", "transaction amount", "value"]:
            col_map[c] = "Amount"
        elif low in ["date", "transaction date", "posted date"]:
            col_map[c] = "Date"
    if col_map:
        df = df.rename(columns=col_map)
    return df


def coerce_amount(x) -> float:
    if pd.isna(x):
        return 0.0
    s = str(x).strip()
    if s == "":
        return 0.0
    s = s.replace("$", "").replace(",", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except Exception:
        return 0.0


def line_code(line: str) -> str:
    """'11b - Fees for services...' -> '11b'"""
    line = (line or "").strip()
    return line.split(" ", 1)[0] if line else ""


# ============================================================
# AUTO-CLASSIFICATION KEYWORDS
# ============================================================
PROFESSIONAL_FEES_IT_KEYWORDS = [
    "squarespace", "squaresp", "sqsp", "sqsp*",
    "wild apricot", "wildapricot",
    "airtable.com", "airtable",
    "g suite", "gsuite", "google workspace", "google*gsuite",
    "convertkit", "kit.com", "httpskit.com",
    "networksolutio", "network solutions",
    "authnet gateway", "authnet",
    "stripe", "cardconnect",
    "apple.com",
    "mighty networks", "mighty network",
    "quickbooks", "qbooks",  # accounting software subscription, not an accountant's fee
]
PROFESSIONAL_FEES_ACCT_KEYWORDS = ["cpa", "accounting", "bookkeeping", "tax prep", "tax preparation"]
PROFESSIONAL_FEES_LEGAL_KEYWORDS = ["cooley", "legal", "attorney", "law firm", "counsel"]
PROFESSIONAL_FEES_MKT_KEYWORDS = ["advertis", "marketing", "promotion", "promo", "facebook ads", "google ads", "linkedin ads", "adwords", "sponsored post"]
PROFESSIONAL_FEES_SERVICES_KEYWORDS = ["consulting", "consultant", "contractor", "upwork"]


# ============================================================
# CORE CLASSIFIER
# Assigns Form 990 lines directly from the bank description.
# ============================================================
def classify_transaction(description, amount: float) -> dict:
    desc = str(description or "").lower()

    def out(revenue="", expense="", label="", review=False, sponsor=False, ignore=False, payee_1099=""):
        return {
            "ignore": ignore,
            "revenue_line": FORM990_REVENUE_OPTIONS[revenue] if revenue else "",
            "expense_line": FORM990_EXPENSE_OPTIONS[expense] if expense else "",
            "label": label,
            "needs_review": review,
            "potential_sponsor": sponsor,
            "payee_1099": payee_1099,
        }

    # Ignore balance lines
    if "balance" in desc and not any(kw in desc for kw in ["deposit", "withdrawal", "paid from", "pos debit", "ach"]):
        return out(ignore=True)

    # Ignore internal transfers between accounts
    if "transfer" in desc and "savings" in desc:
        return out(ignore=True)

    # ---------------- Revenue ----------------
    if amount > 0:
        for rule in REVENUE_VENDOR_RULES:
            if any(k in desc for k in rule["keywords"]):
                return out(revenue=rule["revenue"], label=rule["label"])

        if "affinipay" in desc:
            return out(revenue="1b")

        if "stripe transfer" in desc:
            if amount < 9:
                return out(revenue="2", label="Journal subscriptions")
            return out(revenue="1b")

        if any(x in desc for x in ["sponsorship", "sponsor", "corp sponsor", "donation", "donor"]):
            return out(revenue="1f", review=True, sponsor=True)

        # Bank interest, and Navy Federal savings "dividends" (credit union share dividends are interest)
        if "interest" in desc or "dividend" in desc:
            return out(revenue="3", label="Interest on Savings")

    # ---------------- Expenses ----------------
    if amount < 0:
        # Chief of Staff monthly payment (checked first so "consulting" etc. in the payee name doesn't win)
        card = is_card_payment(desc)
        if CHIEF_OF_STAFF_KEYWORDS and any(k in desc for k in CHIEF_OF_STAFF_KEYWORDS):
            return out(
                expense=LABEL_TO_EXPENSE_LINE[CHIEF_OF_STAFF_LABEL],
                label=CHIEF_OF_STAFF_LABEL,
                payee_1099="" if card else CHIEF_OF_STAFF_PAYEE,
                review=not CHIEF_OF_STAFF_PAYEE,
            )

        # Known recurring vendors
        for rule in VENDOR_RULES:
            if any(k in desc for k in rule["keywords"]):
                return out(expense=rule["expense"], label=rule["label"],
                           payee_1099="" if card else rule["payee_1099"])

        # FAO Shine Spouse Grants (flagged so the treasurer records the recipient)
        if any(k in desc for k in SHINE_KEYWORDS):
            return out(expense="2", label=SHINE_LABEL, review=True)

        # Professional fees (with sub-labels)
        if any(k in desc for k in PROFESSIONAL_FEES_IT_KEYWORDS):
            return out(expense="14", label=PF_IT)
        if any(k in desc for k in PROFESSIONAL_FEES_LEGAL_KEYWORDS):
            return out(expense="11b", label=PF_LEGAL)
        if any(k in desc for k in PROFESSIONAL_FEES_ACCT_KEYWORDS):
            return out(expense="11c", label=PF_ACCT)
        if any(k in desc for k in PROFESSIONAL_FEES_MKT_KEYWORDS):
            return out(expense="12", label=PF_MKT)
        if any(k in desc for k in PROFESSIONAL_FEES_SERVICES_KEYWORDS):
            return out(expense="11g", label=PF_SERV)

        # Grants / awards paid out
        if any(x in desc for x in ["awards recognition", "maxter group"]):
            return out(expense="2", review=True)

        # Member / chapter events
        if any(x in desc for x in ["chapter event", "chapter dinner", "chapter lunch", "chapter meeting", "paypal *sam", "paypal sam"]):
            return out(expense="19", label="Chapter event", review=True)

        # Bank fees
        if any(x in desc for x in ["bkcrd fees", "merchant fee", "processing fee"]):
            return out(expense="24", label="Bank fees", review=True)

        # Interest expense
        if "interest" in desc:
            return out(expense="20")

        # Fallback expense
        return out(expense="24", review=True)

    # Fallback revenue
    if amount > 0:
        if amount >= LARGE_SPONSOR_THRESHOLD:
            return out(revenue="1f", review=True, sponsor=True)
        return out(revenue="11", review=True)

    # Zero-amount rows: nothing to tag, but show them to the treasurer
    return out(review=True)


# ============================================================
# LINE INFERENCE FROM LABELS (runs after Section 1 edits)
# ============================================================
def infer_990_revenue_line(label: str, base_line: str, amt: float) -> str:
    if amt <= 0:
        return ""
    label = (label or "").strip()
    if label in LINE20_LABELS:
        return ""  # not revenue: reported on 990-EZ line 20 instead
    if label in LABEL_TO_REVENUE_LINE:
        return FORM990_REVENUE_OPTIONS[LABEL_TO_REVENUE_LINE[label]]
    if label.startswith("Fundraising Event"):
        return FORM990_REVENUE_OPTIONS["8"]
    return base_line or ""


def infer_990_expense_line(label: str, base_line: str, amt: float) -> str:
    if amt >= 0:
        return ""
    label = (label or "").strip()
    if label in LABEL_TO_EXPENSE_LINE:
        return FORM990_EXPENSE_OPTIONS[LABEL_TO_EXPENSE_LINE[label]]
    if label.startswith("Fundraising Event"):
        return FORM990_EXPENSE_OPTIONS["24"]
    if "travel" in label.lower():
        return FORM990_EXPENSE_OPTIONS["17"]
    return base_line or ""


# ============================================================
# FUNCTIONAL CATEGORY INFERENCE (Program / M&G / Fundraising)
# ============================================================
FUNDRAISING_TERMS = ["fundraising event", "fundraising", "gala", "5/10k", "donor"]
GOVERNANCE_TERMS = ["board travel", "executive conclave", "board meeting", "board governance", "governance"]
PROGRAM_TERMS = [
    "member networking", "networking", "chapter", "member event", "member outreach",
    "outreach", "recruitment", "journal", "fao bridge", "bridge program", "career transition",
    "grant", "scholarship", "pme award", "award", "social", "dinner", "reception",
    "event", "job fair", "career fair",
]


def infer_990_functional_category(label_common: str, label_990: str, expense_line: str, amt: float) -> str:
    """Every expense gets a category; revenue gets ''. Treasurer can override."""
    if amt >= 0:
        return ""

    labels = f"{label_common or ''} | {label_990 or ''}".lower()
    code = line_code(expense_line)

    def has(terms):
        return any(t in labels for t in terms)

    # Fundraising
    if code == "11e" or has(FUNDRAISING_TERMS):
        return "Fundraising"

    # Board / governance is admin, even when it is travel or a meeting
    if has(GOVERNANCE_TERMS):
        return "M&G"

    # Program: grants and member benefits, or mission-related labels
    if code in ["1", "2", "3", "4"] or has(PROGRAM_TERMS):
        return "Program"

    # Everything else (IT, accounting, legal, bank fees, interest, generic travel,
    # meetings, marketing, supplies, misc) defaults to M&G — the conservative choice
    return "M&G"


def to_990ez_line(revenue_line: str, expense_line: str, label: str, amt: float) -> str:
    label_l = (label or "").lower()
    if amt > 0 and (label or "").strip() in LINE20_LABELS:
        return FORM990EZ_LINES["20"]
    # Revenue rows, including refunds (negative amounts that carry a revenue line)
    if revenue_line and (amt > 0 or not expense_line):
        ez = REVENUE_990_TO_EZ.get(line_code(revenue_line))
        return FORM990EZ_LINES[ez] if ez else ""
    if amt < 0:
        code = line_code(expense_line)
        if not code:
            return ""
        # Direct costs of goods/services at fundraising events are netted on line 6c.
        # Costs of soliciting contributions (event marketing) stay on lines 12-16.
        if label_l.startswith("fundraising event") and "(marketing)" not in label_l:
            return FORM990EZ_LINES["6c"]
        if any(x in label_l for x in ["postage", "printing", "shipping", "mailing"]):
            return FORM990EZ_LINES["15"]
        ez = EXPENSE_990_TO_EZ.get(code)
        return FORM990EZ_LINES[ez] if ez else ""
    return ""


def infer_program_service(label_common: str, label_990: str, expense_line: str, functional: str) -> str:
    """Part III program for Program expenses; '' for everything else."""
    if functional != "Program":
        return ""
    labels = f"{label_common or ''} | {label_990 or ''}".lower()
    if "bridge" in labels:
        return "FAO Bridge Program"
    if "shine" in labels:
        return "FAO Shine Spouse Grants"
    if "journal" in labels:
        return "FAOA Journal"
    if line_code(expense_line) in ["1", "2", "3"] or any(t in labels for t in ["grant", "scholarship", "award", "pme"]):
        return "Scholarships & PME Awards"
    if any(t in labels for t in ["outreach", "recruitment", "symposium"]):
        return "Member Outreach"
    if any(t in labels for t in ["chapter", "networking", "member event", "social", "dinner", "reception", "event"]):
        return "Chapter & Member Events"
    return "Other program services"


# ============================================================
# DATAFRAME HELPERS
# ============================================================
TEXT_COLS = [
    "Itemization Preset",
    "Itemization Label (Common)",
    "Sponsor Name",
    "Grant Recipient",
    "1099-NEC Payee",
    "Member/Event Label",
    "Event Location",
    "Event Purpose",
    "Form 990 Revenue Line",
    "Form 990 Expense Line",
    "Form 990 Functional Category",
    "Program Service (Part III)",
    "Itemization Label (990)",
]
BOOL_COLS = ["Needs Further Investigation", "Potential Sponsorship"]


def apply_edits(df: pd.DataFrame, edited: pd.DataFrame, cols: list[str]) -> None:
    """Write editor values back into df (unlike df.update, this also applies cleared cells)."""
    for c in cols:
        if c not in edited.columns:
            continue
        if c in BOOL_COLS:
            df.loc[edited.index, c] = edited[c].fillna(False).astype(bool).values
        else:
            df.loc[edited.index, c] = edited[c].fillna("").astype(str).values


def fill_blank(df: pd.DataFrame, col: str, mask: pd.Series, values_fn) -> None:
    if mask.any():
        df.loc[mask, col] = [values_fn(r) for _, r in df.loc[mask].iterrows()]


def fill_functional(df: pd.DataFrame) -> None:
    mask = (df["Form 990 Functional Category"] == "") & (df["Amount"] < 0) & (df["Form 990 Expense Line"] != "")
    fill_blank(
        df, "Form 990 Functional Category", mask,
        lambda r: infer_990_functional_category(
            r["Itemization Label (Common)"], r["Itemization Label (990)"],
            r["Form 990 Expense Line"], r["Amount"],
        ),
    )


def sync_program_service(df: pd.DataFrame) -> None:
    """Only Program expenses carry a Part III program; fill any that are blank."""
    df.loc[df["Form 990 Functional Category"] != "Program", "Program Service (Part III)"] = ""
    mask = (df["Form 990 Functional Category"] == "Program") & (df["Program Service (Part III)"] == "")
    fill_blank(
        df, "Program Service (Part III)", mask,
        lambda r: infer_program_service(
            r["Itemization Label (Common)"], r["Itemization Label (990)"],
            r["Form 990 Expense Line"], r["Form 990 Functional Category"],
        ),
    )


def derive_990_fields(df: pd.DataFrame) -> None:
    """Labels -> 990 label -> 990 lines -> functional category. Only fills blanks,
    so values from an uploaded file or the Section 2 editor are never overwritten."""
    common = df["Itemization Label (Common)"]
    use_preset = (df["Itemization Preset"] != "") & ((common == "") | (common == df["_Suggested Label"]))
    df.loc[use_preset, "Itemization Label (Common)"] = df.loc[use_preset, "Itemization Preset"]

    # Known contractors tagged by hand: fill the 1099 payee (non-card payments only)
    for label, payee in LABEL_TO_PAYEE.items():
        tag = ((df["Itemization Label (Common)"] == label) & (df["1099-NEC Payee"] == "")
               & ~df["Description"].map(is_card_payment))
        df.loc[tag, "1099-NEC Payee"] = payee

    blank = df["Itemization Label (990)"] == ""
    df.loc[blank, "Itemization Label (990)"] = df.loc[blank, "Itemization Label (Common)"]

    fill_blank(
        df, "Form 990 Revenue Line", df["Form 990 Revenue Line"] == "",
        lambda r: infer_990_revenue_line(r["Itemization Label (990)"], r["_Base Revenue Line"], r["Amount"]),
    )
    fill_blank(
        df, "Form 990 Expense Line", df["Form 990 Expense Line"] == "",
        lambda r: infer_990_expense_line(r["Itemization Label (990)"], r["_Base Expense Line"], r["Amount"]),
    )
    fill_functional(df)
    sync_program_service(df)


# ============================================================
# STRIPE (optional)
# Every Stripe payout reaches the bank as one "Stripe Transfer" deposit that mixes
# Mighty Networks dues, Substack Journal subscriptions and Ticket Tailor gala tickets,
# net of fees. With Stripe's payments export, each deposit is replaced by its gross
# revenue per stream, any refunds, and one fee line — together equal to the deposit.
# ============================================================
STREAM_LABEL = {"membership": STRIPE_MEMBERSHIP_LABEL, "journal": STRIPE_JOURNAL_LABEL,
                "gala": STRIPE_GALA_LABEL, "unknown": STRIPE_UNKNOWN_LABEL}
STREAM_REVENUE = {"membership": "1b", "journal": "2", "gala": "8", "unknown": "11"}
STRIPE_REQUIRED = ["Created date (UTC)", "Amount", "Fee", "Status", "Transfer"]


def stripe_stream(desc: str, ticket_tailor: str, amount: float, fee: float) -> str:
    if ticket_tailor.strip() or desc.startswith("Order for "):
        return "gala"
    if amount in MEMBERSHIP_PRICES:
        return "membership"
    if amount in JOURNAL_PRICES:
        return "journal"
    # Unknown price: use the platform's cut on top of Stripe's 2.9% + 30c
    # (Mighty Networks takes 2%, Substack 10%)
    extra = (fee - (amount * 0.029 + 0.30)) / amount if amount else 0.0
    if extra >= 0.06:
        return "journal"
    if extra >= 0.005:
        return "membership"
    return "unknown"


def load_stripe(file) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (paid charges that went into a payout, refund events)."""
    s = pd.read_csv(file, dtype=str, keep_default_na=False)
    missing = [c for c in STRIPE_REQUIRED if c not in s.columns]
    if missing:
        raise ValueError(f"Stripe file is missing column(s): {', '.join(missing)}. "
                         "Export from Stripe → Payments → Export with all columns.")
    for c in ["Description", "TicketTailor (metadata)", "event_name (metadata)", "Amount Refunded", "Refunded date (UTC)"]:
        if c not in s.columns:
            s[c] = ""
    s["Amount"] = s["Amount"].map(coerce_amount)
    s["Fee"] = s["Fee"].map(coerce_amount)
    s["Amount Refunded"] = s["Amount Refunded"].map(coerce_amount)
    s["created"] = pd.to_datetime(s["Created date (UTC)"], errors="coerce")
    s["refunded"] = pd.to_datetime(s["Refunded date (UTC)"], errors="coerce")
    paid = s[s["Status"].str.lower().eq("paid")].copy()
    paid["stream"] = [stripe_stream(d, t, a, f) for d, t, a, f in
                      zip(paid["Description"], paid["TicketTailor (metadata)"], paid["Amount"], paid["Fee"])]
    charges = paid[paid["Transfer"].str.strip() != ""].copy()
    refunds = paid[(paid["Amount Refunded"] > 0) & paid["refunded"].notna()][
        ["refunded", "Amount Refunded", "stream"]].reset_index(drop=True)
    return charges, refunds


def _bank_date(x):
    return pd.to_datetime(x, errors="coerce")


def expand_stripe_deposits(bank: pd.DataFrame, charges: pd.DataFrame, refunds: pd.DataFrame):
    """Replace matched 'Stripe Transfer' deposits with per-stream rows. Returns (new bank df, recon table)."""
    payouts = (charges.assign(net=charges["Amount"] - charges["Fee"])
               .groupby("Transfer").agg(net=("net", "sum"), last=("created", "max")).reset_index())
    payouts["net"] = payouts["net"].round(2)
    used_payouts, used_refunds = set(), set()
    out_rows, recon = [], []

    is_stripe = bank["Description"].astype(str).str.lower().str.contains("stripe transfer") & (bank["Amount"] > 0)
    order = sorted(bank.index[is_stripe], key=lambda i: (_bank_date(bank.at[i, "Date"]), i))
    matches = {}
    for i in order:
        amt, d = round(float(bank.at[i, "Amount"]), 2), _bank_date(bank.at[i, "Date"])
        if pd.isna(d):
            continue
        cand = payouts[~payouts["Transfer"].isin(used_payouts)
                       & (payouts["last"].dt.normalize() <= d)
                       & (payouts["last"] >= d - pd.Timedelta(days=10))].sort_values("last", ascending=False)
        hit, hit_refunds = None, []
        exact = cand[cand["net"] == amt]
        if len(exact):
            hit = exact.iloc[0]
        else:
            # Deposit short by refunds Stripe took out of this payout?
            avail = refunds[~refunds.index.isin(used_refunds)
                            & (refunds["refunded"].dt.normalize() >= d - pd.Timedelta(days=6))
                            & (refunds["refunded"].dt.normalize() <= d)]
            idx = list(avail.index)
            combos = [[a] for a in idx] + [[a, b] for k, a in enumerate(idx) for b in idx[k + 1:]]
            for _, p in cand.iterrows():
                for combo in combos:
                    if round(p["net"] - refunds.loc[combo, "Amount Refunded"].sum(), 2) == amt:
                        hit, hit_refunds = p, combo
                        break
                if hit is not None:
                    break
        if hit is not None:
            used_payouts.add(hit["Transfer"])
            used_refunds.update(hit_refunds)
            matches[i] = (hit["Transfer"], hit_refunds)

    for i, r in bank.iterrows():
        if i not in matches:
            row = r.to_dict()
            if is_stripe.get(i, False):
                row["_Stripe Unmatched"] = True
                recon.append({"Date": r["Date"], "Deposit": r["Amount"], "Payout": "",
                              "Status": "NOT MATCHED — tagged as dues, please review"})
            out_rows.append(row)
            continue
        transfer, refund_idx = matches[i]
        ch = charges[charges["Transfer"] == transfer]
        base = r.to_dict()
        parts = {}
        for stream, g in ch.groupby("stream"):
            row = dict(base)
            n = len(g)
            row.update({"Amount": round(g["Amount"].sum(), 2),
                        "Description": f"{r['Description']} | {STREAM_LABEL[stream]} ({n} charge{'s' if n != 1 else ''})",
                        "_Stripe": True, "_Stripe Label": STREAM_LABEL[stream],
                        "_Stripe Rev": STREAM_REVENUE[stream], "_Stripe Exp": "",
                        "_Stripe Review": stream == "unknown"})
            if stream == "gala":
                names = [e for e in g["event_name (metadata)"].unique() if e]
                if names:
                    row["Member/Event Label"] = names[0]
            out_rows.append(row)
            parts[STREAM_LABEL[stream]] = row["Amount"]
        for k in refund_idx:
            rf = refunds.loc[k]
            row = dict(base)
            label = STREAM_LABEL[rf["stream"]]
            row.update({"Amount": -round(rf["Amount Refunded"], 2),
                        "Description": f"{r['Description']} | Refund – {label} (refunded {rf['refunded'].date()})",
                        "_Stripe": True, "_Stripe Label": f"Refund – {label}",
                        "_Stripe Rev": STREAM_REVENUE[rf["stream"]], "_Stripe Exp": "", "_Stripe Review": False,
                        "Form 990 Revenue Line": FORM990_REVENUE_OPTIONS[STREAM_REVENUE[rf["stream"]]]})
            out_rows.append(row)
        fees = round(ch["Fee"].sum(), 2)
        if fees:
            row = dict(base)
            row.update({"Amount": -fees, "Description": f"{r['Description']} | {STRIPE_FEE_LABEL}",
                        "_Stripe": True, "_Stripe Label": STRIPE_FEE_LABEL,
                        "_Stripe Rev": "", "_Stripe Exp": "24", "_Stripe Review": False})
            out_rows.append(row)
        rec = {"Date": r["Date"], "Deposit": r["Amount"], "Payout": transfer,
               "Status": "Matched" + (" (after refund)" if refund_idx else "")}
        rec.update(parts)
        rec["Refunds"] = -round(refunds.loc[refund_idx, "Amount Refunded"].sum(), 2) if refund_idx else 0.0
        rec["Fees"] = -fees
        recon.append(rec)

    new = pd.DataFrame(out_rows)
    for c in ["_Stripe", "_Stripe Review", "_Stripe Unmatched"]:
        new[c] = new[c].fillna(False).astype(bool) if c in new.columns else False
    for c in ["_Stripe Label", "_Stripe Rev", "_Stripe Exp"]:
        new[c] = new[c].fillna("") if c in new.columns else ""
    return new, pd.DataFrame(recon).fillna(0.0)


# ============================================================
# FILE UPLOAD
# ============================================================
uploaded_file = st.file_uploader("Upload a bank statement (CSV or Excel)", type=["csv", "xlsx"])
stripe_file = st.file_uploader(
    "Optional but recommended: Stripe payments export (CSV)",
    type=["csv"],
    help="Splits each 'Stripe Transfer' deposit into Mighty Networks dues, Substack Journal subscriptions "
         "and Ticket Tailor gala tickets, reported gross with fees as an expense.",
)
with st.expander("How to export payments from Stripe"):
    st.markdown("""
1. In the Stripe Dashboard, go to **Transactions → Payments** (keep the **All** filter).
2. Set **Date** to **is between January 1 of this year and today**.
3. Click the **Export** button (top right, next to *Create payment*), choose **all columns**, and download the CSV.

One year-to-date export works for every month: the tool only uses the payouts that match deposits on the
bank statement you upload and ignores the rest. Starting on January 1 lets it see refunds of older charges,
which come out of later payouts. Download a fresh copy when you run a newer month.

The tool only uses amounts, fees, payout IDs, refund dates and the Ticket Tailor event name. No customer
details are carried into the monthly CSV.
""")
if uploaded_file is None:
    st.info("Upload a bank statement file to begin.")
    st.stop()

try:
    if uploaded_file.name.lower().endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    else:
        xls = pd.ExcelFile(uploaded_file)
        sheet = st.selectbox("Excel sheet", options=xls.sheet_names, index=0)
        df = pd.read_excel(xls, sheet_name=sheet)
except Exception as e:
    st.error(f"Could not read file: {e}")
    st.stop()

df = normalize_columns(df)

missing = [c for c in ["Description", "Amount"] if c not in df.columns]
if missing:
    st.error(f"Missing required columns: {missing}. Ensure your file has 'Description' and 'Amount'.")
    st.stop()

df["Amount"] = df["Amount"].apply(coerce_amount)
df = df.dropna(subset=["Description"])

st.subheader("Raw data preview")
st.dataframe(df.head())

stripe_recon = pd.DataFrame()
if stripe_file is not None:
    try:
        stripe_charges, stripe_refunds = load_stripe(stripe_file)
        df, stripe_recon = expand_stripe_deposits(df.reset_index(drop=True), stripe_charges, stripe_refunds)
    except Exception as e:
        st.error(f"Could not use the Stripe file: {e}")
        stripe_recon = pd.DataFrame()
for c in ["_Stripe", "_Stripe Review", "_Stripe Unmatched"]:
    if c not in df.columns:
        df[c] = False
for c in ["_Stripe Label", "_Stripe Rev", "_Stripe Exp"]:
    if c not in df.columns:
        df[c] = ""

if not stripe_recon.empty:
    n_bad = int((~stripe_recon["Status"].str.startswith("Matched")).sum())
    with st.expander(f"Stripe reconciliation — {len(stripe_recon) - n_bad} of {len(stripe_recon)} deposits matched",
                     expanded=n_bad > 0):
        if n_bad:
            st.warning(
                f"{n_bad} Stripe deposit(s) couldn't be matched to a payout. They stay tagged as membership dues and "
                "are flagged for review. Usual causes: the Stripe export doesn't start early enough (payouts arrive "
                "about 2 days after the charges), or a refund or adjustment isn't in the export."
            )
        st.dataframe(stripe_recon, hide_index=True)

if "Date" not in df.columns:
    df["Date"] = ""

for c in TEXT_COLS:
    df[c] = df[c].fillna("").astype(str) if c in df.columns else ""
for c in BOOL_COLS:
    df[c] = df[c].fillna(False).astype(bool) if c in df.columns else False

df["Month"] = month_number
df["Year"] = int(year)

# Stable row ID shared by the editors
df.index = df.reset_index(drop=True).index.astype(str)
df.index.name = "Row"

# ============================================================
# APPLY CLASSIFICATION
# ============================================================
cls = pd.DataFrame(
    [classify_transaction(d, a) for d, a in zip(df["Description"], df["Amount"])],
    index=df.index,
)
# Rows built from the Stripe export carry their own treatment
stripe_rows = df["_Stripe"].astype(bool)
if stripe_rows.any():
    cls.loc[stripe_rows, "ignore"] = False
    cls.loc[stripe_rows, "label"] = df.loc[stripe_rows, "_Stripe Label"]
    cls.loc[stripe_rows, "revenue_line"] = [
        FORM990_REVENUE_OPTIONS[c] if c and a > 0 else ""
        for c, a in zip(df.loc[stripe_rows, "_Stripe Rev"], df.loc[stripe_rows, "Amount"])
    ]
    cls.loc[stripe_rows, "expense_line"] = [FORM990_EXPENSE_OPTIONS[c] if c else "" for c in df.loc[stripe_rows, "_Stripe Exp"]]
    cls.loc[stripe_rows, "needs_review"] = df.loc[stripe_rows, "_Stripe Review"]
    cls.loc[stripe_rows, "potential_sponsor"] = False
    cls.loc[stripe_rows, "payee_1099"] = ""
cls.loc[df["_Stripe Unmatched"].astype(bool), "needs_review"] = True

keep = ~cls["ignore"].astype(bool)
df, cls = df[keep].copy(), cls[keep]

df["_Base Revenue Line"] = cls["revenue_line"]
df["_Base Expense Line"] = cls["expense_line"]
df["_Suggested Label"] = cls["label"]
df["_Needs Review"] = cls["needs_review"].astype(bool)
df["Potential Sponsorship"] = cls["potential_sponsor"].astype(bool)

blank_common = df["Itemization Label (Common)"] == ""
df.loc[blank_common, "Itemization Label (Common)"] = df.loc[blank_common, "_Suggested Label"]

blank_payee = df["1099-NEC Payee"] == ""
df.loc[blank_payee, "1099-NEC Payee"] = cls.loc[blank_payee, "payee_1099"]

show_all = st.checkbox(
    "Show all transactions in the reconciliation tables (not just flagged ones)",
    help="Use this to correct an auto-classified line, e.g. to tag a payment as the Chief of Staff or add a 1099-NEC payee.",
)
review_ids = df.index if show_all else df.index[df["_Needs Review"]]
has_review = len(review_ids) > 0


# ============================================================
# MANUAL RECONCILIATION UI — Section 1 (labels)
# ============================================================
def section_header(text: str, color: str):
    st.markdown(
        f"""
<div style="padding:10px 12px; border-radius:10px; background:{color}; font-weight:700;">
{text}
</div>
""",
        unsafe_allow_html=True,
    )


if has_review:
    st.subheader("Manual Reconciliation")

    st.markdown("""
Flagged transactions are reconciled here so every line is ready for **IRS Form 990-EZ**.

**Fill out the sections in order (1 → 2).** Most items only need Section 1 — the Form 990 lines and
functional category are filled in automatically from the label you choose. Use Section 2 only to correct them.
""")

    with st.expander("📖 HOW TO USE THIS TOOL (click to expand)", expanded=False):
        st.markdown("""
### Basic Editing
- **Click once** in any cell to edit it
- **Dropdown columns** show a list of options when clicked
- **Free text columns** allow you to type anything
- Changes are applied immediately — no save button needed

### Column Priority
1. **Itemization Preset** — use this first if a standard label fits the transaction
2. **Itemization Label (Common)** — use this for custom descriptions (free text)
3. The Common label copies to **Itemization Label (990)** and drives the auto-filled Form 990 lines

### When to Use Each Section
| Section | When to Use |
|---------|-------------|
| **1) COMMON** | Always — label and describe the transaction |
| **2) Form 990** | Only if the Revenue/Expense Line or Functional Category is wrong |

Finish Section 1 before editing Section 2: changing a label in Section 1 refreshes the Section 2 table.

### Key Fields Explained
- **Itemization Preset**: pre-defined labels that map to the right Form 990 line (recommended)
- **Itemization Label (Common)**: free text for custom descriptions — use IRS-friendly language. Words like *travel*, *board*, *chapter*, *outreach*, *grant* steer the auto-fill.
- **Sponsor Name**: needed for donations/sponsorships of $250 or more (donor acknowledgment), and for Schedule B (any contributor giving $5,000+ in the year)
- **Grant Recipient**: who received a grant, scholarship, or award — 990-EZ line 10 requires listing each grantee over $5,000 in Schedule O (organizations: name and address). For individuals (e.g. FAO Shine Spouse Grants), also note any family or employment relationship to a FAOA officer, director, or key employee — Schedule O must disclose it.
- **1099-NEC Payee**: legal name (per W-9) of any individual or firm paid for services by check, ACH, or Zelle — the Chief of Staff, contractors, attorneys. Payments by debit/credit card or PayPal are reported by the processor on Form 1099-K instead, so leave the payee blank for those. Leave blank for vendors that don't get a 1099.
- **Functional Category**: Program, M&G (admin), or Fundraising. The Program total is 990-EZ Part III line 32.
- **Program Service (Part III)**: which FAOA program a Program expense belongs to — 501(c)(3)s must report expenses (and grants) for their three largest programs on lines 28–30
- **Needs Further Investigation**: check this if you can't tell what the transaction was for
- **Form 990-EZ Line** (export only): computed from the Form 990 line — not edited directly
""")

    with st.expander("📋 COMMON FAOA SCENARIOS & COPY-PASTE EXAMPLES (click to expand)", expanded=False):
        st.markdown("""
### 🎖️ BOARD TRAVEL (Executive Conclave, etc.)

| Field | What to Enter |
|-------|---------------|
| **Itemization Label (Common)** | `Board travel – Executive Conclave` |
| **Member/Event Label** | `Executive Board Conclave` |
| **Event Location** | `Arlington, VA` |
| **Event Purpose** | `Annual board governance meeting` |
| Auto-filled → **Form 990 Expense Line** | `17 - Travel` |
| Auto-filled → **Functional Category** | `M&G` |

---

### 🎺 GALA EXPENSES (band, venue, catering, etc.)

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | Select the matching `Fundraising Event – Gala (...)` option |
| Auto-filled → **Form 990 Expense Line** | `24 - Other expenses` (`12 - Advertising` for the marketing presets) |
| Auto-filled → **Functional Category** | `Fundraising` |
| Auto-filled → **990-EZ Line** | `6c` for direct costs (venue, catering, band, decor, shirts/medals…); `16` for event marketing |

---

### 🎟️ GALA / 5K INCOME

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | `Fundraising Event – Gala (tickets)` or `– 5/10K (registrations)` → 990-EZ line 6b |
| **Itemization Preset** | `Fundraising Event – Gala (sponsorship)` → 990-EZ line 1 |
| **Event Purpose** | Note the per-ticket value of the meal/entertainment (e.g. `$160 value per $400 ticket`) |

⚠️ On the 990-EZ only the **value attendees receive** goes on line 6b; anything paid above it is a **contribution
on line 1**. This tool can't split one deposit, so record the per-ticket value so the split can be made at year-end.

---

### 🏆 PME AWARDS

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | `PME Awards` |
| **Grant Recipient** | Name of the award recipient |
| Auto-filled → **Form 990 Expense Line** | `2 - Grants and other assistance to domestic individuals` |
| Auto-filled → **Functional Category** | `Program` |
| Auto-filled → **990-EZ Line** | `10 - Grants and similar amounts paid` |

---

### 🌟 FAO SHINE SPOUSE GRANTS

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | `Grant – FAO Shine Spouse` (auto-filled when the bank description mentions FAO Shine) |
| **Grant Recipient** | Recipient name, plus any relationship to a FAOA officer/director (e.g. `J. Smith — spouse of Director X`) |
| Auto-filled → **Form 990 Expense Line** | `2 - Grants and other assistance to domestic individuals` |
| Auto-filled → **Functional / Program Service** | `Program` / `FAO Shine Spouse Grants` |
| Auto-filled → **990-EZ Line** | `10 - Grants and similar amounts paid` |

---

### 🧭 CHIEF OF STAFF (monthly 1099-NEC payment)

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | `Contractor – Chief of Staff (1099-NEC)` (auto-filled for payments to Kate McGrath) |
| **1099-NEC Payee** | `Kate McGrath` (auto-filled; must match the W-9) |
| Auto-filled → **Form 990 Expense Line** | `11a - Management` (→ 990-EZ line 13). Part-time contractor, not an officer — not listed in Part IV |
| Auto-filled → **Functional Category** | `M&G` — change it if the month's work was mainly program work |

---

### 🌉 FAO BRIDGE PROGRAM — Your Next Jump (Tim Lo)

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | `FAO Bridge Program – Your Next Jump (Tim Lo)` (auto-filled for "Your Next Jump" payments) |
| **1099-NEC Payee** | `Tim Lo (Your Next Jump)` (auto-filled unless paid by card) — confirm the name and entity type on the W-9 |
| Auto-filled → **Form 990 Expense Line** | `11g - Fees for services: Other` (→ 990-EZ line 13) |
| Auto-filled → **Functional / Program Service** | `Program` / `FAO Bridge Program` |

---

### 🎤 MEMBER OUTREACH TRAVEL (representing FAOA at FAO events)

| Field | What to Enter |
|-------|---------------|
| **Itemization Label (Common)** | `Member outreach travel – FAO Symposium` |
| **Member/Event Label** | `FAO Symposium` |
| **Event Purpose** | `Member recruitment and association outreach` |
| Auto-filled → **Form 990 Expense Line** | `17 - Travel` |
| Auto-filled → **Functional Category** | `Program` |

---

### 💰 SPONSORSHIP/DONATION INCOME

| Field | What to Enter |
|-------|---------------|
| **Sponsor Name** | Actual sponsor name (REQUIRED for $250+) |
| **Itemization Label (Common)** | `Corporate sponsorship – Gala` or `Individual donation` |
| **Form 990 Revenue Line** (Section 2) | `1f - All other contributions...` (auto), or `1c - Fundraising events` for gala sponsorships |

---

### ↩️ REPAYMENT FROM A FORMER OFFICER (funds taken in a prior year)

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | `Repayment of prior-year funds – former officer` |
| **Event Purpose** | Optional note for Schedule O, e.g. `Repayment of funds taken 2021–2022, discovered 2026`. Leave blank and the report drafts the explanation |
| Auto-filled → **Form 990 Revenue Line** | blank — this is not revenue |
| Auto-filled → **990-EZ Line** | `20 - Other changes in net assets` (explained in Schedule O) |

⚠️ Talk to your CPA: this is likely an excess benefit transaction (990-EZ line 40b and Schedule L, Part I).
""")

    with st.expander("⚠️ FUNCTIONAL CATEGORY QUICK GUIDE (click to expand)", expanded=False):
        st.markdown("""
### Every expense needs one of these:

| Category | Use For | FAOA Examples |
|----------|---------|---------------|
| **Program** | Directly serves members or FAO mission | Scholarships, PME awards, Journal, chapter events, member outreach |
| **M&G** | Admin/overhead | Board governance travel, accounting, legal, IT, bank fees |
| **Fundraising** | Raising donations | Gala expenses, 5K race costs, donor mailings |

### Quick Test
*"Does this directly benefit members or advance the FAO profession?"*
- **Yes** → Program
- **No, it's admin/overhead** → M&G
- **No, it's for raising money** → Fundraising
""")

    st.markdown("---")
    st.markdown("## 📝 Lines to be Manually Reviewed, Labeled, and Reconciled:")

    section_header("1) COMMON — fill this first", "#e8f0fe")
    st.markdown("""
**Start here for every flagged transaction.** Enter a clear, IRS-appropriate description.

| Column | When to Use | Example |
|--------|-------------|---------|
| **Itemization Preset** | Standard expense types (recommended) | Select `Travel` from dropdown |
| **Itemization Label (Common)** | Custom descriptions (free text) | `Board travel – Executive Conclave` |
| **Sponsor Name** | Donations/sponsorships ≥$250 | `Booz Allen Hamilton` |
| **Grant Recipient** | Grants, scholarships, awards paid | `NDU Foundation, Washington, DC` |
| **1099-NEC Payee** | Contractors/attorneys paid by check, ACH, Zelle | `Jane Doe` |
| **Member/Event Label** | Any member event | `Executive Board Conclave` |
| **Event Location** | Where event occurred | `Arlington, VA` |
| **Event Purpose** | Brief purpose statement | `Annual board governance meeting` |

💡 **Tip**: Open the "COMMON FAOA SCENARIOS" expander above for copy-paste examples.
""")

    common_editable = [
        "Itemization Preset", "Itemization Label (Common)", "Sponsor Name", "Grant Recipient",
        "1099-NEC Payee", "Member/Event Label", "Event Location", "Event Purpose",
        "Needs Further Investigation",
    ]
    common_view = df.loc[review_ids, ["Date", "Description", "Amount"] + common_editable[:-1]
                         + ["Potential Sponsorship", "Needs Further Investigation"]].copy()

    edited_common = st.data_editor(
        common_view,
        column_config={
            "Itemization Preset": st.column_config.SelectboxColumn(
                "Itemization Preset (recommended)",
                options=ITEMIZATION_PRESETS,
                help="Select a standard label. It fills Itemization Label (Common) unless you typed your own label there.",
            ),
            "Itemization Label (Common)": st.column_config.TextColumn(
                "Itemization Label (Common) (free text allowed)",
                help="If you need a custom label, type it here.",
            ),
            "Potential Sponsorship": st.column_config.CheckboxColumn("Potential Sponsorship"),
            "Needs Further Investigation": st.column_config.CheckboxColumn("Needs Further Investigation"),
        },
        disabled=["Date", "Description", "Amount", "Potential Sponsorship"],
        use_container_width=True,
        num_rows="fixed",
        key="common_editor",
    )
    apply_edits(df, edited_common, common_editable)

# Labels -> Form 990 lines -> functional category (all rows, after Section 1 edits)
derive_990_fields(df)

# ============================================================
# MANUAL RECONCILIATION UI — Section 2 (Form 990 lines)
# ============================================================
if has_review:
    section_header("2) IRS FORM 990 LINES (feeds the 990-EZ)", "#fff4e5")
    st.markdown("""
**Only edit this section if an auto-filled line or Functional Category is wrong.**

↩️ **Repayment from a former officer?** It isn't revenue, so it's not in the Revenue Line dropdown. Pick the
`Repayment of prior-year funds – former officer` preset in **Section 1** — the Revenue Line clears and the deposit
goes to 990-EZ line 20.

| If you see... | But it is... | Change to |
|---------------|--------------|-----------|
| Revenue `11 - All other revenue` | A sponsorship/donation | `1f - All other contributions...` (or `1c` for gala sponsorships) |
| Expense `24 - Other expenses` | Travel | `17 - Travel` (or put "travel" in the Section 1 label) |
| Expense `24 - Other expenses` | A grant or award to a person | `2 - Grants and other assistance to domestic individuals` |
| Expense `11g - Fees for services: Other` | A gala vendor | `24 - Other expenses` + Functional `Fundraising` (or pick a Gala preset in Section 1) |

⚠️ Don't use expense line `4 - Benefits paid to or for members` for FAOA. On the 990-EZ that line (line 11) is only for
insurance-type benefits paid by 501(c)(8), (9), and (17) organizations. Member events go on `19` (→ 990-EZ line 16).

### Revenue Lines (deposits) — most common for FAOA
- `1b - Membership dues` — AffiniPay/Stripe membership payments (→ 990-EZ line 3)
- `1f - All other contributions...` — Sponsorships, donations (→ 990-EZ line 1)
- `2 - Program service revenue` — Journal sales, Bridge program fees (→ 990-EZ line 2)
- `3 - Investment income...` — Bank interest (→ 990-EZ line 4)

### Expense Lines (withdrawals) — most common for FAOA
- `17 - Travel` — Airfare, hotels, per diem
- `19 - Conferences, conventions, and meetings` — Event venues, catering
- `2 - Grants to domestic individuals` — Scholarships, PME awards (→ 990-EZ line 10)
- `11b`/`11c`/`11g` — Legal, accounting, contractors (→ 990-EZ line 13)
- `24 - Other expenses` — Misc, gala costs

### Functional Category and Program Service
**Every expense needs a functional category** (leave blank for revenue). Program / M&G / Fundraising — see the quick guide above.
Program expenses also get a **Program Service** for 990-EZ Part III; it's auto-filled from the label.
""")

    f990_editable = [
        "Form 990 Revenue Line", "Form 990 Expense Line",
        "Form 990 Functional Category", "Program Service (Part III)", "Itemization Label (990)",
    ]
    f990_view = df.loc[review_ids, ["Date", "Description", "Amount", "Itemization Label (Common)"] + f990_editable].copy()

    edited_990 = st.data_editor(
        f990_view,
        column_config={
            "Form 990 Revenue Line": st.column_config.SelectboxColumn(
                "Form 990 Revenue Line",
                options=FORM990_REVENUE_LIST,
                help="Deposits only. Leave blank for withdrawals. Former-officer repayments: use the Section 1 preset instead.",
            ),
            "Form 990 Expense Line": st.column_config.SelectboxColumn(
                "Form 990 Expense Line",
                options=FORM990_EXPENSE_LIST,
                help="Withdrawals only. Auto-filled from the label; override if wrong.",
            ),
            "Form 990 Functional Category": st.column_config.SelectboxColumn(
                "Form 990 Functional Category",
                options=FORM990_FUNCTIONAL_CATEGORIES,
                help="Program, M&G, or Fundraising. Expenses only.",
            ),
            "Program Service (Part III)": st.column_config.SelectboxColumn(
                "Program Service (Part III)",
                options=PROGRAM_SERVICES,
                help="Program expenses only: which program this belongs to on 990-EZ Part III.",
            ),
            "Itemization Label (990)": st.column_config.TextColumn(
                "Itemization Label (990)",
                help="Defaults from the Common label. Change only if needed.",
            ),
        },
        disabled=["Date", "Description", "Amount", "Itemization Label (Common)"],
        use_container_width=True,
        num_rows="fixed",
        key="f990_editor",
    )
    apply_edits(df, edited_990, f990_editable)

# Any expense whose functional category was cleared gets a default again
fill_functional(df)
sync_program_service(df)

# Roll up to the 990-EZ Part I line
df["Form 990-EZ Line"] = [
    to_990ez_line(r, e, l, a)
    for r, e, l, a in zip(df["Form 990 Revenue Line"], df["Form 990 Expense Line"], df["Itemization Label (990)"], df["Amount"])
]

# A line 20 repayment is not a contribution: clear the classifier's sponsorship hint
df.loc[df["Form 990-EZ Line"] == FORM990EZ_LINES["20"], "Potential Sponsorship"] = False

# ============================================================
# FINAL TABLE
# ============================================================
df = df.drop(columns=[c for c in df.columns if c.startswith("_")])

st.subheader("Final categorized transactions")
st.dataframe(df.head(50))

# ============================================================
# FORM 990-EZ PART I — computed the way the form computes it
# ============================================================
PART1_ROWS = [
    ("1",  "Contributions, gifts, grants, and similar amounts received"),
    ("2",  "Program service revenue including government fees and contracts"),
    ("3",  "Membership dues and assessments"),
    ("4",  "Investment income"),
    ("5a", "Gross amount from sale of assets other than inventory"),
    ("5b", "Less: cost or other basis and sales expenses (not tracked — enter manually)"),
    ("5c", "Gain or (loss) from sale of assets other than inventory"),
    ("6a", "Gross income from gaming"),
    ("6b", "Gross income from fundraising events"),
    ("6c", "Less: direct expenses from gaming and fundraising events"),
    ("6d", "Net income or (loss) from gaming and fundraising events"),
    ("7a", "Gross sales of inventory, less returns and allowances"),
    ("7b", "Less: cost of goods sold (not tracked — enter manually)"),
    ("7c", "Gross profit or (loss) from sales of inventory"),
    ("8",  "Other revenue (describe in Schedule O)"),
    ("9",  "Total revenue (lines 1, 2, 3, 4, 5c, 6d, 7c, 8)"),
    ("10", "Grants and similar amounts paid (list in Schedule O)"),
    ("11", "Benefits paid to or for members"),
    ("12", "Salaries, other compensation, and employee benefits"),
    ("13", "Professional fees and other payments to independent contractors"),
    ("14", "Occupancy, rent, utilities, and maintenance"),
    ("15", "Printing, publications, postage, and shipping"),
    ("16", "Other expenses (describe in Schedule O)"),
    ("17", "Total expenses (lines 10 through 16)"),
    ("18", "Excess or (deficit) for the period (line 9 less line 17)"),
    ("20", "Other changes in net assets recorded this period (explain in Schedule O)"),
    ("L",  "Gross receipts (line 9 + 5b + 6c + 7b) — under $200,000 for the year to file 990-EZ"),
]


def build_part1(df: pd.DataFrame) -> pd.DataFrame:
    # Revenue lines add signed amounts (refunds reduce them); expense lines flip the sign
    revenue_codes = {"1", "2", "3", "4", "5a", "6a", "6b", "7a", "8", "20"}
    v = {}
    for code, label in FORM990EZ_LINES.items():
        total = float(df.loc[df["Form 990-EZ Line"] == label, "Amount"].sum())
        v[code] = total if code in revenue_codes else -total
    v["5b"] = 0.0  # cost basis of assets sold: not in bank data
    v["7b"] = 0.0  # cost of goods sold: not in bank data
    v["5c"] = v["5a"] - v["5b"]
    v["6d"] = v["6a"] + v["6b"] - v["6c"]
    v["7c"] = v["7a"] - v["7b"]
    v["9"] = sum(v[c] for c in ["1", "2", "3", "4", "5c", "6d", "7c", "8"])
    v["17"] = sum(v[c] for c in ["10", "11", "12", "13", "14", "15", "16"])
    v["18"] = v["9"] - v["17"]
    v["L"] = v["9"] + v["5b"] + v["6c"] + v["7b"]
    return pd.DataFrame([{"Line": c, "Description": d, "Amount": round(v[c], 2) + 0.0} for c, d in PART1_ROWS])


def label_or_placeholder(s: pd.Series) -> pd.Series:
    return s.where(s.str.strip() != "", "(no label — add a description)")


part1 = build_part1(df)

rev_df = df[df["Form 990 Revenue Line"] != ""].copy()   # includes refunds (negative)
exp_df = df[(df["Amount"] < 0) & (df["Form 990 Revenue Line"] == "")].copy()
exp_df["Amount_Positive"] = exp_df["Amount"].abs()

# Line 6b parenthetical: fundraising-event contributions already reported on line 1
event_contributions = float(rev_df.loc[rev_df["Form 990 Revenue Line"].str.startswith("1c "), "Amount"].sum())

# Part III: expenses and grants by program service
prog = exp_df[exp_df["Form 990 Functional Category"] == "Program"].copy()
prog["Grants"] = prog["Amount_Positive"].where(prog["Form 990-EZ Line"] == FORM990EZ_LINES["10"], 0.0)
part3 = (
    prog.groupby("Program Service (Part III)")[["Amount_Positive", "Grants"]].sum()
    .rename(columns={"Amount_Positive": "Expenses"})
    .sort_values("Expenses", ascending=False)
    .reset_index()
)
program_service_total = float(prog["Amount_Positive"].sum())

# Schedule O detail
line8_detail = (
    rev_df[rev_df["Form 990-EZ Line"] == FORM990EZ_LINES["8"]]
    .assign(Description_for_Schedule_O=lambda d: label_or_placeholder(d["Itemization Label (990)"]))
    .groupby("Description_for_Schedule_O")["Amount"].sum().reset_index()
)
line16_detail = (
    exp_df[exp_df["Form 990-EZ Line"] == FORM990EZ_LINES["16"]]
    .assign(Description_for_Schedule_O=lambda d: label_or_placeholder(d["Itemization Label (990)"]))
    .groupby("Description_for_Schedule_O")["Amount_Positive"].sum().reset_index()
    .sort_values("Amount_Positive", ascending=False)
)
grants_list = exp_df.loc[
    exp_df["Form 990-EZ Line"] == FORM990EZ_LINES["10"],
    ["Date", "Grant Recipient", "Itemization Label (990)", "Amount_Positive"],
]
line20_detail = df.loc[
    df["Form 990-EZ Line"] == FORM990EZ_LINES["20"],
    ["Date", "Itemization Label (990)", "Event Purpose", "Amount"],
]

# Schedule B support: contributions by contributor
contributors = (
    rev_df[rev_df["Form 990-EZ Line"] == FORM990EZ_LINES["1"]]
    .assign(Contributor=lambda d: d["Sponsor Name"].where(d["Sponsor Name"].str.strip() != "", "(no sponsor name)"))
    .groupby("Contributor")["Amount"].sum().reset_index()
    .sort_values("Amount", ascending=False)
)

# 1099-NEC support: payments by payee this month (Tool 2 totals the year)
payments_1099 = (
    exp_df[exp_df["1099-NEC Payee"].str.strip() != ""]
    .groupby("1099-NEC Payee")["Amount_Positive"].sum().reset_index()
    .sort_values("Amount_Positive", ascending=False)
)

# Form 990 detail and functional totals
rev_990 = (
    rev_df[rev_df["Form 990 Revenue Line"] != ""]
    .groupby("Form 990 Revenue Line")["Amount"].sum().reset_index()
    .sort_values("Form 990 Revenue Line")
)
exp_990 = (
    exp_df[exp_df["Form 990 Expense Line"] != ""]
    .groupby("Form 990 Expense Line")["Amount_Positive"].sum().reset_index()
    .sort_values("Form 990 Expense Line")
)
func_990 = (
    exp_df[exp_df["Form 990 Functional Category"] != ""]
    .groupby("Form 990 Functional Category")["Amount_Positive"].sum().reset_index()
    .sort_values("Form 990 Functional Category")
)

# ============================================================
# FILING CHECKS
# ============================================================
checks = []
no_sponsor = rev_df[(rev_df["Form 990-EZ Line"] == FORM990EZ_LINES["1"]) & (rev_df["Sponsor Name"].str.strip() == "")]
if not no_sponsor.empty:
    checks.append(f"{len(no_sponsor)} contribution(s) totaling ${no_sponsor['Amount'].sum():,.2f} have no Sponsor Name "
                  "(needed for Schedule B if a contributor gives $5,000+ in the year).")
no_recipient = exp_df[(exp_df["Form 990-EZ Line"] == FORM990EZ_LINES["10"]) & (exp_df["Grant Recipient"].str.strip() == "")]
if not no_recipient.empty:
    checks.append(f"{len(no_recipient)} grant/award payment(s) totaling ${no_recipient['Amount_Positive'].sum():,.2f} have no "
                  "Grant Recipient (line 10: grantees over $5,000 must be listed in Schedule O).")
unlabeled = df[df["Form 990-EZ Line"].isin([FORM990EZ_LINES["8"], FORM990EZ_LINES["16"]]) & (df["Itemization Label (990)"].str.strip() == "")]
if not unlabeled.empty:
    checks.append(f"{len(unlabeled)} line 8/16 item(s) have no label (Schedule O needs a description of other revenue and other expenses).")
line4 = exp_df[exp_df["Form 990 Expense Line"].str.startswith("4 ")]
if not line4.empty:
    checks.append(f"{len(line4)} expense(s) use Form 990 line 4 (→ 990-EZ line 11, benefits to members). That line is for "
                  "insurance-type benefits of 501(c)(8)/(9)/(17) organizations; FAOA member events belong on line 19.")
if not stripe_recon.empty:
    unmatched = stripe_recon[~stripe_recon["Status"].str.startswith("Matched")]
    if not unmatched.empty:
        checks.append(f"{len(unmatched)} Stripe deposit(s) totaling ${unmatched['Deposit'].sum():,.2f} weren't matched to a Stripe "
                      "payout and are still tagged as membership dues (net of fees). Re-export Stripe payments from January 1 "
                      "through today (Transactions → Payments → Export), or re-tag them by hand.")
elif df["Description"].str.lower().str.contains("stripe transfer").any():
    checks.append("Stripe deposits were tagged as membership dues because no Stripe export was uploaded. Upload the "
                  "Stripe payments export to split them into dues, Journal and gala revenue (gross, with fees as an expense).")
chrono = df[df["Description"].str.lower().str.contains("chronotrack") & (df["Amount"] > 0)]
if not chrono.empty:
    checks.append(f"ChronoTrack 5K payouts (${chrono['Amount'].sum():,.2f}) are recorded as deposited, which is likely net of "
                  "ChronoTrack's fees. Line 6b should be gross: from ChronoTrack's payout report, add the fees as an expense "
                  "(preset 'Fundraising Event – 5/10K (other)') and any donations made at registration as contributions (line 1).")
line20_rows = df[df["Form 990-EZ Line"] == FORM990EZ_LINES["20"]]
if not line20_rows.empty:
    checks.append(f"${line20_rows['Amount'].sum():,.2f} recorded on line 20 as a repayment of prior-year funds by a former "
                  "officer — explain it in Schedule O. Funds a former officer took for personal use are likely an excess "
                  "benefit transaction: if it wasn't reported on an earlier return, line 40b is 'Yes' with Schedule L, "
                  "Part I. Confirm the treatment, and whether interest was owed, with your CPA.")
untagged = df[(df["Form 990-EZ Line"] == "") & (df["Amount"] != 0)]
if not untagged.empty:
    checks.append(f"{len(untagged)} transaction(s) have no Form 990 line, so they are missing from Part I.")
journal_ads = float(rev_df.loc[rev_df["Itemization Label (990)"] == "Journal ads", "Amount"].sum())
if journal_ads > 0:
    checks.append(f"Journal ad revenue this month: ${journal_ads:,.2f}. Advertising can be unrelated business income — "
                  "990-EZ line 35a asks whether UBI reached $1,000 for the year (Form 990-T). Confirm with your CPA.")
cos_rows = exp_df[exp_df["Itemization Label (Common)"] == CHIEF_OF_STAFF_LABEL]
cos_noncard = cos_rows[~cos_rows["Description"].map(is_card_payment)]
if not cos_noncard.empty and (cos_noncard["1099-NEC Payee"].str.strip() == "").any():
    checks.append("A Chief of Staff payment has no 1099-NEC Payee. Enter the legal name from the W-9, or set "
                  "CHIEF_OF_STAFF_PAYEE in the app's secrets so it fills automatically.")
if cos_rows.empty:
    checks.append("No Chief of Staff payment was identified this month. If one was paid, tick 'Show all transactions' "
                  "and tag it with the Chief of Staff preset" + ("" if CHIEF_OF_STAFF_KEYWORDS else
                  ", and set CHIEF_OF_STAFF_KEYWORDS in the app's secrets so it's recognized automatically") + ".")
if not cos_rows.empty and CHIEF_OF_STAFF_IS_OFFICER_OR_KEY_EMPLOYEE:
    checks.append("The Chief of Staff is set up as an officer/key employee: list them in 990-EZ Part IV with their "
                  "1099-NEC compensation in column (c).")
if not payments_1099.empty:
    checks.append(f"1099-NEC: payees paid ${nec_threshold(int(year)):,.0f} or more for {int(year)} need a Form 1099-NEC "
                  "by January 31 of the next year (moves to the next business day on a weekend). Keep a W-9 on file for each payee.")
if part1.loc[part1["Line"] == "6b", "Amount"].iloc[0] > 0:
    checks.append("Fundraising event income is on line 6b. Only the value attendees received belongs there; the excess "
                  "is a contribution (line 1). Schedule G is required if event income plus event contributions exceed $15,000 for the year.")

# ============================================================
# DISPLAY
# ============================================================
st.subheader("Form 990-EZ Part I (this month)")
st.dataframe(part1, hide_index=True, use_container_width=True)
st.caption(f"Line 6b parenthetical — contributions from fundraising events included on line 1: ${event_contributions:,.2f}")

st.subheader("Form 990-EZ Part III — program service expenses")
st.dataframe(part3, hide_index=True)
st.metric("Total program service expenses (line 32)", f"${program_service_total:,.2f}")

st.subheader("Schedule O detail")
st.markdown("**Line 8 — other revenue**")
st.dataframe(line8_detail, hide_index=True)
st.markdown("**Line 10 — grants paid**")
st.dataframe(grants_list, hide_index=True)
st.markdown("**Line 16 — other expenses**")
st.dataframe(line16_detail, hide_index=True)
if not line20_detail.empty:
    st.markdown("**Line 20 — other changes in net assets**")
    st.dataframe(line20_detail, hide_index=True)

st.subheader("Contributions by contributor (Schedule B support)")
st.dataframe(contributors, hide_index=True)

st.subheader("1099-NEC payments by payee (this month)")
st.dataframe(payments_1099, hide_index=True)

st.subheader("Filing checks")
if checks:
    for c in checks:
        st.warning(c)
else:
    st.success("No filing issues found for this month.")

with st.expander("Form 990 line detail and functional totals"):
    st.markdown("**Revenue by Form 990 line**")
    st.dataframe(rev_990, hide_index=True)
    st.markdown("**Expenses by Form 990 line**")
    st.dataframe(exp_990, hide_index=True)
    st.markdown("**Expenses by functional category**")
    st.dataframe(func_990, hide_index=True)

# ============================================================
# EXPORTS
# ============================================================
EXPORT_COLS = [
    "Year", "Month", "Date", "Description", "Amount",
    # Common
    "Itemization Preset",
    "Itemization Label (Common)",
    "Sponsor Name",
    "Grant Recipient",
    "1099-NEC Payee",
    "Member/Event Label",
    "Event Location",
    "Event Purpose",
    "Potential Sponsorship",
    "Needs Further Investigation",
    # Form 990 / 990-EZ
    "Form 990 Revenue Line",
    "Form 990 Expense Line",
    "Form 990 Functional Category",
    "Program Service (Part III)",
    "Itemization Label (990)",
    "Form 990-EZ Line",
]


def build_monthly_activity_csv(df: pd.DataFrame) -> bytes:
    out = df.copy()
    for c in EXPORT_COLS:
        if c not in out.columns:
            out[c] = ""
    return out[EXPORT_COLS].to_csv(index=False).encode("utf-8")


def build_text_report(month_name: str, year_val: int) -> bytes:
    out = io.StringIO()
    w = out.write
    w(f"{month_name} {year_val} Foreign Area Officer Association Financial Report\n")
    w("Foreign Area Officer Association (FAOA) — Form 990-EZ basis (cash)\n")
    w("-" * 72 + "\n\n")

    w("FORM 990-EZ PART I (Monthly)\n")
    for _, r in part1.iterrows():
        w(f"  {r['Line']:>3}  {r['Description']}: {r['Amount']:,.2f}\n")
    w(f"  Line 6b parenthetical (event contributions on line 1): {event_contributions:,.2f}\n\n")

    w("FORM 990-EZ PART III — PROGRAM SERVICE EXPENSES\n")
    if part3.empty:
        w("  (No program service expenses this period.)\n")
    for _, r in part3.iterrows():
        w(f"  {r['Program Service (Part III)']}: {r['Expenses']:,.2f} (grants {r['Grants']:,.2f})\n")
    w(f"  Line 32 total program service expenses: {program_service_total:,.2f}\n\n")

    w("SCHEDULE O — LINE 8 OTHER REVENUE\n")
    if line8_detail.empty:
        w("  (None.)\n")
    for _, r in line8_detail.iterrows():
        w(f"  {r['Description_for_Schedule_O']}: {r['Amount']:,.2f}\n")
    w("\nSCHEDULE O — LINE 10 GRANTS PAID\n")
    if grants_list.empty:
        w("  (None.)\n")
    for _, r in grants_list.iterrows():
        w(f"  {r['Date']}  {r['Grant Recipient'] or '(recipient missing)'} — {r['Itemization Label (990)']}: {r['Amount_Positive']:,.2f}\n")
    w("\nSCHEDULE O — LINE 16 OTHER EXPENSES\n")
    if line16_detail.empty:
        w("  (None.)\n")
    for _, r in line16_detail.iterrows():
        w(f"  {r['Description_for_Schedule_O']}: {r['Amount_Positive']:,.2f}\n")

    if not line20_detail.empty:
        w("\nSCHEDULE O — LINE 20 OTHER CHANGES IN NET ASSETS\n")
        for _, r in line20_detail.iterrows():
            purpose = str(r["Event Purpose"]).strip()
            w(f"  {r['Date']}  {r['Itemization Label (990)']}: {r['Amount']:,.2f}\n")
            if purpose:
                w(f"      Explanation: {purpose}\n")
            else:
                draft = LINE20_SCHEDULE_O_DRAFT.get(r["Itemization Label (990)"], "[Explain this change in net assets.]")
                w(f"      Draft Schedule O explanation: {draft}\n")

    w("\nCONTRIBUTIONS BY CONTRIBUTOR (Schedule B support)\n")
    if contributors.empty:
        w("  (None.)\n")
    for _, r in contributors.iterrows():
        w(f"  {r['Contributor']}: {r['Amount']:,.2f}\n")

    w("\n1099-NEC PAYMENTS BY PAYEE (this month)\n")
    if payments_1099.empty:
        w("  (None.)\n")
    for _, r in payments_1099.iterrows():
        w(f"  {r['1099-NEC Payee']}: {r['Amount_Positive']:,.2f}\n")

    w("\nFILING CHECKS\n")
    if not checks:
        w("  No filing issues found.\n")
    for c in checks:
        w(f"  - {c}\n")

    w("\nFORM 990 FUNCTIONAL EXPENSE TOTALS\n")
    for _, r in func_990.iterrows():
        w(f"  {r['Form 990 Functional Category']}: {r['Amount_Positive']:,.2f}\n")

    w("\nEnd of report.\n")
    return out.getvalue().encode("utf-8")


monthly_report_csv = build_monthly_activity_csv(df)
text_report = build_text_report(month_name, int(year))

st.download_button(
    label="Download Monthly Report CSV (Form 990-EZ columns)",
    data=monthly_report_csv,
    file_name=f"FAOA_Monthly_Financial_Activity_Report_{int(year)}_{month_number:02d}.csv",
    mime="text/csv",
)

st.download_button(
    label="Download formatted monthly report (text)",
    data=text_report,
    file_name=f"FAOA_Financial_Report_{int(year)}_{month_number:02d}.txt",
    mime="text/plain",
)

st.success("Done. Reconcile the flagged lines using the sections above, then download the monthly report.")
