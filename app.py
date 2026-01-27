import streamlit as st
import pandas as pd
import io

st.set_page_config(page_title="FAOA 501(c)(3) Treasurer Tool", layout="wide")

st.title("FAOA Bank Statement → IRS Category Classifier")

st.markdown("""
Upload a **CSV or Excel** bank statement and this tool will:

1. Classify each transaction into IRS Form 1023/990-EZ categories  
2. Produce a summary of totals by IRS category  
3. Let you download the categorized data and the summary as CSV files  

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
# MONTH / YEAR INPUTS (REQUIRED FOR EXPORT)
# -----------------------------
st.markdown("### Report period")

MONTHS = [
    ("January", 1),
    ("February", 2),
    ("March", 3),
    ("April", 4),
    ("May", 5),
    ("June", 6),
    ("July", 7),
    ("August", 8),
    ("September", 9),
    ("October", 10),
    ("November", 11),
    ("December", 12),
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
PF_IT = "Professional Fees (IT Services)"
PF_ACCT = "Professional Fees (Accounting Fees)"
PF_LEGAL = "Professional Fees (Legal Fees)"
PF_MKT = "Professional Fees (Marketing/Advertising)"
PF_SERV = "Professional Fees (Services)"

# -----------------------------
# KEYWORD SETS
# -----------------------------
# IMPORTANT: All IT/SaaS/platform items MUST be lumped together as PF_IT and auto-categorized as Category 22.
PROFESSIONAL_FEES_IT_KEYWORDS = [
    # Website / hosting / domains
    "squarespace", "squaresp", "httpssquaresp", "sqsp", "sqsp*",
    "networksolutio", "network solutions",
    # Membership / portals / databases / productivity
    "wild apricot", "wildapricot",
    "airtable.com", "airtable",
    "g suite", "gsuite", "google workspace", "google*gsuite",
    # Email / distribution / marketing platforms treated as IT tools for FAOA operations
    "convertkit", "kit.com", "httpskit.com",
    # Payment platforms used as tools (treated as IT services for operational lumping)
    "authnet gateway", "authnet",
    "stripe", "cardconnect",
    # Misc platform charges
    "apple.com",
]

PROFESSIONAL_FEES_ACCT_KEYWORDS = [
    "cpa", "accounting", "bookkeeping", "tax prep", "tax preparation", "quickbooks",
]

PROFESSIONAL_FEES_LEGAL_KEYWORDS = [
    "cooley", "legal", "attorney", "law firm", "counsel",
]

PROFESSIONAL_FEES_MKT_KEYWORDS = [
    "advertis", "marketing", "promotion", "promo", "facebook ads", "google ads", "linkedin ads",
    "adwords", "sponsored post",
]

PROFESSIONAL_FEES_SERVICES_KEYWORDS = [
    "consulting", "consultant", "contractor", "upwork",
]

# -----------------------------
# CORE CLASSIFICATION LOGIC
# -----------------------------
def classify_row(row: pd.Series) -> tuple[str, bool, bool, str]:
    """
    Return (IRS category label, needs_review, potential_sponsorship, itemization_label_suggestion)

    Hard rule:
    - All IT/SaaS/platform-related items -> Category 22 + Itemization Label = PF_IT + NOT flagged for review.
    """
    desc = str(row.get("Description", "")).lower()
    amount_raw = row.get("Amount", 0)

    try:
        amount = float(amount_raw)
    except Exception:
        amount = 0.0

    # ---- HARD IGNORE: balance / non-transaction rows ----
    if "balance" in desc and not any(
        kw in desc for kw in ["deposit", "withdrawal", "paid from", "pos debit", "ach"]
    ):
        return "IGNORE", False, False, ""

    # ---- INTERNAL TRANSFERS TO/FROM SAVINGS (IGNORE) ----
    if "transfer" in desc and "savings" in desc:
        return "IGNORE", False, False, ""

    potential_sponsorship = False

    # -----------------
    # REVENUE RULES
    # -----------------
    if "affinipay" in desc and amount > 0:
        return CATEGORY_LABELS["2"], False, False, ""

    if "stripe transfer" in desc and amount > 0:
        if abs(amount) < 9:
            return CATEGORY_LABELS["9"], False, False, "Journal subscriptions"
        else:
            return CATEGORY_LABELS["2"], False, False, ""

    if any(x in desc for x in ["sponsorship", "sponsor", "corp sponsor", "donation", "donor"]):
        return CATEGORY_LABELS["1"], True, True, ""

    # Interest income (Category 3) with explicit savings label
    if "interest" in desc and amount > 0:
        if "savings" in desc:
            return CATEGORY_LABELS["3"], False, False, "Interest on Savings"
        return CATEGORY_LABELS["3"], False, False, ""

    # -----------------
    # EXPENSE RULES
    # -----------------

    # 1) IT/SaaS/platform tools MUST be auto-lumped together
    if any(k in desc for k in PROFESSIONAL_FEES_IT_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_IT

    # 2) Other Professional Fees subcategories
    if any(k in desc for k in PROFESSIONAL_FEES_LEGAL_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_LEGAL

    if any(k in desc for k in PROFESSIONAL_FEES_ACCT_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_ACCT

    if any(k in desc for k in PROFESSIONAL_FEES_MKT_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_MKT

    if any(k in desc for k in PROFESSIONAL_FEES_SERVICES_KEYWORDS):
        return CATEGORY_LABELS["22"], False, False, PF_SERV

    # Awards donated to PME (Maxter Group, Awards Recognition)
    if any(x in desc for x in ["awards recognition", "maxter group"]):
        return CATEGORY_LABELS["15"], False, False, ""

    # Chapter events / member-focused events
    if any(x in desc for x in [
        "chapter event", "chapter dinner", "chapter lunch", "chapter meeting",
        "paypal *sam", "paypal sam"
    ]):
        return CATEGORY_LABELS["16"], True, False, ""

    # Payment processor / merchant fees (true fees, not platforms)
    if any(x in desc for x in ["bkcrd fees", "merchant fee", "processing fee"]):
        return CATEGORY_LABELS["23"], False, False, "Bank/merchant fees"

    # Interest expense
    if "interest" in desc and amount < 0:
        return CATEGORY_LABELS["19"], False, False, ""

    # -----------------
    # FALLBACKS → TREASURER REVIEW REQUIRED
    # -----------------
    if amount > 0:
        if amount >= LARGE_SPONSOR_THRESHOLD:
            return CATEGORY_LABELS["1"], True, True, ""
        return CATEGORY_LABELS["7"], True, False, ""
    else:
        return CATEGORY_LABELS["23"], True, False, ""


# -----------------------------
# FILE UPLOAD
# -----------------------------
uploaded_file = st.file_uploader("Upload a bank statement (CSV or Excel)", type=["csv", "xlsx"])

if uploaded_file is None:
    st.info("Upload a bank statement file to begin.")
    st.stop()

try:
    if uploaded_file.name.lower().endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    else:
        df = pd.read_excel(uploaded_file)
except Exception as e:
    st.error(f"Could not read file: {e}")
    st.stop()

# Clean up obvious junk rows
if "Description" in df.columns:
    df = df.dropna(subset=["Description"])
    df = df[~df["Description"].str.contains("balance", case=False, na=False)]

st.subheader("Raw data preview")
st.dataframe(df.head())

required_cols = ["Description", "Amount"]
missing = [c for c in required_cols if c not in df.columns]
if missing:
    st.error(
        f"Missing required columns: {missing}. "
        f"Make sure your exported file has at least 'Description' and 'Amount' columns."
    )
    st.stop()

if "Date" not in df.columns:
    df["Date"] = ""

for col in [
    "Member/Event Label",
    "Event Location",
    "Event Purpose",
    "Sponsor Name",
    "Itemization Label",
    "Needs Further Investigation",
]:
    if col not in df.columns:
        df[col] = False if col == "Needs Further Investigation" else ""

df["Month"] = month_number
df["Year"] = int(year)

# APPLY CLASSIFICATION
result = df.apply(classify_row, axis=1, result_type="expand")
result.columns = ["IRS Category", "Needs Review", "Potential Sponsorship", "Itemization Suggestion"]
df[["IRS Category", "Needs Review", "Potential Sponsorship", "Itemization Suggestion"]] = result

df = df[df["IRS Category"] != "IGNORE"]

# Auto-fill Itemization Label if blank and suggestion exists
blank_itemization = (df["Itemization Label"] == "") & (df["Itemization Suggestion"] != "")
df.loc[blank_itemization, "Itemization Label"] = df.loc[blank_itemization, "Itemization Suggestion"]

# Stripe < $9 -> Journal subscriptions
amount_series = pd.to_numeric(df["Amount"], errors="coerce").fillna(0.0)
journal_mask = (
    df["Description"].str.lower().str.contains("stripe transfer", na=False)
    & (amount_series > 0)
    & (amount_series.abs() < 9)
)
df.loc[journal_mask, "IRS Category"] = CATEGORY_LABELS["9"]
df.loc[journal_mask & (df["Itemization Label"] == ""), "Itemization Label"] = "Journal subscriptions"

st.subheader("Categorized transactions (initial pass)")
st.dataframe(df.head(50))

# Force review for categories that require itemization/manual labeling
df["Needs Review"] = df["Needs Review"] | df["IRS Category"].str.startswith(("7 ", "9 ", "15 ", "16 ", "23 "))
df.loc[journal_mask, "Needs Review"] = False

review_df = df[df["Needs Review"]]

if not review_df.empty:
    st.subheader("Manual Reconciliation")

    st.markdown(f"""
The rows below **must** be reviewed and reconciled:

- **Category 3 – GROSS INVESTMENT INCOME:**  
  Interest credited to the FAOA **savings account** should use Itemization Label: `Interest on Savings`.

- **Category 7 – OTHER REVENUE:**  
  Use **Itemization Label** to group similar types (e.g., `Journal ads`, `Misc reimbursements`).  

- **Category 9 – GROSS RECEIPTS FROM EXEMPT PURPOSE:**  
  Use **Itemization Label** to identify each **program service revenue source** (e.g., `FAOA Journal Sales`, `Bridge Program Fees`).  

- **Category 15 – CONTRIBUTIONS/GIFTS/GRANTS PAID OUT:**  
  Use **Itemization Label** to capture **vendor or grant type** (e.g., `Grant – NDU`, `Scholarship – AFIT`).  

- **Category 16 – DISBURSEMENTS TO/FOR MEMBERS:**  
  These are **individual events**. For each row:  
  - Fill **Member/Event Label** (e.g., `Hawaii Chapter Event – Mar 2026`)  
  - Fill **Event Location** (e.g., `Honolulu, HI`)  
  - Fill **Event Purpose** (e.g., `Networking & professional development`)  

- **Category 22 – PROFESSIONAL FEES (Automatic lumping for IT/SaaS):**  
  All IT/SaaS/platform operating tools are automatically categorized as **Category 22** and automatically grouped under Itemization Label:  
  - `{PF_IT}`  
  You do **not** need to reconcile these unless something looks unusual.

- **Category 23 – OTHER EXPENSES NOT CLASSIFIED ABOVE:**  
  Use **Itemization Label** to describe the type (e.g., `Bank fees`, `Postage`, `Supplies`, `Misc operating expense`).  
  If a transaction **cannot be clearly associated with any known or documented FAOA activity or purpose**,  
  set **Needs Further Investigation** to **True**.

- **Potential Sponsorships (large deposits):**  
  Any row with **“Potential Sponsorship = True”** is a large deposit that is **probably a sponsorship**.  
  - Confirm the IRS Category is **1 - Gifts, grants, contributions received** (or adjust if wrong).  
  - Enter the **Sponsor Name** so FAOA can issue tax acknowledgements later.

**How to edit:**  
- Click once in the **IRS Category** cell to reveal the dropdown, then choose the correct category.  
- The columns are ordered as: Date, Description, Amount, IRS Category, Needs Further Investigation, …  
- Use the check box for **Needs Further Investigation** when appropriate.  
- Fill in the text fields where applicable.
""")

    st.markdown("## Lines to be Manually Reviewed, Labeled, and Reconciled:")

    cat_options = list(CATEGORY_LABELS.values())

    desired_order = [
        "Date",
        "Description",
        "Amount",
        "IRS Category",
        "Needs Further Investigation",
        "Member/Event Label",
        "Event Location",
        "Event Purpose",
        "Sponsor Name",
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
                help="Click once in the cell, then choose from the dropdown list.",
            ),
            "Itemization Label": st.column_config.TextColumn(
                "Itemization Label",
                help="Short standardized label (e.g., 'Journal ads', 'Interest on Savings'). IT/SaaS should remain grouped as 'Professional Fees (IT Services)'.",
            ),
            "Member/Event Label": st.column_config.TextColumn(
                "Member/Event Label (for Category 16 items)",
                help="Name the event, e.g., 'Hawaii Chapter Event – Mar 2026'.",
            ),
            "Event Location": st.column_config.TextColumn(
                "Event Location (for Category 16 items)",
                help="Where the event took place, e.g., 'Honolulu, HI'.",
            ),
            "Event Purpose": st.column_config.TextColumn(
                "Event Purpose (for Category 16 items)",
                help="Short purpose, e.g., 'Networking & professional development'.",
            ),
            "Sponsor Name": st.column_config.TextColumn(
                "Sponsor Name (for Category 1 items)",
                help="Enter the sponsor/donor name for tax documentation.",
            ),
            "Potential Sponsorship": st.column_config.CheckboxColumn(
                "Potential Sponsorship",
                help="True means this is a large deposit likely to be a sponsorship.",
                disabled=True,
            ),
            "Needs Further Investigation": st.column_config.CheckboxColumn(
                "Needs Further Investigation",
                help="Set to True if the treasurer deems this transaction requires further investigation.",
            ),
        },
        num_rows="fixed",
        use_container_width=True,
        key="review_editor",
    )

    df.update(review_df)

df = df.drop(columns=["Needs Review"])

st.subheader("Final categorized transactions")
st.dataframe(df.head(50))

summary = df.groupby("IRS Category")["Amount"].sum().reset_index().sort_values("IRS Category")
summary["Month"] = month_number
summary["Year"] = int(year)

st.subheader("Totals by IRS category")
st.dataframe(summary)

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
            out[c] = 0 if c in ["Amount", "Month", "Year"] else (False if c in ["Potential Sponsorship", "Needs Further Investigation"] else "")

    out = out[cols_order]
    return out.to_csv(index=False).encode("utf-8")


def build_text_report(df: pd.DataFrame, summary: pd.DataFrame, month_name: str, year_val: int) -> bytes:
    out = io.StringIO()
    out.write(f"{month_name} {year_val} Foreign Area Officer Association Financial Report\n")
    out.write("Foreign Area Officer Association (FAOA)\n")
    out.write("-" * 72 + "\n\n")

    amount_series_local = pd.to_numeric(df["Amount"], errors="coerce").fillna(0.0)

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

    out.write("ITEMIZED REVENUE\n")
    rev_items = df[(amount_series_local > 0) & (df["Itemization Label"] != "")].copy()
    if rev_items.empty:
        out.write("  (No itemized revenue entries.)\n")
    else:
        grouped = rev_items.groupby("Itemization Label")["Amount"].sum().reset_index().sort_values("Itemization Label")
        for _, r in grouped.iterrows():
            out.write(f"  {r['Itemization Label']}: {float(r['Amount']):,.2f}\n")

    sponsor_items = df[(amount_series_local > 0) & (df["Sponsor Name"] != "")].copy()
    if not sponsor_items.empty:
        out.write("\n  Sponsorship / Donor Detail:\n")
        grouped_s = sponsor_items.groupby("Sponsor Name")["Amount"].sum().reset_index().sort_values("Sponsor Name")
        for _, r in grouped_s.iterrows():
            out.write(f"    {r['Sponsor Name']}: {float(r['Amount']):,.2f}\n")

    out.write("\n")

    out.write("ITEMIZED EXPENSES\n")
    cat16 = df[df["IRS Category"].str.startswith("16 ")]
    if not cat16.empty:
        out.write("  Category 16 – Disbursements to/for members (individual events):\n")
        out.write("    Date | Event | Location | Purpose | Amount\n")
        for _, r in cat16.iterrows():
            out.write(
                f"    {str(r.get('Date','') or '')} | "
                f"{str(r.get('Member/Event Label','') or '')} | "
                f"{str(r.get('Event Location','') or '')} | "
                f"{str(r.get('Event Purpose','') or '')} | "
                f"{float(r['Amount']):,.2f}\n"
            )
        out.write("\n")

    exp_items = df[(amount_series_local < 0) & (df["Itemization Label"] != "") & (~df["IRS Category"].str.startswith("16 "))].copy()
    if exp_items.empty and cat16.empty:
        out.write("  (No itemized expense entries.)\n")
    elif not exp_items.empty:
        out.write("  Consolidated itemization by type (categories 15, 23, etc.):\n")
        grouped_e = exp_items.groupby("Itemization Label")["Amount"].sum().reset_index().sort_values("Itemization Label")
        for _, r in grouped_e.iterrows():
            out.write(f"    {r['Itemization Label']}: {float(r['Amount']):,.2f}\n")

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
text_report = build_text_report(df, summary, month_name, int(year))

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

st.success("Processing complete. Use the Manual Reconciliation section to resolve any remaining items, then download the monthly report and supporting files.")
