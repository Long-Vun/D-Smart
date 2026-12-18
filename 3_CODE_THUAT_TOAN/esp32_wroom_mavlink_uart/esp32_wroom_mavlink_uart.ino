/*
 * Ground bench bridge for ESP32-WROOM DevKit + transparent UART modem only.
 * USB Serial 115200 8N1 <-> UART2 8N1. Set RADIO_BAUD to the modem's local UART.
 * Assumes free GPIO16 RX from TXD, GPIO17 TX to RXD and compatible 3.3 V logic.
 * No SPI, RF configuration, JSON, commands, automatic retries or text logs.
 * Use only with a matching air modem carrying binary MAVLink from the FC.
 */
#include <Arduino.h>
constexpr uint32_t USB_BAUD = 115200;
constexpr uint32_t RADIO_BAUD = 9600; // example only, check the modem before flashing
constexpr int RX_PIN = 16;
constexpr int TX_PIN = 17;

static void forwardBytes(HardwareSerial &src, HardwareSerial &dst) {
  int count = src.available();
  const int room = dst.availableForWrite();
  if (count > room) count = room;
  if (count > 64) count = 64;
  while (count-- > 0) {
    const int byteRead = src.read();
    if (byteRead < 0) break;
    dst.write(static_cast<uint8_t>(byteRead));
  }
}

void setup() {
  Serial.begin(USB_BAUD);
  Serial2.begin(RADIO_BAUD, SERIAL_8N1, RX_PIN, TX_PIN);
}

void loop() {
  forwardBytes(Serial2, Serial);
  forwardBytes(Serial, Serial2);
  delay(1);
}
