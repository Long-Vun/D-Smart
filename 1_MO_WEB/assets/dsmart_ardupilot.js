    // =========================================================================
    // 17. ARDUPILOT MAVLINK TELEMETRY, INTERACTIVE GPS MAP & FLIGHT CONTROL
    // =========================================================================
    const apState = {
      connected: false,
      is_mock: false,
      link_alive: false,
      armed: false,
      flight_mode: 'UNKNOWN',
      lat: 0.0,
      lon: 0.0,
      home_lat: 0.0,
      home_lon: 0.0,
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
      gps_fix_type: 0,
      gps_fix_label: 'No GPS',
      satellites: 0,
      eph_hdop: 99.9,
      flight_path: [],
      mission_waypoints: [],
      status_log: [],
      mapMode: 'view', // 'view' | 'goto' | 'mission'
      mapLayer: 'hybrid', // 'hybrid' | 'road' | 'sat' | 'terrain'
      followUav: true,
      pendingGoto: null,
      draftWaypoints: [],
      ws: null,
      wsRetryMs: 1200,
      pollTimer: null,
      portsLoadedOnce: false,
      _lastSeenMissionCompletedCount: null,
    };
    window._dsmartApState = apState;

    const apWebSerial = {
      active: false,
      portObj: null,
      reader: null,
      writer: null,
      ws: null,
      writeChain: Promise.resolve(),
    };

    function _updateApWebSerialBtnUI(active) {
      const btn = document.getElementById('btnApWebSerial');
      if (!btn) return;
      btn.textContent = active ? '🔌 Ngắt USB' : '🌐 USB Trình duyệt';
      btn.className = active
        ? 'px-2.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white border border-emerald-700 text-xs font-semibold whitespace-nowrap transition'
        : 'px-2.5 py-2 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-300 text-xs font-semibold whitespace-nowrap transition';
    }

    async function apDisconnectWebSerial(silent = false) {
      apWebSerial.active = false;
      _updateApWebSerialBtnUI(false);
      if (apWebSerial.ws) {
        try { apWebSerial.ws.close(); } catch (_) { }
        apWebSerial.ws = null;
      }
      if (apWebSerial.reader) {
        try { await apWebSerial.reader.cancel(); } catch (_) { }
        try { apWebSerial.reader.releaseLock(); } catch (_) { }
        apWebSerial.reader = null;
      }
      if (apWebSerial.writer) {
        try { await apWebSerial.writer.close(); } catch (_) { }
        try { apWebSerial.writer.releaseLock(); } catch (_) { }
        apWebSerial.writer = null;
      }
      if (apWebSerial.portObj) {
        try { await apWebSerial.portObj.close(); } catch (_) { }
        apWebSerial.portObj = null;
      }
      if (!silent) showToast('Đã ngắt kết nối Web Serial ArduPilot.', 'info');
    }

    async function apConnectWebSerial() {
      if (!requireAdminControl('kết nối ArduPilot FC qua USB Trình duyệt (Web Serial)')) return false;
      if (apWebSerial.active) {
        await apDisconnectWebSerial(false);
        return false;
      }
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

      apWebSerial.portObj = port;
      apWebSerial.writer = port.writable ? port.writable.getWriter() : null;
      apWebSerial.writeChain = Promise.resolve();
      apWebSerial.active = true;
      _updateApWebSerialBtnUI(true);

      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${proto}//${location.host}/ws/ardupilot/webserial?token=${encodeURIComponent(tok)}&baud=${baud}&label=${encodeURIComponent('WEBSERIAL://USB-FC')}`;
      const ws = new WebSocket(wsUrl);
      ws.binaryType = 'arraybuffer';
      apWebSerial.ws = ws;

      let rxLoopStarted = false;
      const startRxLoop = () => {
        if (rxLoopStarted || !apWebSerial.active || !port.readable) return;
        rxLoopStarted = true;
        const reader = port.readable.getReader();
        apWebSerial.reader = reader;
        (async () => {
          try {
            while (apWebSerial.active && apWebSerial.reader === reader) {
              const { value, done } = await reader.read();
              if (done) break;
              if (value && value.length > 0 && ws.readyState === WebSocket.OPEN) {
                ws.send(value);
              }
            }
          } catch (_) {
          } finally {
            if (apWebSerial.active) apDisconnectWebSerial(true);
          }
        })();
      };

      ws.onmessage = (ev) => {
        if (typeof ev.data === 'string') {
          try {
            const msg = JSON.parse(ev.data);
            if (msg.type === 'bridge_ready') {
              showToast(`🌐 Đã mở cổng USB Trình duyệt (${baud} baud) — đang chờ HEARTBEAT từ FC...`, 'info');
              startRxLoop();
            } else if (msg.type === 'connected') {
              if (msg.ardupilot) apApplyTelemetryState(msg.ardupilot);
              apStartTelemetryStream();
              showToast(`✅ Đã kết nối ArduPilot FC qua USB Trình duyệt (${baud} baud)!`, 'success');
            } else if (msg.type === 'error') {
              showToast('Lỗi MAVLink Web Serial: ' + (msg.detail || 'Không nhận được HEARTBEAT'), 'error');
              apDisconnectWebSerial(true);
            }
          } catch (_) { }
          return;
        }
        if (apWebSerial.writer && ev.data) {
          apWebSerial.writeChain = apWebSerial.writeChain.then(async () => {
            if (!apWebSerial.active || !apWebSerial.writer) return;
            const buf = (ev.data instanceof ArrayBuffer)
              ? new Uint8Array(ev.data)
              : new Uint8Array(await ev.data.arrayBuffer());
            if (buf.length > 0) await apWebSerial.writer.write(buf);
          }).catch(() => { });
        }
      };
      ws.onclose = () => {
        if (apWebSerial.active) apDisconnectWebSerial(true);
      };
      ws.onerror = () => {
        if (apWebSerial.active) {
          showToast('Mất kết nối cầu WebSocket ArduPilot Web Serial.', 'error');
          apDisconnectWebSerial(true);
        }
      };
      return true;
    }

    const apMapCtx = {
      map: null,
      layers: {},
      searchMarker: null,
      uavMarker: null,
      homeMarker: null,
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

    function _apDroneSvgHtml(headingDeg, armed) {
      const hdg = Number.isFinite(Number(headingDeg)) ? Number(headingDeg) : 0;
      const fill = armed ? '#ef4444' : '#2563eb';
      return `<svg width="36" height="36" viewBox="0 0 36 36" class="ap-drone-icon-svg" style="transform: rotate(${hdg.toFixed(1)}deg);">
        <circle cx="18" cy="18" r="15" fill="rgba(255,255,255,0.28)" stroke="${fill}" stroke-width="1.5"/>
        <polygon points="18,4 27,28 18,22 9,28" fill="${fill}" stroke="#ffffff" stroke-width="1.6" stroke-linejoin="round"/>
      </svg>`;
    }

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

      const defaultCenter = [21.028511, 105.854167];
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

      apMapCtx.pathPolyline = L.polyline([], { color: '#38bdf8', weight: 3, opacity: 0.9 }).addTo(map);
      apMapCtx.missionPolyline = L.polyline([], { color: '#10b981', weight: 2.5, dashArray: '6, 5', opacity: 0.9 }).addTo(map);

      map.on('mousemove', (ev) => {
        const el = document.getElementById('apMapCursorCoords');
        if (el) el.textContent = `Con trỏ: ${ev.latlng.lat.toFixed(6)}, ${ev.latlng.lng.toFixed(6)}`;
      });
      map.on('zoomend', () => {
        const el = document.getElementById('apMapZoomInfo');
        if (el) el.textContent = `Zoom: ${map.getZoom()} • Google Maps (VN)`;
      });

      map.on('click', (ev) => {
        const lat = Number(ev.latlng.lat.toFixed(7));
        const lon = Number(ev.latlng.lng.toFixed(7));
        if (apState.mapMode === 'goto') {
          if (!requireAdminControl('chọn điểm bay tới GUIDED')) return;
          apState.pendingGoto = { lat, lon };
          if (apMapCtx.gotoMarker) {
            apMapCtx.gotoMarker.setLatLng([lat, lon]);
          } else {
            apMapCtx.gotoMarker = L.circleMarker([lat, lon], {
              radius: 8, color: '#0284c7', fillColor: '#38bdf8', fillOpacity: 0.85, weight: 2
            }).addTo(map);
          }
          const bar = document.getElementById('apGotoConfirmBar');
          const txt = document.getElementById('apGotoCoordsText');
          if (txt) txt.textContent = `${lat.toFixed(6)}, ${lon.toFixed(6)}`;
          if (bar) bar.classList.remove('hidden');
        } else if (apState.mapMode === 'mission') {
          if (!requireAdminControl('thêm Waypoint Mission')) return;
          const altInput = document.getElementById('apGotoAltInput');
          const defaultAlt = Math.max(1, Math.min(120, Number((altInput && altInput.value) || 15)));
          apState.draftWaypoints.push({ lat, lon, alt: defaultAlt });
          apRenderMissionTable();
          apUpdateMapObjects();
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
      for (let x = 0; x < w; x += 40) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      }
      for (let y = 0; y < h; y += 40) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
      }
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
      if (apState.lat || apState.lon) {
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
      const hasFix = Math.abs(apState.lat) > 0.0001 || Math.abs(apState.lon) > 0.0001;

      if (hasFix) {
        const ll = [apState.lat, apState.lon];
        const icon = L.divIcon({
          className: 'ap-drone-marker-wrap',
          html: _apDroneSvgHtml(apState.heading_deg, apState.armed),
          iconSize: [36, 36],
          iconAnchor: [18, 18],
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

      if (Math.abs(apState.home_lat) > 0.0001 || Math.abs(apState.home_lon) > 0.0001) {
        const hll = [apState.home_lat, apState.home_lon];
        if (!apMapCtx.homeMarker) {
          apMapCtx.homeMarker = L.circleMarker(hll, {
            radius: 7, color: '#ffffff', fillColor: '#f59e0b', fillOpacity: 0.95, weight: 2
          }).bindTooltip('HOME', { direction: 'top' }).addTo(map);
        } else {
          apMapCtx.homeMarker.setLatLng(hll);
        }
      }

      if (apMapCtx.pathPolyline) {
        apMapCtx.pathPolyline.setLatLngs(Array.isArray(apState.flight_path) ? apState.flight_path : []);
      }

      // Render Mission Markers & Polyline
      apMapCtx.missionMarkers.forEach(m => map.removeLayer(m));
      apMapCtx.missionMarkers = [];
      const wps = apState.draftWaypoints.length ? apState.draftWaypoints : (apState.mission_waypoints || []);
      const wpCoords = [];
      wps.forEach((wp, idx) => {
        const pt = [Number(wp.lat), Number(wp.lon)];
        wpCoords.push(pt);
        const mk = L.circleMarker(pt, {
          radius: 7, color: '#065f46', fillColor: '#10b981', fillOpacity: 0.9, weight: 2
        }).bindTooltip(`WP #${idx + 1} (${Number(wp.alt || 15).toFixed(0)}m)`, { permanent: true, direction: 'right' }).addTo(map);
        apMapCtx.missionMarkers.push(mk);
      });
      if (apMapCtx.missionPolyline) {
        apMapCtx.missionPolyline.setLatLngs(wpCoords);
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
        if (key === mode) {
          btn.className = `px-2.5 py-1 rounded-xl ${activeCls} text-xs font-bold transition whitespace-nowrap`;
        } else {
          btn.className = 'px-2.5 py-1 rounded-xl bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 text-xs font-semibold transition whitespace-nowrap';
        }
      });
      if (mapEl) {
        mapEl.style.cursor = mode === 'view' ? '' : 'crosshair';
      }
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
          ? 'px-2.5 py-1 rounded-xl bg-slate-900 text-white text-[11px] font-semibold transition whitespace-nowrap'
          : 'px-2.5 py-1 rounded-xl bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 text-[11px] font-semibold transition whitespace-nowrap';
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
        const lat = Number(coordMatch[1]);
        const lon = Number(coordMatch[2]);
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
        const lat = Number(hit.lat);
        const lon = Number(hit.lon);
        _apJumpMapTo(lat, lon, String(hit.display_name || q).split(',')[0]);
        showToast(`Đã tìm thấy: ${String(hit.display_name || q).slice(0, 70)}`, 'success');
      } catch (e) {
        showToast(`Lỗi tìm địa điểm: ${e.message}`, 'error');
      }
    }

    function apRenderMissionTable() {
      const tbody = document.getElementById('apMissionTableBody');
      const badge = document.getElementById('apMissionCountBadge');
      const wps = apState.draftWaypoints;
      if (badge) badge.textContent = `${wps.length} điểm`;
      if (!tbody) return;
      if (!wps.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="py-3 text-center text-slate-400 font-sans">Chọn "🚩 Thêm Waypoint" rồi nhấn lên bản đồ để lập lộ trình bay tự động.</td></tr>';
        return;
      }
      tbody.innerHTML = wps.map((wp, idx) => `
        <tr>
          <td class="py-1.5 px-2 font-bold text-emerald-700">#${idx + 1}</td>
          <td class="py-1.5 px-2">${Number(wp.lat).toFixed(6)}</td>
          <td class="py-1.5 px-2">${Number(wp.lon).toFixed(6)}</td>
          <td class="py-1.5 px-2">
            <input type="number" min="1" max="120" step="1" value="${Number(wp.alt || 15)}" data-wp-alt-idx="${idx}"
              class="w-16 rounded border border-slate-300 px-1.5 py-0.5 text-xs font-mono-code bg-white" />
          </td>
          <td class="py-1.5 px-2 text-right">
            <button type="button" data-wp-del-idx="${idx}" class="text-rose-600 hover:underline font-sans font-semibold">Xóa</button>
          </td>
        </tr>
      `).join('');

      tbody.querySelectorAll('[data-wp-alt-idx]').forEach(inp => {
        inp.addEventListener('change', () => {
          const i = Number(inp.getAttribute('data-wp-alt-idx'));
          if (apState.draftWaypoints[i]) {
            apState.draftWaypoints[i].alt = Math.max(1, Math.min(120, Number(inp.value) || 15));
            apUpdateMapObjects();
          }
        });
      });
      tbody.querySelectorAll('[data-wp-del-idx]').forEach(btn => {
        btn.addEventListener('click', () => {
          const i = Number(btn.getAttribute('data-wp-del-idx'));
          apState.draftWaypoints.splice(i, 1);
          apRenderMissionTable();
          apUpdateMapObjects();
        });
      });
    }

    function apApplyTelemetryState(st) {
      if (!st || typeof st !== 'object') return;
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
      if (Array.isArray(st.mission_waypoints) && st.mission_waypoints.length && apState.draftWaypoints.length === 0) {
        apState.draftWaypoints = st.mission_waypoints.map(w => ({ ...w }));
        apRenderMissionTable();
      }

      const isAdmin = Boolean(appState.user && String(appState.user.role || '').toLowerCase() === 'admin');
      const roBanner = document.getElementById('apViewerReadonlyBanner');
      if (roBanner) roBanner.classList.toggle('hidden', isAdmin);

      // Update Sidebar Badge & Header Connection Badge
      const sbBadge = document.getElementById('apSidebarBadge');
      const connBadge = document.getElementById('apConnBadge');
      const linkMeta = document.getElementById('apLinkMetaText');
      if (sbBadge) {
        if (!apState.connected) {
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
        if (!apState.connected) {
          connBadge.textContent = 'DISCONNECTED';
          connBadge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono-code font-bold bg-slate-100 text-slate-700 border border-slate-300';
        } else {
          connBadge.textContent = apState.is_mock
            ? `CONNECTED • MOCK SITL`
            : `CONNECTED • ${apState.port} @ ${apState.baud}`;
          connBadge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono-code font-bold bg-emerald-100 text-emerald-800 border border-emerald-300';
        }
      }
      if (linkMeta) {
        if (!apState.connected) {
          linkMeta.textContent = apState.last_error
            ? `Lỗi: ${apState.last_error}`
            : 'Chọn cổng COM (SiK 433/915MHz / Pixhawk USB) hoặc MOCK://SITL-DEMO để kết nối.';
        } else {
          linkMeta.textContent = `MAVLink sys=${apState.target_system || 1} • GPS ${apState.gps_fix_label} (${apState.satellites} sats) • Home: ${(apState.home_lat || 0).toFixed(5)}, ${(apState.home_lon || 0).toFixed(5)}`;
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
      setTxt('apAltRelText', Number(apState.alt_rel_m || 0).toFixed(1));
      setTxt('apClimbText', `${Number(apState.climb_ms || 0) >= 0 ? '+' : ''}${Number(apState.climb_ms || 0).toFixed(1)} m/s`);
      setTxt('apAltMslText', `MSL: ${Number(apState.alt_msl_m || 0).toFixed(1)} m`);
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
          : (fixT === 2
            ? 'text-[11px] font-mono-code font-bold text-amber-600'
            : 'text-[11px] font-mono-code font-bold text-rose-600');
      }
      setTxt('apGpsSatsText', `${Number(apState.satellites || 0)} Sats`);
      setTxt('apGpsHdopText', `HDOP: ${Number(apState.eph_hdop || 99.9).toFixed(2)}`);
      setTxt('apCoordsText', `${Number(apState.lat || 0).toFixed(6)}, ${Number(apState.lon || 0).toFixed(6)}`);

      const attText = document.getElementById('apAttitudeText');
      if (attText) {
        attText.innerHTML = `R: ${Number(apState.roll_deg || 0).toFixed(1)}°<br/>P: ${Number(apState.pitch_deg || 0).toFixed(1)}° • Y: ${Math.round(Number(apState.yaw_deg || 0))}°`;
      }
      const horizon = document.getElementById('apHorizonGroup');
      if (horizon) {
        const pitchPx = Math.max(-22, Math.min(22, Number(apState.pitch_deg || 0) * 0.7));
        const rollDeg = Number(apState.roll_deg || 0);
        horizon.setAttribute('transform', `translate(30, ${(30 + pitchPx).toFixed(1)}) rotate(${(-rollDeg).toFixed(1)})`);
      }

      // Highlight Active Mode Button
      document.querySelectorAll('.ap-mode-btn').forEach(btn => {
        const m = btn.getAttribute('data-ap-mode');
        if (m === apState.flight_mode) {
          btn.className = 'ap-mode-btn px-2 py-2 rounded-xl border border-blue-600 bg-blue-600 text-white text-[11px] font-mono-code font-bold shadow-sm transition';
        } else {
          btn.className = 'ap-mode-btn px-2 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-[11px] font-mono-code font-bold text-slate-700 transition';
        }
      });

      // FC Status Log
      const logBox = document.getElementById('apStatusLogBox');
      if (logBox && Array.isArray(apState.status_log) && apState.status_log.length) {
        logBox.innerHTML = apState.status_log.slice(-25).map(item =>
          `<div><span class="text-sky-400">[${_apFormatTime(item.ts)}]</span> ${_apEscHtml(item.text)}</div>`
        ).join('');
        logBox.scrollTop = logBox.scrollHeight;
      }

      // Sync real ArduPilot telemetry into Dashboard UAV HUD/OSD
      if (apState.connected) {
        appState.uavState.altitudeM = Number(apState.alt_rel_m || 0);
        appState.uavState.pitchDeg = Number(apState.pitch_deg || 0);
        appState.uavState.rollDeg = Number(apState.roll_deg || 0);
        appState.uavState.yawDeg = Number(apState.yaw_deg || 0);
        if (Number(apState.battery_v || 0) > 1.0) {
          appState.uavState.batteryV = Number(apState.battery_v);
        }
        updateUavTelemetryUI();
      }

      if (appState.activeTab === 'ardupilot') {
        apUpdateMapObjects();
      }
    }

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
              ? 'Bản Cloud Render sẵn sàng kết nối FC/SiK trên laptop qua nút "🌐 USB Trình duyệt" (Chrome Web Serial), hoặc chọn MOCK://SITL-DEMO.'
              : 'Đang mở bản Cloud Render — trình duyệt hiện tại không hỗ trợ Web Serial. Hãy dùng Chrome/Edge hoặc mở Web Local (http://127.0.0.1:8000).')
            : 'Windows chưa nhận thấy cổng COM vật lý nào — kiểm tra dây USB dữ liệu của FC/SiK, đóng Mission Planner/Arduino IDE, hoặc xem Device Manager (Ports COM & LPT).';
          if (linkMeta && !apState.connected) linkMeta.textContent = msg;
          if (!silent) showToast(msg, isCloudHost && hasBrowserWebSerial ? 'info' : 'warning');
        } else if (!silent) {
          showToast(`Đã quét thấy ${physPorts.length} cổng COM vật lý (${physPorts.map(p => p.device).join(', ')}) + Mô phỏng SITL.`, 'success');
        }
      } catch (e) {
        if (!silent) showToast('Không quét được cổng COM: ' + e.message, 'error');
      }
    }

    async function apApiPost(path, body = {}, actionLabel = 'gửi lệnh ArduPilot') {
      if (!requireAdminControl(actionLabel)) return null;
      try {
        const resp = await _k230AuthedFetch(path, {
          method: 'POST',
          body: JSON.stringify(body),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          throw new Error(data.detail || `HTTP ${resp.status}`);
        }
        if (data.ardupilot) apApplyTelemetryState(data.ardupilot);
        if (data.state) apApplyTelemetryState(data.state);
        return data;
      } catch (e) {
        showToast(`Lỗi ${actionLabel}: ${e.message}`, 'error');
        return null;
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
      bind('btnApScanPorts', () => apScanSerialPorts(false));
      bind('btnApWebSerial', () => apConnectWebSerial());
      bind('btnApConnect', async () => {
        const customPort = (document.getElementById('apCustomPortInput')?.value || '').trim();
        const selPort = (document.getElementById('apComPortSelect')?.value || '').trim();
        const port = customPort || selPort;
        if (port === 'WEBSERIAL://BROWSER-USB') {
          await apConnectWebSerial();
          return;
        }
        const baud = Number(document.getElementById('apBaudSelect')?.value || 57600);
        const res = await apApiPost('/api/ardupilot/connect', { port, baud }, `kết nối ArduPilot (${port})`);
        if (res) {
          apStartTelemetryStream();
          showToast(`Đã kết nối ArduPilot (${port})!`, 'success');
        }
      });
      bind('btnApQuickMock', async () => {
        await apDisconnectWebSerial(true);
        const res = await apApiPost('/api/ardupilot/connect', { port: 'MOCK://SITL-DEMO', baud: 57600 }, 'chạy Mô phỏng SITL');
        if (res) {
          apStartTelemetryStream();
          showToast('Đã khởi chạy mô phỏng ArduPilot SITL-DEMO!', 'success');
        }
      });
      bind('btnApDisconnect', async () => {
        await apDisconnectWebSerial(true);
        const res = await apApiPost('/api/ardupilot/disconnect', {}, 'ngắt kết nối ArduPilot');
        if (res) showToast('Đã ngắt kết nối ArduPilot.', 'info');
      });

      bind('btnApMapModeView', () => apSetMapMode('view'));
      bind('btnApMapModeGoto', () => apSetMapMode('goto'));
      bind('btnApMapModeMission', () => apSetMapMode('mission'));
      bind('btnApMapLayerHybrid', () => apSetMapLayer('hybrid'));
      bind('btnApMapLayerRoad', () => apSetMapLayer('road'));
      bind('btnApMapLayerSat', () => apSetMapLayer('sat'));
      bind('btnApMapLayerTerrain', () => apSetMapLayer('terrain'));
      bind('btnApMapSearch', () => apSearchMapLocation());
      const searchInp = document.getElementById('apMapSearchInput');
      if (searchInp) {
        searchInp.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter') {
            ev.preventDefault();
            apSearchMapLocation();
          }
        });
      }
      bind('btnApMyLocation', () => {
        if (!navigator.geolocation) {
          showToast('Trình duyệt không hỗ trợ định vị GPS.', 'error');
          return;
        }
        if (!window.isSecureContext) {
          showToast('Định vị GPS trình duyệt bị khóa trên HTTP LAN — hãy mở qua http://127.0.0.1:8000 hoặc HTTPS.', 'error');
          return;
        }
        const applyBrowserPos = async (pos) => {
          const lat = pos.coords.latitude;
          const lon = pos.coords.longitude;
          _apJumpMapTo(lat, lon, 'Vị trí của tôi');
          if (apState.connected && apState.is_mock && !apState.armed && isAdminRole()) {
            const synced = await apApiPost('/api/ardupilot/set_home', { lat, lon }, 'đồng bộ Home MOCK SITL');
            if (synced) {
              showToast('Đã đưa bản đồ và Home MOCK SITL về vị trí hiện tại của bạn.', 'success');
              return;
            }
          }
          showToast('Đã đưa bản đồ về vị trí hiện tại của bạn.', 'success');
        };
        navigator.geolocation.getCurrentPosition(
          applyBrowserPos,
          () => {
            navigator.geolocation.getCurrentPosition(
              applyBrowserPos,
              (err2) => {
                showToast(`Không lấy được vị trí trình duyệt (${err2.message}). Hãy kiểm tra quyền Location hoặc dùng Tìm vị trí.`, 'error');
              },
              { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
            );
          },
          { enableHighAccuracy: true, timeout: 6000, maximumAge: 15000 }
        );
      });
      bind('btnApSetHomeHere', async () => {
        let targetLat = Number(apState.lat || 21.028511);
        let targetLon = Number(apState.lon || 105.854167);
        if (apMapCtx.searchMarker && typeof apMapCtx.searchMarker.getLatLng === 'function') {
          const ll = apMapCtx.searchMarker.getLatLng();
          targetLat = ll.lat;
          targetLon = ll.lng;
        } else if (apMapCtx.map) {
          const c = apMapCtx.map.getCenter();
          targetLat = c.lat;
          targetLon = c.lng;
        }
        const res = await apApiPost(
          '/api/ardupilot/set_home',
          { lat: targetLat, lon: targetLon },
          'đặt Home tại tâm bản đồ'
        );
        if (res) {
          showToast(`Đã đặt Home tại ${targetLat.toFixed(5)}, ${targetLon.toFixed(5)}!`, 'success');
        }
      });
      bind('btnApOpenExternalGmaps', () => {
        const hasUav = Math.abs(apState.lat) > 0.0001 || Math.abs(apState.lon) > 0.0001;
        const c = apMapCtx.map ? apMapCtx.map.getCenter() : { lat: 21.028511, lng: 105.854167 };
        const lat = hasUav ? apState.lat : c.lat;
        const lon = hasUav ? apState.lon : c.lng;
        window.open(`https://www.google.com/maps?q=${Number(lat).toFixed(6)},${Number(lon).toFixed(6)}`, '_blank', 'noopener');
      });

      const chkFollow = document.getElementById('chkApFollowUav');
      if (chkFollow) {
        chkFollow.addEventListener('change', () => {
          apState.followUav = Boolean(chkFollow.checked);
        });
      }
      bind('btnApCenterUav', () => {
        if (apMapCtx.map && (Math.abs(apState.lat) > 0.0001 || Math.abs(apState.lon) > 0.0001)) {
          apMapCtx.map.setView([apState.lat, apState.lon], Math.max(17, apMapCtx.map.getZoom()));
        }
      });
      bind('btnApClearPath', async () => {
        await apApiPost('/api/ardupilot/clear_path', {}, 'xóa vệt bay');
      });

      bind('btnApConfirmGoto', async () => {
        if (!apState.pendingGoto) return;
        const alt = Math.max(1, Math.min(120, Number(document.getElementById('apGotoAltInput')?.value || 15)));
        const res = await apApiPost(
          '/api/ardupilot/goto',
          { lat: apState.pendingGoto.lat, lon: apState.pendingGoto.lon, altitude_m: alt },
          'bay tới điểm GUIDED'
        );
        if (res) {
          showToast(`UAV đang bay tới (${apState.pendingGoto.lat.toFixed(5)}, ${apState.pendingGoto.lon.toFixed(5)}) @ ${alt}m`, 'success');
          document.getElementById('apGotoConfirmBar')?.classList.add('hidden');
        }
      });
      bind('btnApCancelGoto', () => {
        apState.pendingGoto = null;
        document.getElementById('apGotoConfirmBar')?.classList.add('hidden');
        if (apMapCtx.gotoMarker && apMapCtx.map) {
          apMapCtx.map.removeLayer(apMapCtx.gotoMarker);
          apMapCtx.gotoMarker = null;
        }
      });

      bind('btnApUploadMission', async () => {
        if (!apState.draftWaypoints.length) {
          showToast('Chưa có Waypoint nào để nạp lên FC!', 'error');
          return;
        }
        const autoRtl = Boolean(document.getElementById('chkApMissionAutoRtl')?.checked);
        const res = await apApiPost(
          '/api/ardupilot/mission/upload',
          { waypoints: apState.draftWaypoints, auto_rtl: autoRtl },
          'nạp Mission lên FC'
        );
        if (res) showToast(`Đã nạp ${apState.draftWaypoints.length} Waypoint lên FC thành công!`, 'success');
      });
      bind('btnApStartAutoMission', async () => {
        if (apState.draftWaypoints.length > 0) {
          const uploadedWps = Array.isArray(apState.mission_waypoints) ? apState.mission_waypoints : [];
          const needUpload = uploadedWps.length !== apState.draftWaypoints.length
            || apState.draftWaypoints.some((wp, idx) => {
              const up = uploadedWps[idx];
              return !up || Math.abs(up.lat - wp.lat) > 1e-6 || Math.abs(up.lon - wp.lon) > 1e-6 || Math.abs((up.alt || 15) - (wp.alt || 15)) > 0.1;
            });
          if (needUpload) {
            const autoRtl = Boolean(document.getElementById('chkApMissionAutoRtl')?.checked);
            const upRes = await apApiPost(
              '/api/ardupilot/mission/upload',
              { waypoints: apState.draftWaypoints, auto_rtl: autoRtl },
              'tự động nạp Mission trước khi chạy AUTO'
            );
            if (!upRes) return;
          }
        } else if (apState.is_mock && (!Array.isArray(apState.mission_waypoints) || !apState.mission_waypoints.length)) {
          showToast('Chưa có Waypoint nào — hãy chọn "Thêm Waypoint" và chấm điểm trên bản đồ trước!', 'error');
          return;
        }
        const res = await apApiPost('/api/ardupilot/mode', { mode: 'AUTO' }, 'kích hoạt chế độ AUTO');
        if (res) {
          if (typeof window.dsmartPatrolStart === 'function') {
            window.dsmartPatrolStart('ardupilot_auto_mission', 'ardupilot://auto_mission');
          }
          showToast('Đã chuyển chế độ AUTO chạy Mission!', 'success');
        }
      });
      bind('btnApClearMission', async () => {
        apState.draftWaypoints = [];
        apRenderMissionTable();
        apUpdateMapObjects();
        if (apState.connected) {
          await apApiPost('/api/ardupilot/mission/clear', {}, 'xóa Mission trên FC');
        }
      });

      bind('btnApRtl', async () => {
        const res = await apApiPost('/api/ardupilot/mode', { mode: 'RTL' }, 'chuyển chế độ RTL về Home');
        if (res) showToast('Đã gửi lệnh RTL (Return To Launch)!', 'success');
      });
      bind('btnApLand', async () => {
        const res = await apApiPost('/api/ardupilot/mode', { mode: 'LAND' }, 'hạ cánh khẩn cấp LAND');
        if (res) showToast('Đã gửi lệnh LAND (Hạ cánh tại chỗ)!', 'success');
      });
      bind('btnApArm', async () => {
        const safetyOk = Boolean(document.getElementById('chkApSafetyUnlock')?.checked);
        if (!safetyOk) {
          showToast('Hãy tích chọn ô xác nhận an toàn trước khi ARM động cơ!', 'error');
          return;
        }
        const res = await apApiPost('/api/ardupilot/arm', { arm: true, force: false, confirm: true }, 'ARM động cơ UAV');
        if (res) showToast('Đã gửi lệnh ARM động cơ!', 'success');
      });
      bind('btnApDisarm', async () => {
        const res = await apApiPost('/api/ardupilot/arm', { arm: false, force: false, confirm: true }, 'DISARM động cơ UAV');
        if (res) showToast('Đã gửi lệnh DISARM động cơ.', 'info');
      });
      bind('btnApTakeoff', async () => {
        const safetyOk = Boolean(document.getElementById('chkApSafetyUnlock')?.checked);
        if (!safetyOk) {
          showToast('Hãy tích chọn ô xác nhận an toàn trước khi Takeoff!', 'error');
          return;
        }
        const alt = Math.max(1, Math.min(120, Number(document.getElementById('apTakeoffAltInput')?.value || 10)));
        const res = await apApiPost('/api/ardupilot/takeoff', { altitude_m: alt, confirm: true }, `cất cánh Takeoff ${alt}m`);
        if (res) showToast(`Đã gửi lệnh Takeoff lên ${alt}m (GUIDED)!`, 'success');
      });

      document.querySelectorAll('.ap-mode-btn').forEach(btn => {
        btn.addEventListener('click', async () => {
          const mode = btn.getAttribute('data-ap-mode');
          if (!mode) return;
          const res = await apApiPost('/api/ardupilot/mode', { mode }, `chuyển Flight Mode -> ${mode}`);
          if (res) showToast(`Đã chuyển chế độ bay -> ${mode}`, 'success');
        });
      });

      // Start background telemetry listener once authenticated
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
  
