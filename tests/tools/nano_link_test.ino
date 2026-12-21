// nano_link_test -- checks a Nano for uBITX CEC Desktop's link (AJ6CU, 2026-12-18)
//
// 1. Software serial at 57600 on D8 (RX) / D9 (TX), the pins KD8CEC 1.2 uses
//    for the Nextion line. Bytes that arrive are collected until the line has
//    been quiet for 5 ms, then sent back -- the way the radio takes in a
//    command and then answers it.
// 2. Its own clock: "T <millis>" over the USB port (115200) once a second, so
//    the Mac can compare it with real time.
//
// Wiring: CP2102 TXD -> D8, CP2102 RXD -> D9, CP2102 GND -> GND.
// Power the Nano from its own USB. Nothing else connected.

#include <SoftwareSerial.h>

SoftwareSerial link(8, 9);   // RX, TX

uint8_t buf[64];
uint8_t len = 0;
unsigned long lastByteUs = 0;
unsigned long nextReport = 0;

void setup() {
  Serial.begin(115200);
  link.begin(57600);
  nextReport = millis() + 1000;
}

void loop() {
  while (link.available()) {
    int c = link.read();
    if (len < sizeof(buf))
      buf[len++] = (uint8_t)c;
    lastByteUs = micros();
  }

  if (len > 0 && (micros() - lastByteUs) > 5000) {
    link.write(buf, len);
    len = 0;
  }

  if ((long)(millis() - nextReport) >= 0) {
    Serial.print("T ");
    Serial.println(millis());
    nextReport += 1000;
  }
}
