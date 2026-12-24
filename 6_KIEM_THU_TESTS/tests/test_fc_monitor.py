import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'3_CODE_THUAT_TOAN'))
from k230_mini_cam_streamer import ParkingFcRx
from esp32_rf_serial_service import unpack_e01_rf_packet, Esp32RfSerialService
from pymavlink.dialects.v20 import ardupilotmega as mav
from pymavlink.dialects.v10 import ardupilotmega as mav1

def fixture(v1=False,sysid=1):
    m=(mav1 if v1 else mav).MAVLink(None,srcSystem=sysid,srcComponent=1)
    lat,lon=209805900,1058022800
    frames=[m.heartbeat_encode(2,3,128,3,4),
            m.gps_raw_int_encode(0,3,lat,lon,4000,100,100,0,0,12),
            m.global_position_int_encode(0,lat,lon,4000,-1500,0,0,0,0),
            m.sys_status_encode(0,0,0,0,15800,0,80,0,0,0,0,0,0),
            m.home_position_encode(lat,lon,5500,0,0,0,[1.,0.,0.,0.],0,0,0)]
    return [bytes(x.pack(m,force_mavlink1=v1)) for x in frames]

class Monitor(unittest.TestCase):
    def test_stream(self):
        for v1 in (True,False):
            r=ParkingFcRx()
            data=b'junk'+b''.join(fixture(v1))
            for i in range(0,len(data),7):
                r.feed(data[i:i+7],0)
            d=r.snapshot(1)
            self.assertEqual((d['mode'],d['armed'],d['rel_dm'],d['batt_dv'],d['lat_e7'],d['lon_e7']),(3,True,-15,158,209805900,1058022800))
            raw=r.pack(d)
            self.assertEqual(len(raw),18)
            self.assertEqual(unpack_e01_rf_packet(raw),dict(d,crc_ok=True))
            self.assertIsNone(unpack_e01_rf_packet(raw[:-1]+bytes([raw[-1]^1])))
            self.assertIsNone(r.snapshot(3)['rel_dm'])
            self.assertFalse(r.snapshot(4)['heartbeat'])
            self.assertIsNone(r.snapshot(4)['armed'])
    def test_reject(self):
        r=ParkingFcRx()
        hb=fixture()[0]
        r.feed(hb[:-1]+bytes([hb[-1]^1])+b''.join(fixture(sysid=2)),0)
        self.assertFalse(r.snapshot(0)['heartbeat'])
        r.feed(b''.join(fixture()[:-1]),1)
        self.assertIsNone(r.snapshot(1)['rel_dm'])
        svc=Esp32RfSerialService()
        svc.ingest_json_payload(unpack_e01_rf_packet(r.pack(r.snapshot(1))))
        self.assertIsNone(svc.get_status()['last_packet'])
        self.assertTrue(svc.get_status()['fc_monitor']['heartbeat'])
