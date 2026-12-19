    // =========================================================================
    // 17. TRẠM BAY UAV GCS (TÍCH HỢP UAV_GCS + WEB SERIAL + PATROL REPORT)
    // =========================================================================
    const MAV_CMD = {
      WAYPOINT: 16,
      RTL: 20,
      LAND: 21,
      TAKEOFF: 22,
      SPLINE_WAYPOINT: 82,
    };

    const LAST_POS_STORAGE_KEY = 'dsmart_gcs_last_pos_v1';

    const apState = {
      connected: false,
      is_mock: false,
      link_alive: false,
      armed: false,
      observer_only: false,
      vehicle_name: 'D-SMART UAV-01',
      vehicle_type: 'Quadcopter',
      flight_mode: 'UNKNOWN',
      lat: 0.0,
      lon: 0.0,
      home_lat: 0.0,
      home_lon: 0.0,
      home_alt_m: 0.0,
      alt_rel_m: 0.0,
      alt_msl_m: 0.0,
      heading_deg: 0.0,
      roll_deg: 0.0,
      pitch_deg: 0.0,
      yaw_deg: 0.0,
      groundspeed_ms: 0.0,
      climb_ms: 0.0,
      throttle_pct: 0,
      battery_v: 0.0,
      battery_a: 0.0,
      battery_pct: -1,
      rc_rssi: 255,
      gps_fix_type: 0,
      gps_fix_label: 'No GPS',
      satellites: 0,
      eph_hdop: 99.9,
      mission_current_seq: 0,
      mission_status: '',
      mission_verified: false,
      mission_home_item: null,
      flight_path: [],
      mission_waypoints: [],
      status_log: [],
      prearm_warnings: [],
      mapMode: 'view', // 'view' | 'goto' | 'mission'
      mapLayer: 'hybrid', // 'hybrid' | 'road' | 'sat' | 'terrain'
      followUav: true,
      pendingGoto: null,
      draftHomeItem: { seq: 0, current: 1, frame: 0, cmd: 16, p1: 0, p2: 0, p3: 0, p4: 0, lat: 0, lon: 0, alt: 0, autocontinue: 1 },
      draftWaypoints: [],
      pipVisible: false,
      pipTimer: null,
      ws: null,
      wsRetryMs: 1200,
      pollTimer: null,
      portsLoadedOnce: false,
      _lastSeenMissionCompletedCount: null,
      _lastHudSig: '',
      _lastLogSig: '',
    };
    window._dsmartApState = apState;

    const apWebSerial = {
      active: false,
      portObj: null,
      reader: null,
      writer: null,
      ws: null,
      writeChain: Promise.resolve(),
      rx: 0, tx: 0, closing: false, opening: false, radio: false, lastRx: 0,
    };

    function _updateApWebSerialBtnUI(active) {
      const btn = document.getElementById('btnApWebSerial');
      if (!btn) return;
      btn.textContent = active ? '🔌 Ngắt USB' : '🌐 USB Trình duyệt';
      btn.className = active
        ? 'px-2.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white border border-emerald-700 text-xs font-semibold whitespace-nowrap transition'
        : 'px-2.5 py-2 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-300 text-xs font-semibold whitespace-nowrap transition';
    }

    function apSerialInfo(message) {
      const info = document.getElementById('apSerialStatus');
      if (info) info.textContent = message;
    }

    function apSerialCounters() {
      const field = document.getElementById('apSerialBytes');
      const io = apWebSerial;
      if (!field || !(io.active || io.rx || io.tx)) return;
      const hb = apState.connected && String(apState.port).startsWith('WEBSERIAL://') && apState.heartbeat_age_ms != null
        ? `HEARTBEAT cách đây ${((apState.heartbeat_age_ms + Math.max(0, Date.now() - apLastTelemetry)) / 1000).toFixed(1)} s` : 'Chưa có HEARTBEAT';
      const rxAge = io.lastRx ? ` · RX gần nhất ${((Date.now() - io.lastRx) / 1000).toFixed(1)} s` : '';
      field.textContent = `USB RX ${io.rx} B · TX ${io.tx} B${rxAge} · ${hb}`;
    }

    async function apDisconnectWebSerial(silent = false) {
      if (apWebSerial.closing) return;
      const {ws, reader, writer, portObj} = apWebSerial;
      Object.assign(apWebSerial, {closing: true, active: false, ws: null, reader: null, writer: null, portObj: null});
      _updateApWebSerialBtnUI(false);
      try {
        try { ws?.close(); } catch (_) {}
        try { await reader?.cancel(); } catch (_) {}
        try { reader?.releaseLock(); } catch (_) {}
        try { await writer?.abort(); } catch (_) {}
        try { writer?.releaseLock(); } catch (_) {}
        try { await portObj?.close(); } catch (_) {}
      } finally {
        apWebSerial.closing = false;
      }
      if (!silent) {
        apSerialInfo('Đã ngắt cổng USB.');
        showToast('Đã ngắt kết nối Web Serial ArduPilot.', 'info');
      }
    }

    async function apConnectWebSerial(radio = false) {
      if (!requireAdminControl('kết nối FC qua Web Serial')) return false;
      if (apWebSerial.closing || apWebSerial.opening) return false;
      if (apWebSerial.active) {
        if (window.confirm('Ngắt kết nối USB với FC? UAV có thể tiếp tục nhiệm vụ hoặc kích hoạt failsafe.')) await apDisconnectWebSerial();
        return false;
      }
      if (apState.connected) return showToast('Hãy ngắt phiên FC hoặc mô phỏng hiện tại trước.', 'warning');
      apWebSerial.opening = true;
      try {
        return await apOpenSerialPort(radio);
      } finally {
        apWebSerial.opening = false;
      }
    }

    async function apOpenSerialPort(radio) {
      if (typeof navigator === 'undefined' || !navigator.serial || typeof navigator.serial.requestPort !== 'function') {
        showToast('Trình duyệt hiện tại không hỗ trợ Web Serial API — hãy dùng Chrome hoặc Microsoft Edge trên HTTPS / http://127.0.0.1:8000!', 'error');
        return false;
      }
      const baud = Number(document.getElementById('apBaudSelect')?.value || 57600);
      const tok = String((appState.user && appState.user.sessionToken) || '');
      if (!tok || tok.startsWith('tok_')) {
        showToast('Vui lòng đăng nhập phiên Server thực trước khi mở cầu Web Serial!', 'warning');
        return false;
      }
      let port = null;
      try {
        port = await navigator.serial.requestPort();
      } catch (errPick) {
        if (errPick && errPick.name === 'NotFoundError') return false;
        showToast('Không chọn được cổng COM USB: ' + (errPick && errPick.message ? errPick.message : errPick), 'error');
        return false;
      }
      try {
        await port.open({ baudRate: baud });
      } catch (errOpen) {
        const msg = String((errOpen && errOpen.message) || errOpen || '');
        if (/open|serial|access|denied|already|lock/i.test(msg) || (errOpen && (errOpen.name === 'NetworkError' || errOpen.name === 'InvalidStateError'))) {
          showToast('⚠️ Cổng COM đang bị Mission Planner / QGroundControl / Arduino IDE chiếm giữ — hãy đóng phần mềm đó rồi thử lại!', 'warning');
        } else {
          showToast('Không mở được cổng COM USB: ' + msg, 'error');
        }
        return false;
      }

      if (!port.writable || !port.readable) {
        try { await port.close(); } catch (_) {}
        apSerialInfo('Cổng USB không hỗ trợ truyền hai chiều.');
        return false;
      }
      Object.assign(apWebSerial, {rx: 0, tx: 0, lastRx: 0, radio});
      apSerialInfo(`USB đã mở ở ${baud} baud. Chờ cầu WebSocket…`);
      apWebSerial.portObj = port;
      apWebSerial.writer = port.writable ? port.writable.getWriter() : null;
      apWebSerial.writeChain = Promise.resolve();
      apWebSerial.active = true;
      _updateApWebSerialBtnUI(true);

      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${proto}//${location.host}/ws/ardupilot/webserial?token=${encodeURIComponent(tok)}&baud=${baud}&label=${encodeURIComponent(radio ? 'WEBSERIAL://LORA' : 'WEBSERIAL://USB-FC')}`;
      const ws = new WebSocket(wsUrl);
      ws.binaryType = 'arraybuffer';
      apWebSerial.ws = ws;

      const current = () => apWebSerial.ws === ws && apWebSerial.active;
      const stop = reason => {
        if (!current()) return;
        apSerialInfo(reason);
        showToast(reason, 'error');
        apDisconnectWebSerial(true);
      };
      const pump = async () => {
        try {
          const reader = port.readable.getReader();
          apWebSerial.reader = reader;
          while (current()) {
            const {value, done} = await reader.read();
            if (done || !current()) break;
            if (value?.length && ws.readyState === WebSocket.OPEN) {
              apWebSerial.rx += value.length;
              apWebSerial.lastRx = Date.now();
              ws.send(value);
            }
          }
          stop('USB ngừng nhận dữ liệu. Kiểm tra kết nối bộ thu.');
        } catch (err) { stop('Lỗi đọc USB · ' + err.message); }
      };
      ws.onmessage = ev => {
        if (!current()) return;
        if (typeof ev.data === 'string') {
          let msg;
          try { msg = JSON.parse(ev.data); } catch (_) { return stop('Phản hồi WebSocket không hợp lệ.'); }
          if (msg.type === 'bridge_ready' && !apWebSerial.reader) {
            apSerialInfo(`Đã mở USB ${baud} baud. Đang chờ HEARTBEAT ArduCopter…`);
            pump();
          } else if (msg.type === 'connected') {
            if (msg.ardupilot) apApplyTelemetryState(msg.ardupilot);
            apStartTelemetryStream();
            apSerialInfo(`${radio ? 'LoRa · lưu lượng thấp' : 'Web Serial'} · ${baud} baud. Dùng Kiểm tra PreArm để kiểm tra chiều gửi khi DISARM.`);
          } else if (msg.type === 'error') {
            const why = !apWebSerial.rx ? 'USB chưa nhận byte nào. Kiểm tra COM, nguồn và baud của ESP32.'
              : 'Có byte USB nhưng thiếu HEARTBEAT hợp lệ. Kiểm tra MAVLink nhị phân, baud và liên kết radio.';
            stop(String(msg.detail || '').includes('HEARTBEAT') ? why : msg.detail || why);
          }
          return;
        }
        const writer = apWebSerial.writer;
        const received = performance.now();
        apWebSerial.writeChain = apWebSerial.writeChain.then(async () => {
          if (!current() || writer !== apWebSerial.writer) return;
          if (performance.now() - received > 1000) return stop('Hàng đợi USB bị trễ. Đã ngắt để tránh gửi lệnh cũ.');
          const buf = new Uint8Array(ev.data);
          if (buf.length) {
            await writer.write(buf);
            if (current()) apWebSerial.tx += buf.length;
          }
        }).catch(err => stop('Lỗi ghi USB · ' + err.message));
      };
      ws.onclose = ev => stop(`Cầu USB đã đóng (WS ${ev.code}). Kiểm tra kết nối và quyền quản trị.`);
      ws.onerror = () => stop('Mất kết nối WebSocket của cổng USB.');
      return true;
    }

    const apMapCtx = {
      map: null,
      layers: {},
      searchMarker: null,
      uavMarker: null,
      homeMarker: null,
      lastPosMarker: null,
      pathPolyline: null,
      missionPolyline: null,
      missionMarkers: [],
      gotoMarker: null,
      centeredOnce: false,
    };

    function _apEscHtml(s) {
      return String(s || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
    }

    function _apFormatTime(epochSec) {
      try {
        const d = new Date(Number(epochSec) * 1000);
        return d.toTimeString().slice(0, 8);
      } catch (_) {
        return '--:--:--';
      }
    }

    function _apIsValidCoord(lat, lon) {
      const la = Number(lat), lo = Number(lon);
      return Number.isFinite(la) && Number.isFinite(lo) && Math.abs(la) <= 90 && Math.abs(lo) <= 180 && (Math.abs(la) > 1e-4 || Math.abs(lo) > 1e-4);
    }

    function _apHaversineM(lat1, lon1, lat2, lon2) {
      const r = 6371000.0;
      const p1 = (lat1 * Math.PI) / 180.0;
      const p2 = (lat2 * Math.PI) / 180.0;
      const dp = ((lat2 - lat1) * Math.PI) / 180.0;
      const dl = ((lon2 - lon1) * Math.PI) / 180.0;
      const a = Math.sin(dp * 0.5) ** 2 + Math.cos(p1) * Math.cos(p2) * (Math.sin(dl * 0.5) ** 2);
      return 2.0 * r * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0.0, 1.0 - a)));
    }

    function _apLoadSavedPos() {
      try {
        const raw = localStorage.getItem(LAST_POS_STORAGE_KEY);
        if (!raw) return null;
        const d = JSON.parse(raw);
        if (d && _apIsValidCoord(d.lat, d.lon)) return { lat: Number(d.lat), lon: Number(d.lon) };
      } catch (_) { }
      return null;
    }

    function _apSaveLastPos(lat, lon) {
      if (!_apIsValidCoord(lat, lon)) return;
      try {
        localStorage.setItem(LAST_POS_STORAGE_KEY, JSON.stringify({ lat: Number(lat.toFixed(6)), lon: Number(lon.toFixed(6)) }));
      } catch (_) { }
    }

    function _apDroneSvgHtml(headingDeg, vehicleType, armed) {
      const hdg = Number.isFinite(Number(headingDeg)) ? Number(headingDeg) : 0;
      const armColor = armed ? '#ff5252' : '#38bdf8';
      const svgQuad = `<svg viewBox="0 0 100 100" width="40" height="40" xmlns="http://www.w3.org/2000/svg"><line x1="20" y1="20" x2="80" y2="80" stroke="white" stroke-width="6"/><line x1="20" y1="80" x2="80" y2="20" stroke="white" stroke-width="6"/><circle cx="20" cy="20" r="12" fill="${armColor}" stroke="white" stroke-width="2"/><circle cx="80" cy="20" r="12" fill="${armColor}" stroke="white" stroke-width="2"/><circle cx="20" cy="80" r="12" fill="#90a4ae" stroke="white" stroke-width="2"/><circle cx="80" cy="80" r="12" fill="#90a4ae" stroke="white" stroke-width="2"/><polygon points="50,18 58,34 42,34" fill="#ffeb3b"/></svg>`;
      const svgPlane = `<svg viewBox="0 0 100 100" width="40" height="40" xmlns="http://www.w3.org/2000/svg"><path d="M50 10 L55 35 L95 45 L95 55 L55 55 L55 75 L70 85 L70 95 L50 90 L30 95 L30 85 L45 75 L45 55 L5 55 L5 45 L45 35 Z" fill="#00e676" stroke="white" stroke-width="2"/></svg>`;
      const svgVtol = `<svg viewBox="0 0 100 100" width="40" height="40" xmlns="http://www.w3.org/2000/svg"><path d="M50 10 L55 35 L95 45 L95 55 L55 55 L55 75 L70 85 L70 95 L50 90 L30 95 L30 85 L45 75 L45 55 L5 55 L5 45 L45 35 Z" fill="#00e676" stroke="white" stroke-width="2"/><circle cx="30" cy="50" r="10" fill="${armColor}" stroke="white" stroke-width="2"/><circle cx="70" cy="50" r="10" fill="${armColor}" stroke="white" stroke-width="2"/><circle cx="30" cy="80" r="8" fill="#90a4ae" stroke="white" stroke-width="2"/><circle cx="70" cy="80" r="8" fill="#90a4ae" stroke="white" stroke-width="2"/></svg>`;
      let chosen = svgQuad;
      if (vehicleType === 'Fixed-Wing') chosen = svgPlane;
      else if (vehicleType === 'VTOL') chosen = svgVtol;
      return `<div style="transform: rotate(${hdg.toFixed(1)}deg); width:40px; height:40px; filter: drop-shadow(0 2px 4px rgba(0,0,0,0.45));">${chosen}</div>`;
    }

    // -------------------------------------------------------------------------
    // Artificial Horizon & Compass HUD (Canvas port of CustomCompassWidget)
    // -------------------------------------------------------------------------
    function apDrawCompassHud(rollDeg, pitchDeg, headingDeg, force = false) {
      const cv = document.getElementById('apCompassCanvas');
      if (!cv) return;
      const r = Number.isFinite(Number(rollDeg)) ? Number(rollDeg) : 0;
      const p = Number.isFinite(Number(pitchDeg)) ? Number(pitchDeg) : 0;
      const h = ((Number.isFinite(Number(headingDeg)) ? Number(headingDeg) : 0) % 360 + 360) % 360;
      const sig = `${r.toFixed(1)}|${p.toFixed(1)}|${h.toFixed(1)}`;
      if (!force && sig === apState._lastHudSig) return;
      apState._lastHudSig = sig;

      const ctx = cv.getContext('2d');
      if (!ctx) return;
      const w = cv.width, ht = cv.height;
      const side = Math.min(w, ht);
      const scale = side / 200.0;
      const cx = w / 2.0, cy = ht / 2.0;
      const outerR = side / 2.0 - 3.0 * scale;
      const faceR = outerR * 0.74;

      ctx.clearRect(0, 0, w, ht);

      // Outer bezel
      ctx.beginPath();
      ctx.arc(cx, cy, outerR, 0, Math.PI * 2);
      ctx.fillStyle = '#25282b';
      ctx.fill();
      ctx.lineWidth = Math.max(2.0, 4.0 * scale);
      ctx.strokeStyle = '#101214';
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(cx, cy, outerR - 5.0 * scale, 0, Math.PI * 2);
      ctx.lineWidth = Math.max(1.0, 1.5 * scale);
      ctx.strokeStyle = '#55595d';
      ctx.stroke();

      // Clipped artificial horizon
      ctx.save();
      ctx.beginPath();
      ctx.arc(cx, cy, faceR, 0, Math.PI * 2);
      ctx.clip();

      ctx.translate(cx, cy);
      ctx.rotate((-r * Math.PI) / 180.0);
      const pxPerDeg = faceR / 31.0;
      const horY = Math.max(-faceR * 1.4, Math.min(faceR * 1.4, p * pxPerDeg));

      ctx.fillStyle = '#3f97dc';
      ctx.fillRect(-faceR * 3, -faceR * 3, faceR * 6, faceR * 3 + horY);
      ctx.fillStyle = '#78613f';
      ctx.fillRect(-faceR * 3, horY, faceR * 6, faceR * 3);

      ctx.beginPath();
      ctx.moveTo(-faceR * 1.5, horY);
      ctx.lineTo(faceR * 1.5, horY);
      ctx.lineWidth = Math.max(2.0, 3.0 * scale);
      ctx.strokeStyle = '#8f1017';
      ctx.stroke();

      ctx.font = `bold ${Math.max(8, Math.round(10 * scale))}px Arial, sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = '#ffffff';
      ctx.strokeStyle = '#ffffff';
      [-10, -5, 5, 10].forEach(pm => {
        const yy = horY - pm * pxPerDeg;
        const hw = faceR * (Math.abs(pm) === 10 ? 0.31 : 0.18);
        ctx.beginPath();
        ctx.moveTo(-hw, yy);
        ctx.lineTo(hw, yy);
        ctx.lineWidth = Math.max(1.2, 2.0 * scale);
        ctx.stroke();
        if (Math.abs(pm) === 10) {
          ctx.fillText(String(pm), -hw - 12 * scale, yy);
          ctx.fillText(String(pm), hw + 12 * scale, yy);
        }
      });
      ctx.restore();

      // Inner ring border
      ctx.beginPath();
      ctx.arc(cx, cy, faceR, 0, Math.PI * 2);
      ctx.lineWidth = Math.max(2.0, 3.0 * scale);
      ctx.strokeStyle = '#090a0b';
      ctx.stroke();

      // Compass rotating 10-degree ticks & N/E/S/W
      const tickOuter = outerR - 8.5 * scale;
      const cardinals = { 0: 'N', 90: 'E', 180: 'S', 270: 'W' };
      ctx.font = `bold ${Math.max(9, Math.round(14 * scale))}px Arial, sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      for (let deg = 0; deg < 360; deg += 10) {
        const isCard = Object.prototype.hasOwnProperty.call(cardinals, deg);
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(((deg - h) * Math.PI) / 180.0);
        const tickLen = (isCard ? 12.0 : 6.5) * scale;
        ctx.beginPath();
        ctx.moveTo(0, -tickOuter);
        ctx.lineTo(0, -tickOuter + tickLen);
        ctx.lineWidth = Math.max(1.0, (isCard ? 2.4 : 1.5) * scale);
        ctx.strokeStyle = '#ffffff';
        ctx.stroke();
        if (isCard) {
          ctx.fillStyle = deg === 0 ? '#facc15' : '#ffffff';
          ctx.fillText(cardinals[deg], 0, -tickOuter + 20 * scale);
        }
        ctx.restore();
      }

      // Fixed red top heading pointer
      const ptrY = cy - faceR + 2.0 * scale;
      ctx.beginPath();
      ctx.moveTo(cx, ptrY);
      ctx.lineTo(cx - 6.5 * scale, ptrY + 18.0 * scale);
      ctx.lineTo(cx + 6.5 * scale, ptrY + 18.0 * scale);
      ctx.closePath();
      ctx.fillStyle = '#ed1c24';
      ctx.fill();
      ctx.lineWidth = Math.max(1.0, 1.3 * scale);
      ctx.strokeStyle = '#ffffff';
      ctx.stroke();

      // Fixed aircraft wing reference
      ctx.beginPath();
      ctx.moveTo(cx - 38 * scale, cy);
      ctx.lineTo(cx - 12 * scale, cy);
      ctx.lineTo(cx, cy + 5 * scale);
      ctx.lineTo(cx + 12 * scale, cy);
      ctx.lineTo(cx + 38 * scale, cy);
      ctx.lineWidth = Math.max(2.0, 3.0 * scale);
      ctx.strokeStyle = '#861018';
      ctx.stroke();

      // Own-aircraft icon arrow
      const ay = cy + faceR * 0.49;
      ctx.beginPath();
      ctx.moveTo(cx, ay - 12 * scale);
      ctx.lineTo(cx - 8 * scale, ay + 9 * scale);
      ctx.lineTo(cx, ay + 5 * scale);
      ctx.lineTo(cx + 8 * scale, ay + 9 * scale);
      ctx.closePath();
      ctx.fillStyle = '#1976b9';
      ctx.fill();
      ctx.lineWidth = Math.max(1.0, 1.1 * scale);
      ctx.strokeStyle = '#d7e9f7';
      ctx.stroke();
    }

    // -------------------------------------------------------------------------
    // Dynamic Right-Click Context Menu & Slide-to-Confirm ARM Modal
    // -------------------------------------------------------------------------
    function _apHideContextMenu() {
      const m = document.getElementById('apMapContextMenu');
      if (m) m.remove();
    }

    function _apShowMapContextMenu(clientX, clientY, lat, lon) {
      _apHideContextMenu();
      const menu = document.createElement('div');
      menu.id = 'apMapContextMenu';
      menu.style.position = 'fixed';
      menu.style.left = `${Math.min(window.innerWidth - 230, Math.max(8, clientX))}px`;
      menu.style.top = `${Math.min(window.innerHeight - 190, Math.max(8, clientY))}px`;
      menu.style.zIndex = '9999';
      menu.className = 'w-56 rounded-2xl bg-slate-900/95 text-white border border-slate-700 shadow-2xl p-1.5 flex flex-col gap-1 text-xs font-sans';
      menu.innerHTML = `
        <div class="px-2.5 py-1 text-[10px] font-mono-code text-sky-300 border-b border-slate-700/80">${lat.toFixed(6)}, ${lon.toFixed(6)}</div>
        <button type="button" data-ctx="goto" class="text-left px-2.5 py-1.5 rounded-xl hover:bg-sky-600 font-semibold transition">🚀 Bay tới đây (GUIDED)</button>
        <button type="button" data-ctx="land_at" class="text-left px-2.5 py-1.5 rounded-xl hover:bg-rose-600 font-semibold transition">🛬 Hạ cánh tại đây (LAND)</button>
        <button type="button" data-ctx="wp" class="text-left px-2.5 py-1.5 rounded-xl hover:bg-emerald-600 font-semibold transition">🚩 Thêm Waypoint tại đây</button>
        <button type="button" data-ctx="home" class="text-left px-2.5 py-1.5 rounded-xl hover:bg-amber-600 font-semibold transition">🏠 Đặt HOME tại đây</button>
      `;
      menu.querySelectorAll('[data-ctx]').forEach(btn => {
        btn.addEventListener('click', async () => {
          const act = btn.getAttribute('data-ctx');
          _apHideContextMenu();
          if (act === 'wp') {
            if (!requireAdminControl('thêm Waypoint')) return;
            _apAddDraftWaypoint(lat, lon);
            return;
          }
          if (!_apCheckObserverGuard()) return;
          if (act === 'goto') {
            _apSetPendingGoto(lat, lon);
          } else if (act === 'land_at') {
            const res = await apApiPost('/api/ardupilot/land_at', { lat, lon }, 'hạ cánh tại tọa độ đã chọn');
            if (res) showToast(`🛬 UAV đang hạ cánh tại (${lat.toFixed(5)}, ${lon.toFixed(5)})`, 'success');
          } else if (act === 'home') {
            const res = await apApiPost('/api/ardupilot/set_home', { lat, lon }, 'đặt HOME mới');
            if (res) showToast(`🏠 Đã đặt HOME tại (${lat.toFixed(5)}, ${lon.toFixed(5)})`, 'success');
          }
        });
      });
      document.body.appendChild(menu);
    }

    let fcLastReply = 0;
    function showFcReport() {
      const list = document.getElementById('fcReadings');
      const live = apState.connected && apState.link_alive && !apState.is_mock;
      const sys = live && apState.sensor_report;
      const gps = live && apState.gps1_report;
      const unknown = 'Chưa có dữ liệu mới';
      const errors = live && !apState.armed ? (apState.prearm_warnings || []).join(' ') : '';
      const hints = [];
      const rows = [];
      function row(label, value, tone = 0) {
        rows.push([label, value, tone]);
      }
      function sensor(label, key, alarm, help, prefix = '') {
        const fault = alarm.test(errors);
        const status = sys ? sys[key] : null;
        if (fault || status === false) hints.push(help);
        const value = fault ? 'Có cảnh báo gần đây' : status === false ? 'FC báo lỗi'
          : status === true ? 'FC báo tốt' : 'Chưa rõ';
        row(label, prefix + value, fault || status === false ? -1 : status === true ? 1 : 0);
      }
      if (!live) {
        fcLastReply = 0;
        row('MAVLink', apState.is_mock ? 'Mô phỏng' : apState.connected ? 'Mất tín hiệu' : 'Chưa kết nối');
      } else {
        row('HEARTBEAT', 'Đang nhận · SYS ' + apState.target_system, 1);
        row('Hai chiều', fcLastReply && performance.now() - fcLastReply < 10000
          ? 'Đã nhận ACK 401 trong 10 s qua' : 'Chưa xác minh gần đây');
        row('GPS 1', gps ? [gps.fix, gps.sat == null ? '' : gps.sat + ' vệ tinh',
          gps.hdop == null ? '' : 'HDOP ' + gps.hdop.toFixed(2)].filter(Boolean).join(' · ') : unknown);
        row('REL gốc từ FC', apState.altitude_fresh && Number.isFinite(apState.alt_rel_m)
          ? apState.alt_rel_m.toFixed(2) + ' m · Chỉ để đối chiếu' : 'Chưa có dữ liệu mới');
        row('Home', apState.home_reported ? 'Đã nhận HOME_POSITION' : 'Chưa có xác nhận từ FC');
        sensor('La bàn', 'compass', /compass|magnetometer/i,
          'La bàn · Kiểm tra dây SDA, SCL và cảm biến trong Mission Planner.');
        sensor('Pin 4S', 'battery', /battery|batt\b/i,
          'Pin · Đối chiếu điện áp đo được với FC và ngưỡng BATT_ARM_VOLT.',
          sys && sys.volts != null ? sys.volts.toFixed(2) + ' V · ' : '');
        sensor('Bộ thu RC', 'rc', /\bRC\b/i,
          'RC · Nếu chỉ dùng web, kiểm tra cấu hình GCS và phương án khi mất liên lạc.');
        row('PreArm', apState.armed ? 'Đang ARM' : apState.prearm_health === false ? 'Chưa đạt'
          : errors ? 'Xem cảnh báo 30 s gần đây' : apState.prearm_health === true ? 'FC báo đạt' : unknown,
          !apState.armed && (errors || apState.prearm_health === false) ? -1 : 0);
      }
      const key = JSON.stringify(rows);
      if (list.dataset.rows !== key) {
        list.dataset.rows = key;
        list.replaceChildren();
        for (const [name, value, tone] of rows) {
          const line = document.createElement('div');
          line.style.cssText = 'display:flex;justify-content:space-between;gap:10px;border-bottom:1px solid #e7edf3;padding:6px 0';
          const label = document.createElement('dt');
          label.style.cssText = 'flex-shrink:0;color:#475569';
          label.textContent = name;
          const result = document.createElement('dd');
          result.style.cssText = 'text-align:right;font-weight:600;color:' + (tone < 0 ? '#be123c' : tone > 0 ? '#047857' : '#475569');
          result.textContent = value;
          line.append(label, result);
          list.append(line);
        }
      }
      document.getElementById('fcHint').textContent = hints.join('\n');
    }

    function readFcParams(raw) {
      const keys = ['FS_GCS_ENABLE','FS_GCS_TIMEOUT','FS_OPTIONS','FS_THR_ENABLE',
        'BATT_MONITOR','BATT_ARM_VOLT','BATT_VOLT_MULT','COMPASS_USE','COMPASS_DEV_ID','GPS_TYPE','GPS1_TYPE'];
      const values = new Map();
      for (const line of raw.split(/\r?\n/)) {
        const match = line.trim().match(/^([A-Z0-9_]+)(?:\s*,\s*|\s+)([-+\d.eE]+)$/);
        if (!match || !keys.includes(match[1]) || !Number.isFinite(Number(match[2]))) continue;
        if (values.has(match[1]) && values.get(match[1]) !== Number(match[2]))
          return 'File chứa giá trị mâu thuẫn cho ' + match[1];
        values.set(match[1], Number(match[2]));
      }
      if (!values.size) return 'Không thấy thông số phù hợp. Chọn file xuất từ Full Parameter List.';
      const summary = keys.filter(k => values.has(k)).map(k => k + ' = ' + values.get(k));
      if (values.get('FS_GCS_ENABLE') === 0) summary.unshift('Cảnh báo · File cho thấy bảo vệ mất kết nối GCS đang tắt.');
      if (!values.has('FS_GCS_ENABLE')) summary.unshift('Thiếu FS_GCS_ENABLE trong file.');
      return summary.join('\n');
    }

    async function loadFcParams(event) {
      const input = event.target;
      const file = input.files[0];
      const out = document.getElementById('fcParams');
      out.textContent = '';
      if (!file) return;
      if (!/\.par(am|m)$/i.test(file.name) || file.size > 1048576) {
        out.textContent = 'Chọn file .param hoặc .parm tối đa 1 MB.';
        return;
      }
      try {
        const raw = await file.text();
        if (input.files[0] === file) out.textContent = readFcParams(raw);
      } catch {
        if (input.files[0] === file) out.textContent = 'Không đọc được file.';
      }
    }

    let armPending = false;
    function armFeedback(message) {
      document.getElementById('apArmFeedback').textContent = message;
    }
    function armLockReason() {
      if (!isCurrentUserAdmin()) return 'Cần tài khoản quản trị để điều khiển.';
      if (!apState.connected) return 'Chưa kết nối FC. Với ESP32, chọn LoRa / ESP32 qua USB.';
      if (!apState.link_alive) return 'Mất HEARTBEAT hoặc telemetry web. Đã khóa ARM. Kiểm tra USB RX và đường truyền.';
      if (apState.observer_only) return 'Đang bật Chỉ giám sát. Web không gửi lệnh.';
      if (!apState.armed && !apState.is_mock && apState.flight_mode === 'AUTO') return 'FC đang ở AUTO. Web không ARM trong AUTO. Kiểm tra chế độ trên tay điều khiển.';
      return '';
    }
    function renderArmPanel() {
      showFcReport();
      const reason = armLockReason();
      const arm = document.getElementById('btnApOpenArmSlider');
      const check = document.getElementById('btnApCheckPrearm');
      const radio = document.getElementById('btnApRadio');
      if (radio) radio.textContent = apWebSerial.active ? 'Ngắt USB' : 'LoRa / ESP32 qua USB';
      arm.disabled = Boolean(reason) || armPending;
      arm.classList.toggle('opacity-45', arm.disabled);
      arm.title = reason;
      check.disabled = armPending || !isCurrentUserAdmin() || !apState.connected || !apState.link_alive || apState.observer_only || apState.armed;
      const health = apState.prearm_health === false ? 'FC báo chưa đạt PreArm.' :
        apState.prearm_health === true ? 'SYS_STATUS báo PreArm đạt. FC vẫn kiểm tra lại khi ARM.' : 'Chưa có kết quả SYS_STATUS về PreArm.';
      document.getElementById('apArmReason').textContent = reason || (apState.is_mock ? 'Đang mô phỏng.' :
        apState.armed ? 'FC đang ARM.' : `${apState.flight_mode} · DISARM · ${health}`);
      const warnings = apState.link_alive && !apState.armed ? (apState.prearm_warnings || []).join(' · ') : '';
      document.getElementById('apFcWarnings').textContent = warnings ? 'Cảnh báo 30 giây gần đây · ' + warnings : '';
      const modal = document.getElementById('apArmSlideModal');
      if (modal && (reason || modal.dataset.mode !== apState.flight_mode || modal.dataset.armed !== String(apState.armed))) {
        modal.remove();
        armFeedback('Trạng thái liên kết hoặc FC đã đổi. Đã hủy xác nhận.');
      }
      apSerialCounters();
    }

    async function apArmRequest(action) {
      if (armPending || !requireAdminControl(action)) return;
      const link = apState.link_id;
      const diagnostic = action === 'PreArm';
      const body = diagnostic ? {link_id: link} : {link_id: link, arm: action === 'ARM', confirm: true};
      armPending = true;
      armFeedback(`Đang chờ FC phản hồi ${action}…`);
      renderArmPanel();
      try {
        const res = await _k230AuthedFetch('/api/ardupilot/' + (diagnostic ? 'prearm' : 'arm'),
          {method: 'POST', body: JSON.stringify(body)});
        const data = await res.json();
        if (link !== apState.link_id) return;
        if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
        if (data.state?.link_id !== link) throw new Error('Không xác minh được phiên FC.');
        if (diagnostic) {
          if (data.ack && data.ack !== 'MOCK' && apState.link_alive) fcLastReply = performance.now();
          armFeedback(data.ack === 'MOCK' ? 'Mô phỏng, chưa có liên kết radio thật.' :
            `Phản hồi hai chiều · ACK 401 = ${data.ack}. Đây là phản hồi lệnh kiểm tra. Xem SYS_STATUS và cảnh báo FC.`);
        } else {
          if (data.ack !== 'ACCEPTED' || data.state.armed !== body.arm) throw new Error('Chưa xác nhận trạng thái FC.');
          armFeedback('FC xác nhận ' + action + '.');
        }
      } catch (err) {
        if (link === apState.link_id) armFeedback(`${action} · ${err.message} Kiểm tra trạng thái FC trước khi thao tác tiếp.`);
      } finally {
        armPending = false;
        renderArmPanel();
      }
    }

    function _apOpenArmSlideModal() {
      if (!requireAdminControl('ARM / DISARM động cơ UAV')) return;
      if (!_apCheckObserverGuard()) return;
      if (!apState.connected) {
        showToast('Chưa kết nối FC SpeedyBee F405 Mini! Hãy cắm USB hoặc bật cầu nối không dây K230 Wi-Fi MAVLink.', 'warning');
        return;
      }
      const old = document.getElementById('apArmSlideModal');
      if (old) old.remove();

      const modal = document.createElement('div');
      modal.id = 'apArmSlideModal';
      modal.className = 'fixed inset-0 z-[9999] bg-slate-950/65 flex items-center justify-center p-4';
      const armLink = apState.link_id;
      modal.dataset.mode = apState.flight_mode;
      modal.dataset.armed = String(apState.armed);
      modal.style.overflowY = 'auto';
      const defaultAct = apState.armed ? 'DISARM' : 'ARM';
      const curMode = String(apState.flight_mode || 'UNKNOWN').toUpperCase();
      const gpsFix = Number(apState.gps_fix_type || 0);
      const gpsLabel = String(apState.gps_fix_label || 'No GPS');
      const batV = Number(apState.battery_v || 0);
      const prearmHtml = (apState.prearm_warnings || []).map(w => `<div>${_apEscHtml(w)}</div>`).join('')
        || 'Xem trạng thái FC và kiểm tra PreArm trước khi xác nhận.';
      modal.innerHTML = `
        <div style="max-height:94vh;overflow:auto" class="w-full max-w-md rounded-3xl bg-slate-900 text-white border border-slate-700 shadow-2xl p-5 flex flex-col gap-3.5">
          <div class="flex items-center justify-between">
            <h3 class="text-sm font-extrabold">🔒 Xác nhận ARM / DISARM (Slide-to-Confirm)</h3>
            <button type="button" id="btnCloseArmModal" class="w-7 h-7 rounded-full bg-slate-800 hover:bg-slate-700 text-xs font-bold">✕</button>
          </div>
          <div class="rounded-2xl bg-slate-800/80 border border-slate-700 px-3 py-2 text-[11px] font-mono-code flex flex-wrap gap-x-3 gap-y-1 text-slate-200">
            <span>Mode: <b class="text-sky-300">${_apEscHtml(curMode)}</b></span>
            <span>GPS: <b class="${gpsFix >= 3 ? 'text-emerald-300' : 'text-amber-300'}">${_apEscHtml(gpsLabel)} (${Number(apState.satellites || 0)} sats)</b></span>
            <span>Pin: <b class="${batV >= 6.0 ? 'text-emerald-300' : 'text-amber-300'}">${batV.toFixed(2)}V</b></span>
            <span class="w-full truncate text-slate-400">Link: ${_apEscHtml(apState.port || '--')}</span>
          </div>
          <div id="apArmPrearmBox" class="rounded-2xl bg-slate-950/70 border border-amber-500/35 px-3 py-2 text-[11px] text-amber-200 flex flex-col gap-1">
            ${prearmHtml}
          </div>
          <p class="text-xs text-amber-200">Kiểm tra vùng cánh quạt. Khi thử trên bàn, tháo toàn bộ cánh trước khi cấp nguồn. Giữ nguyên kiểm tra PreArm của FC.</p>
          <div id="apArmSlideHint" class="text-center text-xs font-bold text-amber-400">
            Kéo hết sang phải (100%) để xác nhận lệnh ${defaultAct}
          </div>
          <div class="rounded-2xl bg-slate-800 border border-slate-700 p-3">
            <input id="apArmSlideRange" type="range" min="0" max="100" value="0" class="w-full accent-amber-500 cursor-pointer h-6" />
          </div>
          <div class="flex justify-end">
            <button type="button" id="btnCancelArmModal" class="px-4 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold">Hủy</button>
          </div>
        </div>
      `;
      document.body.appendChild(modal);

      const rng = document.getElementById('apArmSlideRange');
      rng.addEventListener('input', () => {
        document.getElementById('apArmSlideHint').textContent = `${defaultAct} · ${rng.value}% · Kéo đến 100% để xác nhận`;
      });
      const closeModal = () => modal.remove();
      document.getElementById('btnCloseArmModal').addEventListener('click', closeModal);
      document.getElementById('btnCancelArmModal').addEventListener('click', closeModal);
      let submitted = false;
      const releaseFn = async () => {
        if (submitted) return;
        if (Number(rng.value) >= 100) {
          submitted = true;
          if (!modal.isConnected || armLink !== apState.link_id || armLockReason()
              || modal.dataset.mode !== apState.flight_mode || modal.dataset.armed !== String(apState.armed)) {
            closeModal();
            return armFeedback('Đã hủy do trạng thái FC thay đổi.');
          }
          closeModal();
          await apArmRequest(defaultAct);
        } else {
          rng.value = '0';
          document.getElementById('apArmSlideHint').textContent = 'Chưa gửi lệnh. Cần kéo hết đến 100%.';
        }
      };
      rng.addEventListener('mouseup', releaseFn);
      rng.addEventListener('touchend', releaseFn);
      rng.addEventListener('change', () => { if (Number(rng.value) >= 100) releaseFn(); });
    }

    function _apCheckObserverGuard() {
      if (apState.observer_only) {
        showToast('👁 CHỈ GIÁM SÁT đang BẬT — đã khóa mọi lệnh gửi xuống Flight Controller!', 'warning');
        return false;
      }
      return true;
    }

    function _apSetPendingGoto(lat, lon) {
      if (!requireAdminControl('chọn điểm bay tới GUIDED')) return;
      if (!_apCheckObserverGuard()) return;
      apState.pendingGoto = { lat, lon };
      if (apMapCtx.map) {
        if (apMapCtx.gotoMarker) {
          apMapCtx.gotoMarker.setLatLng([lat, lon]);
        } else {
          apMapCtx.gotoMarker = L.circleMarker([lat, lon], {
            radius: 8, color: '#0284c7', fillColor: '#38bdf8', fillOpacity: 0.85, weight: 2
          }).addTo(apMapCtx.map);
        }
      }
      const bar = document.getElementById('apGotoConfirmBar');
      const txt = document.getElementById('apGotoCoordsText');
      if (txt) txt.textContent = `${lat.toFixed(6)}, ${lon.toFixed(6)}`;
      if (bar) bar.classList.remove('hidden');
    }

    function _apAddDraftWaypoint(lat, lon) {
      const altInput = document.getElementById('apGotoAltInput');
      const defaultAlt = Math.max(1, Math.min(120, Number((altInput && altInput.value) || 15)));
      const cmd = apState.draftWaypoints.length === 0 ? MAV_CMD.TAKEOFF : MAV_CMD.WAYPOINT;
      apState.draftWaypoints.push({
        seq: apState.draftWaypoints.length + 1,
        current: 0,
        frame: 3,
        cmd,
        p1: 0, p2: 0, p3: 0, p4: 0,
        lat: Number(lat.toFixed(7)),
        lon: Number(lon.toFixed(7)),
        alt: defaultAlt,
        autocontinue: 1,
      });
      apRenderMissionTable();
      apUpdateMapObjects();
    }

    // -------------------------------------------------------------------------
    // Map Initialization & Updates
    // -------------------------------------------------------------------------
    function apInitMapIfNeeded() {
      const container = document.getElementById('apMapContainer');
      const fallbackCanvas = document.getElementById('apOfflineMapCanvas');
      if (!container) return;

      if (typeof window.L === 'undefined') {
        if (fallbackCanvas) fallbackCanvas.classList.remove('hidden');
        apRenderOfflineCanvasMap();
        return;
      }
      if (fallbackCanvas) fallbackCanvas.classList.add('hidden');
      if (apMapCtx.map) return;

      const savedPos = _apLoadSavedPos();
      const defaultCenter = savedPos ? [savedPos.lat, savedPos.lon] : [21.028511, 105.854167];
      const map = L.map(container, {
        center: defaultCenter,
        zoom: 18,
        maxZoom: 22,
        zoomControl: true,
        attributionControl: true,
      });

      const gSub = ['mt0', 'mt1', 'mt2', 'mt3'];
      const layers = {
        hybrid: L.tileLayer('https://{s}.google.com/vt/lyrs=y&hl=vi&x={x}&y={y}&z={z}', {
          subdomains: gSub, maxNativeZoom: 21, maxZoom: 22, attribution: 'Google Maps Hybrid'
        }),
        road: L.tileLayer('https://{s}.google.com/vt/lyrs=m&hl=vi&x={x}&y={y}&z={z}', {
          subdomains: gSub, maxNativeZoom: 21, maxZoom: 22, attribution: 'Google Maps'
        }),
        sat: L.tileLayer('https://{s}.google.com/vt/lyrs=s&hl=vi&x={x}&y={y}&z={z}', {
          subdomains: gSub, maxNativeZoom: 21, maxZoom: 22, attribution: 'Google Satellite'
        }),
        terrain: L.tileLayer('https://{s}.google.com/vt/lyrs=p&hl=vi&x={x}&y={y}&z={z}', {
          subdomains: gSub, maxNativeZoom: 20, maxZoom: 22, attribution: 'Google Terrain'
        }),
      };

      const initKey = layers[apState.mapLayer] ? apState.mapLayer : 'hybrid';
      layers[initKey].addTo(map);
      L.control.scale({ metric: true, imperial: false, position: 'bottomleft' }).addTo(map);
      apMapCtx.map = map;
      apMapCtx.layers = layers;

      if (savedPos) {
        apMapCtx.lastPosMarker = L.circleMarker([savedPos.lat, savedPos.lon], {
          color: '#00bcd4', fillColor: '#00bcd4', fillOpacity: 0.85, radius: 8, weight: 2
        }).bindTooltip('<b>VỊ TRÍ DRONE LẦN TRƯỚC</b>', { permanent: true, direction: 'right' }).addTo(map);
      }

      apMapCtx.pathPolyline = L.polyline([], { color: '#38bdf8', weight: 3, opacity: 0.9 }).addTo(map);
      apMapCtx.missionPolyline = L.polyline([], { color: '#ffeb3b', weight: 3.5, dashArray: '8, 8', opacity: 0.95 }).addTo(map);

      map.on('mousemove', (ev) => {
        const el = document.getElementById('apMapCursorCoords');
        if (el) el.textContent = `Con trỏ: ${ev.latlng.lat.toFixed(6)}, ${ev.latlng.lng.toFixed(6)} • Chuột phải để mở lệnh bay`;
      });
      map.on('zoomend', () => {
        const el = document.getElementById('apMapZoomInfo');
        if (el) el.textContent = `Zoom: ${map.getZoom()} • Google Maps (VN)`;
      });
      map.on('contextmenu', (ev) => {
        if (ev.originalEvent) ev.originalEvent.preventDefault();
        _apShowMapContextMenu(
          ev.originalEvent ? ev.originalEvent.clientX : 200,
          ev.originalEvent ? ev.originalEvent.clientY : 200,
          Number(ev.latlng.lat.toFixed(7)),
          Number(ev.latlng.lng.toFixed(7))
        );
      });
      map.on('click', (ev) => {
        _apHideContextMenu();
        const lat = Number(ev.latlng.lat.toFixed(7));
        const lon = Number(ev.latlng.lng.toFixed(7));
        if (apState.mapMode === 'goto') {
          _apSetPendingGoto(lat, lon);
        } else if (apState.mapMode === 'mission') {
          if (!requireAdminControl('thêm Waypoint Mission')) return;
          _apAddDraftWaypoint(lat, lon);
        }
      });
    }

    function apRenderOfflineCanvasMap() {
      const cv = document.getElementById('apOfflineMapCanvas');
      if (!cv) return;
      const ctx = cv.getContext('2d');
      if (!ctx) return;
      const w = cv.width, h = cv.height;
      ctx.fillStyle = '#0f172a';
      ctx.fillRect(0, 0, w, h);
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.2)';
      ctx.lineWidth = 1;
      for (let x = 0; x < w; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke(); }
      for (let y = 0; y < h; y += 40) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); }
      const refLat = apState.home_lat || apState.lat || 21.028511;
      const refLon = apState.home_lon || apState.lon || 105.854167;
      const proj = (la, lo) => {
        const dx = (lo - refLon) * 111320 * Math.cos(refLat * Math.PI / 180) * 2.4;
        const dy = -(la - refLat) * 111320 * 2.4;
        return [w * 0.5 + dx, h * 0.5 + dy];
      };
      if (apState.flight_path && apState.flight_path.length > 1) {
        ctx.strokeStyle = '#38bdf8';
        ctx.lineWidth = 2;
        ctx.beginPath();
        apState.flight_path.forEach((p, idx) => {
          const [px, py] = proj(p[0], p[1]);
          if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        });
        ctx.stroke();
      }
      if (_apIsValidCoord(apState.lat, apState.lon)) {
        const [ux, uy] = proj(apState.lat, apState.lon);
        ctx.save();
        ctx.translate(ux, uy);
        ctx.rotate((apState.heading_deg || 0) * Math.PI / 180);
        ctx.fillStyle = apState.armed ? '#ef4444' : '#38bdf8';
        ctx.beginPath();
        ctx.moveTo(0, -12); ctx.lineTo(9, 10); ctx.lineTo(0, 5); ctx.lineTo(-9, 10); ctx.closePath();
        ctx.fill();
        ctx.restore();
      }
      ctx.fillStyle = '#cbd5e1';
      ctx.font = '12px JetBrains Mono, monospace';
      ctx.fillText(`Offline Radar Map | GPS: ${(apState.lat || 0).toFixed(6)}, ${(apState.lon || 0).toFixed(6)}`, 14, 24);
    }

    function apUpdateMapObjects() {
      if (!apMapCtx.map) {
        apRenderOfflineCanvasMap();
        return;
      }
      const map = apMapCtx.map;
      const hasFix = _apIsValidCoord(apState.lat, apState.lon);

      if (hasFix) {
        if (apMapCtx.lastPosMarker) {
          map.removeLayer(apMapCtx.lastPosMarker);
          apMapCtx.lastPosMarker = null;
        }
        _apSaveLastPos(apState.lat, apState.lon);
        const ll = [apState.lat, apState.lon];
        const icon = L.divIcon({
          className: 'ap-drone-marker-wrap',
          html: _apDroneSvgHtml(apState.heading_deg, apState.vehicle_type, apState.armed),
          iconSize: [40, 40],
          iconAnchor: [20, 20],
        });
        if (!apMapCtx.uavMarker) {
          apMapCtx.uavMarker = L.marker(ll, { icon, zIndexOffset: 500 }).addTo(map);
        } else {
          apMapCtx.uavMarker.setLatLng(ll);
          apMapCtx.uavMarker.setIcon(icon);
        }
        if (apState.followUav || !apMapCtx.centeredOnce) {
          map.panTo(ll, { animate: apMapCtx.centeredOnce, duration: 0.25 });
          apMapCtx.centeredOnce = true;
        }
      }

      if (_apIsValidCoord(apState.home_lat, apState.home_lon)) {
        const hll = [apState.home_lat, apState.home_lon];
        if (!apMapCtx.homeMarker) {
          apMapCtx.homeMarker = L.circleMarker(hll, {
            radius: 8, color: '#ffffff', fillColor: '#ef4444', fillOpacity: 0.98, weight: 2
          }).bindTooltip('<b>HOME FC</b>', { permanent: true, direction: 'right' }).addTo(map);
        } else {
          apMapCtx.homeMarker.setLatLng(hll);
        }
      }

      if (apMapCtx.pathPolyline) {
        apMapCtx.pathPolyline.setLatLngs(Array.isArray(apState.flight_path) ? apState.flight_path : []);
      }

      // Color-coded draggable QGC Mission Markers
      apMapCtx.missionMarkers.forEach(m => map.removeLayer(m));
      apMapCtx.missionMarkers = [];
      const wps = apState.draftWaypoints.length ? apState.draftWaypoints : (apState.mission_waypoints || []);
      const wpCoords = [];
      wps.forEach((wp, idx) => {
        const la = Number(wp.lat), lo = Number(wp.lon);
        if (!_apIsValidCoord(la, lo)) return;
        const pt = [la, lo];
        wpCoords.push(pt);
        const cmd = Number(wp.cmd || MAV_CMD.WAYPOINT);
        const seqNum = idx + 1;
        const mColor = cmd === MAV_CMD.TAKEOFF ? '#ffb300'
          : (cmd === MAV_CMD.LAND ? '#ef5350'
            : (cmd === MAV_CMD.SPLINE_WAYPOINT ? '#8e24aa'
              : (cmd === MAV_CMD.RTL ? '#fb8c00' : '#42a5f5')));
        const mText = cmd === MAV_CMD.TAKEOFF ? 'T'
          : (cmd === MAV_CMD.LAND ? 'L'
            : (cmd === MAV_CMD.SPLINE_WAYPOINT ? `S${seqNum}`
              : (cmd === MAV_CMD.RTL ? 'R' : String(seqNum))));
        const cName = cmd === MAV_CMD.TAKEOFF ? 'TAKEOFF'
          : (cmd === MAV_CMD.LAND ? 'LAND'
            : (cmd === MAV_CMD.SPLINE_WAYPOINT ? `SPLINE ${seqNum}`
              : (cmd === MAV_CMD.RTL ? 'RTL' : `WP ${seqNum}`)));

        const mIcon = L.divIcon({
          className: 'ap-wp-badge-icon',
          html: `<div style="background:${mColor};color:#fff;border:2px solid #fff;border-radius:14px;min-width:24px;height:24px;line-height:20px;text-align:center;font-weight:bold;font-size:11px;box-shadow:0 1px 5px rgba(0,0,0,0.6);padding:0 4px;">${mText}</div>`,
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        });
        const mk = L.marker(pt, { draggable: true, icon: mIcon })
          .bindTooltip(`<b>${cName}</b><br>Alt: ${Number(wp.alt || 15).toFixed(1)}m`, { permanent: false, direction: 'right' })
          .addTo(map);
        mk.on('drag', (ev) => {
          const pIdx = wpCoords.length ? apMapCtx.missionMarkers.indexOf(mk) : idx;
          if (pIdx >= 0 && apMapCtx.missionPolyline) {
            const cur = apMapCtx.missionPolyline.getLatLngs();
            cur[pIdx] = ev.target.getLatLng();
            apMapCtx.missionPolyline.setLatLngs(cur);
          }
        });
        mk.on('dragend', (ev) => {
          const pos = ev.target.getLatLng();
          if (apState.draftWaypoints[idx]) {
            apState.draftWaypoints[idx].lat = Number(pos.lat.toFixed(7));
            apState.draftWaypoints[idx].lon = Number(pos.lng.toFixed(7));
            apRenderMissionTable();
            apUpdateMapObjects();
          }
        });
        apMapCtx.missionMarkers.push(mk);
      });
      if (apMapCtx.missionPolyline) {
        apMapCtx.missionPolyline.setLatLngs(wpCoords);
      }
    }

    function _apFitMissionBounds(wps, home) {
      if (!apMapCtx.map) return;
      const pts = [];
      (wps || []).forEach(w => {
        if (_apIsValidCoord(w.lat, w.lon)) pts.push([Number(w.lat), Number(w.lon)]);
      });
      if (home && _apIsValidCoord(home.lat, home.lon)) pts.push([Number(home.lat), Number(home.lon)]);
      if (pts.length > 0) {
        apState.followUav = false;
        const chk = document.getElementById('chkApFollowUav');
        if (chk) chk.checked = false;
        apMapCtx.map.fitBounds(pts, { padding: [36, 36], maxZoom: 19 });
      }
    }

    function apSetMapMode(mode) {
      apState.mapMode = mode;
      const mapEl = document.getElementById('apMapContainer');
      const modes = [
        ['btnApMapModeView', 'view', 'bg-blue-600 text-white'],
        ['btnApMapModeGoto', 'goto', 'bg-sky-600 text-white'],
        ['btnApMapModeMission', 'mission', 'bg-emerald-600 text-white'],
      ];
      modes.forEach(([id, key, activeCls]) => {
        const btn = document.getElementById(id);
        if (!btn) return;
        btn.className = key === mode
          ? `px-2.5 py-1 rounded-xl ${activeCls} text-xs font-bold transition whitespace-nowrap`
          : 'px-2.5 py-1 rounded-xl bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 text-xs font-semibold transition whitespace-nowrap';
      });
      if (mapEl) mapEl.style.cursor = mode === 'view' ? '' : 'crosshair';
    }

    function apSetMapLayer(layerKey) {
      const validKey = ['hybrid', 'road', 'sat', 'terrain'].includes(layerKey) ? layerKey : 'hybrid';
      apState.mapLayer = validKey;
      const btnMap = {
        hybrid: document.getElementById('btnApMapLayerHybrid'),
        road: document.getElementById('btnApMapLayerRoad'),
        sat: document.getElementById('btnApMapLayerSat'),
        terrain: document.getElementById('btnApMapLayerTerrain'),
      };
      Object.entries(btnMap).forEach(([k, btn]) => {
        if (!btn) return;
        btn.className = k === validKey
          ? 'px-2 py-1 rounded-xl bg-slate-900 text-white text-[11px] font-semibold transition'
          : 'px-2 py-1 rounded-xl bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 text-[11px] font-semibold transition';
      });
      if (!apMapCtx.map || !apMapCtx.layers) return;
      Object.entries(apMapCtx.layers).forEach(([k, layer]) => {
        if (!layer) return;
        const has = apMapCtx.map.hasLayer(layer);
        if (k === validKey && !has) layer.addTo(apMapCtx.map);
        else if (k !== validKey && has) apMapCtx.map.removeLayer(layer);
      });
    }

    function _apJumpMapTo(lat, lon, labelText = '') {
      apInitMapIfNeeded();
      if (!apMapCtx.map) return;
      apState.followUav = false;
      const chkFollow = document.getElementById('chkApFollowUav');
      if (chkFollow) chkFollow.checked = false;
      apMapCtx.map.setView([lat, lon], Math.max(18, apMapCtx.map.getZoom()));
      if (apMapCtx.searchMarker) {
        apMapCtx.searchMarker.setLatLng([lat, lon]);
      } else {
        apMapCtx.searchMarker = L.circleMarker([lat, lon], {
          radius: 7, color: '#be123c', fillColor: '#fb7185', fillOpacity: 0.9, weight: 2
        }).addTo(apMapCtx.map);
      }
      if (labelText) {
        apMapCtx.searchMarker.bindTooltip(labelText, { direction: 'top' }).openTooltip();
      }
    }

    async function apSearchMapLocation() {
      const inp = document.getElementById('apMapSearchInput');
      const q = (inp && inp.value ? inp.value : '').trim();
      if (!q) {
        showToast('Nhập tên địa điểm hoặc tọa độ Lat, Lon cần tìm!', 'error');
        return;
      }
      const coordMatch = q.match(/^\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*$/);
      if (coordMatch) {
        const lat = Number(coordMatch[1]), lon = Number(coordMatch[2]);
        if (Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180) {
          _apJumpMapTo(lat, lon, `${lat.toFixed(6)}, ${lon.toFixed(6)}`);
          showToast(`Đã chuyển bản đồ tới ${lat.toFixed(5)}, ${lon.toFixed(5)}`, 'success');
          return;
        }
      }
      try {
        const url = `https://nominatim.openstreetmap.org/search?format=json&limit=1&accept-language=vi&q=${encodeURIComponent(q)}`;
        const resp = await fetch(url);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const list = await resp.json();
        if (!Array.isArray(list) || !list.length) {
          showToast(`Không tìm thấy địa điểm "${q}"!`, 'error');
          return;
        }
        const hit = list[0];
        const lat = Number(hit.lat), lon = Number(hit.lon);
        _apJumpMapTo(lat, lon, String(hit.display_name || q).split(',')[0]);
        showToast(`Đã tìm thấy: ${String(hit.display_name || q).slice(0, 70)}`, 'success');
      } catch (e) {
        showToast(`Lỗi tìm địa điểm: ${e.message}`, 'error');
      }
    }

    // -------------------------------------------------------------------------
    // QGC WPL Mission Table (with TAKEOFF promotion)
    // -------------------------------------------------------------------------
    function _apPromoteTakeoff(selectedIdx) {
      const items = apState.draftWaypoints.map(w => ({ ...w }));
      if (selectedIdx < 0 || selectedIdx >= items.length) return;
      const sel = items.splice(selectedIdx, 1)[0];
      items.forEach(it => {
        if (Number(it.cmd) === MAV_CMD.TAKEOFF) {
          it.cmd = MAV_CMD.WAYPOINT;
          if (!it.alt || it.alt <= 0) it.alt = 15;
        }
      });
      sel.cmd = MAV_CMD.TAKEOFF;
      if (!sel.alt || sel.alt <= 0) sel.alt = 15;
      items.unshift(sel);
      items.forEach((it, i) => { it.seq = i + 1; });
      apState.draftWaypoints = items;
    }

    function apRenderMissionTable() {
      const tbody = document.getElementById('apMissionTableBody');
      const badge = document.getElementById('apMissionCountBadge');
      const wps = apState.draftWaypoints;
      if (badge) badge.textContent = `${wps.length} mục`;
      if (!tbody) return;
      if (!wps.length) {
        tbody.innerHTML = '<tr><td colspan="6" class="py-3 text-center text-slate-400 font-sans">Chấm điểm trên bản đồ, nạp file .waypoints hoặc bấm ⚡ Mission 1 / Mission 2.</td></tr>';
        return;
      }
      tbody.innerHTML = wps.map((wp, idx) => {
        const cmd = Number(wp.cmd || MAV_CMD.WAYPOINT);
        return `
        <tr>
          <td class="py-1 px-2 font-bold text-emerald-700">#${idx + 1}</td>
          <td class="py-1 px-2">
            <select data-wp-cmd-idx="${idx}" class="rounded border border-slate-300 px-1 py-0.5 text-[11px] font-mono-code bg-white">
              <option value="22" ${cmd === 22 ? 'selected' : ''}>TAKEOFF</option>
              <option value="16" ${cmd === 16 ? 'selected' : ''}>WAYPOINT</option>
              <option value="82" ${cmd === 82 ? 'selected' : ''}>SPLINE</option>
              <option value="21" ${cmd === 21 ? 'selected' : ''}>LAND</option>
              <option value="20" ${cmd === 20 ? 'selected' : ''}>RTL</option>
            </select>
          </td>
          <td class="py-1 px-2">${Number(wp.lat || 0).toFixed(6)}</td>
          <td class="py-1 px-2">${Number(wp.lon || 0).toFixed(6)}</td>
          <td class="py-1 px-2">
            <input type="number" min="0" max="120" step="1" value="${Number(wp.alt ?? 15)}" data-wp-alt-idx="${idx}"
              class="w-14 rounded border border-slate-300 px-1.5 py-0.5 text-xs font-mono-code bg-white" />
          </td>
          <td class="py-1 px-2 text-right">
            <button type="button" data-wp-del-idx="${idx}" class="text-rose-600 hover:underline font-sans font-semibold">Xóa</button>
          </td>
        </tr>`;
      }).join('');

      tbody.querySelectorAll('[data-wp-cmd-idx]').forEach(sel => {
        sel.addEventListener('change', () => {
          const i = Number(sel.getAttribute('data-wp-cmd-idx'));
          const newCmd = Number(sel.value);
          if (!apState.draftWaypoints[i]) return;
          if (newCmd === MAV_CMD.TAKEOFF) {
            _apPromoteTakeoff(i);
            showToast('Đã chuyển mục đã chọn lên STT #1 làm TAKEOFF (giữ nguyên tọa độ).', 'info');
          } else {
            apState.draftWaypoints[i].cmd = newCmd;
          }
          apRenderMissionTable();
          apUpdateMapObjects();
        });
      });
      tbody.querySelectorAll('[data-wp-alt-idx]').forEach(inp => {
        inp.addEventListener('change', () => {
          const i = Number(inp.getAttribute('data-wp-alt-idx'));
          if (apState.draftWaypoints[i]) {
            apState.draftWaypoints[i].alt = Math.max(0, Math.min(120, Number(inp.value) || 0));
            apUpdateMapObjects();
          }
        });
      });
      tbody.querySelectorAll('[data-wp-del-idx]').forEach(btn => {
        btn.addEventListener('click', () => {
          const i = Number(btn.getAttribute('data-wp-del-idx'));
          apState.draftWaypoints.splice(i, 1);
          apState.draftWaypoints.forEach((it, idx) => { it.seq = idx + 1; });
          apRenderMissionTable();
          apUpdateMapObjects();
        });
      });
    }

    // -------------------------------------------------------------------------
    // Apply Telemetry & Observer-Only Enforcement
    // -------------------------------------------------------------------------
    function _apApplyObserverUI(obs) {
      const banner = document.getElementById('apObserverBanner');
      if (banner) banner.classList.toggle('hidden', !obs);
      const chk = document.getElementById('chkApObserverOnly');
      if (chk && chk.checked !== obs) chk.checked = obs;
      const lockIds = [
        'btnApRtl', 'btnApLand', 'btnApOpenArmSlider', 'btnApTakeoff',
        'btnApUploadMission', 'btnApStartAutoMission', 'btnApClearMission',
        'btnApSetHomeHere', 'btnApConfirmGoto',
      ];
      lockIds.forEach(id => {
        const el = document.getElementById(id);
        if (el) {
          el.disabled = obs;
          el.classList.toggle('opacity-45', obs);
          el.classList.toggle('cursor-not-allowed', obs);
          el.title = obs ? 'Đã khóa bởi chế độ Chỉ giám sát' : '';
        }
      });
      document.querySelectorAll('.ap-mode-btn').forEach(btn => {
        btn.disabled = obs;
        btn.classList.toggle('opacity-45', obs);
      });
    }

    let apVerifiedDraft = null;
    let apLastTelemetry = 0;
    function apDraftSignature() {
      return JSON.stringify([apState.draftHomeItem, apState.draftWaypoints, Boolean(document.getElementById('chkApMissionAutoRtl')?.checked)]);
    }
    function apAutoIssue() {
      if (!apState.connected || !apState.link_alive) return 'Chờ HEARTBEAT từ FC';
      if (apState.observer_only) return 'Đang ở chế độ chỉ giám sát';
      if (apState.is_mock) return '';
      if (apState.flight_mode === 'AUTO') return 'FC đang ở AUTO';
      if (!apState.mission_verified || !apVerifiedDraft || apVerifiedDraft.id !== apState.mission_id ||
          apVerifiedDraft.signature !== apDraftSignature()) return 'Nạp và kiểm chứng bản nhiệm vụ hiện tại khi DISARM';
      if (apState.mission_current_seq !== 1) return 'Kiểm tra mục bắt đầu trên FC';
      if (!apState.navigation_ready) return 'Chờ GPS 3D và vị trí mới từ FC';
      if (!apState.armed) return 'FC chưa ARM';
      return '';
    }
    function apRenderWireless() {
      const status = document.getElementById('apK230Status');
      const ready = document.getElementById('apAutoReady');
      const btn = document.getElementById('btnApK230Listen');
      const live = apState.connected && !apState.is_mock && String(apState.port || '').startsWith('K230-WIFI://');
      const labels = {
        waiting: 'Đang chờ K230 chủ động kết nối. Kiểm tra Wi-Fi, URL máy chủ, khóa và UART.',
        heartbeat: 'K230 đã mở WebSocket. Đang chờ HEARTBEAT từ ArduCopter…',
        unconfigured: 'Máy chủ chưa đặt K230_DEVICE_KEY riêng.',
        paused: 'Đã tạm ngắt K230. Bấm Kết nối K230 Wi-Fi để nhận lại dữ liệu.'
      };
      if (status) status.textContent = live
        ? (apState.link_alive ? `${apState.port.slice(12)} · MAVLink ${apState.baud} baud · SYS ${apState.target_system} · HEARTBEAT OK` : 'Mất HEARTBEAT. Đã khóa lệnh điều khiển.')
        : apState.connected ? (apState.is_mock ? 'Mô phỏng đang chạy. Ngắt mô phỏng trước khi dùng K230.' : 'Đang dùng kết nối khác.')
          : labels[apState.k230_phase] || 'Đang đồng bộ trạng thái K230…';
      if (ready) ready.textContent = apState.connected && !apState.is_mock
        ? ('AUTO · ' + (apAutoIssue() || 'Đã kiểm chứng nhiệm vụ. Kiểm tra vùng bay trước khi xác nhận.')) : '';
      if (btn) {
        btn.disabled = live && apState.link_alive;
        btn.textContent = btn.disabled ? 'Đã kết nối K230' : 'Kết nối K230 Wi-Fi';
      }
      const locked = !apState.connected || !apState.link_alive || apState.observer_only;
      document.querySelectorAll('.ap-mode-btn, #btnApRtl, #btnApLand, #btnApOpenArmSlider, #btnApTakeoff, #btnApUploadMission, #btnApStartAutoMission, #btnApConfirmGoto, #btnApSetHomeHere').forEach(el => {
        el.disabled = locked;
        el.classList.toggle('opacity-45', locked);
      });
      renderArmPanel();
    }

    function apRenderAltitude(s) {
      const live = s.connected && s.link_alive;
      const fresh = live && (s.is_mock || s.altitude_fresh) && Number.isFinite(s.alt_rel_m);
      const ready = fresh && (s.is_mock || (s.home_reported && s.navigation_ready));
      const reason = !live ? 'Mất kết nối FC' : !fresh ? 'Chờ độ cao mới từ FC'
        : !s.home_reported ? 'Chưa xác nhận HOME' : 'Chờ GPS 3D và vị trí mới';
      const set = (id, value) => { const el = document.getElementById(id); if (el) el.textContent = value; };
      const estimated = fresh && !ready && s.armed;
      set('apAltRelText', ready ? s.alt_rel_m.toFixed(1) : estimated ? '≈' + s.alt_rel_m.toFixed(1) : '—');
      const climb = Number.isFinite(s.climb_ms) ? Math.round(s.climb_ms * 10) / 10 : null;
      set('apClimbText', ready && climb !== null ? (climb > 0 ? '+' : '') + climb.toFixed(1) + ' m/s' : '—');
      set('apAltMslText', ready ? (s.is_mock ? 'Mô phỏng · ' : '') + 'MSL: ' +
        (Number.isFinite(s.alt_msl_m) ? s.alt_msl_m.toFixed(1) + ' m' : '—')
        : (estimated ? 'Ước tính FC · ' : '') + reason);
      appState.uavState.altitudeM = ready ? s.alt_rel_m : null;
      appState.uavState.altitudeMock = Boolean(ready && s.is_mock);
    }

    function apApplyTelemetryState(st) {
      if (!st || typeof st !== 'object') return;
      if (st.link_id !== apState.link_id) {
        fcLastReply = 0;
        armFeedback('');
        apVerifiedDraft = null;
        apState.pendingGoto = null;
        document.getElementById('apGotoConfirmBar')?.classList.add('hidden');
        document.getElementById('apArmSlideModal')?.remove();
      }
      apLastTelemetry = Date.now();
      Object.assign(apState, st);
      if (apState._lastSeenMissionCompletedCount === null) {
        apState._lastSeenMissionCompletedCount = Number(st.mission_completed_count || 0);
      } else if (Number(st.mission_completed_count || 0) > apState._lastSeenMissionCompletedCount) {
        apState._lastSeenMissionCompletedCount = Number(st.mission_completed_count || 0);
        if (typeof window.dsmartPatrolHasLiveData === 'function' && window.dsmartPatrolHasLiveData() && typeof window.dsmartPatrolComplete === 'function') {
          window.dsmartPatrolComplete(st.last_mission_trigger || 'ardupilot_mission_complete');
        } else if (typeof window.dsmartLoadPatrolReports === 'function') {
          window.dsmartLoadPatrolReports();
        }
      }
      if (Array.isArray(st.mission_waypoints) && st.mission_waypoints.length && !apState.draftWaypoints.length && !apVerifiedDraft) {
        apState.draftWaypoints = st.mission_waypoints.map(w => ({ cmd: 16, ...w }));
        apRenderMissionTable();
      }
      if (!apState.draftWaypoints.length && st.mission_home_item && typeof st.mission_home_item === 'object') {
        apState.draftHomeItem = { ...st.mission_home_item };
      }

      const isAdmin = Boolean(appState.user && String(appState.user.role || '').toLowerCase() === 'admin');
      const roBanner = document.getElementById('apViewerReadonlyBanner');
      if (roBanner) roBanner.classList.toggle('hidden', isAdmin);

      _apApplyObserverUI(Boolean(apState.observer_only));

      // Sync vehicle inputs if user isn't typing
      const vNameEl = document.getElementById('apVehicleNameInput');
      if (vNameEl && document.activeElement !== vNameEl && st.vehicle_name) {
        vNameEl.value = st.vehicle_name;
      }
      const vTypeEl = document.getElementById('apVehicleTypeSelect');
      if (vTypeEl && document.activeElement !== vTypeEl && st.vehicle_type) {
        vTypeEl.value = st.vehicle_type;
      }

      // Badges
      const sbBadge = document.getElementById('apSidebarBadge');
      const connBadge = document.getElementById('apConnBadge');
      const linkMeta = document.getElementById('apLinkMetaText');
      if (sbBadge) {
        if (apState.observer_only && apState.connected) {
          sbBadge.textContent = 'OBS';
          sbBadge.className = 'px-2 py-0.5 rounded-full bg-amber-100 border border-amber-300 text-amber-800 font-mono-code text-[11px] font-bold shrink-0';
        } else if (!apState.connected) {
          sbBadge.textContent = 'OFF';
          sbBadge.className = 'px-2 py-0.5 rounded-full bg-slate-100 border border-slate-200 text-slate-600 font-mono-code text-[11px] font-bold shrink-0';
        } else if (apState.is_mock) {
          sbBadge.textContent = 'MOCK';
          sbBadge.className = 'px-2 py-0.5 rounded-full bg-sky-100 border border-sky-300 text-sky-800 font-mono-code text-[11px] font-bold shrink-0';
        } else {
          sbBadge.textContent = apState.link_alive ? 'LIVE' : 'WARN';
          sbBadge.className = apState.link_alive
            ? 'px-2 py-0.5 rounded-full bg-emerald-100 border border-emerald-300 text-emerald-800 font-mono-code text-[11px] font-bold shrink-0'
            : 'px-2 py-0.5 rounded-full bg-amber-100 border border-amber-300 text-amber-800 font-mono-code text-[11px] font-bold shrink-0';
        }
      }
      if (connBadge) {
        if (apState.observer_only) {
          connBadge.textContent = apState.connected ? `👁 CHỈ GIÁM SÁT • ${apState.port}` : '👁 CHỈ GIÁM SÁT • OFFLINE';
          connBadge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono-code font-bold bg-amber-100 text-amber-900 border border-amber-300';
        } else if (!apState.connected) {
          connBadge.textContent = 'DISCONNECTED';
          connBadge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono-code font-bold bg-slate-100 text-slate-700 border border-slate-300';
        } else if (!apState.link_alive) {
          connBadge.textContent = 'MẤT HEARTBEAT';
          connBadge.className = 'text-xs font-bold text-rose-700';
        } else {
          const isK230Wifi = String(apState.port || '').startsWith('K230-WIFI://');
          connBadge.textContent = apState.is_mock
            ? `CONNECTED • MOCK SITL`
            : `${isK230Wifi ? '📶 ' : ''}CONNECTED • ${apState.port} @ ${apState.baud}`;
          connBadge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono-code font-bold bg-emerald-100 text-emerald-800 border border-emerald-300';
        }
      }
      if (linkMeta) {
        if (!apState.connected) {
          linkMeta.textContent = apState.last_error
            ? `Lỗi: ${apState.last_error}`
            : 'Chọn cổng COM, 🌐 USB Trình duyệt hoặc 🧪 SITL để kết nối.';
        } else {
          linkMeta.textContent = `MAVLink sys=${apState.target_system || 1} • ${apState.gps_fix_label} (${apState.satellites} sats) • Home: ${(apState.home_lat || 0).toFixed(5)}, ${(apState.home_lon || 0).toFixed(5)}`;
        }
      }

      // Telemetry Cards
      const armedEl = document.getElementById('apArmedBadge');
      if (armedEl) {
        armedEl.textContent = apState.armed ? 'ARMED' : 'DISARMED';
        armedEl.className = apState.armed
          ? 'px-2 py-0.5 rounded-full text-[11px] font-mono-code font-extrabold bg-rose-600 text-white animate-pulse'
          : 'px-2 py-0.5 rounded-full text-[11px] font-mono-code font-extrabold bg-slate-200 text-slate-700';
      }
      const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
      setTxt('apFlightModeText', apState.flight_mode || 'UNKNOWN');
      setTxt('apModeSubText', apState.connected ? (apState.link_alive ? 'Heartbeat: OK' : 'Heartbeat: Chậm') : 'Chưa kết nối FC');
      apRenderAltitude(st);
      setTxt('apGroundSpeedText', Number(apState.groundspeed_ms || 0).toFixed(1));
      setTxt('apHeadingText', `${Math.round(Number(apState.heading_deg || 0))}°`);
      setTxt('apThrottleText', `Ga (Throttle): ${Number(apState.throttle_pct || 0)}%`);
      setTxt('apBatteryVoltText', `${Number(apState.battery_v || 0).toFixed(2)}V`);
      setTxt('apBatteryPctText', Number(apState.battery_pct) >= 0 ? `${apState.battery_pct}%` : '--%');
      setTxt('apBatteryAmpText', `Dòng: ${Number(apState.battery_a || 0).toFixed(1)} A`);
      setTxt('apGpsFixText', apState.gps_fix_label || 'No GPS');
      const gpsFixEl = document.getElementById('apGpsFixText');
      if (gpsFixEl) {
        const fixT = Number(apState.gps_fix_type || 0);
        gpsFixEl.className = fixT >= 3
          ? 'text-[11px] font-mono-code font-bold text-emerald-700'
          : (fixT === 2 ? 'text-[11px] font-mono-code font-bold text-amber-600' : 'text-[11px] font-mono-code font-bold text-rose-600');
      }
      setTxt('apGpsSatsText', `${Number(apState.satellites || 0)} Sats`);
      setTxt('apGpsHdopText', `HDOP: ${Number(apState.eph_hdop || 99.9).toFixed(2)}`);
      setTxt('apCoordsText', `${Number(apState.lat || 0).toFixed(6)}, ${Number(apState.lon || 0).toFixed(6)}`);

      const rssi = Number(apState.rc_rssi);
      setTxt('apRcRssiText', (rssi >= 0 && rssi < 255) ? `RSSI: ${rssi}` : 'RSSI: --');
      setTxt('apMissionSeqText', `WP Seq: ${Number(apState.mission_current_seq || 0)}`);
      if (_apIsValidCoord(apState.lat, apState.lon) && _apIsValidCoord(apState.home_lat, apState.home_lon)) {
        const dHome = _apHaversineM(apState.home_lat, apState.home_lon, apState.lat, apState.lon);
        setTxt('apHomeDistText', `Home: ${dHome.toFixed(0)}m`);
      } else {
        setTxt('apHomeDistText', 'Home: --m');
      }
      const hLat = Number((apState.draftHomeItem && apState.draftHomeItem.lat) || apState.home_lat || 0);
      const hLon = Number((apState.draftHomeItem && apState.draftHomeItem.lon) || apState.home_lon || 0);
      setTxt('apMissionHomeText', _apIsValidCoord(hLat, hLon) ? `HOME: ${hLat.toFixed(5)}, ${hLon.toFixed(5)}` : 'HOME: Chưa có GPS/file');
      setTxt('apMissionStatusText', st.mission_status || '');

      const attText = document.getElementById('apAttitudeText');
      if (attText) {
        attText.innerHTML = `Roll: ${Number(apState.roll_deg || 0).toFixed(1)}°<br/>Pitch: ${Number(apState.pitch_deg || 0).toFixed(1)}°<br/>Yaw: ${Math.round(Number(apState.yaw_deg || 0))}°`;
      }
      apDrawCompassHud(apState.roll_deg, apState.pitch_deg, apState.heading_deg || apState.yaw_deg);

      // Highlight Active Mode Button
      document.querySelectorAll('.ap-mode-btn').forEach(btn => {
        const m = btn.getAttribute('data-ap-mode');
        btn.className = m === apState.flight_mode
          ? 'ap-mode-btn px-2 py-1.5 rounded-xl border border-blue-600 bg-blue-600 text-white text-[11px] font-mono-code font-bold shadow-sm transition'
          : 'ap-mode-btn px-2 py-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-[11px] font-mono-code font-bold text-slate-700 transition';
        btn.disabled = Boolean(apState.observer_only);
        btn.classList.toggle('opacity-45', Boolean(apState.observer_only));
      });

      apRenderWireless();

      // FC Status Log
      const logBox = document.getElementById('apStatusLogBox');
      if (logBox && Array.isArray(apState.status_log) && apState.status_log.length) {
        const lastLog = apState.status_log[apState.status_log.length - 1];
        const lSig = `${apState.status_log.length}|${lastLog.ts}|${lastLog.text}`;
        if (lSig !== apState._lastLogSig) {
          apState._lastLogSig = lSig;
          logBox.innerHTML = apState.status_log.slice(-30).map(item => {
            const sev = Number(item.severity ?? 6);
            const cls = sev <= 3 ? 'text-rose-400' : (sev === 4 ? 'text-amber-300' : 'text-slate-100');
            return `<div class="${cls}"><span class="text-sky-400">[${_apFormatTime(item.ts)}]</span> ${_apEscHtml(item.text)}</div>`;
          }).join('');
          logBox.scrollTop = logBox.scrollHeight;
        }
      }

      // Sync Telemetry to Dashboard UAV HUD/OSD
      if (apState.connected) {

        appState.uavState.pitchDeg = Number(apState.pitch_deg || 0);
        appState.uavState.rollDeg = Number(apState.roll_deg || 0);
        appState.uavState.yawDeg = Number(apState.yaw_deg || 0);
        if (Number(apState.battery_v || 0) > 1.0) appState.uavState.batteryV = Number(apState.battery_v);
      }
      updateUavTelemetryUI();

      if (appState.activeTab === 'ardupilot') {
        apUpdateMapObjects();
      }
    }

    // -------------------------------------------------------------------------
    // Ports, API Requests & Telemetry WebSocket
    // -------------------------------------------------------------------------
    async function apScanSerialPorts(silent = false) {
      const sel = document.getElementById('apComPortSelect');
      if (!sel) return;
      try {
        const resp = await _k230AuthedFetch('/api/ardupilot/ports', { method: 'GET' });
        if (resp.status === 401) {
          if (!silent) showToast('Vui lòng đăng nhập lại trước khi quét cổng COM!', 'warning');
          return;
        }
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const data = await resp.json();
        const prev = sel.value;
        sel.innerHTML = '';
        const allPorts = data.ports || [];
        const hasBrowserWebSerial = (typeof navigator !== 'undefined' && navigator.serial && typeof navigator.serial.requestPort === 'function');
        const isCloudHost = Boolean(data.cloud_mode) || (
          location.hostname !== '127.0.0.1' &&
          location.hostname !== 'localhost' &&
          !/^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(location.hostname)
        );
        const physPorts = allPorts.filter(p => !p.is_mock);
        const renderOpt = (val, text) => {
          const opt = document.createElement('option');
          opt.value = val;
          opt.textContent = text;
          sel.appendChild(opt);
        };
        if (hasBrowserWebSerial && isCloudHost) {
          renderOpt('WEBSERIAL://BROWSER-USB', '🌐 WEBSERIAL://BROWSER-USB — Chọn cổng COM trên laptop (Chạy được trên Cloud!)');
        }
        physPorts.forEach(p => {
          renderOpt(p.device, `🔌 ${p.device} — ${p.description}`);
        });
        if (hasBrowserWebSerial && !isCloudHost) {
          renderOpt('WEBSERIAL://BROWSER-USB', '🌐 WEBSERIAL://BROWSER-USB — Chọn cổng COM qua Chrome Web Serial');
        }
        allPorts.filter(p => p.is_mock).forEach(p => {
          renderOpt(p.device, `🧪 ${p.device} — ${p.description}`);
        });

        if (physPorts.length > 0 && (!prev || prev === 'MOCK://SITL-DEMO')) {
          sel.value = physPorts[0].device;
        } else if (hasBrowserWebSerial && isCloudHost && (!prev || prev === 'MOCK://SITL-DEMO')) {
          sel.value = 'WEBSERIAL://BROWSER-USB';
        } else if (prev && Array.from(sel.options).some(o => o.value === prev)) {
          sel.value = prev;
        }
        apState.portsLoadedOnce = true;

        const linkMeta = document.getElementById('apLinkMetaText');
        if (physPorts.length === 0) {
          const msg = isCloudHost
            ? (hasBrowserWebSerial
              ? 'Bản Cloud Render sẵn sàng kết nối FC/SiK trên laptop qua nút "🌐 USB Trình duyệt" (Chrome Web Serial), hoặc 🧪 SITL.'
              : 'Đang mở bản Cloud Render — dùng Chrome/Edge để bật Web Serial, hoặc mở Web Local.')
            : 'Windows chưa nhận thấy cổng COM vật lý nào — kiểm tra dây USB của FC/SiK hoặc đóng Mission Planner.';
          if (linkMeta && !apState.connected) linkMeta.textContent = msg;
          if (!silent) showToast(msg, isCloudHost && hasBrowserWebSerial ? 'info' : 'warning');
        } else if (!silent) {
          showToast(`Đã quét thấy ${physPorts.length} cổng COM vật lý (${physPorts.map(p => p.device).join(', ')}) + Mô phỏng SITL.`, 'success');
        }
      } catch (e) {
        if (!silent) showToast('Không quét được cổng COM: ' + e.message, 'error');
      }
    }

    async function apApiPost(path, body = {}, actionLabel = 'gửi lệnh UAV GCS') {
      if (!requireAdminControl(actionLabel)) return null;
      try {
        const resp = await _k230AuthedFetch(path, { method: 'POST', body: JSON.stringify(body) });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
        if (data.ardupilot) apApplyTelemetryState(data.ardupilot);
        if (data.state) apApplyTelemetryState(data.state);
        return data;
      } catch (e) {
        showToast(`Lỗi ${actionLabel}: ${e.message}`, 'error');
        return null;
      }
    }

    let apSlotBusy = false;
    async function apMissionSlot(slotId, save) {
      if (apSlotBusy || (save && !requireAdminControl('lưu Mission'))) return;
      if (save && !apState.draftWaypoints.length) {
        showToast('Chưa có Waypoint để lưu.', 'warning');
        return;
      }
      const status = document.getElementById('apSlotResult');
      const signature = apDraftSignature();
      const action = save ? 'lưu' : 'mở';
      apSlotBusy = true;
      status.style.color = '#475569';
      status.textContent = 'Đang ' + action + ' S' + slotId + '…';
      try {
        const resp = await _k230AuthedFetch(`/api/ardupilot/mission/slots/${slotId}`, save
          ? {method:'POST', body: JSON.stringify({home:apState.draftHomeItem, waypoints:apState.draftWaypoints})}
          : {method:'GET', cache:'no-store'});
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'HTTP ' + resp.status);
        if (data.slot_id !== slotId || !Array.isArray(data.waypoints) || !data.waypoints.length)
          throw new Error('Phản hồi thiếu lộ trình.');
        if (save) {
          status.textContent = `Đã lưu S${slotId} · ${data.count} mục trên máy chủ.` +
            (signature !== apDraftSignature() ? ' Bản nháp đã thay đổi sau khi bấm lưu.' : '') +
            (appState.cloudMode || location.hostname.endsWith('.onrender.com') ? ' Trên Render Free, dữ liệu có thể mất khi máy chủ ngủ hoặc khởi động lại. Bấm Lưu File để giữ bản sao.' : '');
        } else {
          if (signature !== apDraftSignature()) throw new Error('Bản nháp đã thay đổi. Hãy mở lại.');
          apVerifiedDraft = null;
          apState.draftHomeItem = data.home;
          apState.draftWaypoints = data.waypoints;
          apRenderMissionTable();
          apUpdateMapObjects();
          _apFitMissionBounds(data.waypoints, data.home);
          const source = data.source === 'file' ? ' · từ file có sẵn trên máy chủ' : '';
          status.textContent = `Đã mở S${slotId} · ${data.waypoints.length} mục${source}. Chưa nạp vào FC.`;
        }
        status.style.color = '#047857';
        showToast(status.textContent, 'success');
      } catch (e) {
        status.style.color = '#be123c';
        status.textContent = `Lỗi ${action} S${slotId} · ${e.message}`;
        showToast(status.textContent, 'error');
      } finally {
        apSlotBusy = false;
      }
    }

    function _apTogglePip(forceVal = null) {
      const box = document.getElementById('apPipOverlay');
      const btn = document.getElementById('btnApTogglePip');
      apState.pipVisible = forceVal === null ? !apState.pipVisible : Boolean(forceVal);
      if (box) box.classList.toggle('hidden', !apState.pipVisible);
      if (btn) {
        btn.className = apState.pipVisible
          ? 'px-2.5 py-1 rounded-xl bg-indigo-600 text-white text-xs font-bold transition whitespace-nowrap'
          : 'px-2.5 py-1 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-300 text-xs font-semibold transition whitespace-nowrap';
      }
      if (apState.pipTimer) {
        clearInterval(apState.pipTimer);
        apState.pipTimer = null;
      }
      if (apState.pipVisible) {
        const copyFrame = () => {
          if (!apState.pipVisible || appState.activeTab !== 'ardupilot') return;
          const out = document.getElementById('apPipVideoCanvas');
          if (!out) return;
          const ctx = out.getContext('2d');
          if (!ctx) return;
          const srcCanvas = document.getElementById('fpvCanvas');
          const mjpegImg = document.getElementById('k230MjpegImg');
          if (mjpegImg && !mjpegImg.classList.contains('hidden') && mjpegImg.naturalWidth > 0) {
            ctx.drawImage(mjpegImg, 0, 0, out.width, out.height);
          } else if (srcCanvas && srcCanvas.width > 0) {
            ctx.drawImage(srcCanvas, 0, 0, out.width, out.height);
          } else {
            ctx.fillStyle = '#090d16';
            ctx.fillRect(0, 0, out.width, out.height);
            ctx.fillStyle = '#94a3b8';
            ctx.font = '12px JetBrains Mono, monospace';
            ctx.fillText('VIDEO STREAM OFFLINE (Bật Camera/Video ở Bàn Giám sát)', 16, out.height / 2);
          }
        };
        copyFrame();
        apState.pipTimer = setInterval(copyFrame, 100);
      }
    }

    function apStartTelemetryStream() {
      if (!appState.user || !appState.user.authenticated) return;
      const tok = String(appState.user.sessionToken || '');
      if (!tok || tok.startsWith('tok_')) {
        setTimeout(apStartTelemetryStream, 1000);
        return;
      }
      if (apState.ws && (apState.ws.readyState === WebSocket.OPEN || apState.ws.readyState === WebSocket.CONNECTING)) {
        return;
      }
      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${proto}//${location.host}/ws/ardupilot/telemetry?token=${encodeURIComponent(tok)}`;
      try {
        const ws = new WebSocket(wsUrl);
        apState.ws = ws;
        ws.onopen = () => { apState.wsRetryMs = 1200; };
        ws.onmessage = (ev) => {
          try {
            const payload = JSON.parse(ev.data);
            if (payload && payload.ardupilot) apApplyTelemetryState(payload.ardupilot);
            if (payload && payload.latest_patrol_report && typeof window.dsmartSyncPatrolReport === 'function') {
              window.dsmartSyncPatrolReport(payload.latest_patrol_report);
            }
          } catch (_) { }
        };
        ws.onclose = () => {
          apState.ws = null;
          setTimeout(apStartTelemetryStream, apState.wsRetryMs);
          apState.wsRetryMs = Math.min(8000, Math.round(apState.wsRetryMs * 1.5));
        };
        ws.onerror = () => {
          try { ws.close(); } catch (_) { }
        };
      } catch (_) {
        if (!apState.pollTimer) {
          apState.pollTimer = setInterval(async () => {
            if (!appState.user || !appState.user.authenticated) return;
            try {
              const r = await _k230AuthedFetch('/api/ardupilot/telemetry', { method: 'GET' });
              if (r.ok) {
                const d = await r.json();
                if (d.ardupilot) apApplyTelemetryState(d.ardupilot);
                if (d.latest_patrol_report && typeof window.dsmartSyncPatrolReport === 'function') {
                  window.dsmartSyncPatrolReport(d.latest_patrol_report);
                }
              }
            } catch (_) { }
          }, 800);
        }
      }
    }

    function apOnTabActivated() {
      apInitMapIfNeeded();
      apDrawCompassHud(apState.roll_deg, apState.pitch_deg, apState.heading_deg || apState.yaw_deg, true);
      setTimeout(() => {
        if (apMapCtx.map) {
          apMapCtx.map.invalidateSize();
          apUpdateMapObjects();
        } else {
          apRenderOfflineCanvasMap();
        }
      }, 90);
      if (!apState.portsLoadedOnce && appState.user && appState.user.authenticated) {
        apScanSerialPorts(true);
      }
      apStartTelemetryStream();
    }

    let _apControllerInitialized = false;
    function apInitController() {
      if (_apControllerInitialized) return;
      _apControllerInitialized = true;
      const bind = (id, fn) => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('click', fn);
      };

      apDrawCompassHud(0, 0, 0, true);
      document.addEventListener('click', (ev) => {
        const menu = document.getElementById('apMapContextMenu');
        if (menu && !menu.contains(ev.target)) _apHideContextMenu();
      });

      setInterval(() => {
        if (apState.connected && apState.link_alive && Date.now() - apLastTelemetry > 4500) {
          apState.link_alive = false;
          apState.navigation_ready = false;
          apRenderAltitude(apState);
          updateUavTelemetryUI();
          apVerifiedDraft = null;
          apRenderWireless();
          document.getElementById('apConnBadge').textContent = 'MẤT TELEMETRY WEB';
        }
      }, 500);
      bind('btnApK230Listen', async () => {
        apStartTelemetryStream();
        const res = await apApiPost('/api/ardupilot/k230/listen', {}, 'mở kết nối K230');
        if (res && !res.ardupilot.connected) showToast('Đang chờ K230 gửi HEARTBEAT từ FC qua Wi-Fi.', 'info');
      });
      bind('btnApScanPorts', () => apScanSerialPorts(false));
      bind('btnApWebSerial', () => apConnectWebSerial());
      bind('btnApRadio', () => apConnectWebSerial(true));
      bind('btnApCheckPrearm', () => apArmRequest('PreArm'));
      document.getElementById('fcFile').addEventListener('change', loadFcParams);
      const fitFlightPanel = () => {
        if (window.innerWidth < 960 && !document.getElementById('tabPanel_ardupilot').classList.contains('hidden')
            && !document.getElementById('geminiSidebar').classList.contains('hidden')) {
          document.getElementById('btnCollapseSidebar').click();
        }
      };
      window.addEventListener('resize', fitFlightPanel);
      document.getElementById('tabBtn_ardupilot').addEventListener('click', () => requestAnimationFrame(fitFlightPanel));
      setInterval(apSerialCounters, 500);
      bind('btnApConnect', async () => {
        const customPort = (document.getElementById('apCustomPortInput')?.value || '').trim();
        const selPort = (document.getElementById('apComPortSelect')?.value || '').trim();
        if (/^COM[0-9]+$/i.test(customPort) && (appState.cloudMode || location.hostname.endsWith('.onrender.com'))) {
          return showToast('Cổng COM ở máy của bạn. Chọn LoRa / ESP32 qua USB hoặc USB Trình duyệt.', 'warning');
        }
        const port = customPort || selPort;
        if (port === 'WEBSERIAL://BROWSER-USB') {
          await apConnectWebSerial();
          return;
        }
        const baud = Number(document.getElementById('apBaudSelect')?.value || 57600);
        const res = await apApiPost('/api/ardupilot/connect', { port, baud }, `kết nối ArduPilot (${port})`);
        if (res) {
          apStartTelemetryStream();
          showToast(`Đã kết nối UAV GCS (${port})!`, 'success');
        }
      });
      bind('btnApQuickMock', async () => {
        if (apState.connected && !apState.is_mock) return showToast('Hãy ngắt FC trước khi mô phỏng.', 'warning');
        await apDisconnectWebSerial(true);
        const res = await apApiPost('/api/ardupilot/connect', { port: 'MOCK://SITL-DEMO', baud: 57600 }, 'chạy Mô phỏng SITL');
        if (res) {
          apStartTelemetryStream();
          showToast('Đã khởi chạy mô phỏng ArduPilot SITL-DEMO!', 'success');
        }
      });
      bind('btnApDisconnect', async () => {
        if (apState.connected && !apState.is_mock && !window.confirm('Ngắt liên kết điều khiển? UAV có thể tiếp tục nhiệm vụ hoặc kích hoạt failsafe.')) return;
        await apDisconnectWebSerial(true);
        const res = await apApiPost('/api/ardupilot/disconnect', {}, 'ngắt kết nối ArduPilot');
        if (res) showToast('Đã ngắt kết nối ArduPilot.', 'info');
      });

      // Observer-only & Vehicle Profile
      const chkObs = document.getElementById('chkApObserverOnly');
      if (chkObs) {
        chkObs.addEventListener('change', async () => {
          if (!requireAdminControl('bật/tắt chế độ Chỉ giám sát')) {
            chkObs.checked = Boolean(apState.observer_only);
            return;
          }
          const res = await apApiPost('/api/ardupilot/observer', { observer_only: Boolean(chkObs.checked) }, 'đổi chế độ Chỉ giám sát');
          if (!res) chkObs.checked = Boolean(apState.observer_only);
        });
      }
      const vNameEl = document.getElementById('apVehicleNameInput');
      if (vNameEl) {
        const pushName = async () => {
          await apApiPost('/api/ardupilot/vehicle', { vehicle_name: vNameEl.value.trim() }, 'cập nhật tên UAV');
        };
        vNameEl.addEventListener('blur', pushName);
        vNameEl.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); vNameEl.blur(); } });
      }
      const vTypeEl = document.getElementById('apVehicleTypeSelect');
      if (vTypeEl) {
        vTypeEl.addEventListener('change', async () => {
          await apApiPost('/api/ardupilot/vehicle', { vehicle_type: vTypeEl.value }, 'đổi biểu tượng UAV');
          apUpdateMapObjects();
        });
      }

      bind('btnApMapModeView', () => apSetMapMode('view'));
      bind('btnApMapModeGoto', () => apSetMapMode('goto'));
      bind('btnApMapModeMission', () => apSetMapMode('mission'));
      bind('btnApTogglePip', () => _apTogglePip());
      bind('btnApClosePip', () => _apTogglePip(false));
      bind('btnApPipToDashboard', () => {
        if (typeof switchTab === 'function') switchTab('dashboard');
      });
      bind('btnApMapLayerHybrid', () => apSetMapLayer('hybrid'));
      bind('btnApMapLayerRoad', () => apSetMapLayer('road'));
      bind('btnApMapLayerSat', () => apSetMapLayer('sat'));
      bind('btnApMapLayerTerrain', () => apSetMapLayer('terrain'));
      bind('btnApMapSearch', () => apSearchMapLocation());
      const searchInp = document.getElementById('apMapSearchInput');
      if (searchInp) {
        searchInp.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter') { ev.preventDefault(); apSearchMapLocation(); }
        });
      }
      bind('btnApMyLocation', () => {
        if (!navigator.geolocation) {
          showToast('Trình duyệt không hỗ trợ định vị GPS.', 'error');
          return;
        }
        if (!window.isSecureContext) {
          showToast('Định vị GPS trình duyệt bị khóa trên HTTP LAN — hãy dùng http://127.0.0.1:8000 hoặc HTTPS.', 'error');
          return;
        }
        const applyBrowserPos = async (pos) => {
          const lat = pos.coords.latitude, lon = pos.coords.longitude;
          _apJumpMapTo(lat, lon, 'Vị trí của tôi');
          if (apState.connected && apState.is_mock && !apState.armed && !apState.observer_only && isCurrentUserAdmin()) {
            const synced = await apApiPost('/api/ardupilot/set_home', { lat, lon }, 'đồng bộ Home MOCK SITL');
            if (synced) { showToast('Đã đưa bản đồ và Home MOCK SITL về vị trí hiện tại.', 'success'); return; }
          }
          showToast('Đã đưa bản đồ về vị trí hiện tại của bạn.', 'success');
        };
        navigator.geolocation.getCurrentPosition(applyBrowserPos, () => {
          navigator.geolocation.getCurrentPosition(applyBrowserPos, (err2) => {
            showToast(`Không lấy được vị trí trình duyệt (${err2.message}).`, 'error');
          }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
        }, { enableHighAccuracy: true, timeout: 6000, maximumAge: 15000 });
      });
      bind('btnApSetHomeHere', async () => {
        if (!_apCheckObserverGuard()) return;
        let targetLat = Number(apState.lat || 21.028511), targetLon = Number(apState.lon || 105.854167);
        if (apMapCtx.searchMarker && typeof apMapCtx.searchMarker.getLatLng === 'function') {
          const ll = apMapCtx.searchMarker.getLatLng();
          targetLat = ll.lat; targetLon = ll.lng;
        } else if (apMapCtx.map) {
          const c = apMapCtx.map.getCenter();
          targetLat = c.lat; targetLon = c.lng;
        }
        const res = await apApiPost('/api/ardupilot/set_home', { lat: targetLat, lon: targetLon }, 'đặt Home tại tâm bản đồ');
        if (res) showToast(`Đã đặt Home tại ${targetLat.toFixed(5)}, ${targetLon.toFixed(5)}!`, 'success');
      });
      bind('btnApOpenExternalGmaps', () => {
        const hasUav = _apIsValidCoord(apState.lat, apState.lon);
        const c = apMapCtx.map ? apMapCtx.map.getCenter() : { lat: 21.028511, lng: 105.854167 };
        const lat = hasUav ? apState.lat : c.lat, lon = hasUav ? apState.lon : c.lng;
        window.open(`https://www.google.com/maps?q=${Number(lat).toFixed(6)},${Number(lon).toFixed(6)}`, '_blank', 'noopener');
      });

      const chkFollow = document.getElementById('chkApFollowUav');
      if (chkFollow) chkFollow.addEventListener('change', () => { apState.followUav = Boolean(chkFollow.checked); });
      bind('btnApCenterUav', () => {
        if (apMapCtx.map && _apIsValidCoord(apState.lat, apState.lon)) {
          apMapCtx.map.setView([apState.lat, apState.lon], Math.max(17, apMapCtx.map.getZoom()));
        }
      });
      bind('btnApClearPath', async () => { await apApiPost('/api/ardupilot/clear_path', {}, 'xóa vệt bay'); });

      bind('btnApConfirmGoto', async () => {
        if (!apState.pendingGoto || !_apCheckObserverGuard()) return;
        const alt = Math.max(1, Math.min(120, Number(document.getElementById('apGotoAltInput')?.value || 15)));
        const res = await apApiPost('/api/ardupilot/goto', { lat: apState.pendingGoto.lat, lon: apState.pendingGoto.lon, altitude_m: alt }, 'bay tới điểm GUIDED');
        if (res) {
          showToast(`UAV đang bay tới (${apState.pendingGoto.lat.toFixed(5)}, ${apState.pendingGoto.lon.toFixed(5)}) @ ${alt}m`, 'success');
          document.getElementById('apGotoConfirmBar')?.classList.add('hidden');
        }
      });
      bind('btnApCancelGoto', () => {
        apState.pendingGoto = null;
        document.getElementById('apGotoConfirmBar')?.classList.add('hidden');
        if (apMapCtx.gotoMarker && apMapCtx.map) { apMapCtx.map.removeLayer(apMapCtx.gotoMarker); apMapCtx.gotoMarker = null; }
      });

      // QGC Mission Slots, Import/Export, Download FC & Verified Upload
      bind('btnApSlotLoad1', () => apMissionSlot(1, false));
      bind('btnApSlotLoad2', () => apMissionSlot(2, false));
      bind('btnApSlotSave1', () => apMissionSlot(1, true));
      bind('btnApSlotSave2', () => apMissionSlot(2, true));
      bind('btnApImportWpl', () => document.getElementById('apWplFileInput')?.click());
      const wplInp = document.getElementById('apWplFileInput');
      if (wplInp) {
        wplInp.addEventListener('change', async () => {
          const f = wplInp.files && wplInp.files[0];
          wplInp.value = '';
          if (!f) return;
          try {
            const txt = await f.text();
            const resp = await _k230AuthedFetch('/api/ardupilot/mission/parse_wpl', {
              method: 'POST',
              body: JSON.stringify({ wpl_text: txt }),
            });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
            apState.draftHomeItem = data.home || apState.draftHomeItem;
            apState.draftWaypoints = Array.isArray(data.waypoints) ? data.waypoints : [];
            apRenderMissionTable();
            apUpdateMapObjects();
            _apFitMissionBounds(apState.draftWaypoints, apState.draftHomeItem);
            showToast(`📂 Đã nạp ${apState.draftWaypoints.length} mục QGC từ ${f.name}!`, 'success');
          } catch (e) {
            showToast(`Lỗi đọc file .waypoints: ${e.message}`, 'error');
          }
        });
      }
      bind('btnApExportWpl', async () => {
        if (!apState.draftWaypoints.length) {
          showToast('Chưa có Waypoint để xuất file .waypoints!', 'warning');
          return;
        }
        try {
          const resp = await _k230AuthedFetch('/api/ardupilot/mission/export_wpl', {
            method: 'POST',
            body: JSON.stringify({ home: apState.draftHomeItem, waypoints: apState.draftWaypoints }),
          });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
          const blob = new Blob([data.wpl_text], { type: 'text/plain;charset=utf-8' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = `dsmart_mission_${Date.now()}.waypoints`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(a.href), 1500);
          showToast('💾 Đã xuất file QGC .waypoints!', 'success');
        } catch (e) {
          showToast(`Lỗi xuất file .waypoints: ${e.message}`, 'error');
        }
      });
      bind('btnApDownloadMission', async () => {
        if (!requireAdminControl('đọc Mission từ FC')) return;
        try {
          const resp = await _k230AuthedFetch('/api/ardupilot/mission/download', { method: 'GET' });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
          if (data.state) apApplyTelemetryState(data.state);
          apState.draftHomeItem = data.home || apState.draftHomeItem;
          apState.draftWaypoints = Array.isArray(data.waypoints) ? data.waypoints : [];
          apRenderMissionTable();
          apUpdateMapObjects();
          _apFitMissionBounds(apState.draftWaypoints, apState.draftHomeItem);
          showToast(`📥 Đã đọc ${apState.draftWaypoints.length} mục Mission từ FC!`, 'success');
        } catch (e) {
          showToast(`Lỗi đọc Mission từ FC: ${e.message}`, 'error');
        }
      });

      bind('btnApUploadMission', async () => {
        if (!_apCheckObserverGuard()) return;
        if (!apState.draftWaypoints.length) {
          showToast('Chưa có Waypoint nào để nạp lên FC!', 'error');
          return;
        }
        const autoRtl = Boolean(document.getElementById('chkApMissionAutoRtl')?.checked);
        if (!apState.is_mock && !window.confirm(`Nạp ${apState.draftWaypoints.length} mục lên ${apState.port} và thay nhiệm vụ cũ? Hãy kiểm tra tọa độ, độ cao và điểm kết thúc.`)) return;
        const signature = apDraftSignature();
        apVerifiedDraft = null;
        const res = await apApiPost('/api/ardupilot/mission/upload',
          { home: apState.draftHomeItem, waypoints: apState.draftWaypoints, auto_rtl: autoRtl, verify_readback: true },
          'nạp và kiểm chứng Mission');
        if (res?.verified) {
          apVerifiedDraft = { signature, id: res.state.mission_id };
          apRenderWireless();
          showToast('Đã nạp và kiểm chứng nhiệm vụ trên FC.', 'success');
        }
      });
      bind('btnApStartAutoMission', async () => {
        if (!_apCheckObserverGuard()) return;
        const issue = apAutoIssue();
        if (issue) return showToast(issue, 'warning');
        if (apState.is_mock) {
          if (!apState.draftWaypoints.length) return showToast('Chưa có nhiệm vụ mô phỏng.', 'warning');
          const mock = await apApiPost('/api/ardupilot/mission/upload',
            { home: apState.draftHomeItem, waypoints: apState.draftWaypoints, auto_rtl: Boolean(document.getElementById('chkApMissionAutoRtl')?.checked) },
            'nạp mô phỏng');
          if (!mock?.state?.is_mock) return;
        } else if (!window.confirm(`Chuyển ${apState.port} (SYS ${apState.target_system}) sang AUTO với ${apState.mission_waypoints.length} mục? UAV có thể di chuyển ngay. Xác nhận vùng bay an toàn và sẵn sàng tiếp quản bằng RC.`)) return;
        const res = await apApiPost('/api/ardupilot/mode', { mode: 'AUTO', confirm: true, mission_id: apState.mission_id || '' }, 'chuyển AUTO');
        if (res?.state?.flight_mode === 'AUTO') {
          if (typeof window.dsmartPatrolStart === 'function') window.dsmartPatrolStart('ardupilot_auto_mission', 'ardupilot://auto_mission');
          showToast('FC xác nhận AUTO. Theo dõi tiến độ nhiệm vụ trên telemetry.', 'success');
        }
      });
      bind('btnApClearMission', async () => {
        if (!_apCheckObserverGuard()) return;
        if (apState.connected) {
          if (!apState.is_mock && !window.confirm('Xóa nhiệm vụ trên FC và bản nháp?')) return;
          if (!await apApiPost('/api/ardupilot/mission/clear', {}, 'xóa Mission trên FC')) return;
        }
        apVerifiedDraft = null;
        apState.draftWaypoints = [];
        apRenderMissionTable();
        apUpdateMapObjects();
      });

      bind('btnApRtl', async () => {
        if (!_apCheckObserverGuard()) return;
        const res = await apApiPost('/api/ardupilot/mode', { mode: 'RTL' }, 'chuyển chế độ RTL về Home');
        if (res) showToast('Đã gửi lệnh RTL (Return To Launch)!', 'success');
      });
      bind('btnApLand', async () => {
        if (!_apCheckObserverGuard()) return;
        const res = await apApiPost('/api/ardupilot/mode', { mode: 'LAND' }, 'hạ cánh khẩn cấp LAND');
        if (res) showToast('Đã gửi lệnh LAND (Hạ cánh tại chỗ)!', 'success');
      });
      bind('btnApOpenArmSlider', () => _apOpenArmSlideModal());
      bind('btnApTakeoff', async () => {
        if (!_apCheckObserverGuard()) return;
        const alt = Math.max(1, Math.min(120, Number(document.getElementById('apTakeoffAltInput')?.value || 10)));
        if (!apState.is_mock && !window.confirm(`Xác nhận cất cánh GUIDED lên ${alt} m?`)) return;
        const res = await apApiPost('/api/ardupilot/takeoff', { altitude_m: alt, confirm: true }, `cất cánh Takeoff ${alt}m`);
        if (res) showToast(`Đã gửi lệnh Takeoff lên ${alt}m (GUIDED)!`, 'success');
      });

      document.querySelectorAll('.ap-mode-btn').forEach(btn => {
        btn.addEventListener('click', async () => {
          if (!_apCheckObserverGuard()) return;
          const mode = btn.getAttribute('data-ap-mode');
          if (!mode) return;
          if (mode === 'AUTO') return document.getElementById('btnApStartAutoMission').click();
          const res = await apApiPost('/api/ardupilot/mode', { mode }, `chuyển Flight Mode -> ${mode}`);
          if (res) showToast(`Đã chuyển chế độ bay -> ${mode}`, 'success');
        });
      });

      setTimeout(() => {
        if (appState.user && appState.user.authenticated) {
          apStartTelemetryStream();
        }
      }, 1500);
    }

    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', apInitController);
    } else {
      apInitController();
    }
