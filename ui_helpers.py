import re
import json
import urllib.request
from datetime import datetime
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
from fpdf import FPDF
from groq import Groq

def apply_theme(light_mode: bool = False):
    bg = "#F8FAFC" if light_mode else "#0F172A"
    card = "#FFFFFF" if light_mode else "#1E293B"
    border = "#CBD5E1" if light_mode else "#334155"
    txt = "#0F172A" if light_mode else "#F8FAFC"
    st.markdown(
        f"<style>"
        f"@import url('https://googleapis.com');"
        f".stApp {{ background-color: {bg}; color: {txt}; font-family: 'Inter', sans-serif; }}"
        f".block-container {{ padding-top: 1.2rem; padding-bottom: 2rem; }}"
        f"div[data-testid='metric-container'] {{ background-color: {card}; border: 1px solid {border}; padding: 14px; border-radius: 10px; }}"
        f".summary-box {{ background-color: {card}; border: 1px solid {border}; border-left: 5px solid #EF4444; padding: 15px; border-radius: 8px; margin-bottom: 0.8rem; }}"
        f".chain-box {{ background-color: {card}; border: 1px solid {border}; border-left: 5px solid #06B6D4; padding: 15px; border-radius: 8px; margin-bottom: 1rem; }}"
        f".erp-card {{ background-color: {card}; border: 1px solid {border}; padding: 10px 12px; border-radius: 8px; margin-bottom: 8px; font-size: 0.86rem; width: 100%; }}"
        f".mono {{ font-family: 'JetBrains Mono', monospace; color: #06B6D4; font-weight: 600; }}"
        f"div[data-testid='stCheckbox'] {{ width: 100% !important; }}"
        f"div[data-testid='stCheckbox'] label {{ width: 100% !important; display: flex !important; align-items: flex-start !important; padding: 10px 12px; background: {card}; border: 1px solid {border}; border-radius: 8px; margin-bottom: 6px; min-height: 48px; box-sizing: border-box; }}"
        f"div[data-testid='stCheckbox'] label > div:last-child {{ width: 100% !important; }}"
        f"div[data-testid='stCheckbox'] label p {{ white-space: normal !important; overflow: visible !important; text-overflow: unset !important; line-height: 1.45 !important; }}"
        f"</style>",
        unsafe_allow_html=True,
    )

def detect_sensor_columns(df: pd.DataFrame) -> list[str]:
    ignore = ("rul", "id", "index", "unnamed", "step", "row")
    sensors = []
    for col in df.columns:
        if any(k in col.lower() for k in ignore):
            continue
        series = pd.to_numeric(df[col], errors="coerce")
        if series.notna().sum() >= max(2, int(len(df) * 0.5)) and series.nunique() > 1:
            sensors.append(col)
    return sensors

def make_gauge(title: str, value: float, min_val: float, max_val: float, warn_val: float, crit_val: float, unit: str):
    bar_color = "#10B981" if value < warn_val else ("#F59E0B" if value < crit_val else "#EF4444")
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=value,
        number={"suffix": f" {unit}", "font": {"size": 21, "color": "#06B6D4", "family": "JetBrains Mono"}},
        title={"text": title, "font": {"size": 13, "color": "#94A3B8"}},
        gauge={
            "axis": {"range": list((min_val, max_val)), "tickcolor": "#64748B"},
            "bar": {"color": bar_color},
            "bgcolor": "#0F172A",
            "borderwidth": 1,
            "bordercolor": "#334155",
            "steps": [
                {"range": list((min_val, warn_val)), "color": "rgba(16, 185, 129, 0.15)"},
                {"range": list((warn_val, crit_val)), "color": "rgba(245, 158, 11, 0.2)"},
                {"range": list((crit_val, max_val)), "color": "rgba(239, 68, 68, 0.25)"},
            ],
        },
    ))
    fig.update_layout(height=210, margin=dict(l=30, r=30, t=45, b=15), paper_bgcolor="rgba(0,0,0,0)")
    return fig

def make_sync_timeline_chart(df: pd.DataFrame):
    plot_df = df.copy().reset_index(drop=True)
    time_col = next((c for c in ["Time", "timestamp", "Timestamp", "time", "datetime"] if c in plot_df.columns), None)
    x_vals = plot_df[time_col].astype(str).tolist() if time_col else [str(i) for i in range(len(plot_df))]
    sensors = detect_sensor_columns(plot_df)[:4]
    colors = ["#EF4444", "#06B6D4", "#F59E0B", "#10B981"]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    for idx, col in enumerate(sensors):
        y_vals = pd.to_numeric(plot_df[col], errors="coerce").tolist()
        fig.add_trace(
            go.Scatter(x=x_vals, y=y_vals, name=col, mode="lines+markers", marker=dict(size=4), line=dict(color=colors[idx % len(colors)], width=2.5)),
            secondary_y=(idx >= 2),
        )
    err_col = next((c for c in ["Error_Code", "fault_code", "status", "state"] if c in plot_df.columns), None)
    if err_col:
        codes = plot_df[err_col].astype(str).tolist()
        for i in range(len(codes)):
            if i == 0 or codes[i] != codes[i - 1]:
                if any(k in codes[i].upper() for k in ["WARN", "ALARM", "FAULT", "ERR", "DEGRADED"]):
                    clr = "#F59E0B" if ("WARN" in codes[i].upper() or "DEGRADED" in codes[i].upper()) else "#EF4444"
                    fig.add_vline(x=i, line_dash="dash", line_color=clr, annotation_text=codes[i], annotation_position="top left", annotation_font_color=clr)
    fig.update_layout(height=330, margin=dict(l=10, r=10, t=35, b=10), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(30,41,59,0.5)", legend=dict(orientation="h", y=1.15), xaxis=dict(type="category", nticks=10))
    return fig

@st.cache_data(ttl=3600)
def get_live_usd_inr() -> tuple[float, str]:
    try:
        req = urllib.request.Request("https://er-api.com", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            rate = float(json.loads(resp.read().decode("utf-8"))["rates"]["INR"])
            return rate, "Live FX (er-api.com)"
    except Exception:
        return 84.50, "Cached FX"

@st.cache_data(ttl=3600)
def estimate_unknown_part_inr(part_desc: str, groq_key: str) -> float:
    if not groq_key:
        return 6500.0
    try:
        g_client = Groq(api_key=groq_key.strip())
        models = [m.id for m in g_client.models.list().data if "llama" in m.id.lower() or "qwen" in m.id.lower()]
        m_id = next(iter(models)) if models else "llama-3.1-8b-instant"
        chat = g_client.chat.completions.create(
            model=m_id,
            messages=[{"role": "user", "content": f"Estimate realistic industrial MRO replacement price in Indian Rupees (INR) for: '{part_desc}'. Return ONLY a single integer number, no text."}],
            temperature=0.0,
        )
        digits = re.findall(r"\d+", next(iter(chat.choices)).message.content.replace(",", ""))
        return float(next(iter(digits))) if digits else 6500.0
    except Exception:
        return 6500.0

def enrich_erp_parts(parts: list, pricing_mode: str = "Auto 3-Tier Cascade", groq_key: str = "") -> tuple[list[dict], float, float, str]:
    usd_inr, fx_source = get_live_usd_inr()
    erp_master = {
        "R928006755": ("Bin H-04 (SAP PM)", "In Stock (6 units)", 8450.0),
        "R900012489": ("Bin H-01 (SAP PM)", "In Stock (48 pcs)", 680.0),
        "R900945112": ("Bin H-02 (SAP PM)", "In Stock (15 kits)", 1950.0),
        "R928005891": ("Bin H-06 (SAP PM)", "In Stock (9 units)", 6200.0),
        "R902210450": ("Lube Bay 1 (SAP PM)", "In Stock (420 L)", 790.0),
        "1622-3651-80": ("Bin C-14 (ERPNext)", "In Stock (3 units)", 34800.0),
        "1613-9032-00": ("Bin C-03 (ERPNext)", "In Stock (11 sets)", 4650.0),
        "1625-7526-00": ("Bin C-08 (ERPNext)", "In Stock (18 units)", 5100.0),
        "2901-1701-00": ("Lube Bay 2 (ERPNext)", "In Stock (210 L)", 920.0),
        "1613-7407-00": ("Bin C-02 (ERPNext)", "Low Stock (2 units)", 4300.0),
    }
    mro_categories = [
        (["o-ring", "seal", "gasket", "viton"], "Moglix B2B MRO", "24h Dispatch", 1100.0),
        (["strainer", "100-mesh", "suction"], "Bosch Rexroth India", "In Stock (Pune WH)", 8200.0),
        (["filter", "cartridge", "element"], "Moglix B2B MRO", "24h Dispatch", 5600.0),
        (["oil", "fluid", "lubricant", "vg 46", "xtend"], "Moglix Industrial Lubes", "In Stock (20L Pail)", 850.0),
        (["fan", "motor", "assembly", "impeller"], "Atlas Copco e-Shop IN", "2-Day Air", 33500.0),
        (["belt", "coupling"], "Moglix B2B MRO", "24h Dispatch", 4400.0),
    ]
    enriched, base_inr = [], 0.0
    for p in parts:
        low = p.lower()
        liters_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:l|liter|liters)\b", low)
        qty = float(liters_match.group(1)) if liters_match else 1.0
        exact_sku = next((sku for sku in erp_master if sku.lower() in low), None)

        if exact_sku and "MRO" not in pricing_mode:
            bin_loc, stock, unit_inr = erp_master[exact_sku]
            item_inr = unit_inr * qty
            tag = "ERP Contract Price (INR)"
        else:
            cat_match = next((r for r in mro_categories if any(k in low for k in next(iter(r)))), None)
            if cat_match:
                _, bin_loc, stock, unit_inr = cat_match
                item_inr = unit_inr * qty
                tag = "MRO Catalog Benchmark (INR)"
            else:
                bin_loc, stock = "Web Grounded Lookup", "Est. 3-5 Days"
                item_inr = estimate_unknown_part_inr(p, groq_key) * qty
                tag = "Est. Market Price (INR)"
        base_inr += item_inr
        enriched.append({"part": p, "bin": bin_loc, "stock": stock, "inr": item_inr, "tag": tag})

    gst_inr = base_inr * 1.18
    return enriched, base_inr, gst_inr, f"1 USD = INR {usd_inr:.2f} ({fx_source})"

def build_work_order_csv(asset_id: str, r: dict, clean_steps: list) -> str:
    rows = [
        {"Field": "Timestamp", "Value": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
        {"Field": "Asset_ID", "Value": asset_id},
                {"Field": "Severity", "Value": r["severity"].upper()},
        {"Field": "Fault_Title", "Value": r["fault_title"]},
        {"Field": "Major_Root_Cause", "Value": r["major_root_cause"]},
        {"Field": "Detailed_Explanation", "Value": r["detailed_explanation"]},
        {"Field": "Reference", "Value": r["manual_reference"]},
        {"Field": "Est_Downtime_Hrs", "Value": r["estimated_downtime_hours"]},
        {"Field": "Required_Parts", "Value": "; ".join(r["required_parts"])},
    ]
    for i, s in enumerate(clean_steps, 1):
        rows.append({"Field": f"Step_{i}", "Value": s})
    return pd.DataFrame(rows).to_csv(index=False)

def build_cmms_json(asset_id: str, r: dict, clean_steps: list, tech_name: str) -> str:
    payload = {
        "cmms_schema": "SAP_PM_MAXIMO_V2",
        "work_order_id": f"WO-{datetime.now().strftime('%Y%m%d-%H%M')}",
        "asset_id": asset_id,
        "priority": "1_EMERGENCY" if r["severity"].lower() == "critical" else "2_URGENT",
        "fault_summary": r["fault_title"],
        "root_cause": r["major_root_cause"],
        "technical_analysis": r["detailed_explanation"],
        "manual_citation": r["manual_reference"],
        "estimated_hours": r["estimated_downtime_hours"],
        "assigned_technician": tech_name or "Unassigned",
        "operations": [{"op_no": i * 10, "description": s, "loto_required": i == 1} for i, s in enumerate(clean_steps, 1)],
        "materials": r["required_parts"],
    }
    return json.dumps(payload, indent=2)

def safe_txt(val) -> str:
    s = str(val).replace("\u2014", "-").replace("\u2013", "-").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u20b9", "INR ")
    return s.encode("latin-1", "replace").decode("latin-1")

def build_work_order_pdf(asset_id: str, r: dict, clean_steps: list, tech_name: str = "") -> bytes:
    pdf = FPDF()
    pdf.add_page()
    w = pdf.epw
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(w, 10, safe_txt(f"MECHGUARD SHOP-FLOOR JOB PACKET | {asset_id}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(w, 6, safe_txt(f"Issued: {datetime.now().strftime('%Y-%m-%d %H:%M')} | Severity: {r['severity'].upper()} | Tech: {tech_name or 'Pending Sign-Off'}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(w, 6, safe_txt(f"Citation: {r['manual_reference']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    for heading, body in [("1. MAJOR ROOT CAUSE", r["major_root_cause"]), ("2. DETAILED EXPLANATION", r["detailed_explanation"])]:
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(w, 7, heading, new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(w, 5, safe_txt(body), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(w, 7, "3. ERP SPARE PARTS & MATERIALS", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for part in r["required_parts"]:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(w, 5, safe_txt(f"- {part}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(w, 7, "4. LOTO-GATED TECHNICIAN CHECKLIST", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for i, step in enumerate(clean_steps, 1):
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(w, 5, safe_txt(f"[ ] Step {i}: {step}"), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
 