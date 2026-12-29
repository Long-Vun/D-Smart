# CanMV K230 Mini 01Studio. Run separately in CanMV IDE after stopping main.py.
# Only FC TX -> IO12 and common GND are needed. No UART writes, no network.
# Keep propellers off and FC disarmed. Restart board to restore main.py.
import time

TX_PIN = 11  # CanMV v1.8 requires UART2_TXD mapped in FPIOA; keep IO11 unwired
RX_PIN = 12
BAUDS = (57600, 115200, 38400)

def checksum(data):
    crc = 65535
    for v in data:
        tmp = v ^ (crc & 255)
        tmp = (tmp ^ (tmp << 4)) & 255
        crc = ((crc >> 8) ^ (tmp << 8) ^ (tmp << 3) ^ (tmp >> 4)) & 65535
    return crc

def inspect(buf, previous=0):
    # HEARTBEAT, 9-byte payload, MAVLink 1 or 2, CRC_EXTRA 50.
    # CRC checks transport only, not sender identity or signing.
    hits = []
    for i in range(len(buf)):
        if buf[i] not in (253, 254):
            continue
        h = 10 if buf[i] == 253 else 6
        end = i + h + 9
        if end+2 > len(buf):
            break
        if end+2 <= previous or buf[i+1] != 9:
            continue
        if h == 10:
            if buf[i+7:i+10] != b'\0\0\0':
                continue
            sysid, comp = buf[i+5], buf[i+6]
        else:
            if buf[i+5] != 0:
                continue
            sysid, comp = buf[i+3], buf[i+4]
        if checksum(buf[i+1:end] + b'\x32') != buf[end] + 256*buf[end+1]:
            continue
        hits.append((sysid, comp, buf[i+h+5], 2 if h == 10 else 1))
    return hits

def scan(rate):
    from machine import FPIOA, UART
    fp = FPIOA()
    fp.set_function(TX_PIN, FPIOA.UART2_TXD)
    fp.set_function(RX_PIN, FPIOA.UART2_RXD)
    uart = UART(UART.UART2, rate)
    total = 0
    tail = b''
    good = 0
    start = time.ticks_ms()
    try:
        while time.ticks_diff(time.ticks_ms(), start) < 4500:
            n = uart.any() if hasattr(uart, 'any') else 512
            part = uart.read(min(512,n)) if n else None
            if part:
                total += len(part)
                data = tail + bytes(part)
                for sysid, comp, autopilot, version in inspect(data,len(tail)):
                    print('HEARTBEAT MAV%d SYS=%d COMP=%d AUTOPILOT=%d' % (version, sysid, comp, autopilot))
                    if 0 < sysid < 256 and comp == 1 and autopilot == 3:
                        good += 1
                tail = data[-20:]
                if good >= 2:
                    break
            time.sleep_ms(5)
    finally:
        if hasattr(uart,'deinit'):
            uart.deinit()
    print('baud=%d bytes=%d FC_HB=%d' % (rate,total,good))
    return total,good

def main():
    print('RX ONLY UART2 IO%d | STOP main.py before test' % RX_PIN)
    received = 0
    for rate in BAUDS:
        size, hits = scan(rate)
        received += size
        if hits:
            print('FC_HEARTBEAT_OK baud=%d | Test Wi-Fi / WebSocket next' % rate)
            return
    print('DATA_NO_FC_HEARTBEAT' if received else 'NO_UART_DATA')

if __name__ == '__main__':
    main()
