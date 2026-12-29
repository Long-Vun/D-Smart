import sys, unittest, struct
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'3_CODE_THUAT_TOAN'))
import k230_mini_cam_streamer as k
from test_fc_monitor import fixture, mav

class ScanPositions(unittest.TestCase):
    def setUp(self):
        m=mav.MAVLink(None,srcSystem=1,srcComponent=1)
        r=self.rx=k.ParkingFcRx()
        r.feed(b''.join(fixture())+m.global_position_int_encode(100,209805900,1058022800,18000,15000,0,0,0,0).pack(m)+m.attitude_encode(0,0.,0.,0.,0,0,0).pack(m),1)
        self.config=SimpleNamespace(SCAN_FLAT_NADIR=True,SCAN_HFOV_DEG=90,SCAN_TOP_DEG=0)
        self.pkt=dict(vehicles=[dict(bbox=[24,25,82,113],confidence=.83)]*3,width=640,height=360,scene_guard={'is_parking_lot':True},detector_ok=True,fc_monitor=r.snapshot(1))
    def test_geometry(self):
        self.assertAlmostEqual(k.scan_geometry(self.rx,1,self.config)['span_m'],30)
        self.assertIsNone(k.scan_geometry(self.rx,1,None))
        self.assertIsNone(k.scan_geometry(self.rx,2,self.config))
    def test_crc_and_count(self):
        parts=list(k.scan_frames(self.pkt,19))
        self.assertEqual([p[2] for p in parts],[5,6,6])
        self.assertEqual([p[4] for p in parts],[3,0,2])
        for p in parts:
            self.assertEqual(len(p),18)
            self.assertEqual(struct.unpack('<H',p[-2:])[0],k.e01_crc16_ccitt(p[:16]))
    def test_no_scan(self):
        for fields in [dict(fc_monitor={}),dict(vehicles=self.pkt['vehicles']*22),dict(detector_ok=False)]:
            self.assertEqual(list(k.scan_frames(dict(self.pkt,**fields),19)),[])
        self.assertEqual(len(list(k.scan_frames(dict(self.pkt,vehicles=[]),20))),1)
