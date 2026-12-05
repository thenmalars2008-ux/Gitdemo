import random
from datetime import datetime
import pandas as pd
import streamlit as st

def get_plant_fleet() -> pd.DataFrame:
    assets = [
        {"Asset_ID": "PRESS-HYD-07", "Type": "Hydraulic Press", "Zone": "Bay-1", "RUL_Hrs": 0.0, "Temp_C": 98.4, "Vib_mms": 8.9, "Status": "CRITICAL"},
        {"Asset_ID": "COMP-GA90-02", "Type": "Screw Compressor", "Zone": "Utility", "RUL_Hrs": 2.5, "Temp_C": 106.2, "Vib_mms": 6.8, "Status": "WARNING"},
        {"Asset_ID": "TURB-STM-01", "Type": "Steam Turbine", "Zone": "Powerhouse", "RUL_Hrs": 6.0, "Temp_C": 114.0, "Vib_mms": 5.4, "Status": "WARNING"},
        {"Asset_ID": "CHIL-CEN-03", "Type": "Centrifugal Chiller", "Zone": "HVAC-N", "RUL_Hrs": 14.5, "Temp_C": 49.2, "Vib_mms": 4.1, "Status": "WARNING"},
        {"Asset_ID": "PUMP-HYD-09", "Type": "Axial Piston Pump", "Zone": "Bay-1", "RUL_Hrs": 48.0, "Temp_C": 64.0, "Vib_mms": 2.8, "Status": "HEALTHY"},
        {"Asset_ID": "CNC-MILL-04", "Type": "5-Axis CNC Mill", "Zone": "Machining", "RUL_Hrs": 112.0, "Temp_C": 55.1, "Vib_mms": 1.6, "Status": "HEALTHY"},
        {"Asset_ID": "COMP-GA90-01", "Type": "Screw Compressor", "Zone": "Utility", "RUL_Hrs": 185.0, "Temp_C": 78.0, "Vib_mms": 1.9, "Status": "HEALTHY"},
        {"Asset_ID": "PUMP-COOL-02", "Type": "Coolant Booster", "Zone": "Machining", "RUL_Hrs": 240.0, "Temp_C": 44.5, "Vib_mms": 1.4, "Status": "HEALTHY"},
        {"Asset_ID": "TURB-GAS-02", "Type": "Backup Gas Turbine", "Zone": "Powerhouse", "RUL_Hrs": 310.0, "Temp_C": 82.3, "Vib_mms": 2.1, "Status": "HEALTHY"},
        {"Asset_ID": "CHIL-SCR-01", "Type": "Screw Chiller", "Zone": "HVAC-S", "RUL_Hrs": 390.0, "Temp_C": 41.8, "Vib_mms": 1.3, "Status": "HEALTHY"},
        {"Asset_ID": "PUMP-FEED-05", "Type": "Boiler Feed Pump", "Zone": "Powerhouse", "RUL_Hrs": 450.0, "Temp_C": 68.4, "Vib_mms": 1.8, "Status": "HEALTHY"},
        {"Asset_ID": "CNC-LATH-08", "Type": "CNC Turning Center", "Zone": "Machining", "RUL_Hrs": 520.0, "Temp_C": 51.0, "Vib_mms": 1.2, "Status": "HEALTHY"},
        {"Asset_ID": "COMP-AIR-04", "Type": "Oil-Free Compressor", "Zone": "Cleanroom", "RUL_Hrs": 610.0, "Temp_C": 71.2, "Vib_mms": 1.5, "Status": "HEALTHY"},
        {"Asset_ID": "CHIL-ABS-02", "Type": "Absorption Chiller", "Zone": "HVAC-N", "RUL_Hrs": 740.0, "Temp_C": 39.5, "Vib_mms": 1.1, "Status": "HEALTHY"},
        {"Asset_ID": "PUMP-SUMP-11", "Type": "Submersible Pump", "Zone": "Effluent", "RUL_Hrs": 890.0, "Temp_C": 36.2, "Vib_mms": 1.3, "Status": "HEALTHY"},
        {"Asset_ID": "PRESS-HYD-03", "Type": "Hydraulic Press", "Zone": "Bay-2", "RUL_Hrs": 960.0, "Temp_C": 53.8, "Vib_mms": 1.7, "Status": "HEALTHY"},
    ]
    return pd.DataFrame(assets).sort_values("RUL_Hrs", ascending=True).reset_index(drop=True)

def render_fleet_tab():
    st.subheader("🏭 Multi-Asset Plant RUL Command Grid (16 Critical Assets)")
    st.caption("Sorted automatically by Remaining Useful Life (RUL) so supervisors prioritize imminent trips first.")
    fleet_df = get_plant_fleet()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Monitored Assets", len(fleet_df))
    c2.metric("Critical / Tripped", int((fleet_df["Status"] == "CRITICAL").sum()), delta="Immediate LOTO", delta_color="inverse")
    c3.metric("Degraded / Warning", int((fleet_df["Status"] == "WARNING").sum()), delta="Schedule < 24h", delta_color="off")
    c4.metric("Healthy Fleet", int((fleet_df["Status"] == "HEALTHY").sum()), delta="Nominal")

    cols = st.columns(4)
    for idx, row in fleet_df.iterrows():
        icon = "🔴" if row["Status"] == "CRITICAL" else ("🟡" if row["Status"] == "WARNING" else "🟢")
        border = "#EF4444" if row["Status"] == "CRITICAL" else ("#F59E0B" if row["Status"] == "WARNING" else "#334155")
        with cols[idx % 4]:
            st.markdown(
                f"<div style='background:#1E293B; border:1px solid {border}; border-left:5px solid {border}; padding:11px 12px; border-radius:8px; margin-bottom:10px; min-height:112px; display:flex; flex-direction:column; justify-content:space-between;'>"
                f"<div><b>{icon} {row['Asset_ID']}</b><br><span style='font-size:0.8rem; color:#94A3B8;'>{row['Type']} · {row['Zone']}</span></div>"
                f"<div style='font-size:0.84rem; white-space:nowrap;'><span class='mono'>RUL: {row['RUL_Hrs']}h</span> | {row['Temp_C']}°C | {row['Vib_mms']} mm/s</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

def render_webhook_panel() -> pd.DataFrame:
    st.info("🔌 **Live SCADA Ingestion Endpoint:** `POST https://mechguard-api.cloud` &nbsp;|&nbsp; **MQTT Topic:** `plant/facility-01/+/telemetry`")
    st.session_state.setdefault("mqtt_buffer", [
        {"Time": "18:40:00", "asset_id": "TURB-STM-01", "Temp_C": 91.2, "Vib_mms": 3.8, "Pressure_Bar": 38.5, "Error_Code": "OK"},
        {"Time": "18:41:00", "asset_id": "TURB-STM-01", "Temp_C": 99.6, "Vib_mms": 4.9, "Pressure_Bar": 31.0, "Error_Code": "WARN_LUBE_PRESS_DROP"},
        {"Time": "18:42:00", "asset_id": "TURB-STM-01", "Temp_C": 114.0, "Vib_mms": 6.4, "Pressure_Bar": 22.4, "Error_Code": "ALARM_BEARING_OVERTEMP"},
    ])
    w1, w2 = st.columns(list((1, 2)))
    with w1:
        stream_asset = st.selectbox("Target SCADA Stream", ["TURB-STM-01", "PRESS-HYD-07", "COMP-GA90-02", "CHIL-CEN-03"])
        if st.button("📡 Push Simulated MQTT Packet", use_container_width=True):
            last = st.session_state.mqtt_buffer[-1]
            new_t = round(last["Temp_C"] + random.uniform(2.5, 5.5), 1)
            new_v = round(last["Vib_mms"] + random.uniform(0.4, 1.1), 2)
            new_p = round(max(12.0, last["Pressure_Bar"] - random.uniform(2.0, 4.5)), 1)
            code = "FAULT_CRITICAL_TRIP" if (new_t > 115 or new_v > 7.0 or new_p < 18) else "WARN_DEGRADING"
            st.session_state.mqtt_buffer.append({"Time": datetime.now().strftime("%H:%M:%S"), "asset_id": stream_asset, "Temp_C": new_t, "Vib_mms": new_v, "Pressure_Bar": new_p, "Error_Code": code})
        with st.expander("📋 Sample cURL / JSON Payload"):
            st.code('curl -X POST https://mechguard-api.cloud -H "Content-Type: application/json" -d \'{"asset_id":"TURB-STM-01","temp_c":114.0,"vib_mms":6.4,"fault_code":"ALARM_BEARING_OVERTEMP"}\'', language="bash")
    with w2:
        live_df = pd.DataFrame(st.session_state.mqtt_buffer)
        st.dataframe(live_df, use_container_width=True, hide_index=True)
    return pd.DataFrame(st.session_state.mqtt_buffer)
