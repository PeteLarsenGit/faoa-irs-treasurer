import streamlit as st
import pandas as pd
import io

# ============================================================
# CONFIG
# ============================================================
st.set_page_config(page_title="FAOA 501(c)(3) Treasurer Tool", layout="wide")
st.title("FAOA Bank Statement → IRS Category Classifier")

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
MONTHS = [
    ("January", 1), ("February", 2), ("March", 3), ("April", 4),
    ("May", 5), ("June", 6), ("July", 7), ("August", 8),
    ("September", 9), ("October", 10), ("November", 11), ("December", 12),
]
month_name = st.selectbox("Report month", options=[m[0] for m in MONTHS], index=0)
month_number = dict(MONTHS)[month_name]
year = st.number_input("Report year", min_value=2000, max_value=2100, value=2026, step=1)

# ============================================================
# CATEGORY LABELS
# ============================================================
CATEGORY_LABELS = {
    "1": "1 - Gifts, grants, contributions received",
    "2": "2 - Membership fees received",
    "3": "3 - Gross investment income",
    "7": "7 - Other revenue",
    "9": "9 - Gross receipts from activities related to exempt purpose",
    "14": "14 - Fundraising expenses",
    "15": "15 - Contributions, gifts, grants paid out",
    "16": "16 - Disbursements to/for members",
    "19": "19 - Interest expense",
    "22": "22 - Professional fees",
    "23": "23 - Other expenses not classified above",
}

# Professional fee labels
PF_IT = "Professional Fees (IT Services)"
PF_ACCT = "Professional Fees (Accounting Fees)"
PF_LEGAL = "Professional Fees (Legal Fees)"
PF_MKT = "Professional Fees (Marketing/Advertising)"
PF_SERV = "Professional Fees (Services)"

# ============================================================
# KEYWORDS
# ============================================================
PROFESSIONAL_FEES_IT_KEYWORDS = ["squarespace", "wild apricot", "airtable", "google workspace", "stripe"]
PROFESSIONAL_FEES_ACCT_KEYWORDS = ["accounting", "cpa", "bookkeeping", "tax"]
PROFESSIONAL_FEES_LEGAL_KEYWORDS = ["legal", "attorney", "law firm", "cooley"]
PROFESSIONAL_FEES_MKT_KEYWORDS = ["marketing", "advertising", "promo", "ads"]
PROFESSIONAL_FEES_SERVICES_KEYWORDS = ["consulting", "consultant", "contractor"]

# ============================================================
# HELPERS
# ============================================================
def coerce_amount(x):
    try:
        return float(str(x).replace("$", "").replace(",", ""))
    except Exception:
        return 0.0

def normalize_columns(df):
    df.columns = [c.strip() for c in df.columns]
    return df.rename(columns=lambda c: "Amount" if c.lower() == "amount" else
                               "Description" if c.lower() == "description" else c)

def get_1023_code(x):
    return str(x).split(" ", 1)[0] if x else ""

# ============================================================
# CORE CLASSIFIER (FIXED)
# ============================================================
def classify_row(row):
    desc = str(row.get("Description", "")).lower()
    amt = coerce_amount(row.get("Amount", 0))

    # Revenue
    if amt > 0:
        if "membership" in desc:
            return CATEGORY_LABELS["2"], False, False, ""
        return CATEGORY_LABELS["7"], True, False, ""

    # --- PROFESSIONAL FEES (FIXED & SAFE) ---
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

    # Fallback expense
    return CATEGORY_LABELS["23"], True, False, ""

# ============================================================
# FILE UPLOAD
# ============================================================
uploaded = st.file_uploader("Upload CSV or Excel", type=["csv", "xlsx"])
if not uploaded:
    st.stop()

if uploaded.name.endswith(".csv"):
    df = pd.read_csv(uploaded)
else:
    df = pd.read_excel(uploaded)

df = normalize_columns(df)
df["Amount"] = df["Amount"].apply(coerce_amount)

# ============================================================
# ENSURE COLUMNS
# ============================================================
ensure_cols = [
    "IRS Category (1023)",
    "Itemization Label (Common)",
    "Form 990 Expense Line",
    "Form 990 Functional Column",
    "Functional Program %",
    "Functional M&G %",
    "Functional Fundraising %",
    "Needs Functional Split",
    "Needs Further Investigation",
]
for c in ensure_cols:
    if c not in df.columns:
        df[c] = ""

# ============================================================
# APPLY CLASSIFICATION
# ============================================================
res = df.apply(classify_row, axis=1, result_type="expand")
df["IRS Category (1023)"] = res[0]
df["_Needs Review"] = res[1]

# ============================================================
# FINAL CHANGE — FORCE REVIEW FOR AMBIGUOUS FUNCTIONAL ROWS
# ============================================================
withdraw = df["Amount"] < 0

force_review = (
    withdraw
    & (
        (df["Needs Functional Split"] == True)
        | (df["Form 990 Expense Line"].astype(str).str.strip() == "")
        | (df["Form 990 Functional Column"].astype(str).str.strip() == "")
    )
)

df["_Needs Review"] = df["_Needs Review"] | force_review

review_df = df[df["_Needs Review"]]

# ============================================================
# UI
# ============================================================
st.subheader("Rows requiring manual review")
st.dataframe(review_df)

st.subheader("All rows")
st.dataframe(df)

# ============================================================
# EXPORT
# ============================================================
df = df.drop(columns=["_Needs Review"], errors="ignore")
csv = df.to_csv(index=False).encode("utf-8")

st.download_button(
    "Download Monthly CSV",
    csv,
    file_name=f"FAOA_Monthly_{year}_{month_number:02d}.csv",
    mime="text/csv",
)
