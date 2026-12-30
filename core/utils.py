import csv
import io
import math
from datetime import date

import google.generativeai as genai
from django.conf import settings

IMPORT_CATEGORIES = {
    "electricity": "Electricity",
    "water": "Water",
    "petrol": "Petrol",
    "diesel": "Diesel",
    "travel": "Travel",
}
MAX_IMPORT_BYTES = 1_048_576  # 1 MB
MAX_IMPORT_ROWS = 500


def parse_activity_csv(uploaded_file):
    """
    Validate and parse an uploaded CSV file of activity log rows.

    Returns (valid_rows, row_errors, fatal_error).
    Each valid row is {'line': int, 'activity_date': date, 'category': str, 'quantity': float}.
    """
    if not uploaded_file:
        return [], [], "Please select a CSV file to upload."

    name = getattr(uploaded_file, "name", "") or ""
    if not name.lower().endswith(".csv"):
        return [], [], "Only .csv files are supported."

    if getattr(uploaded_file, "size", 0) > MAX_IMPORT_BYTES:
        return [], [], "File is too large. Maximum size is 1 MB."

    try:
        raw_text = uploaded_file.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [], "File must be UTF-8 encoded text."

    reader = csv.DictReader(io.StringIO(raw_text))
    if not reader.fieldnames:
        return [], [], "The uploaded CSV file is empty."

    header_map = {h.strip().lower(): h for h in reader.fieldnames if h}
    required = {"date", "category", "quantity"}
    missing = sorted(required - set(header_map))
    if missing:
        return [], [], f"Missing required column(s): {', '.join(missing)}."

    today = date.today()
    valid_rows = []
    row_errors = []
    data_count = 0

    for line_no, raw_row in enumerate(reader, start=2):
        date_val = (raw_row.get(header_map["date"]) or "").strip()
        cat_val = (raw_row.get(header_map["category"]) or "").strip()
        qty_val = (raw_row.get(header_map["quantity"]) or "").strip()

        if not date_val and not cat_val and not qty_val:
            continue

        data_count += 1
        if data_count > MAX_IMPORT_ROWS:
            return [], [], f"Too many rows. Maximum is {MAX_IMPORT_ROWS} entries per upload."

        issues = []

        parsed_date = None
        if not date_val:
            issues.append("missing date")
        else:
            try:
                parsed_date = date.fromisoformat(date_val)
                if parsed_date > today:
                    issues.append("date cannot be in the future")
            except ValueError:
                issues.append("date must be YYYY-MM-DD")

        canonical_cat = IMPORT_CATEGORIES.get(cat_val.lower())
        if not canonical_cat:
            issues.append("invalid category (use Electricity, Water, Petrol, Diesel, or Travel)")

        parsed_qty = None
        if not qty_val:
            issues.append("missing quantity")
        else:
            try:
                parsed_qty = float(qty_val)
                if not math.isfinite(parsed_qty) or parsed_qty <= 0:
                    issues.append("quantity must be a positive finite number")
            except ValueError:
                issues.append("quantity must be numeric")

        if issues:
            row_errors.append({"line": line_no, "error": "; ".join(issues)})
        else:
            valid_rows.append({
                "line": line_no,
                "activity_date": parsed_date,
                "category": canonical_cat,
                "quantity": parsed_qty,
            })

    if data_count == 0:
        return [], [], "No activity rows found in the CSV file."

    return valid_rows, row_errors, None

def get_gemini_recommendations(stats_text: str) -> str:
    try:
        # Step 1: Ensure API Key is pulled correctly from your .env via settings.py
        api_key = settings.GEMINI_API_KEY
        if not api_key:
            return "Configuration Error: API Key missing."

        genai.configure(api_key=api_key)
        
        # Step 2: Use the CURRENT 2026 stable model name
        # 'gemini-1.5-flash' is deprecated. Use 'gemini-3.1-flash-lite' for best results.
        model = genai.GenerativeModel("gemini-3.1-flash-lite-preview")

        prompt = f"""
You are an AI Sustainability Consultant for EcoTrack, a Corporate Carbon Footprint Management platform.

Analyze the following organization emission data carefully:

{stats_text}

Your task:
Provide professional, data-driven sustainability insights for the organization.

Response Format:

1. Executive Summary
- Briefly explain the organization's current carbon performance.

2. Key Insights
- Identify the highest emission source.
- Mention important emission trends.
- Highlight departments or activities contributing most to emissions.

3. Actionable Recommendations
Provide 3 practical and realistic recommendations to reduce emissions.
Recommendations must be specific to the provided data.

4. Risk Alerts
- Mention any unusual increase, overconsumption, or sustainability concern.

5. Sustainability Score
- Give a score out of 100 with a one-line justification.

Rules:
- Keep the response concise and professional.
- Use clean business language.
- Avoid generic advice.
- Do not invent data that is not provided.
- Format output using short paragraphs or bullet points.
- Maximum 300 words total.
"""
        response = model.generate_content(prompt, request_options={"timeout": 20})
        return response.text.strip()

    except Exception as exc:
        err_text = str(exc)
        if "DeadlineExceeded" in err_text or "timed out" in err_text.lower() or "504" in err_text:
            return "AI analysis timed out. Please click Refresh to try again."
        if "404" in err_text:
            return "AI Error: Model version mismatch. Please use 'gemini-3-flash' or 'gemini-3.1-flash-lite'."
        return f"AI analysis temporarily unavailable. (Error: {exc})"