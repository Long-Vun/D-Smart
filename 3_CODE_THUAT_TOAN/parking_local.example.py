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
