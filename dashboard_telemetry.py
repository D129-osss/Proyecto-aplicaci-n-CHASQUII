import os
import struct
import pandas as pd
from datetime import datetime, timezone

# ==============================
# CONFIGURACIÓN
# ==============================

PRIMARY_HEADER_SIZE = 6
MAX_PACKET_SIZE = 2048

# ==============================
# CCSDS HEADER
# ==============================

def parse_ccsds_primary_header(header_bytes):
    try:
        first_two = struct.unpack(">H", header_bytes[0:2])[0]
        apid = first_two & 0x07FF

        ccsds_length = struct.unpack(">H", header_bytes[4:6])[0]
        total_packet_size = PRIMARY_HEADER_SIZE + ccsds_length + 1

        if total_packet_size <= PRIMARY_HEADER_SIZE or total_packet_size > MAX_PACKET_SIZE:
            return None, None

        return apid, total_packet_size

    except:
        return None, None

# ==============================
# TIMESTAMP
# ==============================

def extract_timestamp_from_payload(payload):
    try:
        if len(payload) < 8:
            return None

        time_sec = struct.unpack(">I", payload[0:4])[0]
        time_us  = struct.unpack(">I", payload[4:8])[0]

        ts = datetime.fromtimestamp(time_sec + time_us / 1e6, tz=timezone.utc)

        if ts.year < 2020 or ts.year > 2100:
            return None

        return ts

    except:
        return None

# ==============================
# 🔥 PARSER REAL BEACON
# ==============================

def parse_beacon_packet(payload, timestamp):
    try:
        offset = 0

        if len(payload) < 100:
            return None

        record = {"timestamp": timestamp}

        # HEADER INTERNO
        offset += 4   # Sync
        offset += 1   # Version
        offset += 2   # APID
        offset += 2   # Seq
        offset += 2   # Size
        offset += 4   # OBC Time hdr

        # MODOS
        record["Sat_Mode"] = payload[offset]; offset += 1
        offset += 7

        # THRESHOLDS
        offset += 6

        # TIME + COUNTERS
        offset += 4
        offset += 4

        # FLASH POINTERS
        offset += 24

        # COMMAND COUNTERS
        record["Cmd_Accept"] = struct.unpack(">I", payload[offset:offset+4])[0]
        offset += 4
        record["Cmd_Reject"] = struct.unpack(">I", payload[offset:offset+4])[0]
        offset += 4

        # TIMERS
        offset += 24

        # =========================
        # CORRIENTES
        # =========================
        def read_curr():
            nonlocal offset
            val = struct.unpack(">H", payload[offset:offset+2])[0]
            offset += 2
            return val * 0.0005

        record["Panel0_Curr"] = read_curr()
        record["Panel1_Curr"] = read_curr()
        record["Panel2_Curr"] = read_curr()

        # =========================
        # VOLTAJES
        # =========================
        def read_volt():
            nonlocal offset
            val = struct.unpack(">H", payload[offset:offset+2])[0]
            offset += 2
            return val * 0.001

        record["Panel0_Volt"] = read_volt()
        record["Panel1_Volt"] = read_volt()
        record["Panel2_Volt"] = read_volt()

        # =========================
        # BATERÍA
        # =========================
        offset += 12

        record["Main_Batt_Curr"] = read_curr()
        record["PL_12v_Volt"] = read_volt()
        record["Batt_Htr_Volt"] = read_volt()
        record["Main_Batt_Volt"] = read_volt()

        record["Battery_Charge_Curr"] = read_curr()
        record["Battery_Charge_Volt"] = struct.unpack(">H", payload[offset:offset+2])[0] * 0.00125
        offset += 2

        # =========================
        # TEMPERATURAS
        # =========================
        def read_temp_poly():
            nonlocal offset
            raw = struct.unpack(">H", payload[offset:offset+2])[0]
            offset += 2
            return 91.394 - 0.08949*raw + 3.55e-05*(raw**2)

        record["Temp_SP0"] = read_temp_poly()
        record["Temp_SP1"] = read_temp_poly()
        record["Temp_SP2"] = read_temp_poly()

        def read_temp_linear():
            nonlocal offset
            raw = struct.unpack(">H", payload[offset:offset+2])[0]
            offset += 2
            return -265 + 1.57*raw

        record["Temp_Bat1"] = read_temp_linear()
        record["Temp_Bat2"] = read_temp_linear()

        record["Temp_CDH"] = read_temp_poly()
        record["Temp_IF"] = read_temp_poly()
        record["Temp_EPS"] = read_temp_poly()

        # =========================
        # SOC
        # =========================
        def read_soc():
            nonlocal offset
            raw = struct.unpack(">H", payload[offset:offset+2])[0]
            offset += 2
            return raw * 0.00390625

        record["SoC1"] = read_soc()
        record["SoC2"] = read_soc()
        record["SoC3"] = read_soc()

        return record

    except:
        return None

# ==============================
# MAIN
# ==============================

def process_all_bins(path, files=None):

    all_records = []

    if files is None:
        files = [f for f in os.listdir(path) if f.endswith(".bin")]

    for file in files:

        full_path = os.path.join(path, file)

        try:
            with open(full_path, "rb") as f:

                while True:

                    pos = f.tell()
                    header = f.read(PRIMARY_HEADER_SIZE)

                    if len(header) < PRIMARY_HEADER_SIZE:
                        break

                    apid, total_packet_size = parse_ccsds_primary_header(header)

                    if apid is None:
                        f.seek(pos + 1)
                        continue

                    remaining_bytes = total_packet_size - PRIMARY_HEADER_SIZE
                    payload = f.read(remaining_bytes)

                    if len(payload) < remaining_bytes:
                        break

                    timestamp = extract_timestamp_from_payload(payload)

                    if timestamp is None:
                        continue

                    # 🔥 USAR BEACON
                    record = parse_beacon_packet(payload, timestamp)

                    if record:
                        all_records.append(record)

        except Exception as e:
            print("❌ error archivo:", e)

    df = pd.DataFrame(all_records)

    if not df.empty:
        df = df[df["timestamp"].notnull()]
        df = df.sort_values("timestamp")

    return df