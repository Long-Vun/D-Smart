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
static const uint8_t E01_RF_CHANNEL = 118; // Match K230 (2518 MHz, kenh sach nhieu nhat)
static const uint8_t E01_PIPE_ADDR[6] = "DSP01";

RF24 radio(PIN_CE, PIN_CSN, 2000000);

static uint32_t crcErrCount = 0;
static uint32_t rxOkCount = 0;
static bool radioReady = false;
static uint32_t lastInitRetryMs = 0;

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

// Types 5/6: exact-frame GPS and up to 64 image detections. Drop incomplete scans.
void receiveScan(const uint8_t* b) {
  static uint8_t head[16], cars[64][5], next;
  static bool openFrame=false;
  static uint32_t since=0;
  if(b[2]==5){
    openFrame=b[4]<=64;
    if(!openFrame)return;
    memcpy(head,b,16);
    next=0;since=millis();
  } else {
    if(!openFrame || millis()-since>1000 || b[3]!=head[3] || b[4]!=next || b[5]!=head[4]){
      openFrame=false;return;
    }
    for(int j=0;j<2 && next<head[4];j++,next++)memcpy(cars[next],b+6+j*5,5);
  }
  if(next!=head[4])return;
  openFrame=false;
  int32_t lat,lon;
  memcpy(&lat,head+5,4);memcpy(&lon,head+9,4);
  Serial.print("{\"type\":\"scan\",\"crc_ok\":true,\"width\":640,\"height\":360,\"frame_id\":");
  Serial.print(head[3]);Serial.print(",\"fc_monitor\":{\"heartbeat\":true");
  printFcNumber("lat_e7",true,lat);printFcNumber("lon_e7",true,lon);
  Serial.print("}");
  if(read_u16_le(head+14)){
    Serial.print(",\"scan_geo\":{\"span_m\":");Serial.print(read_u16_le(head+14)/10.0f,1);
    Serial.print(",\"top_deg\":");Serial.print(head[13]*360.0f/256,2);Serial.print("}");
  }
  Serial.print(",\"vehicles\":[");
  for(uint8_t i=0;i<next;i++){
    if(i)Serial.print(",");
    Serial.print("{\"bbox\":[");
    for(int j=0;j<4;j++){
      if(j)Serial.print(",");
      Serial.print((j%2?360:640)*cars[i][j]/255.0f,2);
    }
    Serial.print("],\"confidence\":");Serial.print(cars[i][4]/255.0f,3);Serial.print("}");
  }
  Serial.println("]}");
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
  if (buf[2]==5 || buf[2]==6) { receiveScan(buf); return; }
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

static char prettyBuf[1024];

void emitDebugInfo() {
  bool conn = radio.isChipConnected();
  bool pvar = radio.isPVariant();
  uint8_t ch = radio.getChannel();
  int rate = (int)radio.getDataRate();
  uint8_t pa = radio.getPALevel();
  int crc = (int)radio.getCRCLength();
  uint8_t pw = radio.getPayloadSize();
  bool rpd = radio.testRPD();
  bool car = radio.testCarrier();

  Serial.print("{\"type\":\"debug\",\"cmd\":\"info\",\"radio_ready\":");
  Serial.print(radioReady ? "true" : "false");
  Serial.print(",\"connected\":");
  Serial.print(conn ? "true" : "false");
  Serial.print(",\"p_variant\":");
  Serial.print(pvar ? "true" : "false");
  Serial.print(",\"ce_pin\":");
  Serial.print(PIN_CE);
  Serial.print(",\"csn_pin\":");
  Serial.print(PIN_CSN);
  Serial.print(",\"ch\":");
  Serial.print(ch);
  Serial.print(",\"rate\":");
  Serial.print(rate);
  Serial.print(",\"pa\":");
  Serial.print(pa);
  Serial.print(",\"crc\":");
  Serial.print(crc);
  Serial.print(",\"pw\":");
  Serial.print(pw);
  Serial.print(",\"rpd\":");
  Serial.print(rpd ? "true" : "false");
  Serial.print(",\"carrier\":");
  Serial.print(car ? "true" : "false");
  Serial.print(",\"rx_ok\":");
  Serial.print(rxOkCount);
  Serial.print(",\"crc_err\":");
  Serial.print(crcErrCount);
  Serial.println("}");

  prettyBuf[0] = '\0';
  radio.sprintfPrettyDetails(prettyBuf);
  prettyBuf[sizeof(prettyBuf) - 1] = '\0';
  Serial.println("--- RF24 DETAILS ---");
  Serial.println(prettyBuf);
  Serial.println("--- END DETAILS ---");
}

void runScanRpd() {
  uint16_t rpdHits = 0;
  uint16_t carHits = 0;
  const uint16_t samples = 200;
  for (uint16_t i = 0; i < samples; i++) {
    if (radio.testRPD()) rpdHits++;
    if (radio.testCarrier()) carHits++;
    delay(3);
  }
  Serial.print("{\"type\":\"debug\",\"cmd\":\"scan_rpd\",\"ch\":");
  Serial.print(radio.getChannel());
  Serial.print(",\"rpd_hits\":");
  Serial.print(rpdHits);
  Serial.print(",\"carrier_hits\":");
  Serial.print(carHits);
  Serial.print(",\"samples\":");
  Serial.print(samples);
  Serial.println("}");
}

void runScanCe() {
  const uint8_t candidates[] = {22, 4, 2, 15, 25, 26, 27, 32, 33};
  // Keep PRIM_RX=1 while toggling each candidate pin as CE
  radio.startListening();
  pinMode(PIN_CE, OUTPUT);
  digitalWrite(PIN_CE, LOW);
  delay(2);

  for (size_t i = 0; i < sizeof(candidates); i++) {
    uint8_t p = candidates[i];
    pinMode(p, OUTPUT);
    digitalWrite(p, HIGH);
    delay(2);

    uint16_t availHits = 0;
    uint16_t rpdHits = 0;
    for (uint8_t s = 0; s < 40; s++) {
      if (radio.available()) availHits++;
      if (radio.testRPD()) rpdHits++;
      delay(10);
    }

    digitalWrite(p, LOW);
    if (p != PIN_CE) {
      pinMode(p, INPUT);
    }

    if (p == PIN_CE || availHits > 0 || rpdHits > 0) {
      Serial.print("{\"type\":\"debug\",\"cmd\":\"scan_ce_pin\",\"pin\":");
      Serial.print(p);
      Serial.print(",\"avail_hits\":");
      Serial.print(availHits);
      Serial.print(",\"rpd_hits\":");
      Serial.print(rpdHits);
      Serial.println("}");
    }
  }

  pinMode(PIN_CE, OUTPUT);
  digitalWrite(PIN_CE, LOW);
  radio.startListening();
  Serial.print("{\"type\":\"debug\",\"cmd\":\"scan_ce_done\",\"default_ce\":");
  Serial.print(PIN_CE);
  Serial.println("}");
}

void runTxTest() {
  uint8_t pkt[E01_PACKET_SIZE] = {
    E01_SYNC_0, E01_SYNC_1, E01_MSG_LIVE, 1,
    99, 0, 5, 10, 5, 5, 5, 5,
    123, 0, 77, 0, 0, 0
  };
  uint16_t crc = crc16_ccitt_false(pkt, 16);
  pkt[16] = (uint8_t)(crc & 0xFF);
  pkt[17] = (uint8_t)((crc >> 8) & 0xFF);

  radio.stopListening();
  radio.openWritingPipe(E01_PIPE_ADDR);
  bool ok = radio.write(pkt, E01_PACKET_SIZE);
  radio.openReadingPipe(1, E01_PIPE_ADDR);
  radio.startListening();

  Serial.print("{\"type\":\"debug\",\"cmd\":\"tx_test\",\"ch\":");
  Serial.print(radio.getChannel());
  Serial.print(",\"ack\":");
  Serial.print(ok ? "true" : "false");
  Serial.println("}");
}

bool initRadio() {
  if (!radio.begin()) {
    radioReady = false;
    return false;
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
  radioReady = radio.isChipConnected() && (radio.getChannel() == E01_RF_CHANNEL);
  return radioReady;
}

void emitStatusJson(bool ok, const char* msg) {
  uint8_t ch = ok ? radio.getChannel() : E01_RF_CHANNEL;
  Serial.print("{\"schema\":\"dsmart.rf.e01.v1\",\"type\":\"status\",\"radio_ready\":");
  Serial.print(ok ? "true" : "false");
  Serial.print(",\"channel\":");
  Serial.print(ch);
  Serial.print(",\"rate\":\"250kbps\",\"pa\":\"MIN\",\"msg\":\"");
  Serial.print(msg);
  Serial.println("\"}");
}

void setup() {
  Serial.begin(115200);
  delay(250);
  SPI.begin(18, 19, 23, PIN_CSN);

  for (int attempt = 1; attempt <= 5; attempt++) {
    if (initRadio()) break;
    delay(200);
  }
  lastInitRetryMs = millis();

  if (!radioReady) {
    emitStatusJson(false, "Khong tim thay module E01-2G4M27SX tren SPI! Tu dong thu lai moi 2s...");
    return;
  }

  emitStatusJson(true, "ESP32 E01-2G4M27SX RX san sang");
}

void loop() {
  if (!radioReady && (uint32_t)(millis() - lastInitRetryMs) >= 2000UL) {
    lastInitRetryMs = millis();
    if (initRadio()) {
      emitStatusJson(true, "ESP32 E01-2G4M27SX RX da ket noi lai");
    }
  }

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
    } else if (cmd == "INFO") {
      emitDebugInfo();
    } else if (cmd == "SCAN_RPD") {
      runScanRpd();
    } else if (cmd == "SCAN_CE") {
      runScanCe();
    } else if (cmd.startsWith("CH ")) {
      int ch = cmd.substring(3).toInt();
      if (ch >= 0 && ch <= 125) {
        radio.stopListening();
        radio.setChannel((uint8_t)ch);
        radio.startListening();
        Serial.print("{\"type\":\"debug\",\"cmd\":\"ch\",\"ch\":");
        Serial.print(radio.getChannel());
        Serial.println("}");
      }
    } else if (cmd == "TX_TEST") {
      runTxTest();
    } else if (cmd == "REINIT") {
      bool ok = initRadio();
      lastInitRetryMs = millis();
      emitStatusJson(ok, ok ? "ESP32 E01-2G4M27SX RX da khoi tao lai" : "Khoi tao lai E01 that bai");
    }
  }
  delay(2);
}
