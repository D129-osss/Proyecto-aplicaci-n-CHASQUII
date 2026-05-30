import streamlit as st
import hashlib
import pandas as pd
import plotly.express as px
import os
import traceback
import time
from dashboard_telemetry import process_all_bins

# ======================================================
# CONFIG
# ======================================================
BASE_LOGS_PATH = r"C:\COSMOS4\projects\CHASQUI\Demo\outputs\logs"
BIN_PATH = BASE_LOGS_PATH

st.set_page_config(page_title="Mission Control", layout="wide")

# ======================================================
# AUTH
# ======================================================
def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

USERS = {
    "admin": {"password": hash_password("mission2026"), "role": "admin"},
    "operador": {"password": hash_password("control123"), "role": "operador"}
}

if "authenticated" not in st.session_state:
    st.session_state.authenticated = False

if "last_update" not in st.session_state:
    st.session_state.last_update = 0

# ======================================================
# LOGIN
# ======================================================
if not st.session_state.authenticated:
    st.title("🔐 Mission Control Login")
    user = st.text_input("Usuario")
    pw = st.text_input("Contraseña", type="password")

    if st.button("Acceder"):
        if user in USERS and USERS[user]["password"] == hash_password(pw):
            st.session_state.authenticated = True
            st.session_state.username = user
            st.session_state.role = USERS[user]["role"]
            st.rerun()
        else:
            st.error("Credenciales incorrectas")
    st.stop()

# ======================================================
# HEADER
# ======================================================
colA, colB, colC = st.columns([7,1,1])
colA.title("🛰 CONTROL DE MISIÓN CHASQUI II")

if colB.button("🔄 Actualizar"):
    st.session_state.last_update = pd.Timestamp.now()
    st.cache_data.clear()
    st.rerun()

if colC.button("Logout"):
    st.session_state.authenticated = False
    st.rerun()

st.sidebar.write(f"👤 Usuario: {st.session_state.username}")
st.sidebar.write(f"🎖 Rol: {st.session_state.role}")

# ======================================================
# VALIDAR ARCHIVOS
# ======================================================
if not os.path.exists(BIN_PATH):
    st.error("Ruta no existe")
    st.stop()

bin_files = sorted(
    [
        f for f in os.listdir(BIN_PATH)
        if f.endswith("tlm.bin") and os.path.getmtime(os.path.join(BIN_PATH, f)) > pd.Timestamp("2026-01-01").timestamp()
    ],
    key=lambda x: os.path.getmtime(os.path.join(BIN_PATH, x))
)

st.sidebar.write(f"📡 BIN usados: {len(bin_files)}")

if not bin_files:
    st.error("No hay archivos .bin")
    st.stop()

# ======================================================
# DATA LOADING
# ======================================================
@st.cache_data
def load_data(path, files, trigger):
    try:
        return process_all_bins(path, files)
    except Exception:
        st.error("Error en procesamiento")
        st.text(traceback.format_exc())
        return pd.DataFrame()

df = load_data(BIN_PATH, tuple(bin_files), st.session_state.last_update)

# ======================================================
# 🔥 CONVERSIÓN INTELIGENTE DE TEMPERATURAS
# ======================================================

def convert_temp(raw):
    return (
        91.394
        + (-0.08949 * raw)
        + (3.55e-05 * raw**2)
        + (-6.26e-09 * raw**3)
        + (1.89e-13 * raw**4)
    )

temp_targets = [
    "Temp_SP0",
    "Temp_SP1",
    "Temp_SP2",
    "Temp_Bat_TH1",
    "Temp_Bat_TH2",
    "Temp_CDH",
    "Temp_IF_card",
    "Temp_EPS"
]

for col in temp_targets:
    if col in df.columns:
        # 🔥 SOLO convertir si parece RAW (valores muy grandes)
        if df[col].mean() > 200:  
            df[col] = df[col].apply(convert_temp)

# ======================================================
# VALIDACIÓN
# ======================================================
if df is None or df.empty:
    st.error("❌ No hay datos procesados")
    st.stop()

if "timestamp" not in df.columns:
    st.error("❌ Datos corruptos: no existe timestamp")
    st.stop()

df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
df = df.dropna(subset=["timestamp"])

df = df[df["timestamp"] < pd.Timestamp.utcnow() + pd.Timedelta(days=1)]
df = df.sort_values("timestamp")

# ======================================================
# DEBUG TIEMPO REAL
# ======================================================
st.sidebar.markdown("## 🧠 Debug Tiempo Real")
st.sidebar.write(f"📊 Filas totales: {len(df)}")
st.sidebar.write(f"⏱ Último timestamp: {df['timestamp'].max()}")

now = pd.Timestamp.utcnow()
last_ts = df["timestamp"].max()

if (now - last_ts).total_seconds() > 10:
    st.sidebar.error("⚠️ DATOS CONGELADOS")
else:
    st.sidebar.success("✅ DATOS EN TIEMPO REAL")

# ======================================================
# FILTRO DE FECHA
# ======================================================
st.sidebar.header("📅 Filtro por Fecha")

min_date = df["timestamp"].min().date()
max_date = df["timestamp"].max().date()

date_input = st.sidebar.date_input(
    "Selecciona rango",
    [min_date, max_date]
)

# 🔥 FIX: soporta selección simple o rango
if isinstance(date_input, tuple):
    start_date, end_date = date_input
else:
    start_date = end_date = date_input

filtered_df = df[
    (df["timestamp"].dt.date >= start_date) &
    (df["timestamp"].dt.date <= end_date)
]

if filtered_df.empty:
    st.warning("No hay datos en ese rango")
    st.stop()

# ======================================================
# VARIABLES DINÁMICAS
# ======================================================
numeric_cols = df.select_dtypes(include="number").columns.tolist()
if "timestamp" in numeric_cols:
    numeric_cols.remove("timestamp")

variable = st.selectbox("Selecciona Variable", numeric_cols)

# ======================================================
# UNIDADES AUTOMÁTICAS
# ======================================================
unit = ""

if "volt" in variable.lower():
    unit = "V"
elif "curr" in variable.lower():
    unit = "A"
elif "temp" in variable.lower():
    unit = "°C"
elif "soc" in variable.lower():
    unit = "%"

# ======================================================
# LIMITES DINÁMICOS
# ======================================================
mean = filtered_df[variable].mean()
std = filtered_df[variable].std()

LOW_CRITICAL = mean - 3 * std
LOW_WARNING  = mean - 2 * std
HIGH_WARNING = mean + 2 * std
HIGH_CRITICAL = mean + 3 * std

# ======================================================
# ALERTAS
# ======================================================
critical = filtered_df[
    (filtered_df[variable] <= LOW_CRITICAL) |
    (filtered_df[variable] >= HIGH_CRITICAL)
]

warning = filtered_df[
    ((filtered_df[variable] > LOW_CRITICAL) & (filtered_df[variable] <= LOW_WARNING)) |
    ((filtered_df[variable] >= HIGH_WARNING) & (filtered_df[variable] < HIGH_CRITICAL))
]

# ======================================================
# PANEL ALERTAS
# ======================================================
st.sidebar.markdown("## 🚨 Panel de Alertas")
st.sidebar.metric("🔴 CRITICAL", len(critical))
st.sidebar.metric("🟡 WARNING", len(warning))

with st.sidebar.expander("Ver alertas del sistema"):
    if len(critical) == 0 and len(warning) == 0:
        st.success("✅ Sin alertas")
    else:
        for _, row in critical.tail(10).iterrows():
            st.error(f"{row['timestamp']} → {row[variable]:.2f} {unit}")
        for _, row in warning.tail(10).iterrows():
            st.warning(f"{row['timestamp']} → {row[variable]:.2f} {unit}")

# ======================================================
# MÉTRICAS
# ======================================================
col1, col2, col3, col4 = st.columns(4)

col1.metric("Último", f"{filtered_df[variable].iloc[-1]:.2f} {unit}")
col2.metric("Promedio", f"{filtered_df[variable].mean():.2f} {unit}")
col3.metric("Máximo", f"{filtered_df[variable].max():.2f} {unit}")
col4.metric("Mínimo", f"{filtered_df[variable].min():.2f} {unit}")

# ======================================================
# ESTADO
# ======================================================
st.success("🟢 Modo tiempo real activo")

# ======================================================
# GRÁFICA
# ======================================================
fig = px.line(
    filtered_df,
    x="timestamp",
    y=variable,
    template="plotly_dark"
)

fig.add_hline(y=LOW_CRITICAL, line_dash="dash", line_color="red")
fig.add_hline(y=LOW_WARNING, line_dash="dash", line_color="yellow")
fig.add_hline(y=HIGH_WARNING, line_dash="dash", line_color="yellow")
fig.add_hline(y=HIGH_CRITICAL, line_dash="dash", line_color="red")

st.plotly_chart(
    fig,
    width="stretch",
    key=f"main_{st.session_state.last_update}"
)

# ======================================================
# HISTOGRAMA
# ======================================================
fig_hist = px.histogram(filtered_df, x=variable)

st.plotly_chart(
    fig_hist,
    width="stretch",
    key=f"hist_{st.session_state.last_update}"
)

# ======================================================
# STATS ADMIN
# ======================================================
if st.session_state.role == "admin":
    st.subheader("📊 Estadísticas")
    st.dataframe(filtered_df.describe())

# ======================================================
# RESUMEN FINAL
# ======================================================
st.write(f"🔴 Total CRITICAL: {len(critical)}")
st.write(f"🟡 Total WARNING: {len(warning)}")

# ======================================================
# AUTO REFRESH
# ======================================================
time.sleep(3)
st.rerun()