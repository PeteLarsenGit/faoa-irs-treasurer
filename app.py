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
3. Add **Form 990 Functional Expense** tagging (Program vs M&G vs Fundraising) for Part IX columns  
4. Produce summaries and allow exports  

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

# ============================================================
# NEW: FORM 990 FUNCTIONAL EXPENSE (Part IX cols B/C/D)
# Allowed values must match exactly.
# ============================================================
FUNC_PROGRAM = "B - Program service"
FUNC_MG = "C - Management and general"
FUNC_FUND = "D - Fundraising"
FORM990_FUNCTIONAL_OPTIONS = ["", FUNC_PROGRAM, FUNC_MG, FUNC_FUND]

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

def get_1023_code(cat_1023: str) -> str:
    if not cat_1023:
        return ""
    s = str(cat_1023).strip()
    if s == "" or s == "IGNORE":
        return ""
    return s.split(" ", 1)[0]

def get_990_exp_code(exp_line: str) -> str:
    if not exp_line:
        return ""
    s = str(exp_line).strip()
    if s == "":
        return ""
    return s.split(" ", 1)[0]  # "11b", "14", etc.

def has_event_fields(row: pd.Series) -> bool:
    return any(
        str(row.get(f, "") or "").strip() != ""
        for f in ["Member/Event Label", "Event Location", "Event Purpose"]
    )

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
    if any(k in desc for k in PROFESSESSIONAL_FEES_ACCT_KEYWORDS := PROFESSIONAL_FEES_ACCT_KEYWORDS):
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
# 990 REVENUE/EXPENSE INFERENCE (existing behavior)
# ============================================================
def infer_990_revenue_line(cat_1023: str, amt: float) -> str:
    code = get_1023_code(cat_1023)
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
    code = get_1023_code(cat_1023)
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

    # Fundraising expenses -> Other expenses (functional fundraising handled separately)
    if code == "14":
        return FORM990_EXPENSE_OPTIONS["24"]

    # Default other
    if code == "23":
        return FORM990_EXPENSE_OPTIONS["24"]

    return ""

# ============================================================
# NEW: 990 FUNCTIONAL EXPENSE INFERENCE (Part IX columns)
# infer_990_functional(row) -> (functional, needs_split, prog_pct, mg_pct, fund_pct)
# ============================================================
def infer_990_functional(row: pd.Series) -> tuple[str, bool, float, float, float]:
    amt = float(row.get("Amount", 0) or 0)
    if amt >= 0:
        return "", False, float("nan"), float("nan"), float("nan")

    cat_1023 = str(row.get("IRS Category (1023)", "") or "")
    code_1023 = get_1023_code(cat_1023)

    preset = str(row.get("Itemization Preset", "") or "")
    common_label = str(row.get("Itemization Label (Common)", "") or "")
    label_990 = str(row.get("Itemization Label (990)", "") or "")
    combined_label = f"{preset} {common_label} {label_990}".lower()

    exp_line = str(row.get("Form 990 Expense Line", "") or "")
    exp_code = get_990_exp_code(exp_line)

    event_present = has_event_fields(row)

    # 1) Fundraising
    if code_1023 == "14" or ("fundraising event" in combined_label):
        return FUNC_FUND, False, 0.0, 0.0, 100.0

    # 2) M&G high confidence: legal/accounting/IT/office/insurance/interest/bank fees (mapped to 24)
    if exp_code in ["11b", "11c", "14", "13", "23", "20"]:
        return FUNC_MG, False, 0.0, 100.0, 0.0
    # bank fees - either explicit label/preset or "24" with bank fee label
    if ("bank fees" in combined_label) or (exp_code == "24" and "bank" in combined_label):
        return FUNC_MG, False, 0.0, 100.0, 0.0

    # 3) Program service: member/event disbursements or event fields
    if code_1023 == "16" or event_present:
        return FUNC_PROGRAM, False, 100.0, 0.0, 0.0

    # 4) Travel / Conference/Meeting with special logic
    if ("travel" in combined_label) or ("conference/meeting" in combined_label) or ("conference" in combined_label):
        # fundraising keywords
        if any(k in combined_label for k in ["gala", "5/10k", "5k", "10k", "sponsor", "fundrais"]):
            return FUNC_FUND, False, 0.0, 0.0, 100.0
        # program if clearly event-related
        if event_present:
            return FUNC_PROGRAM, False, 100.0, 0.0, 0.0
        # otherwise: split suggested
        return FUNC_MG, True, 50.0, 50.0, 0.0

    # 5) Default: M&G. If no 990 expense line, flag further investigation.
    return FUNC_MG, False, 0.0, 100.0, 0.0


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

required_cols = ["Description", "Amount"]
missing = [c for c in required_cols if c not in df.columns]
if missing:
    st.error(f"Missing required columns: {missing}. Ensure your file has 'Description' and 'Amount'.")
    st.stop()

if "Date" not in df.columns:
    df["Date"] = ""

# ============================================================
# Ensure columns exist (COMMON + 1023 + 990 + NEW functional)
# Do not remove or rename any existing columns.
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
    "Itemization Label (990)",
    # NEW functional columns
    "Form 990 Functional Column",
    "Functional Program %",
    "Functional M&G %",
    "Functional Fundraising %",
    "Needs Functional Split",
]
for c in ensure_cols:
    if c not in df.columns:
        if c in ["Needs Further Investigation", "Potential Sponsorship", "Needs Functional Split"]:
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
# 990 AUTO-INFERENCE (keep existing behavior)
# ============================================================
df.loc[df["Form 990 Revenue Line"] == "", "Form 990 Revenue Line"] = [
    infer_990_revenue_line(c, a) for c, a in zip(df["IRS Category (1023)"], df["Amount"])
]
df.loc[df["Form 990 Expense Line"] == "", "Form 990 Expense Line"] = [
    infer_990_expense_line(c, l, a) for c, l, a in zip(df["IRS Category (1023)"], df["Itemization Label (990)"], df["Amount"])
]

# ============================================================
# NEW: 990 FUNCTIONAL DEFAULTS (apply to withdrawals only)
# Behavior:
# - Deposits: leave blanks
# - Withdrawals: infer functional + needs split + pct defaults
# ============================================================
withdraw_mask_all = df["Amount"] < 0

# Ensure numeric percent fields (may be strings from prior exports)
def to_float_or_nan(x):
    if x == "" or pd.isna(x):
        return float("nan")
    try:
        return float(x)
    except Exception:
        return float("nan")

df["Functional Program %"] = df["Functional Program %"].apply(to_float_or_nan)
df["Functional M&G %"] = df["Functional M&G %"].apply(to_float_or_nan)
df["Functional Fundraising %"] = df["Functional Fundraising %"].apply(to_float_or_nan)

# Only fill if blank functional on withdrawals
need_func_fill = withdraw_mask_all & (df["Form 990 Functional Column"].astype(str).str.strip() == "")
if need_func_fill.any():
    inferred = df.loc[need_func_fill].apply(infer_990_functional, axis=1, result_type="expand")
    inferred.columns = ["_func", "_needs_split", "_p_prog", "_p_mg", "_p_fund"]

    df.loc[need_func_fill, "Form 990 Functional Column"] = inferred["_func"].values
    df.loc[need_func_fill, "Needs Functional Split"] = inferred["_needs_split"].fillna(False).astype(bool).values
    df.loc[need_func_fill, "Functional Program %"] = inferred["_p_prog"].values
    df.loc[need_func_fill, "Functional M&G %"] = inferred["_p_mg"].values
    df.loc[need_func_fill, "Functional Fundraising %"] = inferred["_p_fund"].values

# If withdrawals have no 990 expense line, flag further investigation (per requirement)
missing_990_exp = withdraw_mask_all & (df["Form 990 Expense Line"].astype(str).str.strip() == "")
df.loc[missing_990_exp, "Needs Further Investigation"] = True

# If withdrawal and not split, enforce 100% based on functional column
def enforce_non_split_percentages(row: pd.Series) -> pd.Series:
    if float(row.get("Amount", 0) or 0) >= 0:
        # deposits: blank out
        row["Form 990 Functional Column"] = ""
        row["Needs Functional Split"] = False
        row["Functional Program %"] = float("nan")
        row["Functional M&G %"] = float("nan")
        row["Functional Fundraising %"] = float("nan")
        return row

    needs_split = bool(row.get("Needs Functional Split", False))
    if needs_split:
        # leave as-is; validated later
        return row

    func = str(row.get("Form 990 Functional Column", "") or "").strip()
    if func == FUNC_PROGRAM:
        row["Functional Program %"] = 100.0
        row["Functional M&G %"] = 0.0
        row["Functional Fundraising %"] = 0.0
    elif func == FUNC_MG:
        row["Functional Program %"] = 0.0
        row["Functional M&G %"] = 100.0
        row["Functional Fundraising %"] = 0.0
    elif func == FUNC_FUND:
        row["Functional Program %"] = 0.0
        row["Functional M&G %"] = 0.0
        row["Functional Fundraising %"] = 100.0
    else:
        # default to M&G if empty
        row["Form 990 Functional Column"] = FUNC_MG
        row["Functional Program %"] = 0.0
        row["Functional M&G %"] = 100.0
        row["Functional Fundraising %"] = 0.0
    return row

df = df.apply(enforce_non_split_percentages, axis=1)

st.subheader("Categorized transactions (initial pass)")
st.dataframe(df.head(50))

# ============================================================
# MANUAL REVIEW FLAGS (keep existing workflow)
# ============================================================
df["_Needs Review"] = result["_needs_review"].copy()
df["_Needs Review"] = df["_Needs Review"] | df["IRS Category (1023)"].str.startswith(("7 ", "9 ", "14 ", "15 ", "16 ", "23 "))
df.loc[journal_mask, "_Needs Review"] = False

# ============================================================
# FINAL CHANGE NEEDED: force ambiguous functional rows into manual review
# ============================================================
withdraw_mask = df["Amount"] < 0
force_review_needs_split = withdraw_mask & (df["Needs Functional Split"] == True)
force_review_missing_990_exp = withdraw_mask & (df["Form 990 Expense Line"].astype(str).str.strip() == "")
force_review_missing_func = withdraw_mask & (df["Form 990 Functional Column"].astype(str).str.strip() == "")
df["_Needs Review"] = df["_Needs Review"] | force_review_needs_split | force_review_missing_990_exp | force_review_missing_func

review_df = df[df["_Needs Review"]].copy()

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
- **IRS Form 990** (year-end tax lines + functional expense columns B/C/D).

Fill out the sections below **in order**.
""")

    st.markdown("""
**How to edit:**
- Click once in a cell to edit it (dropdowns appear for dropdown columns).
- Prefer **Itemization Preset** for standardized labels.
- If you need a custom label, type into **Itemization Label (Common)** (free text).
- The 990 Revenue/Expense Lines are year-end tax tags. Use them if the auto-fill is missing or clearly wrong.
- The 990 **Functional Column** is for Part IX (Program vs M&G vs Fundraising). Most rows will be auto-filled.
- Use **Needs Further Investigation** when something can’t be tied to a known FAOA activity/purpose.
""")

    st.markdown("## Lines to be Manually Reviewed, Labeled, and Reconciled:")

    # 1) COMMON
    section_header("1) COMMON (applies to BOTH 1023 and 990) — fill this first", "#e8f0fe")
    st.markdown("""
Use this for standardized labeling and context:
- **Itemization Preset** (recommended) OR **Itemization Label (Common)** (free text)
- **Sponsor Name** for sponsorships/donations
- For member/event items: **Member/Event Label**, **Event Location**, **Event Purpose**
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
Use this only if something needs to be corrected for **1023/990-EZ** reporting:
- Confirm **IRS Category (1023)** is correct
- Adjust **Itemization Label (1023)** only if it should differ from the common label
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

    # 3) FORM 990 (split deposits vs withdrawals so functional only appears for withdrawals)
    section_header("3) IRS FORM 990 (year-end tax lines + functional expense columns)", "#fff4e5")

    review_subset = df.loc[review_df.index].copy()
    review_deposits = review_subset[review_subset["Amount"] > 0].copy()
    review_withdrawals = review_subset[review_subset["Amount"] < 0].copy()

    if not review_deposits.empty:
        st.markdown("### 3A) Form 990 – Deposits (Revenue)")
        f990_rev_cols = ["_RowID", "Date", "Description", "Amount", "Form 990 Revenue Line", "Itemization Label (990)"]
        f990_rev_view = df.loc[review_deposits.index, [c for c in f990_rev_cols if c in df.columns]].copy()

        edited_990_rev = st.data_editor(
            f990_rev_view,
            column_config={
                "Form 990 Revenue Line": st.column_config.SelectboxColumn(
                    "Form 990 Revenue Line",
                    options=FORM990_REVENUE_OPTIONS,
                    help="Year-end revenue line tag. Leave blank if not applicable.",
                ),
                "Itemization Label (990)": st.column_config.TextColumn(
                    "Itemization Label (990)",
                    help="Defaults from common label. Change only if needed.",
                ),
            },
            use_container_width=True,
            num_rows="fixed",
            key="f990_rev_editor",
        )
        df.update(edited_990_rev)

    if not review_withdrawals.empty:
        st.markdown("### 3B) Form 990 – Withdrawals (Expenses + Functional Columns B/C/D)")
        f990_exp_cols = [
            "_RowID", "Date", "Description", "Amount",
            "Form 990 Expense Line",
            "Form 990 Functional Column",
            "Needs Functional Split",
            "Functional Program %",
            "Functional M&G %",
            "Functional Fundraising %",
            "Itemization Label (990)",
        ]
        f990_exp_view = df.loc[review_withdrawals.index, [c for c in f990_exp_cols if c in df.columns]].copy()

        edited_990_exp = st.data_editor(
            f990_exp_view,
            column_config={
                "Form 990 Expense Line": st.column_config.SelectboxColumn(
                    "Form 990 Expense Line",
                    options=[""] + FORM990_EXPENSE_LIST,
                    help="Year-end expense line tag. Auto-filled when safe; override if wrong.",
                ),
                "Form 990 Functional Column": st.column_config.SelectboxColumn(
                    "Form 990 Functional Column",
                    options=[FUNC_PROGRAM, FUNC_MG, FUNC_FUND],
                    help="Part IX functional classification (Program vs M&G vs Fundraising).",
                ),
                "Needs Functional Split": st.column_config.CheckboxColumn(
                    "Needs Functional Split",
                    help="Check if the expense must be split across functional columns.",
                ),
                "Functional Program %": st.column_config.NumberColumn(
                    "Functional Program %",
                    help="Only used if Needs Functional Split is checked. Must sum to 100 with the other % fields.",
                    min_value=0.0,
                    max_value=100.0,
                    step=1.0,
                ),
                "Functional M&G %": st.column_config.NumberColumn(
                    "Functional M&G %",
                    help="Only used if Needs Functional Split is checked. Must sum to 100 with the other % fields.",
                    min_value=0.0,
                    max_value=100.0,
                    step=1.0,
                ),
                "Functional Fundraising %": st.column_config.NumberColumn(
                    "Functional Fundraising %",
                    help="Only used if Needs Functional Split is checked. Must sum to 100 with the other % fields.",
                    min_value=0.0,
                    max_value=100.0,
                    step=1.0,
                ),
                "Itemization Label (990)": st.column_config.TextColumn(
                    "Itemization Label (990)",
                    help="Defaults from common label. Change only if needed.",
                ),
            },
            use_container_width=True,
            num_rows="fixed",
            key="f990_exp_editor",
        )
        df.update(edited_990_exp)

# ============================================================
# POST-EDIT ENFORCEMENT + VALIDATION (prevent download if bad split)
# ============================================================
# Re-enforce deposit blanking and non-split 100%s
df = df.apply(enforce_non_split_percentages, axis=1)

# Validate splits sum to 100 for withdrawals where Needs Functional Split is True
split_mask = (df["Amount"] < 0) & (df["Needs Functional Split"] == True)
if split_mask.any():
    # Coerce percent columns to floats; treat blanks as 0 for sum check
    prog = pd.to_numeric(df.loc[split_mask, "Functional Program %"], errors="coerce").fillna(0.0)
    mg = pd.to_numeric(df.loc[split_mask, "Functional M&G %"], errors="coerce").fillna(0.0)
    fund = pd.to_numeric(df.loc[split_mask, "Functional Fundraising %"], errors="coerce").fillna(0.0)
    sums = prog + mg + fund
    bad = (sums.round(6) != 100.0)
    if bad.any():
        bad_rows = df.loc[split_mask].loc[bad, ["Date", "Description", "Amount", "Functional Program %", "Functional M&G %", "Functional Fundraising %"]].copy()
        st.error("Functional split percentages must sum to 100 for every row where Needs Functional Split is checked. Fix the rows below before downloading.")
        st.dataframe(bad_rows)
        BLOCK_DOWNLOADS = True
    else:
        BLOCK_DOWNLOADS = False
else:
    BLOCK_DOWNLOADS = False

# After manual edits, we no longer expose internal review flag
df = df.drop(columns=["_Needs Review"], errors="ignore")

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

# ============================================================
# NEW: Monthly summary table for functional expenses
# group withdrawals by (Expense Line, Functional Column) and show totals (absolute)
# plus totals by functional column (absolute)
# ============================================================
st.subheader("Form 990 functional expense summary (monthly; absolute values)")

exp_func = df[df["Amount"] < 0].copy()
exp_func["AbsAmount"] = exp_func["Amount"].abs()

by_line_func = (
    exp_func.groupby(["Form 990 Expense Line", "Form 990 Functional Column"])["AbsAmount"]
    .sum()
    .reset_index()
    .sort_values(["Form 990 Expense Line", "Form 990 Functional Column"])
)
st.dataframe(by_line_func)

totals_by_func = (
    exp_func.groupby("Form 990 Functional Column")["AbsAmount"]
    .sum()
    .reset_index()
    .sort_values("Form 990 Functional Column")
)
st.dataframe(totals_by_func)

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
        "Itemization Label (990)",
        # NEW functional fields (append only)
        "Form 990 Functional Column",
        "Functional Program %",
        "Functional M&G %",
        "Functional Fundraising %",
        "Needs Functional Split",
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
    totals_by_func: pd.DataFrame,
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

    out.write("FORM 990 FUNCTIONAL EXPENSE TOTALS (Monthly; absolute values)\n")
    if totals_by_func.empty:
        out.write("  (No functional expense totals this period.)\n")
    else:
        for _, r in totals_by_func.iterrows():
            out.write(f"  {r['Form 990 Functional Column']}: {float(r['AbsAmount']):,.2f}\n")
    out.write("\n")

    out.write("End of report.\n")
    return out.getvalue().encode("utf-8")


monthly_report_csv = build_monthly_activity_csv(df)

# Build a text report that includes functional totals
text_report = build_text_report(
    df=df,
    summary_1023=summary_1023,
    month_name=month_name,
    year_val=int(year),
    rev_990=rev_990,
    exp_990=exp_990,
    totals_by_func=totals_by_func.rename(columns={"AbsAmount": "AbsAmount"}) if not totals_by_func.empty else totals_by_func,
)

# ============================================================
# DOWNLOADS (blocked if functional splits invalid)
# ============================================================
if BLOCK_DOWNLOADS:
    st.warning("Downloads are disabled until functional split percentages are corrected.")
    st.stop()

st.download_button(
    label="Download Monthly Report CSV (includes 1023 + 990 + 990 Functional columns)",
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

st.success("Done. Reconcile the flagged lines (including any functional splits), then download the monthly report.")
