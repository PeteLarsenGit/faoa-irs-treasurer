import streamlit as st
import pandas as pd
import io

st.set_page_config(page_title="FAOA 501(c)(3) Treasurer Tool", layout="wide")

st.title("FAOA Bank Statement → IRS Category Classifier")

st.markdown("""
Upload a **CSV or Excel** bank statement and this tool will:

1. Classify each transaction into IRS Form 1023/990-EZ categories  
2. Produce a summary of totals by IRS category  
3. Add Form 990-friendly expense tagging (to simplify year-end taxes)  
4. Let you download the categorized data and the summary as CSV files  

**Assumptions for this tool:**
- Your file has at least two columns:  
  - `Description` – text description of the transaction  
  - `Amount` – deposits positive, withdrawals negative  
- No bank data is stored by this app – everything is processed in memory only.
""")

with st.expander("If your statement is a PDF – how to convert it to CSV with an AI assistant"):
    st.markdown("""
If your bank only gives you a **PDF statement**, do this before using this tool:

1. Open an AI assistant (e.g., ChatGPT) that supports **file upload**.  
2. Upload your **PDF bank statement**.  
3. Use a prompt like this:

> **Sample prompt:**  
> *“You are a data assistant. I will upload a PDF bank statement.  
> Extract all **transaction rows** and convert them into a **CSV table** with the exact headers:  
> `Date,Description,Amount`.  
> - One row per transaction.  
> - `Amount` must be numeric (no `$` or commas).  
> - Deposits should be **positive** numbers, withdrawals or debits should be **negative** numbers.  
> - Do **not** include beginning/ending balances, running balance columns, account numbers, page headers, or footers.  
> Return only raw CSV text, with the first line as the header row, no extra commentary or markdown.”*

4. Copy the CSV text the AI gives you into a `.csv` file, or download it if the AI offers a file.  
5. Upload that CSV file into this FAOA tool.
""")

# -----------------------------
# SIMPLE PASSWORD GATE (optional)
# -----------------------------
APP_PASSWORD = st.secrets.get("APP_PASSWORD", "")
if APP_PASSWORD:
    pwd = st.text_input("Enter FAOA treasurer password", type="password")
    if pwd != APP_PASSWORD:
        st.stop()

# -----------------------------
# MONTH / YEAR INPUTS
# -----------------------------
st.markdown("### Report period")

MONTHS = [
    ("January", 1), ("February", 2), ("March", 3), ("April", 4),
    ("May", 5), ("June", 6), ("July", 7), ("August", 8),
    ("September", 9), ("October", 10), ("November", 11), ("December", 12),
]

month_name = st.selectbox(
    "Report month",
    options=[m[0] for m in MONTHS],
    index=0,
    help="Select the month this bank statement covers (use the month the statement ENDS in).",
)
month_number = dict(MONTHS)[month_name]

year = st.number_input(
    "Report year",
    min_value=2000,
    max_value=2100,
    value=2026,
    step=1,
    help="Enter the calendar year for this statement (e.g., 2026).",
)

# -----------------------------
# IRS CATEGORY LABELS
# -----------------------------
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

REVENUE_CODES = {"1", "2", "3", "4", "6", "7", "9"}
EXPENSE_CODES = {"14", "15", "16", "18", "19", "22", "23"}

LARGE_SPONSOR_THRESHOLD = 500.0

# -----------------------------
# PROFESSIONAL FEES SUBCATEGORIES (Itemization Labels)
# -----------------------------
PF_IT   = "Professional Fees (IT Services)"
PF_ACCT = "Professional Fees (Accounting Fees)"
PF_LEGAL= "Professional Fees (Legal Fees)"
PF_MKT  = "Professional Fees (Marketing/Advertising)"
PF_SERV = "Professional Fees (Services)"

# -----------------------------
# PRESET LABELS (DROPDOWN) + FREE TEXT
# -----------------------------
ITEMIZATION_PRESETS = [
    "",  # blank allowed
    # Core revenue labels
    "Interest on Savings",
    "Journal ads",
    "Misc reimbursements",
    "Other revenue",
    "FAOA Journal Sales",
    "FAO Bridge Program Fees",
    "Program revenue – other",
    # Professional fees buckets
    PF_IT,
    PF_ACCT,
    PF_LEGAL,
    PF_MKT,
    PF_SERV,
    # Travel labels
    "Travel – airfare",
    "Travel – lodging",
    "Travel – ground transport",
    "Travel – per diem",
    "Travel – other",
    # Conference/Meeting labels
    "Conference/Meeting – registration",
    "Conference/Meeting – venue/space",
    "Conference/Meeting – other",
    # Fundraising labels (Gala)
    "Fundraising Event – Gala (venue)",
    "Fundraising Event – Gala (catering)",
    "Fundraising Event – Gala (speaker fees)",
    "Fundraising Event – Gala (entertainment)",
    "Fundraising Event – Gala (centerpieces/decor)",
    "Fundraising Event – Gala (marketing)",
    "Fundraising Event – Gala (other)",
    # Fundraising labels (5/10K)
    "Fundraising Event – 5/10K (permits)",
    "Fundraising Event – 5/10K (shirts/medals)",
    "Fundraising Event – 5/10K (timing services)",
    "Fundraising Event – 5/10K (marketing)",
    "Fundraising Event – 5/10K (other)",
    # Other expense labels
    "Bank fees",
    "Postage",
    "Supplies",
    "Misc operating expense",
    # Grants examples
    "Grant – NDU",
    "Scholarship – AFIT",
    "Grant/assistance – other",
]

ITEMIZATION_HELP_TEXT = """
Use the Itemization Preset dropdown for standardized labels (recommended), OR type a custom label in Itemization Label.
If you choose a preset and Itemization Label is blank, the tool will auto-fill Itemization Label for you.

TRAVEL (Form 990 Line 17):
- Travel – airfare
- Travel – lodging
- Travel – ground transport
- Travel – per diem
- Travel – other

CONFERENCES / MEETINGS (Form 990 Line 19 for event costs; NOT travel):
- Conference/Meeting – registration
- Conference/Meeting – venue/space
- Conference/Meeting – other

FUNDRAISING EVENTS (use Category 14 and these labels):
GALA:
- Fundraising Event – Gala (speaker fees)
- Fundraising Event – Gala (centerpieces/decor)
- Fundraising Event – Gala (entertainment)
(plus venue/catering/marketing/other)

5/10K:
- Fundraising Event – 5/10K (permits)
- Fundraising Event – 5/10K (shirts/medals)
- Fundraising Event – 5/10K (timing services)
(plus marketing/other)

PROFESSIONAL FEES (Category 22 buckets):
- Professional Fees (IT Services)  -> Form 990 Line 14
- Professional Fees (Legal Fees) -> Form 990 Line 11b
- Professional Fees (Accounting Fees) -> Form 990 Line 11c
- Professional Fees (Marketing/Advertising) -> Form 990 Line 12
- Professional Fees (Services) -> Form 990 Line 11g
"""

# -----------------------------
# FORM 990 EXPENSE LINE OPTIONS
# -----------------------------
FORM990_EXPENSE_OPTIONS = {
    "11a": "11a - Fees for services (nonemployees): Management",
    "11b": "11b - Fees for services (nonemployees): Legal",
    "11c": "11c - Fees for services (nonemployees): Accounting",
    "11d": "11d - Fees for services (nonemployees): Lobbying",
    "11e": "11e - Fees for services (nonemployees): Professional fundraising",
    "11f": "11f - Fees for services (nonemployees): Investment management",
    "11g": "11g - Fees for services (nonemployees): Other",
    "12":  "12 - Advertising and promotion",
    "13":  "13 - Office expenses",
    "14":  "14 - Information technology",
    "16":  "16 - Occupancy",
    "17":  "17 - Travel",
    "19":  "19 - Conferences, conventions, and meetings",
    "20":  "20 - Interest",
    "24":  "24 - Other expenses",
}

OFFICE_EXP_KEYWORDS = ["postage", "stamps", "office", "supplies", "printing", "print", "copies", "copy"]
TRAVEL_KEYWORDS = ["air", "airfare", "uber", "lyft", "hotel", "lodging", "rental car", "southwest", "delta", "american airlines", "united"]
MEETING_KEYWORDS = ["conference", "convention", "meeting", "registration", "event fee"]

# -----------------------------
# KEYWORDS FOR AUTOMATION
# -----------------------------
PROFESSIONAL_FEES_IT_KEYWORDS = [
    "squarespace", "squaresp", "httpssquaresp", "sqsp", "sqsp*",
    "networksolutio", "network solutions",
    "wild apricot", "wildapricot",
    "airtable.com", "airtable",
    "g suite", "gsuite", "google workspace", "google*gsuite",
    "convertkit", "kit.com", "httpskit.com",
    "authnet gateway", "authnet",
    "stripe", "cardconnect",
    "apple.com",
]

PROFESSIONAL_FEES_ACCT_KEYWORDS = ["cpa", "accounting", "bookkeeping", "tax prep", "tax preparation", "quickbooks"]
PROFESSIONAL_FEES_LEGAL_KEYWORDS = ["cooley", "legal", "attorney", "law firm", "counsel"]
PROFESSIONAL_FEES_MKT_KEYWORDS = ["advertis", "marketing", "promotion", "promo", "facebook ads", "google ads", "linkedin ads", "adwords", "sponsored post"]
PROFESSIONAL_FEES_SERVICES_KEYWORDS = ["consulting", "consultant", "contractor", "upwork"]

# -----------------------------
# Helpers: normalize columns, parse Amount robustly
# -----------------------------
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
    # remove currency/commas/parentheses
    s = s.replace("$", "").replace(",", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except Exception:
        return 0.0

# -----------------------------
# FORM 990 AUTO-MAPPING (safe rules)
# -----------------------------
def auto_form990_expense_line(irs_category: str, item_label: str, desc_lower: str, amount: float) -> str:
    item_label = (item_label or "").strip()
    irs_code = str(irs_category).split(" ", 1)[0] if irs_category else ""

    if irs_code == "22":
        if item_label == PF_LEGAL:
            return FORM990_EXPENSE_OPTIONS["11b"]
        if item_label == PF_ACCT:
            return FORM990_EXPENSE_OPTIONS["11c"]
        if item_label == PF_MKT:
            return FORM990_EXPENSE_OPTIONS["12"]
        if item_label == PF_IT:
            return FORM990_EXPENSE_OPTIONS["14"]
        return FORM990_EXPENSE_OPTIONS["11g"]

    if irs_code == "19":
        return FORM990_EXPENSE_OPTIONS["20"]

    if irs_code == "16":
        return FORM990_EXPENSE_OPTIONS["19"]

    if irs_code == "23":
        if item_label.startswith("Travel –") or any(k in desc_lower for k in TRAVEL_KEYWORDS):
            return FORM990_EXPENSE_OPTIONS["17"]
        if item_label.startswith("Conference/Meeting –") or any(k in desc_lower for k in MEETING_KEYWORDS):
            return FORM990_EXPENSE_OPTIONS["19"]
        if any(k in desc_lower for k in OFFICE_EXP_KEYWORDS):
            return FORM990_EXPENSE_OPTIONS["13"]
        return FORM990_EXPENSE_OPTIONS["24"]

    if irs_code == "14":
        # If someone accidentally uses travel/meeting labels under fundraising, still map correctly.
        if item_label.startswith("Travel –"):
            return FORM990_EXPENSE_OPTIONS["17"]
        if item_label.startswith("Conference/Meeting –"):
            return FORM990_EXPENSE_OPTIONS["19"]
        return FORM990_EXPENSE_OPTIONS["24"]

    return ""

# -----------------------------
# CORE CLASSIFICATION LOGIC
# -----------------------------
def classify_row(row: pd.Series) -> tuple[str, bool, bool, str]:
    desc = str(row.get("Description", "")).lower()
    amount = coerce_amount(row.get("Amount", 0))

    # Ignore balance / non-transaction rows
    if "balance" in desc and not any(kw in desc for kw in ["deposit", "withdrawal", "paid from", "pos debit", "ach"]):
        return "IGNORE", False, False, ""

    # Ignore internal transfers between checking and savings
    if "transfer" in desc and "savings" in desc:
        return "IGNORE", False, False, ""

    # REVENUE
    if "affinipay" in desc and amount > 0:
        return CATEGORY_LABELS["2"], False, False, ""

    if "stripe transfer" in desc and amount > 0:
        if abs(amount) < 9:
            return CATEGORY_LABELS["9"], False, False, "Journal subscriptions"
        return CATEGORY_LABELS["2"], False, False, ""

    if any(x in desc for x in ["sponsorship", "sponsor", "corp sponsor", "donation", "donor"]) and amount > 0:
        return CATEGORY_LABELS["1"], True, True, ""

    if "interest" in desc and amount > 0:
        if "savings" in desc:
            return CATEGORY_LABELS["3"], False, False, "Interest on Savings"
        return CATEGORY_LABELS["3"], False, False, ""

    # EXPENSES - Professional fees buckets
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

    # Awards / donations paid out
    if any(x in desc for x in ["awards recognition", "maxter group"]):
        return CATEGORY_LABELS["15"], False, False, ""

    # Chapter/member-focused events
    if any(x in desc for x in ["chapter event", "chapter dinner", "chapter lunch", "chapter meeting", "paypal *sam", "paypal sam"]):
        return CATEGORY_LABELS["16"], True, False, ""

    # Bank / merchant fees
    if any(x in desc for x in ["bkcrd fees", "merchant fee", "processing fee"]):
        return CATEGORY_LABELS["23"], False, False, "Bank fees"

    # Interest expense
    if "interest" in desc and amount < 0:
        return CATEGORY_LABELS["19"], False, False, ""

    # FALLBACKS
    if amount > 0:
        if amount >= LARGE_SPONSOR_THRESHOLD:
            return CATEGORY_LABELS["1"], True, True, ""
        return CATEGORY_LABELS["7"], True, False, ""
    return CATEGORY_LABELS["23"], True, False, ""

# -----------------------------
# FILE UPLOAD + ROBUST INGEST
# -----------------------------
uploaded_file = st.file_uploader("Upload a bank statement (CSV or Excel)", type=["csv", "xlsx"])
if uploaded_file is None:
    st.info("Upload a bank statement file to begin.")
    st.stop()

try:
    if uploaded_file.name.lower().endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    else:
        # allow sheet selection
        xls = pd.ExcelFile(uploaded_file)
        sheet = st.selectbox("Excel sheet", options=xls.sheet_names, index=0)
        df = pd.read_excel(xls, sheet_name=sheet)
except Exception as e:
    st.error(f"Could not read file: {e}")
    st.stop()

df = normalize_columns(df)

# If Amount exists, coerce it robustly (handles $, commas, parentheses)
if "Amount" in df.columns:
    df["Amount"] = df["Amount"].apply(coerce_amount)

# Clean up obvious junk rows
if "Description" in df.columns:
    df = df.dropna(subset=["Description"])
    df = df[~df["Description"].astype(str).str.contains("balance", case=False, na=False)]

st.subheader("Raw data preview")
st.dataframe(df.head())

required_cols = ["Description", "Amount"]
missing = [c for c in required_cols if c not in df.columns]
if missing:
    st.error(
        f"Missing required columns: {missing}. "
        f"Make sure your file has at least 'Description' and 'Amount' columns."
    )
    st.stop()

if "Date" not in df.columns:
    df["Date"] = ""

# Ensure helper columns exist
for col in [
    "Member/Event Label",
    "Event Location",
    "Event Purpose",
    "Sponsor Name",
    "Itemization Preset",
    "Itemization Label",
    "Needs Further Investigation",
    "Form 990 Expense Line",
]:
    if col not in df.columns:
        df[col] = False if col == "Needs Further Investigation" else ""

df["Month"] = month_number
df["Year"] = int(year)

# -----------------------------
# APPLY CLASSIFICATION
# -----------------------------
result = df.apply(classify_row, axis=1, result_type="expand")
result.columns = ["IRS Category", "Needs Review", "Potential Sponsorship", "Itemization Suggestion"]
df[["IRS Category", "Needs Review", "Potential Sponsorship", "Itemization Suggestion"]] = result

df = df[df["IRS Category"] != "IGNORE"]

# Auto-fill Itemization Label if blank and suggestion exists
blank_item = (df["Itemization Label"] == "") & (df["Itemization Suggestion"] != "")
df.loc[blank_item, "Itemization Label"] = df.loc[blank_item, "Itemization Suggestion"]

# Stripe < $9 -> Journal subscriptions
amount_series = pd.to_numeric(df["Amount"], errors="coerce").fillna(0.0)
journal_mask = (
    df["Description"].astype(str).str.lower().str.contains("stripe transfer", na=False)
    & (amount_series > 0)
    & (amount_series.abs() < 9)
)
df.loc[journal_mask, "IRS Category"] = CATEGORY_LABELS["9"]
df.loc[journal_mask & (df["Itemization Label"] == ""), "Itemization Label"] = "Journal subscriptions"

# Apply preset -> label if label is blank
preset_chosen = (df["Itemization Preset"] != "") & (df["Itemization Label"] == "")
df.loc[preset_chosen, "Itemization Label"] = df.loc[preset_chosen, "Itemization Preset"]

# -----------------------------
# FORM 990 EXPENSE LINE AUTO-FILL (only if blank)
# -----------------------------
def fill_form990_line(row):
    desc_lower = str(row.get("Description", "")).lower()
    amt = float(pd.to_numeric(row.get("Amount", 0), errors="coerce") or 0.0)
    return auto_form990_expense_line(
        irs_category=row.get("IRS Category", ""),
        item_label=row.get("Itemization Label", ""),
        desc_lower=desc_lower,
        amount=amt,
    )

blank_990 = (df["Form 990 Expense Line"] == "") | (df["Form 990 Expense Line"].isna())
df.loc[blank_990, "Form 990 Expense Line"] = df.loc[blank_990].apply(fill_form990_line, axis=1)

st.subheader("Categorized transactions (initial pass)")
st.dataframe(df.head(50))

# Manual review required for these categories
df["Needs Review"] = df["Needs Review"] | df["IRS Category"].str.startswith(("7 ", "9 ", "14 ", "15 ", "16 ", "23 "))
df.loc[journal_mask, "Needs Review"] = False

review_df = df[df["Needs Review"]]

# -----------------------------
# MANUAL RECONCILIATION UI + INSTRUCTIONS
# -----------------------------
if not review_df.empty:
    st.subheader("Manual Reconciliation")

    st.markdown("""
The rows below **must** be reviewed, labeled, and reconciled before export.  
Use the **Itemization Preset** dropdown for standardized labels (recommended), or type your own label in **Itemization Label** if needed.
""")

    st.markdown("""
### Required labeling rules (copy/paste labels)

**Category 3 – GROSS INVESTMENT INCOME**  
If the line is savings interest, set Itemization Label to:  
- **Interest on Savings**

**Category 7 – OTHER REVENUE** (examples)  
- **Journal ads**  
- **Misc reimbursements**  
- **Other revenue**

**Category 9 – GROSS RECEIPTS FROM EXEMPT PURPOSE** (examples)  
- **FAOA Journal Sales**  
- **FAO Bridge Program Fees**  
- **Program revenue – other**

**Category 15 – CONTRIBUTIONS/GIFTS/GRANTS PAID OUT** (examples)  
- **Grant – NDU**  
- **Scholarship – AFIT**  
- **Grant/assistance – other**

**Category 16 – DISBURSEMENTS TO/FOR MEMBERS (Events)**  
For each row, complete: Member/Event Label, Event Location, Event Purpose.

**Travel (Form 990 Line 17 — applies even if the travel is for a board meeting or conference)**  
Use these exact Itemization Labels:  
- **Travel – airfare**  
- **Travel – lodging**  
- **Travel – ground transport**  
- **Travel – per diem**  
- **Travel – other**

**Conference/Meeting costs (Form 990 Line 19 — event costs, NOT travel)**  
Use these exact Itemization Labels:  
- **Conference/Meeting – registration**  
- **Conference/Meeting – venue/space**  
- **Conference/Meeting – other**

**Category 14 – FUNDRAISING EXPENSES (Gala / 5/10K)**  
Rule: If the expense would not exist without the fundraising event, it is a fundraising expense.

Gala labels (copy/paste):  
- **Fundraising Event – Gala (speaker fees)**  
- **Fundraising Event – Gala (centerpieces/decor)**  
- **Fundraising Event – Gala (entertainment)**  
- **Fundraising Event – Gala (venue)**  
- **Fundraising Event – Gala (catering)**  
- **Fundraising Event – Gala (marketing)**  
- **Fundraising Event – Gala (other)**

5/10K labels (copy/paste):  
- **Fundraising Event – 5/10K (permits)**  
- **Fundraising Event – 5/10K (shirts/medals)**  
- **Fundraising Event – 5/10K (timing services)**  
- **Fundraising Event – 5/10K (marketing)**  
- **Fundraising Event – 5/10K (other)**

**Category 22 – PROFESSIONAL FEES**  
If a professional fee is miscategorized, set IRS Category → 22 and use one of:  
- **Professional Fees (IT Services)**  
- **Professional Fees (Accounting Fees)**  
- **Professional Fees (Legal Fees)**  
- **Professional Fees (Marketing/Advertising)**  
- **Professional Fees (Services)**

**Category 23 – OTHER EXPENSES NOT CLASSIFIED ABOVE**  
Examples: **Bank fees**, **Postage**, **Supplies**, **Misc operating expense**.  
If a transaction cannot be clearly tied to a known FAOA activity/purpose, set **Needs Further Investigation** to **True**.

**Potential Sponsorships (large deposits)**  
If “Potential Sponsorship = True”: confirm IRS Category 1 and enter the Sponsor Name.
""")

    st.markdown("""
**How to edit:**  
- Click once in the **IRS Category** cell to reveal the dropdown, then choose the correct category.  
- Use **Itemization Preset** to select a standard label, OR type directly into **Itemization Label**.  
- Use **Form 990 Expense Line** only if the auto-tag is missing or clearly wrong.  
- Use **Needs Further Investigation** when appropriate.
""")

    st.markdown("## Lines to be Manually Reviewed, Labeled, and Reconciled:")

    cat_options = list(CATEGORY_LABELS.values())
    form990_options = [""] + list(FORM990_EXPENSE_OPTIONS.values())

    desired_order = [
        "Date",
        "Description",
        "Amount",
        "IRS Category",
        "Form 990 Expense Line",
        "Needs Further Investigation",
        "Member/Event Label",
        "Event Location",
        "Event Purpose",
        "Sponsor Name",
        "Itemization Preset",
        "Itemization Label",
        "Potential Sponsorship",
    ]
    existing_cols = list(review_df.columns)
    ordered_cols = [c for c in desired_order if c in existing_cols] + [c for c in existing_cols if c not in desired_order]
    review_df = review_df[ordered_cols]

    review_df = st.data_editor(
        review_df,
        column_config={
            "IRS Category": st.column_config.SelectboxColumn(
                "IRS Category (click cell for dropdown)",
                options=cat_options,
                help="Primary classification used for monthly reporting.",
            ),
            "Form 990 Expense Line": st.column_config.SelectboxColumn(
                "Form 990 Expense Line (year-end tax prep)",
                options=form990_options,
                help="Auto-filled when safe. Only change if clearly wrong.",
            ),
            "Itemization Preset": st.column_config.SelectboxColumn(
                "Itemization Preset (recommended)",
                options=ITEMIZATION_PRESETS,
                help="Pick a standard label here (recommended). If Itemization Label is blank, this will auto-fill it.",
            ),
            "Itemization Label": st.column_config.TextColumn(
                "Itemization Label (free text allowed)",
                help=ITEMIZATION_HELP_TEXT,
            ),
            "Member/Event Label": st.column_config.TextColumn(
                "Member/Event Label (Category 16)",
                help="Name the event, e.g., 'Hawaii Chapter Event – Mar 2026'.",
            ),
            "Event Location": st.column_config.TextColumn(
                "Event Location (Category 16)",
                help="Where the event took place, e.g., 'Honolulu, HI'.",
            ),
            "Event Purpose": st.column_config.TextColumn(
                "Event Purpose (Category 16)",
                help="Short purpose, e.g., 'Networking & professional development'.",
            ),
            "Sponsor Name": st.column_config.TextColumn(
                "Sponsor Name (Category 1)",
                help="Sponsor/donor name for tax acknowledgements.",
            ),
            "Potential Sponsorship": st.column_config.CheckboxColumn(
                "Potential Sponsorship",
                disabled=True,
            ),
            "Needs Further Investigation": st.column_config.CheckboxColumn(
                "Needs Further Investigation",
                help="Set True if the transaction cannot be clearly tied to a known FAOA activity/purpose.",
            ),
        },
        num_rows="fixed",
        use_container_width=True,
        key="review_editor",
    )

    df.update(review_df)

    # Apply preset -> label if still blank after edits
    preset_chosen2 = (df["Itemization Preset"] != "") & (df["Itemization Label"] == "")
    df.loc[preset_chosen2, "Itemization Label"] = df.loc[preset_chosen2, "Itemization Preset"]

    # Re-fill Form 990 lines where blank (do not overwrite manual edits)
    blank_990_after = (df["Form 990 Expense Line"] == "") | (df["Form 990 Expense Line"].isna())
    df.loc[blank_990_after, "Form 990 Expense Line"] = df.loc[blank_990_after].apply(fill_form990_line, axis=1)

# Drop internal flag
df = df.drop(columns=["Needs Review"])

st.subheader("Final categorized transactions")
st.dataframe(df.head(50))

# -----------------------------
# SUMMARY BY IRS CATEGORY
# -----------------------------
summary = df.groupby("IRS Category")["Amount"].sum().reset_index().sort_values("IRS Category")
summary["Month"] = month_number
summary["Year"] = int(year)

st.subheader("Totals by IRS category")
st.dataframe(summary)

# -----------------------------
# FORM 990 EXPENSE SUMMARY (positive totals by line item)
# -----------------------------
expense_df = df[pd.to_numeric(df["Amount"], errors="coerce").fillna(0.0) < 0].copy()
expense_df["Amount_Positive"] = expense_df["Amount"].abs()

form990_exp_summary = (
    expense_df[expense_df["Form 990 Expense Line"] != ""]
    .groupby("Form 990 Expense Line")["Amount_Positive"]
    .sum()
    .reset_index()
    .sort_values("Form 990 Expense Line")
)

st.subheader("Form 990 expense summary (year-end tax prep)")
st.dataframe(form990_exp_summary)

# -----------------------------
# EXPORTS
# -----------------------------
def build_monthly_activity_csv(df: pd.DataFrame) -> bytes:
    out = df.copy()
    out["IRS Category Code"] = out["IRS Category"].str.split(" ", n=1).str[0]
    out["IRS Category Label"] = out["IRS Category"].str.split(" ", n=1).str[1].str.lstrip("- ").fillna("")

    cols_order = [
        "Year",
        "Month",
        "Date",
        "Description",
        "Amount",
        "IRS Category Code",
        "IRS Category Label",
        "Form 990 Expense Line",
        "Itemization Preset",
        "Itemization Label",
        "Member/Event Label",
        "Event Location",
        "Event Purpose",
        "Sponsor Name",
        "Potential Sponsorship",
        "Needs Further Investigation",
    ]

    for c in cols_order:
        if c not in out.columns:
            if c in ["Amount", "Month", "Year"]:
                out[c] = 0
            elif c in ["Potential Sponsorship", "Needs Further Investigation"]:
                out[c] = False
            else:
                out[c] = ""

    out = out[cols_order]
    return out.to_csv(index=False).encode("utf-8")


def build_text_report(
    df: pd.DataFrame,
    summary: pd.DataFrame,
    month_name: str,
    year_val: int,
    form990_exp_summary: pd.DataFrame
) -> bytes:
    out = io.StringIO()
    out.write(f"{month_name} {year_val} Foreign Area Officer Association Financial Report\n")
    out.write("Foreign Area Officer Association (FAOA)\n")
    out.write("-" * 72 + "\n\n")

    def split_code_label(cat: str):
        parts = cat.split(" ", 1)
        code = parts[0]
        label = parts[1].lstrip("- ") if len(parts) > 1 else ""
        return code, label

    summary_rows = []
    for _, row in summary.iterrows():
        code, label = split_code_label(row["IRS Category"])
        summary_rows.append((code, label, float(row["Amount"])))

    out.write("REVENUE CATEGORIES\n")
    has_rev = False
    for code, label, amt in summary_rows:
        if code in REVENUE_CODES and abs(amt) > 0.0001:
            has_rev = True
            out.write(f"  {code} - {label}: {amt:,.2f}\n")
    if not has_rev:
        out.write("  (No revenue recorded for this period.)\n")
    out.write("\n")

    out.write("EXPENSE CATEGORIES\n")
    has_exp = False
    for code, label, amt in summary_rows:
        if code in EXPENSE_CODES and abs(amt) > 0.0001:
            has_exp = True
            out.write(f"  {code} - {label}: {amt:,.2f}\n")
    if not has_exp:
        out.write("  (No expenses recorded for this period.)\n")
    out.write("\n")

    out.write("FORM 990 – EXPENSE SUMMARY (Year-end tax prep)\n")
    if form990_exp_summary.empty:
        out.write("  (No Form 990 expense-line tagging recorded this period.)\n")
    else:
        for _, r in form990_exp_summary.iterrows():
            out.write(f"  {r['Form 990 Expense Line']}: {float(r['Amount_Positive']):,.2f}\n")
    out.write("\n")

    nfi_mask = df["Needs Further Investigation"] == True
    nfi_total = df.loc[nfi_mask, "Amount"].sum()
    nfi_count = int(nfi_mask.sum())

    out.write("NEEDS FURTHER INVESTIGATION (Treasurer Flagged)\n")
    if nfi_count == 0:
        out.write("  (None flagged this period.)\n")
    else:
        out.write(f"  Count of flagged transactions: {nfi_count}\n")
        out.write(f"  Net total of flagged amounts: {nfi_total:,.2f}\n")

    out.write("\nEnd of report.\n")
    return out.getvalue().encode("utf-8")


monthly_report_csv = build_monthly_activity_csv(df)
text_report = build_text_report(df, summary, month_name, int(year), form990_exp_summary)

st.download_button(
    label="Download FAOA Monthly Financial Activity Report (machine-readable CSV)",
    data=monthly_report_csv,
    file_name=f"FAOA_Monthly_Financial_Activity_Report_{int(year)}_{month_number:02d}.csv",
    mime="text/csv",
)

st.download_button(
    label="Download formatted monthly financial report (text)",
    data=text_report,
    file_name=f"FAOA_Financial_Report_{int(year)}_{month_number:02d}.txt",
    mime="text/plain",
)

st.success("Processing complete. Use Manual Reconciliation only for the flagged lines, then download the monthly report and supporting files.")
