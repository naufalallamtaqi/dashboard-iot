from collections import deque
from datetime import datetime, timedelta, timezone
import json, threading, time
import paho.mqtt.client as mqtt
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ===== PENGATURAN UTAMA =====
BROKER = "broker.emqx.io"
BASE = "sic8/naufalallamtaqi/a7x92"  # Ganti 'namakamu' dengan nama panggilanmu
STALE = 15
WIB = timezone(timedelta(hours=7))

st.set_page_config(page_title="Monitoring Sensor IoT", layout="wide")


@st.cache_resource
def mqtt_start():
  store = {
      "lock": threading.Lock(),
      "data": deque(maxlen=1000),
      "broker": False,
      "device": False,
      "last": None,
  }

  def on_connect(c, u, f, rc, *a):
    store["broker"] = rc == 0
    c.subscribe(f"{BASE}/#")

  def on_disconnect(c, u, *a):
    store["broker"] = False
    store["device"] = False

  def on_message(c, u, msg):
    payload = msg.payload.decode(errors="ignore")
    if msg.topic.endswith("/status"):
      store["device"] = payload == "online"
      return
    try:
      d = json.loads(payload)
    except Exception:
      return

    now_wib = datetime.now(WIB)
    d["waktu"] = now_wib.strftime("%Y-%m-%d %H:%M:%S")
    with store["lock"]:
      store["data"].append(d)
      store["last"] = now_wib
      store["device"] = True

  try:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
  except AttributeError:
    client = mqtt.Client()

  client.on_connect = on_connect
  client.on_disconnect = on_disconnect
  client.on_message = on_message

  try:
    client.connect(BROKER, 1883, 60)
    client.loop_start()
  except Exception as e:
    store["error"] = str(e)
  return store


store = mqtt_start()
with store["lock"]:
  df = pd.DataFrame(list(store["data"]))
  last_msg = store["last"]

st.title("Dashboard Monitoring Suhu, Kelembapan & PPM")

if "error" in store:
  st.error(f"Gagal terhubung ke broker: {store['error']}")

now_wib = datetime.now(WIB)
age = (now_wib - last_msg).total_seconds() if last_msg else None
fresh = age is not None and age <= STALE

c1, c2, c3, c4 = st.columns([2, 2, 2, 1])
c1.metric("Broker", "Connected" if store["broker"] else "Offline")
c2.metric("Device", "Online" if (store["device"] and fresh) else "Offline")
c3.metric(
    "Update Terakhir", f"{age:.0f} dtk lalu" if age is not None else "—"
)
if c4.button("Refresh"):
  st.rerun()

if last_msg is not None and not fresh:
  st.warning(
      f"Tidak ada data baru selama {age:.0f} detik. Periksa Wi-Fi atau daya"
      " ESP32."
  )

if df.empty:
  st.info(
      "Menunggu data dari Arduino/ESP32... Pastikan topik BASE sama dan"
      " perangkat menyala."
  )
else:
  last = df.iloc[-1]
  temp = last.get("temp")
  rh = last.get("rh")
  ppm = last.get("ppm")
  waktu_str = str(last.get("waktu", "—"))
  waktu_jam = waktu_str.split(" ")[-1] if " " in waktu_str else waktu_str

  # Tanda Bahaya / Kuning / Aman
  raw_lvl = last.get("level", 0)
  lvl = int(raw_lvl) if pd.notna(raw_lvl) else 0

  if lvl == 2:
    st.error("🔴 BAHAYA — Parameter melewati batas aman!")
  elif lvl == 1:
    st.warning("🟡 KUNING (WASPADA) — Parameter mendekati batas ambang.")
  else:
    st.success(
        "🟢 AMAN — Suhu, kelembapan, dan PPM dalam kondisi normal."
    )

  st.subheader("Kondisi Terkini")
  k1, k2, k3, k4 = st.columns(4)
  k1.metric("Suhu", f"{float(temp):.1f} °C" if pd.notna(temp) else "N/A")
  k2.metric("Kelembapan", f"{float(rh):.1f} %" if pd.notna(rh) else "N/A")
  k3.metric(
      "Kadar PPM", f"{float(ppm):.1f} ppm" if pd.notna(ppm) else "N/A"
  )
  k4.metric("Waktu (WIB)", waktu_jam)

  st.subheader("Grafik Tren Sensor")
  df["waktu_dt"] = pd.to_datetime(df["waktu"])
  g1, g2 = st.columns(2)

  with g1:
    fig1 = go.Figure()
    if "temp" in df.columns:
      fig1.add_trace(
          go.Scatter(
              x=df["waktu_dt"],
              y=df["temp"],
              name="Suhu (°C)",
              line=dict(color="tomato", width=2),
          )
      )
    if "rh" in df.columns:
      fig1.add_trace(
          go.Scatter(
              x=df["waktu_dt"],
              y=df["rh"],
              name="Kelembapan (%)",
              line=dict(color="royalblue", width=2),
              yaxis="y2",
          )
      )
    fig1.update_layout(
        title="Suhu & Kelembapan",
        height=380,
        template="plotly_white",
        hovermode="x unified",
        yaxis=dict(title="Suhu (°C)"),
        yaxis2=dict(
            title="RH (%)", overlaying="y", side="right", range=[0, 100]
        ),
        legend=dict(orientation="h", y=1.15),
    )
    st.plotly_chart(fig1, use_container_width=True)

  with g2:
    fig2 = go.Figure()
    if "ppm" in df.columns:
      fig2.add_trace(
          go.Scatter(
              x=df["waktu_dt"],
              y=df["ppm"],
              name="PPM",
              line=dict(color="seagreen", width=2),
              fill="tozeroy",
          )
      )
    fig2.update_layout(
        title="Kadar PPM",
        height=380,
        template="plotly_white",
        hovermode="x unified",
        yaxis=dict(title="PPM"),
        legend=dict(orientation="h", y=1.15),
    )
    st.plotly_chart(fig2, use_container_width=True)

  with st.expander("Riwayat Data (30 Terakhir)"):
    tampil_df = df.drop(columns=["waktu_dt"], errors="ignore")
    st.dataframe(
        tampil_df.tail(30).iloc[::-1],
        use_container_width=True,
        hide_index=True,
    )

  csv_bytes = df.drop(columns=["waktu_dt"], errors="ignore").to_csv(
      index=False
  )
  st.download_button(
      "Download Data CSV",
      csv_bytes,
      file_name="data_sensor.csv",
      mime="text/csv",
  )

time.sleep(3)
st.rerun()