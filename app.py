import streamlit as st
import pandas as pd
import io

# ============================================================
# CONFIG
# ============================================================
st.set_page_config(page_title="FAOA 501(c)(3) Treasurer Tool", layout="wide")

st.title("FAOA Bank Statement → IRS Category Classifier")

st.markdown("""
Upload a **CSV or Excel** bank statement and this tool will:

1. Classify each transaction into **FAOA IRS Categories** (used for 1023/990-EZ reporting)  
2. Add **Form 990** revenue/expense line tagging (year-end tax prep)  
3. Produce summaries and allow exports  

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

# ============================================================
# 1023 / 990-EZ (FAOA monthly categories)
# ============================================================
CATEGORY_LABELS = {
    "1": "1 - Gifts, grants, contributions received",
    "2": "2 - Membership fees received",
    "3": "3 - Gross investment income",
    "4": "4 - Net unrelated business income",
    "6": "6 - Value of services/facilities furnished by government",
    "7": "7 - Other revenue",
    "9": "9 - Gross receipts from activities related to exempt purpose",
    "14": "14 - Fundraising expenses",
    "15": "15 - Contributions, gifts, grants paid out",
    "16": "16 - Disbursements to/for members",
    "18": "18 - Other salaries and wages",
    "19": "19 - Interest expense",
    "22": "22 - Professional fees",
    "23": "23 - Other expenses not classified above",
}
LARGE_SPONSOR_THRESHOLD = 500.0

# Professional Fees sub-labels (used via Itemization labels)
PF_IT   = "Professional Fees (IT Services)"
PF_ACCT = "Professional Fees (Accounting Fees)"
PF_LEGAL= "Professional Fees (Legal Fees)"
PF_MKT  = "Professional Fees (Marketing/Advertising)"
PF_SERV = "Professional Fees (Services)"

# ============================================================
# FORM 990: True-to-form dropdowns
# ============================================================
FORM990_REVENUE_OPTIONS = [
    "",
    "1a - Federated campaigns",
    "1b - Membership dues",
    "1c - Fundraising events (contributions reported on 1c)",
    "1d - Related organizations",
    "1e - Government grants (contributions)",
    "1f - All other contributions, gifts, grants, and similar amounts",
    "2 - Program service revenue",
    "3 - Investment income (dividends, interest, and other similar amounts)",
    "4 - Income from investment of tax-exempt bond proceeds",
    "5 - Royalties",
    "6 - Rental income (real/personal; net)",
    "7 - Net gain (loss) from sale of assets other than inventory",
    "8 - Net income (loss) from fundraising events (NOT contributions on 1c)",
    "9 - Net income (loss) from gaming activities",
    "10 - Net income (loss) from sales of inventory",
    "11 - All other revenue",
]

FORM990_EXPENSE_OPTIONS = {
    "":   "",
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
    "11a":"11a - Fees for services (nonemployees): Management",
    "11b":"11b - Fees for services (nonemployees): Legal",
    "11c":"11c - Fees for services (nonemployees): Accounting",
    "11d":"11d - Fees for services (nonemployees): Lobbying",
    "11e":"11e - Fees for services (nonemployees): Professional fundraising services",
    "11f":"11f - Fees for services (nonemployees): Investment management fees",
    "11g":"11g - Fees for services (nonemployees): Other",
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
FORM990_EXPENSE_LIST = list(FORM990_EXPENSE_OPTIONS.values())

# Form 990 Part IX Functional Expense Categories
FORM990_FUNCTIONAL_CATEGORIES = ["", "Program", "M&G", "Fundraising"]

# ============================================================
# COMMON PRESETS (dropdown) — still allows free text
# Travel simplified to one label: Travel
# ============================================================
ITEMIZATION_PRESETS = [
    "",
    "Interest on Savings",
    "Journal ads",
    "Journal subscriptions",
    "Misc reimbursements",
    "Other revenue",
    "FAOA Journal Sales",
    "FAO Bridge Program Fees",
    "Program revenue – other",
    PF_IT, PF_ACCT, PF_LEGAL, PF_MKT, PF_SERV,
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
    "Postage",
    "Supplies",
    "Misc operating expense",
    "Grant – NDU",
    "Scholarship – AFIT",
    "Grant/assistance – other",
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
]
PROFESSIONAL_FEES_ACCT_KEYWORDS = ["cpa", "accounting", "bookkeeping", "tax prep", "tax preparation", "quickbooks"]
PROFESSIONAL_FEES_LEGAL_KEYWORDS = ["cooley", "legal", "attorney", "law firm", "counsel"]
PROFESSIONAL_FEES_MKT_KEYWORDS = ["advertis", "marketing", "promotion", "promo", "facebook ads", "google ads", "linkedin ads", "adwords", "sponsored post"]
PROFESSIONAL_FEES_SERVICES_KEYWORDS = ["consulting", "consultant", "contractor", "upwork"]

# ============================================================
# CORE 1023 CLASSIFIER
# Returns: (1023_cat_label, needs_review, potential_sponsorship, suggested_common_label)
# ============================================================
def classify_row(row: pd.Series) -> tuple[str, bool, bool, str]:
    desc = str(row.get("Description", "")).lower()
    amount = coerce_amount(row.get("Amount", 0))

    # Ignore balance lines
    if "balance" in desc and not any(kw in desc for kw in ["deposit", "withdrawal", "paid from", "pos debit", "ach"]):
        return "IGNORE", False, False, ""

    # Ignore internal transfer between accounts
    if "transfer" in desc and "savings" in desc:
        return "IGNORE", False, False, ""

    # Revenue
    if "affinipay" in desc and amount > 0:
        return CATEGORY_LABELS["2"], False, False, ""

    if "stripe transfer" in desc and amount > 0:
        if abs(amount) < 9:
            return CATEGORY_LABELS["9"], False, False, "Journal subscriptions"
        return CATEGORY_LABELS["2"], False, False, ""

    if any(x in desc for x in ["sponsorship", "sponsor", "corp sponsor", "donation", "donor"]) and amount > 0:
        return CATEGORY_LABELS["1"], True, True, ""

    if "interest" in desc and amount > 0:
        return CATEGORY_LABELS["3"], False, False, "Interest on Savings"

    # Expenses – Category 22 (Professional fees with sublabels)
    if any(k in desc for k in PROFESSIONAL_FEES_IT_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_IT
    if any(k in desc for k in PROFESSIONAL_FEES_LEGAL_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_LEGAL
    if any(k in desc for k in PROFESSIONAL_FEES_ACCT_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_ACCT
    if any(k in desc for k in PROFESSIONAL_FEES_MKT_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_MKT
    if any(k in desc for k in PROFESSIONAL_FEES_SERVICES_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_SERV

    # Grants paid out
    if any(x in desc for x in ["awards recognition", "maxter group"]):
        return CATEGORY_LABELS["15"], False, False, ""

    # Member/chapter events
    if any(x in desc for x in ["chapter event", "chapter dinner", "chapter lunch", "chapter meeting", "paypal *sam", "paypal sam"]):
        return CATEGORY_LABELS["16"], True, False, ""

    # Bank fees
    if any(x in desc for x in ["bkcrd fees", "merchant fee", "processing fee"]):
        return CATEGORY_LABELS["23"], False, False, "Bank fees"

    # Interest expense
    if "interest" in desc and amount < 0:
        return CATEGORY_LABELS["19"], False, False, ""

    # Fallbacks
    if amount > 0:
        if amount >= LARGE_SPONSOR_THRESHOLD:
            return CATEGORY_LABELS["1"], True, True, ""
        return CATEGORY_LABELS["7"], True, False, ""

    return CATEGORY_LABELS["23"], True, False, ""


# ============================================================
# FORM 990 FUNCTIONAL CATEGORY AUTO-INFERENCE
# Returns: functional category or "" for manual review
# ============================================================
def infer_990_functional_category(
    cat_1023: str,
    label_common: str,
    label_990: str,
    expense_line_990: str,
    amt: float
) -> str:
    """
    Infer Form 990 Part IX functional expense category.
    Returns: "Program", "M&G", "Fundraising", or "" (needs manual review)
    Only applies to expenses (amt < 0). Revenue returns "".
    """
    if amt >= 0:
        return ""  # Not an expense, N/A

    code = str(cat_1023).split(" ", 1)[0] if cat_1023 else ""
    label_common = (label_common or "").strip()
    label_990 = (label_990 or "").strip()
    expense_line_990 = (expense_line_990 or "").strip()

    # ----------------------------------------------------------
    # FUNDRAISING - Clear cases
    # ----------------------------------------------------------
    # 1023 Category 14 = Fundraising expenses
    if code == "14":
        return "Fundraising"

    # Fundraising Event labels
    if "Fundraising Event" in label_common or "Fundraising Event" in label_990:
        return "Fundraising"

    # 990 Expense Line 11e = Professional fundraising services
    if "11e" in expense_line_990:
        return "Fundraising"

    # ----------------------------------------------------------
    # PROGRAM - Clear cases
    # ----------------------------------------------------------
    # 1023 Category 15 = Grants/scholarships paid out (NDU, AFIT, etc.)
    if code == "15":
        return "Program"

    # 1023 Category 16 = Member disbursements/events
    if code == "16":
        return "Program"

    # Member networking and chapter events
    if any(x in label_common.lower() for x in ["member networking", "chapter event"]):
        return "Program"
    if any(x in label_990.lower() for x in ["member networking", "chapter event"]):
        return "Program"

    # Journal-related expenses
    if any(x in label_common.lower() for x in ["journal", "faoa journal"]):
        return "Program"
    if any(x in label_990.lower() for x in ["journal", "faoa journal"]):
        return "Program"

    # FAO Bridge Program
    if "fao bridge" in label_common.lower() or "fao bridge" in label_990.lower():
        return "Program"

    # Grant/scholarship/PME Awards labels
    if any(x in label_common.lower() for x in ["grant", "scholarship", "pme award"]):
        return "Program"
    if any(x in label_990.lower() for x in ["grant", "scholarship", "pme award"]):
        return "Program"

    # Member networking events (chapter events, socials, etc.)
    if any(x in label_common.lower() for x in ["member networking", "chapter event", "networking event"]):
        return "Program"
    if any(x in label_990.lower() for x in ["member networking", "chapter event", "networking event"]):
        return "Program"

    # 990 Expense Lines 1-4 = Grants and member benefits
    if any(expense_line_990.startswith(f"{n} -") for n in ["1", "2", "3", "4"]):
        return "Program"

    # ----------------------------------------------------------
    # M&G (Management & General) - Clear cases
    # ----------------------------------------------------------
    # Professional Fees: Accounting, Legal, IT
    if label_common in [PF_ACCT, PF_LEGAL, PF_IT]:
        return "M&G"
    if label_990 in [PF_ACCT, PF_LEGAL, PF_IT]:
        return "M&G"

    # 990 Expense Lines for accounting/legal/IT
    if any(x in expense_line_990 for x in ["11b", "11c", "14 -"]):
        return "M&G"

    # Bank fees
    if "bank fee" in label_common.lower() or "bank fee" in label_990.lower():
        return "M&G"

    # 1023 Category 19 = Interest expense
    if code == "19":
        return "M&G"

    # Insurance
    if "23 - Insurance" in expense_line_990:
        return "M&G"

    # ----------------------------------------------------------
    # AMBIGUOUS - Needs manual review (return blank)
    # BUT FIRST: Check for specific travel/meeting context clues
    # ----------------------------------------------------------
    
    # Board travel / Board governance = M&G
    if any(x in label_common.lower() for x in ["board travel", "executive conclave", "board meeting", "board governance"]):
        return "M&G"
    if any(x in label_990.lower() for x in ["board travel", "executive conclave", "board meeting", "board governance"]):
        return "M&G"
    
    # Member outreach travel = Program
    if any(x in label_common.lower() for x in ["member outreach", "outreach travel", "recruitment"]):
        return "Program"
    if any(x in label_990.lower() for x in ["member outreach", "outreach travel", "recruitment"]):
        return "Program"
    
    # Generic Travel (no context clues) - default to M&G
    if label_common == "Travel" or label_990 == "Travel":
        return "M&G"
    if "17 - Travel" in expense_line_990:
        return "M&G"

    # Conference/Meeting - default to M&G (board/admin meetings more common than program)
    if label_common == "Conference/Meeting" or label_990 == "Conference/Meeting":
        return "M&G"
    if "19 - Conferences" in expense_line_990:
        return "M&G"

    # Marketing/Advertising - default to M&G (conservative choice)
    if label_common == PF_MKT or label_990 == PF_MKT:
        return "M&G"
    if "12 - Advertising" in expense_line_990:
        return "M&G"

    # Professional Fees (Services) - default to M&G (typically admin/contractor work)
    if label_common == PF_SERV or label_990 == PF_SERV:
        return "M&G"

    # Misc operating / Other expenses - default to M&G
    if "misc" in label_common.lower() or "other" in label_common.lower():
        return "M&G"

    # 1023 Category 23 = Other expenses (catchall) - needs review unless we have a clear label
    if code == "23":
        # Check if we have any clear signal from labels
        # If label is blank or generic, needs review
        if label_common == "" and label_990 == "":
            return "M&G"  # Default fallback for unlabeled expenses
        # Postage/Supplies typically M&G
        if any(x in label_common.lower() for x in ["postage", "supplies", "office"]):
            return "M&G"
        if any(x in label_990.lower() for x in ["postage", "supplies", "office"]):
            return "M&G"
        # Default to M&G for remaining Category 23 items
        return "M&G"

    # ----------------------------------------------------------
    # FINAL FALLBACK: Ensure every expense gets a category
    # ----------------------------------------------------------
    # Program indicators (social events, awards, scholarships, networking, FAO Bridge, job fairs)
    program_keywords = ["social", "award", "scholarship", "networking", "chapter", "member", "event", "dinner", "reception", "fao bridge", "bridge program", "job fair", "career fair"]
    if any(x in label_common.lower() for x in program_keywords):
        return "Program"
    if any(x in label_990.lower() for x in program_keywords):
        return "Program"
    
    # Default fallback: M&G (most conservative for ambiguous expenses)
    return "M&G"


# ============================================================
# FILE UPLOAD
# ============================================================
uploaded_file = st.file_uploader("Upload a bank statement (CSV or Excel)", type=["csv", "xlsx"])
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

if "Amount" in df.columns:
    df["Amount"] = df["Amount"].apply(coerce_amount)

if "Description" in df.columns:
    df = df.dropna(subset=["Description"])
    df = df[~df["Description"].astype(str).str.contains("balance", case=False, na=False)]

st.subheader("Raw data preview")
st.dataframe(df.head())

# Required columns
required_cols = ["Description", "Amount"]
missing = [c for c in required_cols if c not in df.columns]
if missing:
    st.error(f"Missing required columns: {missing}. Ensure your file has 'Description' and 'Amount'.")
    st.stop()

if "Date" not in df.columns:
    df["Date"] = ""

# ============================================================
# Ensure columns exist (COMMON + 1023 + 990)
# ============================================================
ensure_cols = [
    # Common
    "Itemization Preset",
    "Itemization Label (Common)",
    "Sponsor Name",
    "Member/Event Label",
    "Event Location",
    "Event Purpose",
    "Needs Further Investigation",
    "Potential Sponsorship",
    # 1023
    "IRS Category (1023)",
    "Itemization Label (1023)",
    # 990
    "Form 990 Revenue Line",
    "Form 990 Expense Line",
    "Form 990 Functional Category",
    "Itemization Label (990)",
]
for c in ensure_cols:
    if c not in df.columns:
        if c in ["Needs Further Investigation", "Potential Sponsorship"]:
            df[c] = False
        else:
            df[c] = ""

df["Month"] = month_number
df["Year"] = int(year)

# Stable Row ID for multi-editor sync
df["_RowID"] = df.index.astype(str)
df = df.set_index("_RowID", drop=False)

# ============================================================
# APPLY 1023 CLASSIFICATION
# ============================================================
result = df.apply(classify_row, axis=1, result_type="expand")
result.columns = ["_cat_1023", "_needs_review", "_potential_sponsor", "_item_suggestion"]

df["IRS Category (1023)"] = result["_cat_1023"]
df["Potential Sponsorship"] = result["_potential_sponsor"]

# Drop ignored
df = df[df["IRS Category (1023)"] != "IGNORE"].copy()
result = result.loc[df.index]

# Suggestion -> common label if blank
blank_common = (df["Itemization Label (Common)"] == "") & (result["_item_suggestion"] != "")
df.loc[blank_common, "Itemization Label (Common)"] = result.loc[blank_common, "_item_suggestion"]

# Stripe journal under $9: force Cat 9 + label
amount_series = pd.to_numeric(df["Amount"], errors="coerce").fillna(0.0)
journal_mask = (
    df["Description"].astype(str).str.lower().str.contains("stripe transfer", na=False)
    & (amount_series > 0)
    & (amount_series.abs() < 9)
)
df.loc[journal_mask, "IRS Category (1023)"] = CATEGORY_LABELS["9"]
df.loc[journal_mask & (df["Itemization Label (Common)"] == ""), "Itemization Label (Common)"] = "Journal subscriptions"

# Preset -> common label if common blank
preset_to_common = (df["Itemization Preset"] != "") & (df["Itemization Label (Common)"] == "")
df.loc[preset_to_common, "Itemization Label (Common)"] = df.loc[preset_to_common, "Itemization Preset"]

# Copy common -> 1023/990 labels if blank
df.loc[df["Itemization Label (1023)"] == "", "Itemization Label (1023)"] = df["Itemization Label (Common)"]
df.loc[df["Itemization Label (990)"] == "", "Itemization Label (990)"] = df["Itemization Label (Common)"]

# ============================================================
# 990 AUTO-INFERENCE (conservative; treasurer can override)
# ============================================================
def infer_990_revenue_line(cat_1023: str, amt: float) -> str:
    code = str(cat_1023).split(" ", 1)[0] if cat_1023 else ""
    if amt <= 0:
        return ""
    if code == "2":
        return "1b - Membership dues"
    if code == "3":
        return "3 - Investment income (dividends, interest, and other similar amounts)"
    if code == "1":
        return "1f - All other contributions, gifts, grants, and similar amounts"
    if code == "9":
        return "2 - Program service revenue"
    if code == "7":
        return "11 - All other revenue"
    return ""

def infer_990_expense_line(cat_1023: str, label_990: str, amt: float) -> str:
    if amt >= 0:
        return ""
    code = str(cat_1023).split(" ", 1)[0] if cat_1023 else ""
    label_990 = (label_990 or "").strip()

    # Professional fees breakdown
    if code == "22":
        if label_990 == PF_LEGAL:
            return FORM990_EXPENSE_OPTIONS["11b"]
        if label_990 == PF_ACCT:
            return FORM990_EXPENSE_OPTIONS["11c"]
        if label_990 == PF_MKT:
            return FORM990_EXPENSE_OPTIONS["12"]
        if label_990 == PF_IT:
            return FORM990_EXPENSE_OPTIONS["14"]
        return FORM990_EXPENSE_OPTIONS["11g"]

    # Interest expense
    if code == "19":
        return FORM990_EXPENSE_OPTIONS["20"]

    # Member benefits / events often align to meetings
    if code == "16":
        return FORM990_EXPENSE_OPTIONS["19"]

    # Label-driven
    if label_990 == "Travel":
        return FORM990_EXPENSE_OPTIONS["17"]
    if label_990 == "Conference/Meeting":
        return FORM990_EXPENSE_OPTIONS["19"]

    # Fundraising expenses -> Other expenses (functional fundraising is handled at year-end)
    if code == "14":
        return FORM990_EXPENSE_OPTIONS["24"]

    # Default other
    if code == "23":
        return FORM990_EXPENSE_OPTIONS["24"]

    return ""

# Auto-fill 990 lines if blank
df.loc[df["Form 990 Revenue Line"] == "", "Form 990 Revenue Line"] = [
    infer_990_revenue_line(c, a) for c, a in zip(df["IRS Category (1023)"], df["Amount"])
]
df.loc[df["Form 990 Expense Line"] == "", "Form 990 Expense Line"] = [
    infer_990_expense_line(c, l, a) for c, l, a in zip(df["IRS Category (1023)"], df["Itemization Label (990)"], df["Amount"])
]

# Auto-fill Form 990 Functional Category if blank
df.loc[df["Form 990 Functional Category"] == "", "Form 990 Functional Category"] = [
    infer_990_functional_category(c, lc, l990, exp, a)
    for c, lc, l990, exp, a in zip(
        df["IRS Category (1023)"],
        df["Itemization Label (Common)"],
        df["Itemization Label (990)"],
        df["Form 990 Expense Line"],
        df["Amount"]
    )
]

st.subheader("Categorized transactions (initial pass)")
st.dataframe(df.head(50))

# ============================================================
# MANUAL REVIEW FLAGS
# ============================================================
df["_Needs Review"] = result["_needs_review"].copy()
df["_Needs Review"] = df["_Needs Review"] | df["IRS Category (1023)"].str.startswith(("7 ", "9 ", "14 ", "15 ", "16 ", "23 "))
df.loc[journal_mask, "_Needs Review"] = False

# Also flag expenses with blank functional category for 990 review
expense_mask = df["Amount"] < 0
blank_functional = (df["Form 990 Functional Category"] == "") & expense_mask
df["_Needs 990 Functional Review"] = blank_functional

review_df = df[df["_Needs Review"]].copy()
review_990_functional_df = df[df["_Needs 990 Functional Review"]].copy()

# ============================================================
# MANUAL RECONCILIATION UI (3 blocks)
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

if not review_df.empty:
    st.subheader("Manual Reconciliation")

    st.markdown("""
This section is designed so manual items are reconciled in a standardized way that supports **both**:
- **IRS Form 1023 / 990-EZ** (FAOA category system), and
- **IRS Form 990** (year-end tax lines).

**Fill out the sections below in order (1 → 2 → 3).** Most items only need Section 1 completed; Sections 2 and 3 are for corrections or edge cases.
""")

    # ---------------------------
    # HOW TO EDIT (global)
    # ---------------------------
    with st.expander("📖 HOW TO USE THIS TOOL (click to expand)", expanded=False):
        st.markdown("""
### Basic Editing
- **Click once** in any cell to edit it
- **Dropdown columns** will show a list of options when clicked
- **Free text columns** allow you to type anything
- Changes are applied immediately — no save button needed

### Column Priority
1. **Itemization Preset** — Use this first if a standard label fits your transaction
2. **Itemization Label (Common)** — Use this for custom descriptions (free text)
3. The Common label automatically copies to both 1023 and 990 labels unless you override them

### When to Use Each Section
| Section | When to Use |
|---------|-------------|
| **1) COMMON** | Always — this is where you label and describe the transaction |
| **2) 1023/990-EZ** | Only if the auto-assigned IRS Category is wrong |
| **3) Form 990** | Only if the Revenue/Expense Line or Functional Category is wrong or missing |

### Key Fields Explained
- **Itemization Preset**: Pre-defined labels that satisfy IRS requirements (recommended)
- **Itemization Label (Common)**: Free text for custom descriptions — use IRS-friendly language
- **Sponsor Name**: Required for donations/sponsorships over $250 (donor acknowledgment)
- **Functional Category**: For Form 990 Part IX — Program, M&G (admin), or Fundraising
- **Needs Further Investigation**: Check this if you can't determine what the expense was for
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
| **IRS Category (1023)** | `16 - Disbursements to/for members` |
| **Form 990 Functional Category** | `M&G` |

---

### 🎺 GALA EXPENSES (band, venue, catering, etc.)

| Field | What to Enter |
|-------|---------------|
| **Itemization Preset** | Select appropriate `Fundraising Event – Gala (...)` option |
| **IRS Category (1023)** | `14 - Fundraising expenses` |
| **Form 990 Functional Category** | `Fundraising` |

---

### 🏆 PME AWARDS

| Field | What to Enter |
|-------|---------------|
| **Itemization Label (Common)** | `PME Awards` |
| **IRS Category (1023)** | `15 - Contributions, gifts, grants paid out` |
| **Form 990 Expense Line** | `2 - Grants and other assistance to domestic individuals` |
| **Form 990 Functional Category** | `Program` |

---

### 🎤 MEMBER OUTREACH TRAVEL (representing FAOA at FAO events)

| Field | What to Enter |
|-------|---------------|
| **Itemization Label (Common)** | `Member outreach – FAO Symposium` |
| **Member/Event Label** | `FAO Symposium` |
| **Event Purpose** | `Member recruitment and association outreach` |
| **IRS Category (1023)** | `16 - Disbursements to/for members` |
| **Form 990 Functional Category** | `Program` |

---

### 💰 SPONSORSHIP/DONATION INCOME

| Field | What to Enter |
|-------|---------------|
| **Sponsor Name** | Actual sponsor name (REQUIRED for $250+) |
| **Itemization Label (Common)** | `Corporate sponsorship – Gala` or `Individual donation` |
| **IRS Category (1023)** | `1 - Gifts, grants, contributions received` |
""")

    with st.expander("⚠️ FUNCTIONAL CATEGORY QUICK GUIDE (click to expand)", expanded=False):
        st.markdown("""
### Form 990 Part IX — Every expense needs one of these:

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

    # 1) COMMON
    section_header("1) COMMON (applies to BOTH 1023 and 990) — fill this first", "#e8f0fe")
    st.markdown("""
**Start here for every flagged transaction.** Enter a clear, IRS-appropriate description.

| Column | When to Use | Example |
|--------|-------------|---------|
| **Itemization Preset** | Standard expense types (recommended) | Select `Travel` from dropdown |
| **Itemization Label (Common)** | Custom descriptions (free text) | `Board travel – Executive Conclave` |
| **Sponsor Name** | Donations/sponsorships ≥$250 | `Booz Allen Hamilton` |
| **Member/Event Label** | Any member event | `Executive Board Conclave` |
| **Event Location** | Where event occurred | `Arlington, VA` |
| **Event Purpose** | Brief purpose statement | `Annual board governance meeting` |

💡 **Tip**: Open the "COMMON FAOA SCENARIOS" expander above for copy-paste examples.
""")

    common_cols = [
        "_RowID", "Date", "Description", "Amount",
        "Itemization Preset", "Itemization Label (Common)",
        "Sponsor Name",
        "Member/Event Label", "Event Location", "Event Purpose",
        "Potential Sponsorship",
        "Needs Further Investigation",
    ]
    common_view = review_df[[c for c in common_cols if c in review_df.columns]].copy()

    edited_common = st.data_editor(
        common_view,
        column_config={
            "Itemization Preset": st.column_config.SelectboxColumn(
                "Itemization Preset (recommended)",
                options=ITEMIZATION_PRESETS,
                help="Select a standard label. If Itemization Label (Common) is blank, the preset will auto-fill it.",
            ),
            "Itemization Label (Common)": st.column_config.TextColumn(
                "Itemization Label (Common) (free text allowed)",
                help="If you need a custom label, type it here.",
            ),
            "Potential Sponsorship": st.column_config.CheckboxColumn("Potential Sponsorship", disabled=True),
            "Needs Further Investigation": st.column_config.CheckboxColumn("Needs Further Investigation"),
        },
        use_container_width=True,
        num_rows="fixed",
        key="common_editor",
    )
    df.update(edited_common)

    # Apply preset -> common if needed
    preset_to_common2 = (df["Itemization Preset"] != "") & (df["Itemization Label (Common)"] == "")
    df.loc[preset_to_common2, "Itemization Label (Common)"] = df.loc[preset_to_common2, "Itemization Preset"]

    # Copy common -> 1023/990 labels if blank
    df.loc[df["Itemization Label (1023)"] == "", "Itemization Label (1023)"] = df["Itemization Label (Common)"]
    df.loc[df["Itemization Label (990)"] == "", "Itemization Label (990)"] = df["Itemization Label (Common)"]

    # 2) 1023 / 990-EZ
    section_header("2) IRS FORM 1023 / 990-EZ (FAOA category system)", "#e6f4ea")
    st.markdown("""
**Only edit this section if the auto-assigned IRS Category is wrong.**

The system auto-classifies based on transaction description. Common corrections needed:

| If you see... | But it should be... | Change to |
|---------------|---------------------|-----------|
| `7 - Other revenue` | A sponsorship/donation | `1 - Gifts, grants, contributions received` |
| `23 - Other expenses` | Board/member travel | `16 - Disbursements to/for members` |
| `23 - Other expenses` | A grant or award | `15 - Contributions, gifts, grants paid out` |
| `22 - Professional fees` | Gala vendor payment | `14 - Fundraising expenses` |

💡 **Most transactions don't need changes here** — the auto-classification handles standard cases.
""")

    cat_options = list(CATEGORY_LABELS.values())
    f1023_cols = ["_RowID", "Date", "Description", "Amount", "IRS Category (1023)", "Itemization Label (1023)"]
    f1023_view = df.loc[review_df.index, [c for c in f1023_cols if c in df.columns]].copy()

    edited_1023 = st.data_editor(
        f1023_view,
        column_config={
            "IRS Category (1023)": st.column_config.SelectboxColumn(
                "IRS Category (1023)",
                options=cat_options,
                help="Monthly category used for 1023/990-EZ reporting.",
            ),
            "Itemization Label (1023)": st.column_config.TextColumn(
                "Itemization Label (1023)",
                help="Defaults from common label. Change only if needed.",
            ),
        },
        use_container_width=True,
        num_rows="fixed",
        key="f1023_editor",
    )
    df.update(edited_1023)

    # 3) FORM 990
    section_header("3) IRS FORM 990 (year-end tax line tagging)", "#fff4e5")
    st.markdown("""
**Only edit this section if the auto-assigned 990 lines or Functional Category are wrong or missing.**

### Revenue Lines (for deposits/income)
Most common for FAOA:
- `1b - Membership dues` — AffinityPay/Stripe membership payments
- `1f - All other contributions...` — Sponsorships, donations
- `2 - Program service revenue` — Journal sales, Bridge program fees
- `3 - Investment income...` — Bank interest

### Expense Lines (for withdrawals)
Most common for FAOA:
- `17 - Travel` — Airfare, hotels, per diem
- `19 - Conferences, conventions, and meetings` — Event venues, catering
- `2 - Grants to domestic individuals` — Scholarships, PME awards
- `24 - Other expenses` — Misc (Gala costs often go here)

### Functional Category (IMPORTANT for Part IX)
**Every expense needs one of these three** (leave blank for revenue — it doesn't apply):

| Category | Use For | FAOA Examples |
|----------|---------|---------------|
| **Program** | Mission-related | Scholarships, PME awards, Journal, chapters, member outreach |
| **M&G** | Admin/overhead | Board governance travel, accounting, legal, IT, bank fees |
| **Fundraising** | Raising money | Gala expenses, 5K race costs, donor cultivation |

⚠️ **Blank Functional Category on an expense = needs your input.** See the "FUNCTIONAL CATEGORY DECISION GUIDE" expander above.
""")

    f990_cols = ["_RowID", "Date", "Description", "Amount", "Form 990 Revenue Line", "Form 990 Expense Line", "Form 990 Functional Category", "Itemization Label (990)"]
    f990_view = df.loc[review_df.index, [c for c in f990_cols if c in df.columns]].copy()

    edited_990 = st.data_editor(
        f990_view,
        column_config={
            "Form 990 Revenue Line": st.column_config.SelectboxColumn(
                "Form 990 Revenue Line",
                options=FORM990_REVENUE_OPTIONS,
                help="Year-end revenue line tag. Leave blank if not applicable.",
            ),
            "Form 990 Expense Line": st.column_config.SelectboxColumn(
                "Form 990 Expense Line",
                options=[""] + FORM990_EXPENSE_LIST,
                help="Year-end expense line tag. Auto-filled when safe; override if wrong.",
            ),
            "Form 990 Functional Category": st.column_config.SelectboxColumn(
                "Form 990 Functional Category",
                options=FORM990_FUNCTIONAL_CATEGORIES,
                help="Part IX functional category: Program, M&G, or Fundraising.",
            ),
            "Itemization Label (990)": st.column_config.TextColumn(
                "Itemization Label (990)",
                help="Defaults from common label. Change only if needed.",
            ),
        },
        use_container_width=True,
        num_rows="fixed",
        key="f990_editor",
    )
    df.update(edited_990)

    # Re-infer functional category for any still-blank expenses after manual label edits
    expense_mask_review = df["Amount"] < 0
    still_blank_review = (df["Form 990 Functional Category"] == "") & expense_mask_review
    if still_blank_review.any():
        df.loc[still_blank_review, "Form 990 Functional Category"] = [
            infer_990_functional_category(c, lc, l990, exp, a)
            for c, lc, l990, exp, a in zip(
                df.loc[still_blank_review, "IRS Category (1023)"],
                df.loc[still_blank_review, "Itemization Label (Common)"],
                df.loc[still_blank_review, "Itemization Label (990)"],
                df.loc[still_blank_review, "Form 990 Expense Line"],
                df.loc[still_blank_review, "Amount"]
            )
        ]

# ============================================================
# SEPARATE 990 FUNCTIONAL CATEGORY REVIEW (for items not in main review)
# ============================================================
# Find EXPENSES that need functional category but weren't in the main review
# (Revenue doesn't need functional category - only expenses do)
needs_functional_only = df["_Needs 990 Functional Review"] & ~df["_Needs Review"]
functional_only_df = df[needs_functional_only & (df["Amount"] < 0)].copy()

if not functional_only_df.empty:
    st.subheader("Form 990 Functional Category Review")
    st.markdown("""
These expenses were **auto-categorized** for 1023/990-EZ but need a **Functional Category** for Form 990 Part IX.

### Quick Reference:
| Category | When to Use | Common FAOA Examples |
|----------|-------------|---------------------|
| **Program** | Directly serves members or FAO mission | Journal, scholarships, chapter events, member outreach travel |
| **M&G** | Administrative/overhead | Board governance, accounting, legal, IT, bank fees |
| **Fundraising** | Raising donations | Gala, 5K race, donor thank-you gifts |

### Decision Help:
- **Travel**: Was it for board governance (M&G) or member outreach (Program)?
- **Conference/Meeting**: Board meeting (M&G) or member event (Program)?
- **Marketing**: Membership promotion (Program) or donor solicitation (Fundraising)?

💡 If unsure, consider: *"Does this directly benefit members or advance the FAO profession?"* → If yes, it's likely **Program**.
""")

    func_cols = ["_RowID", "Date", "Description", "Amount", "Itemization Label (Common)", "Form 990 Expense Line", "Form 990 Functional Category"]
    func_view = functional_only_df[[c for c in func_cols if c in functional_only_df.columns]].copy()

    edited_func = st.data_editor(
        func_view,
        column_config={
            "Form 990 Functional Category": st.column_config.SelectboxColumn(
                "Form 990 Functional Category",
                options=FORM990_FUNCTIONAL_CATEGORIES,
                help="Part IX functional category: Program, M&G, or Fundraising.",
            ),
        },
        use_container_width=True,
        num_rows="fixed",
        key="func_only_editor",
    )
    df.update(edited_func)

# ============================================================
# RE-INFER FUNCTIONAL CATEGORY FOR ANY STILL-BLANK EXPENSES
# (catches cases where treasurer updated labels but not functional category)
# ============================================================
expense_mask = df["Amount"] < 0
still_blank = (df["Form 990 Functional Category"] == "") & expense_mask
if still_blank.any():
    df.loc[still_blank, "Form 990 Functional Category"] = [
        infer_990_functional_category(c, lc, l990, exp, a)
        for c, lc, l990, exp, a in zip(
            df.loc[still_blank, "IRS Category (1023)"],
            df.loc[still_blank, "Itemization Label (Common)"],
            df.loc[still_blank, "Itemization Label (990)"],
            df.loc[still_blank, "Form 990 Expense Line"],
            df.loc[still_blank, "Amount"]
        )
    ]

# ============================================================
# FINAL TABLE
# ============================================================
df = df.drop(columns=["_Needs Review", "_Needs 990 Functional Review"], errors="ignore")

st.subheader("Final categorized transactions")
st.dataframe(df.head(50))

# ============================================================
# SUMMARIES
# ============================================================
summary_1023 = (
    df.groupby("IRS Category (1023)")["Amount"]
    .sum()
    .reset_index()
    .sort_values("IRS Category (1023)")
)
summary_1023["Month"] = month_number
summary_1023["Year"] = int(year)

st.subheader("Totals by IRS Category (1023/990-EZ scheme)")
st.dataframe(summary_1023)

# 990 summaries
rev_df = df[df["Amount"] > 0].copy()
rev_990 = (
    rev_df[rev_df["Form 990 Revenue Line"] != ""]
    .groupby("Form 990 Revenue Line")["Amount"]
    .sum()
    .reset_index()
    .sort_values("Form 990 Revenue Line")
)
st.subheader("Form 990 revenue summary (year-end)")
st.dataframe(rev_990)

exp_df = df[df["Amount"] < 0].copy()
exp_df["Amount_Positive"] = exp_df["Amount"].abs()
exp_990 = (
    exp_df[exp_df["Form 990 Expense Line"] != ""]
    .groupby("Form 990 Expense Line")["Amount_Positive"]
    .sum()
    .reset_index()
    .sort_values("Form 990 Expense Line")
)
st.subheader("Form 990 expense summary (year-end)")
st.dataframe(exp_990)

# Form 990 Functional Category summary
func_990 = (
    exp_df[exp_df["Form 990 Functional Category"] != ""]
    .groupby("Form 990 Functional Category")["Amount_Positive"]
    .sum()
    .reset_index()
    .sort_values("Form 990 Functional Category")
)
st.subheader("Form 990 functional expense summary (Part IX)")
st.dataframe(func_990)

# ============================================================
# EXPORTS
# ============================================================
def build_monthly_activity_csv(df: pd.DataFrame) -> bytes:
    out = df.copy()

    out["IRS Category Code (1023)"] = out["IRS Category (1023)"].astype(str).str.split(" ", n=1).str[0]
    out["IRS Category Label (1023)"] = (
        out["IRS Category (1023)"].astype(str).str.split(" ", n=1).str[1].str.lstrip("- ").fillna("")
    )

    cols = [
        "Year", "Month", "Date", "Description", "Amount",
        # Common
        "Itemization Preset",
        "Itemization Label (Common)",
        "Sponsor Name",
        "Member/Event Label",
        "Event Location",
        "Event Purpose",
        "Potential Sponsorship",
        "Needs Further Investigation",
        # 1023
        "IRS Category (1023)",
        "IRS Category Code (1023)",
        "IRS Category Label (1023)",
        "Itemization Label (1023)",
        # 990
        "Form 990 Revenue Line",
        "Form 990 Expense Line",
        "Form 990 Functional Category",
        "Itemization Label (990)",
    ]
    for c in cols:
        if c not in out.columns:
            out[c] = ""
    out = out[cols]
    return out.to_csv(index=False).encode("utf-8")


def build_text_report(
    df: pd.DataFrame,
    summary_1023: pd.DataFrame,
    month_name: str,
    year_val: int,
    rev_990: pd.DataFrame,
    exp_990: pd.DataFrame,
    func_990: pd.DataFrame,
) -> bytes:
    out = io.StringIO()
    out.write(f"{month_name} {year_val} Foreign Area Officer Association Financial Report\n")
    out.write("Foreign Area Officer Association (FAOA)\n")
    out.write("-" * 72 + "\n\n")

    out.write("1023/990-EZ CATEGORY TOTALS (Monthly)\n")
    for _, r in summary_1023.iterrows():
        out.write(f"  {r['IRS Category (1023)']}: {float(r['Amount']):,.2f}\n")
    out.write("\n")

    out.write("FORM 990 REVENUE SUMMARY (Year-end)\n")
    if rev_990.empty:
        out.write("  (No Form 990 revenue lines tagged this period.)\n")
    else:
        for _, r in rev_990.iterrows():
            out.write(f"  {r['Form 990 Revenue Line']}: {float(r['Amount']):,.2f}\n")
    out.write("\n")

    out.write("FORM 990 EXPENSE SUMMARY (Year-end)\n")
    if exp_990.empty:
        out.write("  (No Form 990 expense lines tagged this period.)\n")
    else:
        for _, r in exp_990.iterrows():
            out.write(f"  {r['Form 990 Expense Line']}: {float(r['Amount_Positive']):,.2f}\n")
    out.write("\n")

    out.write("FORM 990 FUNCTIONAL EXPENSE SUMMARY (Part IX)\n")
    if func_990.empty:
        out.write("  (No Form 990 functional categories tagged this period.)\n")
    else:
        for _, r in func_990.iterrows():
            out.write(f"  {r['Form 990 Functional Category']}: {float(r['Amount_Positive']):,.2f}\n")
    out.write("\n")

    out.write("End of report.\n")
    return out.getvalue().encode("utf-8")


monthly_report_csv = build_monthly_activity_csv(df)
text_report = build_text_report(df, summary_1023, month_name, int(year), rev_990, exp_990, func_990)

st.download_button(
    label="Download Monthly Report CSV (includes 1023 + 990 columns)",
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
