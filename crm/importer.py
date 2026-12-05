"""Read an uploaded CSV or Excel prospect list into Lead rows."""
import csv
import io
import re

from openpyxl import load_workbook

FIELD_ALIASES = {
    "first_name": {"first", "firstname", "fname", "givenname"},
    "last_name": {"last", "lastname", "lname", "surname", "familyname"},
    "full_name": {"name", "fullname", "contact", "contactname", "prospect", "prospectname", "leadname"},
    "phone": {"phone", "phonenumber", "mobile", "mobilephone", "cell", "cellphone", "telephone", "tel", "number", "phone1"},
    "email": {"email", "emailaddress", "mail"},
    "company": {"company", "companyname", "business", "businessname", "organization", "organisation"},
}


def _norm(header):
    return re.sub(r"[^a-z0-9]", "", str(header or "").lower())


def normalize_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits


def format_phone(value):
    digits = normalize_phone(value)
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return str(value or "").strip()


def _rows_from_csv(data):
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def _rows_from_xlsx(data):
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = []
    for row in ws.iter_rows(values_only=True):
        rows.append(["" if v is None else str(v).strip() for v in row])
    wb.close()
    return rows


def parse_upload(filename, data):
    """Return a list of dicts with first_name, last_name, phone, email, company, extra."""
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        rows = _rows_from_xlsx(data)
    elif name.endswith((".csv", ".txt", ".tsv")):
        rows = _rows_from_csv(data)
    else:
        raise ValueError("Upload a .csv or .xlsx file.")

    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return []

    headers = [str(h).strip() for h in rows[0]]
    mapping = {}
    for idx, header in enumerate(headers):
        key = _norm(header)
        for field, aliases in FIELD_ALIASES.items():
            if key in aliases and field not in mapping.values():
                mapping[idx] = field
                break

    if not mapping:
        raise ValueError(
            "Couldn't find any recognizable columns. Include a header row with columns like "
            "First Name, Last Name, Phone, Email, Company."
        )

    leads = []
    for row in rows[1:]:
        rec = {"first_name": "", "last_name": "", "phone": "", "email": "", "company": "", "extra": {}}
        full_name = ""
        for idx, value in enumerate(row):
            value = str(value).strip()
            if not value:
                continue
            field = mapping.get(idx)
            if field == "full_name":
                full_name = value
            elif field:
                rec[field] = value
            elif idx < len(headers) and headers[idx]:
                rec["extra"][headers[idx]] = value
        if full_name and not (rec["first_name"] or rec["last_name"]):
            parts = full_name.split(None, 1)
            rec["first_name"] = parts[0]
            rec["last_name"] = parts[1] if len(parts) > 1 else ""
        rec["phone"] = format_phone(rec["phone"])
        if "@" not in rec["email"]:
            if rec["email"]:
                rec["extra"]["Email (invalid)"] = rec["email"]
            rec["email"] = ""
        rec["first_name"] = rec["first_name"][:100]
        rec["last_name"] = rec["last_name"][:100]
        rec["company"] = rec["company"][:200]
        if rec["first_name"] or rec["last_name"] or rec["phone"] or rec["company"]:
            leads.append(rec)
    return leads
