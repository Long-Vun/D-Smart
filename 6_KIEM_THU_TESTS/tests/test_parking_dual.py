import sys, unittest
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'3_CODE_THUAT_TOAN'))
import k230_mini_cam_streamer as k

class ParkingTests(unittest.TestCase):
    def test_no_wifi_and_back(self):
        up=k.ParkingUplink("https://example.invalid","test")
        radio=k.K230E01Transmitter()
        radio.ready=True
        radio.send_packet_bytes=Mock(return_value=True)
        for i in range(6):
            if i==1 or i==5:
                up.online=True
            if i==3:
                up.offline()
            up.publish(dict(patrol_lap=dict(total_slots=12,free_slots=5,frames_scanned=i)),i,radio)
            self.assertEqual(up.online,up.stats is not None)
        self.assertEqual(radio.send_packet_bytes.call_count,6)
        for n,call in enumerate(radio.send_packet_bytes.call_args_list):
            pkt=call.args[0]
            self.assertEqual(len(pkt),18)
            self.assertEqual(k.unpack_e01_rf_packet(pkt)["frames_scanned"],n)

    def test_drop_backlog_and_radio_independent(self):
        up=k.ParkingUplink('https://example.invalid','test')
        up.online=True
        radio=Mock(ready=True)
        radio.send_live.return_value=False
        up.publish(dict(patrol_lap={},frame_id=1),0,radio)
        up.publish(dict(patrol_lap={},frame_id=2),0.1,radio)
        self.assertEqual(up.stats['frame_id'],2)
        self.assertEqual(up.failed,1)
        up.jpeg=b'123'
        up.offline()
        self.assertIsNone(up.jpeg)
        self.assertIsNone(up.stats)
        with patch.dict(k.CONTROL_STATE,telemetry=False,stream=False):
            up.publish(dict(patrol_lap={}),1,radio)
            self.assertEqual(radio.send_live.call_count,2)

    def test_network_worker_recovers(self):
        up=k.ParkingUplink('https://example.invalid','test')
        radio=Mock(ready=True)
        def wait(ms):
            if ms==2000:
                self.assertFalse(up.online)
                up.publish(dict(patrol_lap={}),0,radio)
            elif not radio.send_live.called or radio.send_live.call_count==1:
                up.publish(dict(patrol_lap={}),1,radio)
                up.jpeg=b'frame'
            else:
                up.live=False
        with patch.object(k,'fetch_control_from_web_server',return_value={'control':{'version':1,'stream_enabled':True,'telemetry_enabled':True}}),patch.object(k,'connect_k230_network',side_effect=[None,'192.168.1.5']),patch.object(k,'_KeepAliveRawStreamClient') as raw,patch.object(k,'post_json_to_web_server') as post,patch.object(k.time,'sleep_ms',wait,create=True),patch.object(k.time,'ticks_ms',return_value=0,create=True),patch.object(k.time,'ticks_diff',return_value=0,create=True):
            up.work()
            post.assert_called_once()
            raw.return_value.push_jpeg.assert_called_once_with(b'frame')
            self.assertEqual(radio.send_live.call_count,2)

    def test_scan_radio_only_esp32_decode(self):
        from esp32_rf_serial_service import unpack_e01_rf_packet,normalize_esp32_json_payload
        radio=k.K230E01Transmitter()
        radio.ready=True
        radio.send_packet_bytes=Mock(return_value=True)
        up=k.ParkingUplink('https://example.invalid','test')
        up.online=True
        with patch.dict(k.CONTROL_STATE,stream=False,telemetry=False):
            up.publish(dict(patrol_lap=dict(total_slots=18,occupied_slots=8,free_slots=10)),0,radio)
        pkt=normalize_esp32_json_payload(unpack_e01_rf_packet(radio.send_packet_bytes.call_args.args[0]))
        self.assertTrue(pkt['scan_only'])
        self.assertEqual(pkt['free_slots'],10)
        self.assertIsNone(up.stats)

    def test_camera_loop_does_not_stop_in_rf_mode(self):
        from contextlib import ExitStack
        import itertools
        sensor=Mock()
        sensor.snapshot.side_effect=[Mock(),Mock(),KeyboardInterrupt()]
        ticks=itertools.count(0,1100)
        model=Mock(ready=True)
        model.infer.return_value=([],0)
        tx=Mock(ready=True)
        with ExitStack() as stack:
            for name,val in dict(PARKING_LINK=True,OPERATING_MODE='parking_rf',MAVLINK_BRIDGE_ENABLED=False,RF_E01_ENABLED=True,CAM_CHN_ID_2=2,CAM_CHN_ID_0=0,
              K230OnboardKpuRunner=Mock(return_value=model),K230E01Transmitter=Mock(return_value=tx),eval_k230_scene_guard=Mock(return_value={"is_parking_lot":True})).items():
                stack.enter_context(patch.object(k,name,val,create=True))
            stack.enter_context(patch.dict(k.CONTROL_STATE))
            stack.enter_context(patch.object(k.time,'ticks_ms',side_effect=lambda:next(ticks),create=True))
            stack.enter_context(patch.object(k.time,'ticks_diff',side_effect=lambda x,y:x-y,create=True))
            with patch.object(k,'connect_k230_network') as net,self.assertRaises(KeyboardInterrupt):
                k._run_k230_capture_loop(sensor)
            net.assert_not_called()
            self.assertEqual(tx.send_live.call_count,2)
            self.assertTrue(all(c.kwargs['chn']==2 for c in sensor.snapshot.call_args_list))

    def test_dual_cloud_and_local_mirror_independent(self):
        # 1) Primary (Cloud) and Mirror (Local) run on independent loops with separate buffers
        up = k.ParkingUplink('https://cloud.invalid', 'cloud-k', 'http://10.50.0.11:8000', 'local-k')
        raw_cloud, raw_local = Mock(), Mock()
        raw_local.push_jpeg.side_effect = [OSError('local down')]

        def fake_fetch(url, key=None):
            return {'control': {'version': 1, 'stream_enabled': True, 'telemetry_enabled': True}}

        def wait_primary(ms):
            up.live = False

        with patch.object(k, 'connect_k230_network', return_value='10.50.0.202'), \
             patch.object(k, 'fetch_control_from_web_server', side_effect=fake_fetch), \
             patch.object(k, '_KeepAliveRawStreamClient', return_value=raw_cloud), \
             patch.object(k, '_k230_wifi_still_up', return_value=True), \
             patch.object(k, 'post_json_to_web_server') as post_c, \
             patch.object(k.time, 'sleep_ms', wait_primary, create=True), \
             patch.object(k.time, 'ticks_ms', return_value=0, create=True), \
             patch.object(k.time, 'ticks_diff', return_value=0, create=True):
            up.stats = {'frame_id': 1, 'state_changed': True}
            up.jpeg = b'jpg-cloud'
            up.work()
            raw_cloud.push_jpeg.assert_called_once_with(b'jpg-cloud')
            post_c.assert_called_once_with('https://cloud.invalid', '/api/k230/telemetry', {'frame_id': 1, 'state_changed': True}, 'cloud-k')

        # 2) Mirror works independently even when primary (Cloud) is offline (no Internet)
        up2 = k.ParkingUplink('https://cloud.invalid', 'cloud-k', 'http://10.50.0.11:8000', 'local-k')

        def wait_mirror(ms):
            up2.live = False

        with patch.object(k, 'fetch_control_from_web_server', side_effect=fake_fetch), \
             patch.object(k, '_KeepAliveRawStreamClient', return_value=raw_local), \
             patch.object(k, '_k230_wifi_still_up', return_value=True), \
             patch.object(k, 'post_json_to_web_server') as post_l, \
             patch.object(k.time, 'sleep_ms', wait_mirror, create=True), \
             patch.object(k.time, 'ticks_ms', return_value=0, create=True), \
             patch.object(k.time, 'ticks_diff', return_value=0, create=True):
            up2.mirror_stats = {'frame_id': 9}
            up2.mirror_jpeg = b'jpg-local'
            raw_local.push_jpeg.side_effect = None
            up2.work_mirror()
            raw_local.push_jpeg.assert_called_once_with(b'jpg-local')
            post_l.assert_called_once_with('http://10.50.0.11:8000', '/api/k230/telemetry', {'frame_id': 9}, 'local-k')

        # 3) start() spawns two independent threads when mirror is configured
        with patch.dict(k.__dict__, {'OPERATING_MODE': 'parking_dual'}), \
             patch('_thread.start_new_thread') as thr:
            up.start()
            self.assertEqual(thr.call_count, 2)
