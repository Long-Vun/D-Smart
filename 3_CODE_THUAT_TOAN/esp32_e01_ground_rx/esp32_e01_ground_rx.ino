/*
 * D-SMART-PARK Ground Receiver Firmware: ESP32 + Ebyte E01-2G4M27SX (nRF24L01P + PA/LNA 2.4GHz)
 * ==============================================================================================
 * Luong du lieu:
 *   [CanMV K230 Mini] --(18B Binary + CRC16)--> [E01-2G4M27SX] ~~~> [ESP32 + E01 RX] --(JSON USB 115200)--> [Web]
 *
 * Thu vien can cai trong Arduino IDE:
 *   - RF24 by TMRh20 (Library Manager -> tim "RF24")
 *
 * SO DO DAU DAY ESP32 <-> E01-2G4M27SX (BAT BUOC DUNG NGUON 3.3V RIENG!):
 *   1. VCC  ---> Nguon ha ap 3.3V doc lap >= 1.5A + tu 100uF~470uF gan chan VCC-GND
 *                (TUYET DOI KHONG CAP 5V! KHONG lay tu chan 3V3 yeu cua mach nap vi PA an toi 720mA!)
 *   2. GND  ---> GND chung giua Nguon 3.3V, E01 va ESP32
 *   3. CE   ---> GPIO 22
 *   4. CSN  ---> GPIO 21
 *   5. SCK  ---> GPIO 18
 *   6. MISO ---> GPIO 19
 *   7. MOSI ---> GPIO 23
 *   8. IRQ  ---> De trong (khong can noi)
 *
 * Luu y test ban:
 *   - Test on bench with antennas installed, propellers removed.
 *   - Go TEST_LIVE hoac TEST_LAP vao Serial Monitor (115200) de gia lap gui JSON ve Web kiem tra ngay!
 */

#include <string.h>
#include <SPI.h>
#include <RF24.h>

#define PIN_CE   22
#define PIN_CSN  21

static const uint8_t E01_SYNC_0 = 0xAA;
static const uint8_t E01_SYNC_1 = 0x55;
static const uint8_t E01_PACKET_SIZE = 18;
static const uint8_t E01_MSG_LIVE = 1;
static const uint8_t E01_MSG_LAP_COMPLETE = 2;
static const uint8_t E01_RF_CHANNEL = 76; // Match K230
static const uint8_t E01_PIPE_ADDR[6] = "DSP01";

RF24 radio(PIN_CE, PIN_CSN);

static uint32_t crcErrCount = 0;
static uint32_t rxOkCount = 0;
static bool radioReady = false;

uint16_t crc16_ccitt_false(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t b = 0; b < 8; b++) {
      if (crc & 0x8000) {
        crc = (uint16_t)((crc << 1) ^ 0x1021);
      } else {
        crc = (uint16_t)(crc << 1);
      }
    }
  }
  return crc;
}

static uint16_t read_u16_le(const uint8_t* p) {
  return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

void emitJsonPacket(
  uint8_t msgType,
  uint8_t lapNum,
  uint16_t framesScanned,
  uint8_t totalVeh,
  uint8_t totalSlots,
  uint8_t occSlots,
  uint8_t freeSlots,
  uint8_t lastVeh,
  uint8_t lastFree,
  uint16_t durDs,
  uint16_t seq
) {
  const char* typeStr = (msgType == E01_MSG_LAP_COMPLETE) ? "lap" : "live";
  float durSec = (float)durDs / 10.0f;
  Serial.print("{\"schema\":\"dsmart.rf.e01.v1\",\"type\":\"");
  Serial.print(typeStr);
  Serial.print("\",\"lap_number\":");
  Serial.print(lapNum);
  Serial.print(",\"frames_scanned\":");
  Serial.print(framesScanned);
  Serial.print(",\"total_vehicles\":");
  Serial.print(totalVeh);
  Serial.print(",\"total_slots\":");
  Serial.print(totalSlots);
  Serial.print(",\"occupied_slots\":");
  Serial.print(occSlots);
  Serial.print(",\"free_slots\":");
  Serial.print(freeSlots);
  Serial.print(",\"last_scan\":{\"vehicles\":");
  Serial.print(lastVeh);
  Serial.print(",\"free_slots\":");
  Serial.print(lastFree);
  Serial.print("},\"duration_sec\":");
  Serial.print(durSec, 1);
  Serial.print(",\"seq\":");
  Serial.print(seq);
  Serial.print(",\"scan_only\":");
  Serial.print(msgType == 3 ? "true" : "false");
  Serial.println(",\"crc_ok\":true}");
}

void printFcNumber(const char* name, bool valid, int32_t value) {
  Serial.print(",\"");
  Serial.print(name);
  Serial.print("\":");
  if (valid) Serial.print(value);
  else Serial.print("null");
}

void emitFcMonitor(const uint8_t* b) {
  bool hb = (b[3] & 1) != 0;
  bool gps = hb && (b[3] & 4);
  int32_t lat, lon;
  memcpy(&lat, b+4, 4);
  memcpy(&lon, b+8, 4);
  int16_t rel = (int16_t)read_u16_le(b+12);
  Serial.print("{\"type\":\"fc\",\"crc_ok\":true,\"heartbeat\":");
  Serial.print(hb ? "true" : "false");
  Serial.print(",\"armed\":");
  Serial.print(!hb ? "null" : ((b[3]&2) ? "true" : "false"));
  printFcNumber("mode",hb && b[15]!=255,b[15]);
  printFcNumber("lat_e7",gps,lat);
  printFcNumber("lon_e7",gps,lon);
  printFcNumber("rel_dm",gps && rel!=-32768,rel);
  printFcNumber("batt_dv",hb && b[14]!=255,b[14]);
  Serial.println("}");
}

void processBinaryFrame(const uint8_t* buf) {
  if (buf[0] != E01_SYNC_0 || buf[1] != E01_SYNC_1) {
    crcErrCount++;
    Serial.print("{\"schema\":\"dsmart.rf.e01.v1\",\"type\":\"error\",\"crc_ok\":false,\"reason\":\"bad_sync\",\"crc_errors\":");
    Serial.print(crcErrCount);
    Serial.println("}");
    return;
  }
  uint16_t calcCrc = crc16_ccitt_false(buf, 16);
  uint16_t rxCrc = read_u16_le(&buf[16]);
  if (calcCrc != rxCrc) {
    crcErrCount++;
    Serial.print("{\"schema\":\"dsmart.rf.e01.v1\",\"type\":\"error\",\"crc_ok\":false,\"reason\":\"crc_mismatch\",\"crc_errors\":");
    Serial.print(crcErrCount);
    Serial.println("}");
    return;
  }
  if (buf[2] == 4) { emitFcMonitor(buf); return; }
  if (buf[2] < 1 || buf[2] > 3) return;
  rxOkCount++;
  emitJsonPacket(
    buf[2],
    buf[3],
    read_u16_le(&buf[4]),
    buf[6],
    buf[7],
    buf[8],
    buf[9],
    buf[10],
    buf[11],
    read_u16_le(&buf[12]),
    read_u16_le(&buf[14])
  );
}

void setup() {
  Serial.begin(115200);
  delay(200);
  SPI.begin(18, 19, 23, PIN_CSN);

  radioReady = radio.begin();
  if (!radioReady) {
    Serial.println("{\"schema\":\"dsmart.rf.e01.v1\",\"type\":\"status\",\"radio_ready\":false,\"msg\":\"Khong tim thay module E01-2G4M27SX tren SPI! Kiem tra day SPI va nguon 3.3V >=1.5A.\"}");
    return;
  }

  radio.setChannel(E01_RF_CHANNEL);
  radio.setDataRate(RF24_250KBPS);
  radio.setPALevel(RF24_PA_MIN);
  radio.setPayloadSize(E01_PACKET_SIZE);
  radio.setCRCLength(RF24_CRC_16);
  radio.setAutoAck(true);
  radio.setRetries(5, 15);
  radio.openReadingPipe(1, E01_PIPE_ADDR);
  radio.startListening();

  Serial.println("{\"schema\":\"dsmart.rf.e01.v1\",\"type\":\"status\",\"radio_ready\":true,\"channel\":76,\"rate\":\"250kbps\",\"msg\":\"ESP32 E01-2G4M27SX RX san sang\"}");
}

void loop() {
  if (radioReady && radio.available()) {
    uint8_t buf[E01_PACKET_SIZE];
    while (radio.available()) {
      radio.read(buf, E01_PACKET_SIZE);
      processBinaryFrame(buf);
    }
  }

  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd == "TEST_LIVE") {
      emitJsonPacket(E01_MSG_LIVE, 1, 150, 7, 10, 7, 3, 4, 2, 185, 901);
    } else if (cmd == "TEST_LAP") {
      emitJsonPacket(E01_MSG_LAP_COMPLETE, 1, 360, 12, 16, 12, 4, 0, 0, 425, 902);
    }
  }
  delay(2);
}
