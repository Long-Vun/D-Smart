# Copy as /sdcard/k230_local.py. Never commit your private settings.
WIFI_SSID = ""
WIFI_PASSWORD = ""
WIFI_PROFILES = []  # optional [("4G hotspot name", "password")]
WEB_SERVER_URL = "https://d-smart-1.onrender.com"
DEVICE_KEY = ""
BOARD_ID = "canmv-k230-mini-01"
OPERATING_MODE = "parking_dual"  # parking_rf = no IP, only E01
# Read the actual wiring first! Five distinct GPIO numbers, in this order:
# CE, CSN, SCK, MOSI, MISO. No 3V3, 5V or GND in this list.
RF_E01_PINS = ()
RF_E01_ENABLED = False

# Passive FC monitor. Only use IO12 if UART2 is free. No UART TX.
FC_RX_ENABLED = True
FC_SYSID = 1
FC_BAUD = 57600

# Spatial E01 packets, types 5 and 6, require a matching receiver.
RF_SCAN_ENABLED = True
# Enable approximate geographic projection only after verifying the camera calibration,
# downward optical axis and flat ground at home altitude. Otherwise use image coordinates.
SCAN_FLAT_NADIR = False
SCAN_HFOV_DEG = 0
SCAN_TOP_DEG = None

# Optional second target to mirror video + telemetry simultaneously (e.g., PC local server alongside Cloud).
MIRROR_WEB_SERVER_URL = ""  # e.g. "http://10.50.0.11:8000"
MIRROR_DEVICE_KEY = "K230-EDGE-KEY-2026"
