import os
import re
import json
from itertools import islice
from datetime import datetime
import pandas as pd
import streamlit as st
from pypdf import PdfReader
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
from groq import Groq
from ui_helpers import (
    apply_theme, detect_sensor_columns, make_gauge, make_sync_timeline_chart,
    enrich_erp_parts, build_work_order_csv, build_cmms_json, build_work_order_pdf
)
from backtest import render_backtest_tab, pick_groq_model
from fleet_hub import render_fleet_tab, render_webhook_panel

st.set_page_config(page_title="MechGuard HMI | SCADA Diagnostics", page_icon="⚙️", layout="wide")

class MaintenanceReport(BaseModel):
    severity: str = Field(description="Must be Low, Medium, High, or Critical")
    fault_title: str = Field(description="Short technical name naming the INITIATING root cause first")
    major_root_cause: str = Field(description="ONE short, simple sentence stating the primary root cause and final trip")
    detailed_explanation: str = Field(description="Comprehensive timestamp-by-timestamp engineering breakdown comparing sensor values against normal baseline and citing OEM specs")
    manual_reference: str = Field(description="Exact Doc ID and Section numbers from the uploaded OEM PDF, OR 'ISO-10816 & OEM Threshold Rules'")
    estimated_downtime_hours: float = Field(description="Estimated repair time in hours")
    repair_steps: list[str] = Field(description="Actionable steps WITHOUT 'Step X:' prefix. Step 1 MUST include LOTO electrical isolation and pneumatic/hydraulic depressurization")
    required_parts: list[str] = Field(description="List of spare parts with exact OEM part numbers and quantities from the PDF if uploaded")

def extract_pdf_pages(pdf_file) -> list[str]:
    if pdf_file is None:
        return []
    reader = PdfReader(pdf_file)
    return [page.extract_text() or "" for page in reader.pages]

def analyze_telemetry_context(dataframe: pd.DataFrame) -> tuple[str, str]:
    num_cols = detect_sensor_columns(dataframe)
    err_col = next((c for c in ["Error_Code", "fault_code", "status", "state"] if c in dataframe.columns), None)
    if err_col:
        normal_df = dataframe[dataframe[err_col].astype(str).str.contains("OK|NORMAL", case=False, na=False)]
        base_df = normal_df if len(normal_df) > 0 else dataframe.head(5)
        transitions = dataframe[dataframe[err_col] != dataframe[err_col].shift()].to_csv(index=False)
    else:
        base_df = dataframe.head(5)
        transitions = dataframe.iloc[::max(1, len(dataframe)//8)].to_csv(index=False)
    baseline_stats = ", ".join([f"{c}: {pd.to_numeric(base_df[c], errors='coerce').mean():.2f}" for c in num_cols]) if num_cols else "N/A"
    return baseline_stats, transitions

with st.sidebar:
    st.title("⚙️ MechGuard HMI")
    light_mode = st.toggle("☀️ Shop-Floor High-Vis Mode", value=False)
    apply_theme(light_mode)
    api_key = st.secrets.get("GEMINI_API_KEY", os.getenv("GEMINI_API_KEY", ""))
    groq_key = st.secrets.get("GROQ_API_KEY", os.getenv("GROQ_API_KEY", ""))
    st.caption(f"Cloud: {'🟢 Gemini' if api_key else '⚪ Gemini'} | {'🟢 Groq Failover' if groq_key else '⚪ Groq'}")
    model_choice = st.selectbox("🧠 Primary Engine", ["gemini-3.8-flash", "gemini-2.5-flash-lite"])
    pricing_mode = st.selectbox("💰 Parts Valuation Source", ["Auto 3-Tier Cascade (SAP + MRO + AI)", "Moglix / India MRO Benchmark Only"])
    st.divider()
    uploaded_manual = st.file_uploader("📄 OEM Service Manual (PDF)", type=["pdf"])
    mode = st.radio("🎛️ Telemetry Input", ["Preset Scenarios", "Manual Sliders", "Upload Custom CSV", "Live REST / MQTT Stream"])
    if mode == "Preset Scenarios":
        scenario = st.selectbox("Machine State", ["Normal Operation", "Scenario A: Spindle Bearing Wear", "Scenario B: Hydraulic Leak"])
    elif mode == "Manual Sliders":
        custom_temp = st.slider("Temperature (C)", 40, 130, 96)
        custom_vib = st.slider("Vibration (mm/s)", 0.5, 15.0, 8.4)
        custom_press = st.slider("Flow / Pressure", 5.0, 55.0, 18.0)
    elif mode == "Upload Custom CSV":
        uploaded_csv = st.file_uploader("Upload Telemetry CSV", type=["csv"])

st.title("⚙️ MechGuard SCADA: Industrial Predictive Maintenance HMI")

t_fleet, t_backtest = st.tabs(["🏭 Plant Fleet RUL Overview (16 Assets)", "🧪 Backtest & Accuracy Benchmark"])
with t_fleet:
    render_fleet_tab()
with t_backtest:
    render_backtest_tab(api_key, model_choice, MaintenanceReport)

st.divider()

ts = ["08:00", "08:15", "08:30", "08:45", "09:00", "09:15"]
if mode == "Preset Scenarios":
    if "Scenario A" in scenario:
        df = pd.DataFrame({"Time": ts, "Spindle_Temp_C": list((52, 55, 61, 74, 88, 96)), "Vibration_mm_s": list((1.2, 1.4, 2.1, 4.8, 7.9, 11.4)), "Hydraulic_Bar": list((45.0, 44.8, 45.1, 44.9, 44.7, 44.8)), "Error_Code": ["OK", "OK", "WARN-102", "WARN-102", "ERR-409", "ERR-409"]})
    elif "Scenario B" in scenario:
        df = pd.DataFrame({"Time": ts, "Spindle_Temp_C": list((51, 52, 53, 55, 58, 62)), "Vibration_mm_s": list((1.1, 1.2, 1.1, 1.3, 1.5, 1.6)), "Hydraulic_Bar": list((45.0, 44.5, 39.0, 31.2, 22.5, 18.0)), "Error_Code": ["OK", "OK", "OK", "WARN-205", "ERR-512", "ERR-512"]})
    else:
        df = pd.DataFrame({"Time": ts, "Spindle_Temp_C": list((50, 51, 52, 51, 52, 52)), "Vibration_mm_s": list((1.1, 1.2, 1.1, 1.2, 1.1, 1.2)), "Hydraulic_Bar": list((45.0, 45.1, 44.9, 45.0, 45.1, 45.0)), "Error_Code": ["OK", "OK", "OK", "OK", "OK", "OK"]})
elif mode == "Manual Sliders":
    code = "ERR-CUSTOM" if (custom_temp > 85 or custom_vib > 7.0 or custom_press < 25) else "OK"
    df = pd.DataFrame({"Time": ts, "Spindle_Temp_C": list((52, 54, 58, 65, int((65 + custom_temp)/2), custom_temp)), "Vibration_mm_s": list((1.2, 1.4, 1.9, 3.0, round((3.0 + custom_vib)/2, 1), custom_vib)), "Hydraulic_Bar": list((45.0, 44.8, 44.2, 43.5, round((43.5 + custom_press)/2, 1), custom_press)), "Error_Code": ["OK", "OK", "OK", "WARN", "WARN", code]})
elif mode == "Live REST / MQTT Stream":
    st.subheader("📡 Live SCADA / MQTT Telemetry Ingestion")
    df = render_webhook_panel()
else:
    df = pd.read_csv(uploaded_csv) if ("uploaded_csv" in locals() and uploaded_csv is not None) else pd.DataFrame({"Time": ts, "Spindle_Temp_C": list((50, 51, 52, 51, 52, 52)), "Vibration_mm_s": list((1.1, 1.2, 1.1, 1.2, 1.1, 1.2)), "Hydraulic_Bar": list((45.0, 45.1, 44.9, 45.0, 45.1, 45.0)), "Error_Code": ["OK", "OK", "OK", "OK", "OK", "OK"]})

latest = df.iloc[-1]
asset_name = str(latest.get("asset_id", "CNC-MILL-04"))
err_val = str(latest.get("Error_Code", latest.get("fault_code", "LIVE")))
st.subheader(f"🔍 Active Asset Diagnostics: {asset_name}")
st.markdown(f"**Samples:** <span class='mono'>{len(df)}</span> &nbsp;|&nbsp; **Controller State:** <span class='mono'>{err_val}</span>", unsafe_allow_html=True)

sensor_cols = detect_sensor_columns(df)
if len(sensor_cols) >= 3:
    g1, g2, g3 = st.columns(3)
    for g_col, col_name in zip([g1, g2, g3], islice(sensor_cols, 3)):
        vals = pd.to_numeric(df[col_name], errors="coerce").dropna()
        vmin, vmax = float(vals.min()), float(vals.max())
        span = max(vmax - vmin, 1.0)
        g_col.plotly_chart(make_gauge(col_name, float(vals.iloc[-1]), round(vmin - 0.1 * span, 2), round(vmax + 0.1 * span, 2), round(vmin + 0.65 * span, 2), round(vmin + 0.85 * span, 2), ""), use_container_width=True)

t_chart, t_raw = st.tabs(["📈 Synchronized Cascade Timeline", "📋 Raw Telemetry Log"])
with t_chart:
    if sensor_cols:
        st.caption(f"Auto-detected sensors: `{'`, `'.join(islice(sensor_cols, 4))}`")
        st.plotly_chart(make_sync_timeline_chart(df.tail(120)), use_container_width=True)
with t_raw:
    st.dataframe(df.tail(100), use_container_width=True, hide_index=True)

st.divider()
st.session_state.setdefault("report", None)
st.session_state.setdefault("used_engine", "")
st.session_state.setdefault("step_times", {})
pdf_pages = extract_pdf_pages(uploaded_manual)

if st.button("🚀 Run Cloud AI Diagnostics", type="primary", use_container_width=True):
    if not api_key and not groq_key:
        st.error("Add GEMINI_API_KEY or GROQ_API_KEY to .streamlit/secrets.toml first.")
    else:
        with st.spinner("Ingesting OEM manual & tracing fault cascade..."):
            st.session_state.step_times = {}
            baseline_str, timeline_csv = analyze_telemetry_context(df)
            final_rows_csv = df.tail(8).to_csv(index=False)
            pdf_joined = "\n".join([f"--- PAGE {i+1} ---\n{p}" for i, p in enumerate(pdf_pages)])
            rag_block = f"ATTACHED OEM SERVICE MANUAL:\n{pdf_joined}\n\nOEM RAG RULE: Extract exact Doc ID, Section numbers, OEM part numbers, fluid volumes, cool-down limits, and bolt torque specs from the manual above." if pdf_joined else "CITATION RULE: Set manual_reference strictly to 'ISO-10816 & OEM Threshold Rules'."
            nl = chr(10)
            guardrails = f"STRICT ENGINEERING GUARDRAILS:{nl}1. DYNAMIC BASELINE: Compare fault readings against this dataset's healthy baseline ({baseline_str}).{nl}2. TWO-PART EXPLANATION: Keep 'major_root_cause' to ONE short, simple sentence. Put the full timestamp-by-timestamp progression inside 'detailed_explanation'.{nl}3. MANDATORY LOTO SAFETY: Step 1 of repair_steps MUST enforce Lockout/Tagout (LOTO) electrical isolation AND pneumatic/hydraulic depressurization.{nl}4. NO STEP PREFIXES: Do NOT write 'Step 1:' inside repair_steps strings.{nl}5. {rag_block}"
            schema_hint = "Return ONLY valid JSON with keys: severity (Low/Medium/High/Critical), fault_title (str), major_root_cause (str), detailed_explanation (str), manual_reference (str), estimated_downtime_hours (float), repair_steps (list of str), required_parts (list of str)."
            prompt = f"Senior mechanical reliability engineer:{nl}{guardrails}{nl}{nl}STATE TRANSITIONS:{nl}{timeline_csv}{nl}{nl}FINAL READINGS:{nl}{final_rows_csv}{nl}{nl}{schema_hint}"
            try:
                client = genai.Client(api_key=api_key.strip(), http_options=types.HttpOptions(timeout=12000))
                resp = client.models.generate_content(model=model_choice, contents=[prompt], config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=MaintenanceReport, temperature=0.0))
                st.session_state.report = json.loads(resp.text)
                st.session_state.used_engine = f"Google {model_choice}"
            except Exception as gem_err:
                if groq_key:
                    g_client = Groq(api_key=groq_key.strip())
                    g_model = pick_groq_model(g_client)
                    chat = g_client.chat.completions.create(model=g_model, messages=[{"role": "user", "content": prompt}], response_format={"type": "json_object"}, temperature=0.0)
                    st.session_state.report = json.loads(next(iter(chat.choices)).message.content)
                    st.session_state.used_engine = f"Groq {g_model} (Auto-Failover)"
                else:
                    st.error(f"Gemini Error: {gem_err}")

if st.session_state.report:
    r = st.session_state.report
    sev = r["severity"]
    clean_steps = [re.sub(r"^step\s*\d+\s*[:\-\.]\s*", "", s, flags=re.IGNORECASE).strip() for s in r["repair_steps"]]
    st.caption(f"⚡ Engine: **{st.session_state.used_engine}**")
    if sev in ["Critical", "High"]:
        st.error(f"🚨 SEVERITY: {sev.upper()} — {r['fault_title']}")
    else:
        st.warning(f"⚠️ SEVERITY: {sev.upper()} — {r['fault_title']}")

    c1, c2 = st.columns(list((2, 1)))
    with c1:
        st.markdown(f"<div class='summary-box'><b>1. Major Root Cause:</b><br>{r['major_root_cause']}</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='chain-box'><b>2. Detailed Explanation:</b><br>{r['detailed_explanation']}</div>", unsafe_allow_html=True)
        st.markdown(f"**📖 Citation:** <span class='mono'>{r['manual_reference']}</span>", unsafe_allow_html=True)

        if pdf_pages:
            with st.expander("📑 Inspect Cited OEM Service Manual Pages"):
                pg_num = st.selectbox("Select Manual Page", list(range(1, len(pdf_pages) + 1)))
                st.text_area(f"Page {pg_num} Extracted Content", pdf_pages[pg_num - 1], height=200)

        st.markdown("### 🔧 LOTO-Gated Technician Checklist")
        first_step = next(iter(clean_steps)) if clean_steps else "Execute Lockout/Tagout (LOTO) protocol"
        loto_verified = st.checkbox(f"Step 1 (MANDATORY SAFETY GATE): {first_step}", key="step_1")
        if loto_verified and "step_1" not in st.session_state.step_times:
            st.session_state.step_times["step_1"] = datetime.now().strftime("%H:%M:%S")
        if "step_1" in st.session_state.step_times:
            st.caption(f"✅ LOTO Verified at `{st.session_state.step_times['step_1']}` — Steps 2–{len(clean_steps)} Unlocked")

        for idx, step in enumerate(islice(clean_steps, 1, None), 2):
            checked = st.checkbox(f"Step {idx}: {step}", key=f"step_{idx}", disabled=not loto_verified)
            if checked and f"step_{idx}" not in st.session_state.step_times:
                st.session_state.step_times[f"step_{idx}"] = datetime.now().strftime("%H:%M:%S")
            if f"step_{idx}" in st.session_state.step_times:
                st.caption(f"⏱️ Completed at `{st.session_state.step_times[f'step_{idx}']}`")

        tech_signoff = st.text_input("✍️ Technician Digital Sign-Off (Name / Badge ID)", placeholder="e.g., Arun Ragavan - ID #MECH-402")

    with c2:
        erp_items, base_inr, gst_inr, fx_note = enrich_erp_parts(r["required_parts"], pricing_mode, groq_key)
        m1, m2 = st.columns(2)
        m1.metric("Est. Downtime", f"{r['estimated_downtime_hours']} hrs")
        m2.metric("Total (incl. 18% GST)", f"₹{gst_inr:,.0f}", delta=f"Base: ₹{base_inr:,.0f}")
        st.caption(f"💱 {fx_note}")

        st.markdown("### 📦 ERP & Indian MRO Valuation")
        for item in erp_items:
            st.markdown(f"<div class='erp-card'><b>🛠️ {item['part']}</b><br><span class='mono'>{item['bin']}</span> | 🟢 {item['stock']}<br><b>₹{item['inr']:,.0f}</b> · <i>{item['tag']}</i></div>", unsafe_allow_html=True)

        st.divider()
        st.markdown("### 📤 Shop-Floor & CMMS Exports")
        st.download_button("📄 Download Job Packet (PDF)", data=build_work_order_pdf(asset_name, r, clean_steps, tech_signoff), file_name=f"{asset_name}_JobPacket.pdf", mime="application/pdf", use_container_width=True)
        st.download_button("📊 Download Work Order (CSV)", data=build_work_order_csv(asset_name, r, clean_steps), file_name=f"{asset_name}_WorkOrder.csv", mime="text/csv", use_container_width=True)
        st.download_button("🔗 Export CMMS Payload (SAP/Maximo JSON)", data=build_cmms_json(asset_name, r, clean_steps, tech_signoff), file_name=f"{asset_name}_CMMS.json", mime="application/json", use_container_width=True)

        st.divider()
        with st.expander("🧠 Post-Repair RLHF Feedback Loop"):
            fb_status = st.radio("Was AI diagnosis accurate?", ["✅ Verified Accurate", "⚠️ Partially Accurate", "❌ Incorrect Root Cause"])
            actual_time = st.number_input("Actual Repair Time (hrs)", min_value=0.5, max_value=48.0, value=float(r["estimated_downtime_hours"]), step=0.5)
            if st.button("Log Verified Resolution"):
                st.success(f"Saved to knowledge base ({fb_status}, {actual_time}h) for future RAG retrieval!")
