# Copy to /sdcard/k230_local.py alongside main.py. Never commit real values.
WIFI_SSID = ""
WIFI_PASSWORD = ""
WEB_SERVER_URL = ""  # e.g. http://192.168.1.50:8000 on a private test LAN
DEVICE_KEY = ""      # same private value as K230_DEVICE_KEY on the server
BOARD_ID = "canmv-k230-mini-01"
MAVLINK_UART_BAUD = 57600
OPERATING_MODE = "mavlink_only"  # or "stream_and_telemetry" with camera + KPU
