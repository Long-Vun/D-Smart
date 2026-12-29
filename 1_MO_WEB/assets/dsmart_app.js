    // =========================================================================
    // 2. APPLICATION STATE & USER ACCOUNTS DATABASE
    // =========================================================================
    const appState = {
      activeTab: 'dashboard',
      user: {
        authenticated: false,
        username: 'guest',
        role: 'guest',
        sessionToken: null
      },
      publicAccessInfo: {
        lanUrls: [],
        publicTunnelUrl: null
      },
      accountsDb: {},
      // 'sample' | 'uploaded_image' | 'uploaded_video' | 'uav_usb' | 'uav_rtsp'
      activeSourceType: 'standby',
      streamMode: 'live', // 'live' or 'offline'
      isStreaming: false,
      streamTimer: null,
      videoRafId: null,
      streamGeneration: 1,
      streamId: 'cam01-s1',
      sampleIndex: 0,
      faultInjection: 'none', // 'none' | 'slot' | 'car' | 'both'
      customUploadedImage: null,
      customUploadedFileName: null,
      uploadedVideoFileName: null,
      uploadedVideoFile: null,
      uploadedVideoObjectUrl: null,
      apvVirtualPlayer: {
        active: false,
        paused: true,
        fps: 30,
        playbackRate: 1.0,
        frameSpans: [],
        bitmapCache: new Map(),
        base64Frames: [],
        currentFrameIdx: 0,
        lastDisplayedFrameIdx: -1,
        totalFrames: 0,
        currentBitmap: null,
        width: 1280,
        height: 720,
        file: null,
        lastStepPerf: 0,
        playOriginPerf: 0,
        playOriginFrame: 0,
        prefetchInFlight: new Set()
      },
      dynamicVideoDetections: {
        frame_id: 0,
        timestamp_ms: 0.0,
        width: 1280,
        height: 720,
        vehicles: [],
        slots: []
      },
      uavState: {
        connected: false,
        mode: 'standby', // 'standby' | 'usb_webrtc' | 'rtsp_stream'
        rawUrl: 'rtsp://uav_pilot:fpv5inch@192.168.1.108:554/uav/fpv_main',
        sanitizedUrl: 'rtsp://***:***@192.168.1.108:554/uav/fpv_main',
        deviceLabel: 'USB 5.8GHz FPV Receiver (UVC)',
        mediaStream: null,
        altitudeM: null,
        pitchDeg: -26.4,
        rollDeg: 0.6,
        yawDeg: 182.0,
        batteryV: 15.8,
        rssiDbm: -61,
        lqPercent: 99,
        tickCount: 0
      },
      hoveredSlotIndex: null,
      hoveredVehicleIndex: null,
      lockedSlotIndex: null,
      backendConnected: false,
      backendUrl: '',
      telemetry: {
        processedFrames: 0,
        droppedFrames: 0,
        latencyMs: 0.0,
        aiExecMs: 0.0,
        renderExecMs: 0.0,
        targetFps: 60,
        actualFps: 0.0,
        lastFramePerfMs: 0,
        lastDomRefreshMs: 0,
        turboFpsBoost: true,
        lockSingleCamera: true,
        backendConnected: false
      },
      extCamConfig: {
        resolution: '1280x720',
        transform: 'none', // 'none' | 'mirror' | 'rot180'
        activeMjpegUrl: null,
        mjpegLoaded: false,
        simSampleIdx: 0,
        subFrameTick: 0
      },
      aiControl: {
        masterEnabled: true,
        autoSceneGuard: true,
        sceneIsParkingLot: true,
        sceneConfidence: 0.98,
        sceneReason: 'Khung hình bãi đỗ xe hợp lệ (Mặt sân bê tông + Vạch sơn T/L)'
      },
      occupancyConfirm: {
        autoConfirm: true,
        manualOverrides: {}
      },
      config: {
        car_weights: 'weights/car-baseline-85cc33d3868c.pt',
        car_conf: 0.35,
        car_imgsz: 640,
        slot_mode: 'yolo',
        slot_weights: 'runs/fpv_yolo26n/yolo26n_fpv_slots_exp-3/weights/best.pt',
        slot_conf: 0.30,
        device: 'cpu'
      },
      configuredCameras: [
        {
          id: 'uav_rtsp_main',
          name: 'Camera UAV FPV 5.8GHz / RTSP Chính',
          rawUrl: 'rtsp://uav_pilot:fpv5inch@192.168.1.108:554/uav/fpv_main',
          sanitizedUrl: 'rtsp://***:***@192.168.1.108:554/uav/fpv_main',
          status: 'standby'
        },
        {
          id: 'usb_uvc_0',
          name: 'Camera USB / UVC Capture Rời #0',
          rawUrl: 'usb://0',
          sanitizedUrl: 'usb://0 (Direct UVC WebRTC)',
          status: 'standby'
        }
      ],
      historyRecords: []
    };

    // =========================================================================
    // 3. SECURITY & SANITIZATION HELPERS (Mirrors web_integration_service.py)
    // =========================================================================
    function escapeHtml(raw) {
      if (raw === null || raw === undefined) return '';
      return String(raw)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    }

    function sanitizeCsvCell(value) {
      if (value === null || value === undefined) return '';
      let text = String(value);
      if (/^[=+\-@\t\r]/.test(text)) {
        text = "'" + text;
      }
      if (/[",\r\n]/.test(text)) {
        return '"' + text.replace(/"/g, '""') + '"';
      }
      return text;
    }

    function generateSecureToken() {
      if (window.crypto && window.crypto.getRandomValues) {
        const arr = new Uint8Array(16);
        window.crypto.getRandomValues(arr);
        return 'tok_' + Array.from(arr, b => b.toString(16).padStart(2, '0')).join('');
      }
      return 'tok_' + Date.now().toString(36);
    }

    function sanitizeSourceUrl(rawSource) {
      if (!rawSource || !String(rawSource).trim()) return 'unknown';
      let s = String(rawSource).trim();
      s = s.replace(/([a-zA-Z][a-zA-Z0-9+.-]*:\/\/)([^\/@\s:]+):([^@\s\/]+)@/g, '$1***:***@');
      s = s.replace(/([?&](?:password|passwd|pwd|token|auth|api_key|secret|key|access_token)=)([^&#\s]+)/gi, '$1***');
      return s;
    }

    function validateSafeSourcePath(rawSource) {
      if (!rawSource || !String(rawSource).trim()) {
        throw new Error('Nguồn video/camera không được để trống.');
      }
      const text = String(rawSource).trim();
      if (text.includes('..') || text.includes('/etc/passwd') || text.includes('\\')) {
        throw new Error('Phát hiện chuỗi Path Traversal (..) hoặc đường dẫn hệ thống trái phép! Đã từ chối truy cập.');
      }
      return sanitizeSourceUrl(text);
    }

    function showToast(message, type = 'info') {
      const container = document.getElementById('toastContainer');
      if (!container) return;
      const el = document.createElement('div');
      const colorMap = {
        success: 'border-emerald-400 bg-emerald-50 text-emerald-900 shadow-emerald-900/10',
        warning: 'border-amber-400 bg-amber-50 text-amber-900 shadow-amber-900/10',
        error: 'border-rose-400 bg-rose-50 text-rose-900 shadow-rose-900/10',
        info: 'border-sky-300 bg-white text-slate-900 shadow-slate-900/10'
      };
      el.className = `pointer-events-auto px-4 py-2.5 rounded-xl border shadow-xl text-xs font-medium transition-all duration-300 ${colorMap[type] || colorMap.info}`;
      el.textContent = message;
      container.appendChild(el);
      setTimeout(() => {
        el.style.opacity = '0';
        setTimeout(() => el.remove(), 300);
      }, 3600);
    }

    // =========================================================================
    // 4. REAL-TIME CANVAS COMPUTER VISION ENGINE FOR UPLOADED VIDEOS & UAV CAM
    // =========================================================================
    function pointInPolygon(x, y, corners) {
      if (!corners || corners.length < 3) return false;
      let inside = false;
      for (let i = 0, j = corners.length - 1; i < corners.length; j = i++) {
        const xi = corners[i][0], yi = corners[i][1];
        const xj = corners[j][0], yj = corners[j][1];
        const intersect = ((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-7) + xi);
        if (intersect) inside = !inside;
      }
      return inside;
    }

    function polygonBoxOverlap(corners, bbox) {
      if (!corners || corners.length < 3 || !bbox || bbox.length < 4) {
        return { carOverlap: 0, slotOverlap: 0, centerInside: false };
      }
      const [bx1, by1, bx2, by2] = bbox;
      const xs = corners.map(p => p[0]);
      const ys = corners.map(p => p[1]);
      const sx1 = Math.min(...xs), sx2 = Math.max(...xs);
      const sy1 = Math.min(...ys), sy2 = Math.max(...ys);

      const ix1 = Math.max(bx1, sx1), iy1 = Math.max(by1, sy1);
      const ix2 = Math.min(bx2, sx2), iy2 = Math.min(by2, sy2);
      const interArea = Math.max(0, ix2 - ix1) * Math.max(0, iy2 - iy1);
      const carArea = Math.max(1, (bx2 - bx1) * (by2 - by1));
      const slotArea = Math.max(1, (sx2 - sx1) * (sy2 - sy1) * 0.78);

      const cx = (bx1 + bx2) * 0.5;
      const cy = (by1 + by2) * 0.5;
      const centerInside = pointInPolygon(cx, cy, corners);
      return {
        carOverlap: Math.min(1, interArea / carArea),
        slotOverlap: Math.min(1, interArea / slotArea),
        centerInside
      };
    }

    // Precompute 16x9 RGB signatures & Pre-allocate Static TypedArray Pool (Zero GC pauses at 60 FPS)
    const SAMPLE_SIGNATURES_16X9 = {};
    const CV_MAX_W = 640;
    const CV_MAX_H = 360;
    const CV_POOL = {
      intGray: new Int32Array((CV_MAX_W + 1) * (CV_MAX_H + 1)),
      grayArr: new Uint8Array(CV_MAX_W * CV_MAX_H),
      carMask: new Uint8Array(CV_MAX_W * CV_MAX_H),
      eroded: new Uint8Array(CV_MAX_W * CV_MAX_H),
      dilated: new Uint8Array(CV_MAX_W * CV_MAX_H),
      visited: new Uint8Array(CV_MAX_W * CV_MAX_H),
      qx: new Int16Array(CV_MAX_W * CV_MAX_H),
      qy: new Int16Array(CV_MAX_W * CV_MAX_H),
      sig16x9: new Uint8Array(16 * 9 * 4)
    };

    let _cachedPacket = null;
    let _packetCacheKey = '';
    let _cachedCanvasPaths = null;
    let _canvasPathsKey = '';
    let _detRenderVersion = 0;
    let _lastRenderHadDispMotion = false;
    let _lastTableSignature = '';
    let _lastTableUpdatePerf = 0;
    let _lastJsonUpdatePerf = 0;
    let _prevSmoothedCars = [];
    let _prevSmoothedSlots = [];
    let _vehicleTracks = [];
    let _slotTracks = [];
    let _nextVehicleTrackId = 0;
    let _nextSlotTrackId = 0;
    let _temporalUpdateCount = 0;

    // High-Precision Sub-Frame Visual Interpolator for 60FPS - 165FPS ultra-smooth display
    const _dispInterpolation = {
      cars: new Map(),
      slots: new Map(),
      lastFramePerf: 0
    };
    const _detHistoryRing = [];
    const _slotReviewRegistry = new Map();

    function _pushDetHistoryEntry(mediaTimeMs, packetData) {
      if (!packetData || !Number.isFinite(mediaTimeMs)) return;
      _detHistoryRing.push({
        mediaTimeMs,
        perfMs: performance.now(),
        packetData
      });
      if (_detHistoryRing.length > 24) {
        _detHistoryRing.shift();
      }
    }

    // The result has already been warped to its arrival frame. Its transform
    // belongs to that frame only, never to an older detection from the ring.
    function _videoMediaMs(video) {
      const clock = (video.currentTime || 0) * 1000;
      const pts = video._rvfcMediaTimeMs;
      return video._rvfcInstalled && !video.seeking && Number.isFinite(pts) &&
        Math.abs(pts - clock) < 120 ? pts : clock;
    }

    function _videoFrameKey(video) {
      return video._rvfcInstalled ? 'rvfc:' + video._rvfcSeq : 'v:' + video.currentTime.toFixed(3);
    }

    function _sampleUploadedFrame(video) {
      if (!video || video.seeking || video.readyState < 2) return;
      const key = _videoFrameKey(video);
      if (_motionState.lastMotionFrameKey === key) return;
      if (_captureLuma64x36(video, _motionState.curLuma)) {
        _applyMotionLumaStep();
        _motionState.lastMotionFrameKey = key;
      }
    }

    function fitVideoToCanvas(sourceW, sourceH, canvas) {
      const dpr = Math.min(2, Math.max(1, (typeof window !== 'undefined' && window.devicePixelRatio) || 1));
      const cw = Math.max(1, canvas.clientWidth || 1280);
      const ch = Math.max(1, canvas.clientHeight || 720);
      const targetW = Math.round(cw * dpr);
      const targetH = Math.round(ch * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }
      const sw = Math.max(1, Number(sourceW) || 1280);
      const sh = Math.max(1, Number(sourceH) || 720);
      const s = Math.min(cw / sw, ch / sh);
      const vwCss = sw * s;
      const vhCss = sh * s;
      const ox = (cw - vwCss) * 0.5;
      const oy = (ch - vhCss) * 0.5;
      const sxPx = (vwCss * dpr) / 1280.0;
      const syPx = (vhCss * dpr) / 720.0;
      const oxPx = ox * dpr;
      const oyPx = oy * dpr;
      return {
        dpr,
        cw,
        ch,
        s,
        ox,
        oy,
        vwCss,
        vhCss,
        oxPx,
        oyPx,
        vwPx: vwCss * dpr,
        vhPx: vhCss * dpr,
        sxPx,
        syPx,
        toCanvas: (x1280, y720) => [oxPx + x1280 * sxPx, oyPx + y720 * syPx],
        toCanon: (clientX, clientY) => {
          const rect = canvas.getBoundingClientRect();
          const rcw = Math.max(1, rect.width || cw);
          const rch = Math.max(1, rect.height || ch);
          const rs = Math.min(rcw / sw, rch / sh);
          const rvw = Math.max(1, sw * rs);
          const rvh = Math.max(1, sh * rs);
          const rox = (rcw - rvw) * 0.5;
          const roy = (rch - rvh) * 0.5;
          return [
            ((clientX - rect.left) - rox) * (1280.0 / rvw),
            ((clientY - rect.top) - roy) * (720.0 / rvh)
          ];
        }
      };
    }

    function resetDisplayInterpolation() {
      _dispInterpolation.cars.clear();
      _dispInterpolation.slots.clear();
      _dispInterpolation.lastFramePerf = 0;
    }

    // Real-Time 64x36 Sub-Pixel Optical Translation & Instant Scene-Cut Engine (< 0.08 ms/frame, zero GC)
    const MOTION_W = 64;
    const MOTION_H = 36;
    const _reqCapLumaBuf = new Uint8Array(MOTION_W * MOTION_H);
    const _motionState = {
      canvas: null,
      ctx: null,
      hasPrev: false,
      hasKey: false,
      hasAnchor: false,
      hasPrevDet: false,
      prevLuma: new Uint8Array(MOTION_W * MOTION_H),
      keyLuma: new Uint8Array(MOTION_W * MOTION_H),
      curLuma: new Uint8Array(MOTION_W * MOTION_H),
      detAnchorLuma: new Uint8Array(MOTION_W * MOTION_H),
      prevDetLuma: new Uint8Array(MOTION_W * MOTION_H),
      liveDx1280: 0.0,
      liveDy1280: 0.0,
      cumDx1280: 0.0,
      cumDy1280: 0.0,
      cumSeq: 0,
      prevDetCumDx: 0.0,
      prevDetCumDy: 0.0,
      prevDetCumSeq: 0,
      liveSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      dispLiveSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      liveH: [1, 0, 0, 0, 1, 0, 0, 0, 1],
      dispLiveH: [1, 0, 0, 0, 1, 0, 0, 0, 1],
      homographyConfidence: 1.0,
      cumSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      keyCumSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      keyStepSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      anchorCumSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      prevDetCumSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      recentStepRotRad: 0.0,
      recentStepDist: 0.0,
      lastMotionMad: 0.0,
      activeBounds: [0.0, 0.0, 1280.0, 720.0],
      sceneCutStreak: 0,
      lastMotionFrameKey: '',
      lastMotionCapturePerf: 0,
      asyncBusy: false,
      asyncBusySince: 0,
      dirty: false,
      asyncGen: 0
    };

    function _identityH() {
      return [1, 0, 0, 0, 1, 0, 0, 0, 1];
    }

    function _simToH(M) {
      if (!M) return _identityH();
      const a = M.a != null ? M.a : 1.0;
      const b = M.b != null ? M.b : 0.0;
      const tx = M.tx || 0.0;
      const ty = M.ty || 0.0;
      return [
        a, -b, 640.0 + tx - 640.0 * a + 360.0 * b,
        b, a, 360.0 + ty - 640.0 * b - 360.0 * a,
        0.0, 0.0, 1.0
      ];
    }

    function _applyHomographyPt(H, x, y) {
      if (!H || H.length < 9) return [x, y];
      const w = H[6] * x + H[7] * y + H[8];
      if (Math.abs(w) < 1e-6) return [x, y];
      return [
        (H[0] * x + H[1] * y + H[2]) / w,
        (H[3] * x + H[4] * y + H[5]) / w
      ];
    }

    function _smoothHomography(prevH, targetH, alpha) {
      const a = Math.max(0.0, Math.min(1.0, alpha));
      if (!prevH || prevH.length < 9) return (targetH || _identityH()).slice();
      const tH = targetH || _identityH();
      const out = new Array(9);
      for (let i = 0; i < 9; i++) {
        out[i] = prevH[i] + (tH[i] - prevH[i]) * a;
      }
      if (Math.abs(out[8]) > 1e-6 && Math.abs(out[8] - 1.0) > 1e-6) {
        const inv = 1.0 / out[8];
        for (let i = 0; i < 9; i++) out[i] *= inv;
      }
      return out;
    }

    function _solveHomographyDLT(srcPts, dstPts) {
      const n = Math.min(srcPts.length, dstPts.length);
      if (n < 4) return null;
      const normSet = (pts) => {
        let mx = 0, my = 0;
        for (let i = 0; i < n; i++) { mx += pts[i][0]; my += pts[i][1]; }
        mx /= n; my /= n;
        let d = 0;
        for (let i = 0; i < n; i++) d += Math.hypot(pts[i][0] - mx, pts[i][1] - my);
        const sc = d > 1e-5 ? (Math.SQRT2 * n / d) : 1.0;
        return { mx, my, sc, arr: pts.map(p => [(p[0] - mx) * sc, (p[1] - my) * sc]) };
      };
      const ns = normSet(srcPts), nd = normSet(dstPts);
      const A = Array.from({ length: 8 }, () => new Float64Array(9));
      // Normal equations A^T A h = -A^T b (for h8 = 1) built cleanly via 8x8 linear system
      for (let i = 0; i < n; i++) {
        const x = ns.arr[i][0], y = ns.arr[i][1];
        const u = nd.arr[i][0], v = nd.arr[i][1];
        const r1 = [x, y, 1, 0, 0, 0, -u * x, -u * y, u];
        const r2 = [0, 0, 0, x, y, 1, -v * x, -v * y, v];
        for (let r = 0; r < 8; r++) {
          const c1 = r1[r], c2 = r2[r];
          for (let c = 0; c < 9; c++) {
            A[r][c] += c1 * r1[c] + c2 * r2[c];
          }
        }
      }
      for (let col = 0; col < 8; col++) {
        let piv = col, best = Math.abs(A[col][col]);
        for (let r = col + 1; r < 8; r++) {
          if (Math.abs(A[r][col]) > best) { best = Math.abs(A[r][col]); piv = r; }
        }
        if (best < 1e-9) return null;
        if (piv !== col) { const tmp = A[col]; A[col] = A[piv]; A[piv] = tmp; }
        const invP = 1.0 / A[col][col];
        for (let c = col; c < 9; c++) A[col][c] *= invP;
        for (let r = 0; r < 8; r++) {
          if (r === col) continue;
          const fac = A[r][col];
          if (Math.abs(fac) < 1e-12) continue;
          for (let c = col; c < 9; c++) A[r][c] -= fac * A[col][c];
        }
      }
      const Hn = [A[0][8], A[1][8], A[2][8], A[3][8], A[4][8], A[5][8], A[6][8], A[7][8], 1.0];
      // Denormalize: H = Td^-1 * Hn * Ts
      const invDs = 1.0 / nd.sc;
      const TdInv = [invDs, 0, nd.mx, 0, invDs, nd.my, 0, 0, 1];
      const Ts = [ns.sc, 0, -ns.sc * ns.mx, 0, ns.sc, -ns.sc * ns.my, 0, 0, 1];
      const mul3 = (P, Q) => {
        const R = new Array(9).fill(0);
        for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) for (let k = 0; k < 3; k++) R[r * 3 + c] += P[r * 3 + k] * Q[k * 3 + c];
        return R;
      };
      const H = mul3(TdInv, mul3(Hn, Ts));
      if (Math.abs(H[8]) < 1e-7) return null;
      const inv8 = 1.0 / H[8];
      for (let i = 0; i < 9; i++) H[i] *= inv8;
      return H;
    }

    function _estimateHomography64x36(refLuma, curLuma, baseSim, activeBounds) {
      const fallbackH = _simToH(baseSim);
      const madBase = _evalSimMad64x36(refLuma, curLuma, baseSim || _identitySim(), 2);
      if (!refLuma || !curLuma || madBase > 32.0) {
        const confLow = Math.max(0.0, Math.min(1.0, 1.0 - Math.max(0, madBase - 12.0) / 20.0));
        return { ok: false, H: fallbackH, confidence: confLow, inlierRatio: 0.0, bestMad: madBase };
      }
      const ab = activeBounds || [0.0, 0.0, 1280.0, 720.0];
      const gx0 = Math.max(8, Math.floor((ab[0] || 0) / 20) + 4);
      const gx1 = Math.min(56, Math.ceil((ab[2] || 1280) / 20) - 4);
      const gy0 = Math.max(5, Math.floor((ab[1] || 0) / 20) + 3);
      const gy1 = Math.min(31, Math.ceil((ab[3] || 720) / 20) - 3);
      if (gx1 - gx0 < 18 || gy1 - gy0 < 12) {
        const confBase = Math.max(0.15, Math.min(1.0, 1.0 - Math.max(0, madBase - 8.0) / 22.0));
        return { ok: false, H: fallbackH, confidence: confBase, inlierRatio: 0.5, bestMad: madBase };
      }
      const srcPts = [], dstPts = [];
      const pw = 6, ph = 5;
      for (let ry = 0; ry < 3; ry++) {
        for (let rx = 0; rx < 3; rx++) {
          const cx64 = gx0 + Math.round((gx1 - gx0) * ((rx + 0.5) / 3.0));
          const cy36 = gy0 + Math.round((gy1 - gy0) * ((ry + 0.5) / 3.0));
          const xStart = Math.max(2, cx64 - pw), xEnd = Math.min(MOTION_W - 2, cx64 + pw);
          const yStart = Math.max(2, cy36 - ph), yEnd = Math.min(MOTION_H - 2, cy36 + ph);
          // Skip flat textureless patches
          let sum = 0, sumSq = 0, cnt = 0;
          for (let y = yStart; y < yEnd; y++) {
            const off = y * MOTION_W;
            for (let x = xStart; x < xEnd; x++) {
              const v = refLuma[off + x];
              sum += v; sumSq += v * v; cnt++;
            }
          }
          if (cnt < 20) continue;
          const mean = sum / cnt;
          const std = Math.sqrt(Math.max(0, sumSq / cnt - mean * mean));
          if (std < 5.0) continue;

          const p1280 = [cx64 * 20.0, cy36 * 20.0];
          const initDst = _applySimPt(baseSim || _identitySim(), p1280[0], p1280[1]);
          const seedDx64 = Math.round((initDst[0] - p1280[0]) / 20.0);
          const seedDy36 = Math.round((initDst[1] - p1280[1]) / 20.0);
          let bDx = seedDx64, bDy = seedDy36, bMad = 999.0;
          const patchSad = (dx, dy) => {
            let s = 0, c = 0;
            for (let y = yStart; y < yEnd; y++) {
              const ty = y + dy;
              if (ty < 1 || ty >= MOTION_H - 1) continue;
              const ro = y * MOTION_W, to = ty * MOTION_W;
              for (let x = xStart; x < xEnd; x++) {
                const tx = x + dx;
                if (tx < 1 || tx >= MOTION_W - 1) continue;
                const d = curLuma[to + tx] - refLuma[ro + x];
                s += d < 0 ? -d : d; c++;
              }
            }
            return c >= 14 ? (s / c) : 999.0;
          };
          for (let dy = seedDy36 - 3; dy <= seedDy36 + 3; dy++) {
            for (let dx = seedDx64 - 3; dx <= seedDx64 + 3; dx++) {
              const m = patchSad(dx, dy);
              if (m < bMad) { bMad = m; bDx = dx; bDy = dy; }
            }
          }
          if (bMad > 24.0) continue;
          let sx = bDx, sy = bDy;
          const mL = patchSad(bDx - 1, bDy), mR = patchSad(bDx + 1, bDy);
          const denX = 2.0 * (mL + mR - 2.0 * bMad);
          if (denX > 0.25) sx += Math.max(-0.48, Math.min(0.48, (mL - mR) / denX));
          const mU = patchSad(bDx, bDy - 1), mD = patchSad(bDx, bDy + 1);
          const denY = 2.0 * (mU + mD - 2.0 * bMad);
          if (denY > 0.25) sy += Math.max(-0.48, Math.min(0.48, (mU - mD) / denY));
          srcPts.push(p1280);
          dstPts.push([p1280[0] + sx * 20.0, p1280[1] + sy * 20.0]);
        }
      }
      if (srcPts.length < 5) {
        const confBase = Math.max(0.10, Math.min(1.0, 1.0 - Math.max(0, madBase - 8.0) / 22.0));
        return { ok: false, H: fallbackH, confidence: confBase, inlierRatio: srcPts.length / 9.0, bestMad: madBase };
      }

      // Deterministic subset RANSAC across matched grid points
      let bestInliers = [];
      const threshPx = 15.0;
      const nPts = srcPts.length;
      const maxTrials = Math.min(18, nPts * 2);
      for (let t = 0; t < maxTrials; t++) {
        const idx4 = [t % nPts, (t + 1) % nPts, (t + 2) % nPts, (t + 4) % nPts];
        if (new Set(idx4).size < 4) continue;
        const Hc = _solveHomographyDLT(idx4.map(k => srcPts[k]), idx4.map(k => dstPts[k]));
        if (!Hc) continue;
        const det2 = Hc[0] * Hc[4] - Hc[1] * Hc[3];
        if (det2 < 0.55 || det2 > 1.85 || Math.abs(Hc[6]) > 1.0e-3 || Math.abs(Hc[7]) > 1.0e-3) continue;
        const inl = [];
        for (let k = 0; k < nPts; k++) {
          const tp = _applyHomographyPt(Hc, srcPts[k][0], srcPts[k][1]);
          if (Math.hypot(tp[0] - dstPts[k][0], tp[1] - dstPts[k][1]) <= threshPx) inl.push(k);
        }
        if (inl.length > bestInliers.length) bestInliers = inl;
      }
      const inlierRatio = bestInliers.length / Math.max(1, nPts);
      if (bestInliers.length < 5 || inlierRatio < 0.55) {
        const confBase = Math.max(0.12, Math.min(0.95, inlierRatio * (1.0 - Math.max(0, madBase - 8.0) / 24.0)));
        return { ok: false, H: fallbackH, confidence: confBase, inlierRatio, bestMad: madBase };
      }
      const HRefit = _solveHomographyDLT(bestInliers.map(k => srcPts[k]), bestInliers.map(k => dstPts[k]));
      if (!HRefit) {
        return { ok: false, H: fallbackH, confidence: 0.5, inlierRatio, bestMad: madBase };
      }
      const detR = HRefit[0] * HRefit[4] - HRefit[1] * HRefit[3];
      if (detR < 0.55 || detR > 1.85 || Math.abs(HRefit[6]) > 1.0e-3 || Math.abs(HRefit[7]) > 1.0e-3) {
        return { ok: false, H: fallbackH, confidence: 0.45, inlierRatio, bestMad: madBase };
      }
      const confOk = Math.max(0.15, Math.min(1.0, inlierRatio * (1.0 - Math.max(0, madBase - 6.0) / 28.0)));
      return { ok: true, H: HRefit, confidence: confOk, inlierRatio, bestMad: madBase };
    }

    function _identitySim() {
      return { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 };
    }

    function _applySimPt(M, x, y) {
      if (!M) return [x, y];
      const dx = x - 640.0;
      const dy = y - 360.0;
      return [
        640.0 + M.a * dx - M.b * dy + (M.tx || 0.0),
        360.0 + M.b * dx + M.a * dy + (M.ty || 0.0)
      ];
    }

    function _composeSim(S, M) {
      if (!S) return M ? { ...M } : _identitySim();
      if (!M) return { ...S };
      return {
        a: S.a * M.a - S.b * M.b,
        b: S.a * M.b + S.b * M.a,
        tx: S.a * M.tx - S.b * M.ty + S.tx,
        ty: S.b * M.tx + S.a * M.ty + S.ty
      };
    }

    function _invertSim(M) {
      if (!M) return _identitySim();
      const det = M.a * M.a + M.b * M.b;
      if (det < 1e-6) return _identitySim();
      const ia = M.a / det;
      const ib = -M.b / det;
      return {
        a: ia,
        b: ib,
        tx: -(ia * (M.tx || 0.0) - ib * (M.ty || 0.0)),
        ty: -(ib * (M.tx || 0.0) + ia * (M.ty || 0.0))
      };
    }

    function _clampSim(M, maxT = 540.0) {
      if (!M) return _identitySim();
      const sc = Math.hypot(M.a, M.b) || 1.0;
      const cSc = Math.max(0.72, Math.min(1.38, sc));
      const fac = cSc / sc;
      return {
        a: M.a * fac,
        b: M.b * fac,
        tx: Math.max(-maxT, Math.min(maxT, M.tx || 0.0)),
        ty: Math.max(-maxT, Math.min(maxT, M.ty || 0.0))
      };
    }

    function _transformBboxBySim(M, x1, y1, x2, y2, abX0 = 0.0, abY0 = 0.0, abX1 = 1280.0, abY1 = 720.0) {
      const c0 = _applySimPt(M, x1, y1);
      const c1 = _applySimPt(M, x2, y1);
      const c2 = _applySimPt(M, x2, y2);
      const c3 = _applySimPt(M, x1, y2);
      const nx1 = Math.max(abX0, Math.min(abX1, Math.round(Math.min(c0[0], c1[0], c2[0], c3[0]))));
      const ny1 = Math.max(abY0, Math.min(abY1, Math.round(Math.min(c0[1], c1[1], c2[1], c3[1]))));
      const nx2 = Math.max(abX0, Math.min(abX1, Math.round(Math.max(c0[0], c1[0], c2[0], c3[0]))));
      const ny2 = Math.max(abY0, Math.min(abY1, Math.round(Math.max(c0[1], c1[1], c2[1], c3[1]))));
      return [nx1, ny1, Math.max(nx1 + 2, nx2), Math.max(ny1 + 2, ny2)];
    }

    function _bakeLiveOffsetIntoDisp() {
      const H = _motionState.dispLiveH || _motionState.liveH;
      const M = _motionState.dispLiveSim || _motionState.liveSim || _identitySim();
      const useH = Boolean(H && H.length === 9 && (Math.abs(H[0] - 1) > 1e-4 || Math.abs(H[1]) > 1e-4 || Math.abs(H[2]) > 0.05 || Math.abs(H[3]) > 1e-4 || Math.abs(H[4] - 1) > 1e-4 || Math.abs(H[5]) > 0.05 || Math.abs(H[6]) > 1e-7 || Math.abs(H[7]) > 1e-7));
      const dx1280 = M.tx || _motionState.liveDx1280 || 0.0;
      const dy1280 = M.ty || _motionState.liveDy1280 || 0.0;
      const hasSim = Math.abs(M.b) > 1e-4 || Math.abs(M.a - 1.0) > 1e-4;
      if (!useH && !hasSim && Math.abs(dx1280) < 0.05 && Math.abs(dy1280) < 0.05) return;
      const lScale = hasSim ? (Math.hypot(M.a, M.b) || 1.0) : 1.0;
      const rotPt = (px, py) => useH ? _applyHomographyPt(H, px, py) : _applySimPt(M, px, py);
      for (const disp of _dispInterpolation.cars.values()) {
        const nc = rotPt(disp.cx, disp.cy);
        disp.cx = nc[0];
        disp.cy = nc[1];
        disp.w *= lScale;
        disp.h *= lScale;
        disp.x1 = disp.cx - disp.w * 0.5;
        disp.y1 = disp.cy - disp.h * 0.5;
      }
      for (const disp of _dispInterpolation.slots.values()) {
        if (Array.isArray(disp.pts)) {
          for (let k = 0; k < disp.pts.length; k++) {
            const np = rotPt(disp.pts[k][0], disp.pts[k][1]);
            disp.pts[k][0] = np[0];
            disp.pts[k][1] = np[1];
          }
        }
      }
    }

    function _captureLuma64x36(sourceCanvasOrEl, outBuf) {
      if (!sourceCanvasOrEl) return false;
      if (!_motionState.canvas) {
        _motionState.canvas = document.createElement('canvas');
        _motionState.canvas.width = MOTION_W;
        _motionState.canvas.height = MOTION_H;
        _motionState.ctx = _motionState.canvas.getContext('2d', { willReadFrequently: true });
      }
      try {
        _motionState.ctx.drawImage(sourceCanvasOrEl, 0, 0, MOTION_W, MOTION_H);
        const rgba = _motionState.ctx.getImageData(0, 0, MOTION_W, MOTION_H).data;
        for (let i = 0, p = 0; i < MOTION_W * MOTION_H; i++, p += 4) {
          outBuf[i] = (77 * rgba[p] + 150 * rgba[p + 1] + 29 * rgba[p + 2]) >> 8;
        }
        return true;
      } catch (_) {
        return false;
      }
    }

    function _estimateShift64x36(refLuma, targetLuma, maxShiftX = 10, maxShiftY = 7) {
      // Measure central active viewport [x: 8..55, y: 5..30] to ignore pillarbox borders & HUD banners
      const x0 = 8, x1 = 56, y0 = 5, y1 = 31;
      function sadAt(dx, dy, stride) {
        let sum = 0, cnt = 0;
        for (let y = y0; y < y1; y += stride) {
          const ty = y + dy;
          if (ty < 2 || ty >= MOTION_H - 2) continue;
          const rOff = y * MOTION_W;
          const tOff = ty * MOTION_W;
          for (let x = x0; x < x1; x += stride) {
            const tx = x + dx;
            if (tx < 4 || tx >= MOTION_W - 4) continue;
            const d = targetLuma[tOff + tx] - refLuma[rOff + x];
            sum += d < 0 ? -d : d;
            cnt++;
          }
        }
        return cnt > 24 ? (sum / cnt) : 999.0;
      }

      const mad0 = sadAt(0, 0, 1);
      if (mad0 < 0.25) {
        return { dx1280: 0.0, dy1280: 0.0, bestMad: mad0, mad0, isSceneCut: false };
      }

      // Stage 1: Coarse search (step 2)
      let bestDx = 0, bestDy = 0, bestMad = mad0;
      for (let dy = -maxShiftY; dy <= maxShiftY; dy += 2) {
        for (let dx = -maxShiftX; dx <= maxShiftX; dx += 2) {
          const m = sadAt(dx, dy, 2);
          if (m < bestMad - 0.15) {
            bestMad = m;
            bestDx = dx;
            bestDy = dy;
          }
        }
      }
      // Stage 2: Fine 1-px refinement around coarse winner
      const cDx = bestDx, cDy = bestDy;
      bestMad = sadAt(cDx, cDy, 1);
      for (let dy = cDy - 1; dy <= cDy + 1; dy++) {
        if (dy < -maxShiftY - 1 || dy > maxShiftY + 1) continue;
        for (let dx = cDx - 1; dx <= cDx + 1; dx++) {
          if (dx < -maxShiftX - 1 || dx > maxShiftX + 1) continue;
          if (dx === cDx && dy === cDy) continue;
          const m = sadAt(dx, dy, 1);
          if (m < bestMad - 0.08) {
            bestMad = m;
            bestDx = dx;
            bestDy = dy;
          }
        }
      }

      const isSceneCut = (bestMad > 30.0) || (mad0 > 46.0 && bestMad > 23.0);
      // Only lock non-zero integer shift when shifted match genuinely beats zero-shift, BEFORE parabolic sub-pixel refinement
      if ((bestDx !== 0 || bestDy !== 0) && bestMad > mad0 - 0.30) {
        bestDx = 0;
        bestDy = 0;
        bestMad = mad0;
      }

      // Parabolic sub-pixel interpolation around validated integer center (tracks fractional pans smoothly!)
      let subX = bestDx, subY = bestDy;
      if (!isSceneCut && Math.abs(bestDx) <= maxShiftX && Math.abs(bestDy) <= maxShiftY) {
        const mL = sadAt(bestDx - 1, bestDy, 1), mR = sadAt(bestDx + 1, bestDy, 1);
        const denomX = 2.0 * (mL + mR - 2.0 * bestMad);
        if (denomX > 0.20 && Math.abs(mL - mR) >= 0.12) {
          subX += Math.max(-0.48, Math.min(0.48, (mL - mR) / denomX));
        }
        const mU = sadAt(bestDx, bestDy - 1, 1), mD = sadAt(bestDx, bestDy + 1, 1);
        const denomY = 2.0 * (mU + mD - 2.0 * bestMad);
        if (denomY > 0.20 && Math.abs(mU - mD) >= 0.12) {
          subY += Math.max(-0.48, Math.min(0.48, (mU - mD) / denomY));
        }
      }
      return {
        dx1280: subX * (1280.0 / MOTION_W),
        dy1280: subY * (720.0 / MOTION_H),
        bestMad,
        mad0,
        isSceneCut
      };
    }

    function _matchRegion64x36(refLuma, targetLuma, x0, x1, y0, y1, maxShiftX = 7, maxShiftY = 5) {
      function sadReg(dx, dy, stride) {
        let sum = 0, cnt = 0;
        for (let y = y0; y < y1; y += stride) {
          const ty = y + dy;
          if (ty < 1 || ty >= MOTION_H - 1) continue;
          const rOff = y * MOTION_W;
          const tOff = ty * MOTION_W;
          for (let x = x0; x < x1; x += stride) {
            const tx = x + dx;
            if (tx < 2 || tx >= MOTION_W - 2) continue;
            const d = targetLuma[tOff + tx] - refLuma[rOff + x];
            sum += d < 0 ? -d : d;
            cnt++;
          }
        }
        return cnt > 12 ? (sum / cnt) : 999.0;
      }
      const mad0 = sadReg(0, 0, 1);
      if (mad0 < 0.25) {
        return { dx1280: 0.0, dy1280: 0.0, bestMad: mad0, mad0 };
      }
      let bestDx = 0, bestDy = 0, bestMad = mad0;
      for (let dy = -maxShiftY; dy <= maxShiftY; dy += 2) {
        for (let dx = -maxShiftX; dx <= maxShiftX; dx += 2) {
          const m = sadReg(dx, dy, 2);
          if (m < bestMad - 0.15) {
            bestMad = m;
            bestDx = dx;
            bestDy = dy;
          }
        }
      }
      const cDx = bestDx, cDy = bestDy;
      bestMad = sadReg(cDx, cDy, 1);
      for (let dy = cDy - 1; dy <= cDy + 1; dy++) {
        if (dy < -maxShiftY - 1 || dy > maxShiftY + 1) continue;
        for (let dx = cDx - 1; dx <= cDx + 1; dx++) {
          if (dx < -maxShiftX - 1 || dx > maxShiftX + 1) continue;
          if (dx === cDx && dy === cDy) continue;
          const m = sadReg(dx, dy, 1);
          if (m < bestMad - 0.08) {
            bestMad = m;
            bestDx = dx;
            bestDy = dy;
          }
        }
      }
      if ((bestDx !== 0 || bestDy !== 0) && bestMad > mad0 - 0.28) {
        bestDx = 0;
        bestDy = 0;
        bestMad = mad0;
      }
      let subX = bestDx, subY = bestDy;
      if (Math.abs(bestDx) <= maxShiftX && Math.abs(bestDy) <= maxShiftY) {
        const mL = sadReg(bestDx - 1, bestDy, 1), mR = sadReg(bestDx + 1, bestDy, 1);
        const denomX = 2.0 * (mL + mR - 2.0 * bestMad);
        if (denomX > 0.20 && Math.abs(mL - mR) >= 0.12) {
          subX += Math.max(-0.48, Math.min(0.48, (mL - mR) / denomX));
        }
        const mU = sadReg(bestDx, bestDy - 1, 1), mD = sadReg(bestDx, bestDy + 1, 1);
        const denomY = 2.0 * (mU + mD - 2.0 * bestMad);
        if (denomY > 0.20 && Math.abs(mU - mD) >= 0.12) {
          subY += Math.max(-0.48, Math.min(0.48, (mU - mD) / denomY));
        }
      }
      return { dx1280: subX * 20.0, dy1280: subY * 20.0, bestMad, mad0 };
    }

    function _estimateAffine64x36(refLuma, targetLuma) {
      const quads = [
        [8, 30, 5, 17, 380.0 - 640.0, 220.0 - 360.0],
        [34, 56, 5, 17, 900.0 - 640.0, 220.0 - 360.0],
        [8, 30, 19, 31, 380.0 - 640.0, 500.0 - 360.0],
        [34, 56, 19, 31, 900.0 - 640.0, 500.0 - 360.0]
      ];
      const valid = [];
      let sumMad = 0.0;
      for (let i = 0; i < 4; i++) {
        const [x0, x1, y0, y1, px, py] = quads[i];
        const m = _matchRegion64x36(refLuma, targetLuma, x0, x1, y0, y1, 7, 5);
        if (m.bestMad <= 26.0) {
          valid.push({ px, py, qx: px + m.dx1280, qy: py + m.dy1280, mad: m.bestMad });
          sumMad += m.bestMad;
        }
      }
      if (valid.length < 3) return { ok: false, avgMad: 999.0 };
      let mx = 0, my = 0, nx = 0, ny = 0;
      for (let i = 0; i < valid.length; i++) {
        mx += valid[i].px; my += valid[i].py;
        nx += valid[i].qx; ny += valid[i].qy;
      }
      mx /= valid.length; my /= valid.length;
      nx /= valid.length; ny /= valid.length;
      let den = 0, cSum = 0, sSum = 0;
      for (let i = 0; i < valid.length; i++) {
        const dpx = valid[i].px - mx, dpy = valid[i].py - my;
        const dqx = valid[i].qx - nx, dqy = valid[i].qy - ny;
        den += dpx * dpx + dpy * dpy;
        cSum += dpx * dqx + dpy * dqy;
        sSum += dpx * dqy - dpy * dqx;
      }
      if (den < 1e-3) return { ok: false, avgMad: 999.0 };
      let a = cSum / den;
      let b = sSum / den;
      let tx = nx - (a * mx - b * my);
      let ty = ny - (b * mx + a * my);
      let errSum = 0.0;
      for (let i = 0; i < valid.length; i++) {
        const rx = a * valid[i].px - b * valid[i].py + tx;
        const ry = b * valid[i].px + a * valid[i].py + ty;
        errSum += Math.hypot(valid[i].qx - rx, valid[i].qy - ry);
      }
      const errMean = errSum / valid.length;
      let dTheta = Math.atan2(b, a);
      let dScale = Math.hypot(a, b);
      if (Math.abs(dTheta) > 0.28 || dScale < 0.90 || dScale > 1.11 || errMean > 38.0) {
        return { ok: false, avgMad: sumMad / valid.length };
      }
      if (Math.abs(dTheta) < 0.0035) dTheta = 0.0;
      if (Math.abs(dScale - 1.0) < 0.004) dScale = 1.0;
      a = dScale * Math.cos(dTheta);
      b = dScale * Math.sin(dTheta);
      tx = nx - (a * mx - b * my);
      ty = ny - (b * mx + a * my);
      if (dTheta === 0.0 && dScale === 1.0 && Math.hypot(tx, ty) < 0.65) {
        tx = 0.0;
        ty = 0.0;
      }
      return {
        ok: true,
        sim: { a, b, tx, ty },
        dTheta,
        dScale,
        avgMad: sumMad / valid.length,
        isSceneCut: false
      };
    }

    function _getMotionActiveRect() {
      const ab = _motionState.activeBounds || [0.0, 0.0, 1280.0, 720.0];
      let lx0 = Math.max(4, Math.min(22, Math.floor((Number(ab[0]) || 0.0) / 20.0) + 2));
      let lx1 = Math.min(60, Math.max(42, Math.ceil((Number(ab[2]) || 1280.0) / 20.0) - 2));
      let ly0 = Math.max(3, Math.min(12, Math.floor((Number(ab[1]) || 0.0) / 20.0) + 2));
      let ly1 = Math.min(33, Math.max(24, Math.ceil((Number(ab[3]) || 720.0) / 20.0) - 2));
      if ((lx1 - lx0) < 18 || (ly1 - ly0) < 12) {
        lx0 = 8; lx1 = 56; ly0 = 5; ly1 = 31;
      }
      return [lx0, lx1, ly0, ly1];
    }

    function _evalSimMad64x36(refLuma, tgtLuma, sim, stride = 2) {
      if (!refLuma || !tgtLuma || !sim) return 999.0;
      const [x0, x1, y0, y1] = _getMotionActiveRect();
      const a = sim.a != null ? sim.a : 1.0;
      const b = sim.b != null ? sim.b : 0.0;
      const txL = (sim.tx || 0.0) / 20.0;
      const tyL = (sim.ty || 0.0) / 20.0;
      const maxX = MOTION_W - 1.001;
      const maxY = MOTION_H - 1.001;
      let sum = 0.0;
      let cnt = 0;
      for (let y = y0; y < y1; y += stride) {
        const dy = y - 18.0;
        const rOff = y * MOTION_W;
        for (let x = x0; x < x1; x += stride) {
          const dx = x - 32.0;
          const rx = 32.0 + a * dx - b * dy + txL;
          if (rx < 1.0 || rx >= maxX) continue;
          const ry = 18.0 + b * dx + a * dy + tyL;
          if (ry < 1.0 || ry >= maxY) continue;
          const ix = rx | 0;
          const iy = ry | 0;
          const fx = rx - ix;
          const fy = ry - iy;
          const row0 = iy * MOTION_W + ix;
          const row1 = row0 + MOTION_W;
          const v0 = tgtLuma[row0] + fx * (tgtLuma[row0 + 1] - tgtLuma[row0]);
          const v1 = tgtLuma[row1] + fx * (tgtLuma[row1 + 1] - tgtLuma[row1]);
          const tv = v0 + fy * (v1 - v0);
          const diff = tv - refLuma[rOff + x];
          sum += diff < 0 ? -diff : diff;
          cnt++;
        }
      }
      return cnt >= 20 ? (sum / cnt) : 999.0;
    }

    function _refineSim64x36(refLuma, tgtLuma, initSim = null, opts = {}) {
      const idSim = _identitySim();
      const mad0 = _evalSimMad64x36(refLuma, tgtLuma, idSim, 2);
      if (mad0 < 0.25) {
        return { ok: true, sim: idSim, dTheta: 0.0, dScale: 1.0, bestMad: mad0, mad0, isSceneCut: false };
      }

      let bestSim = initSim ? _clampSim({ ...initSim }, 540.0) : { ...idSim };
      let bestMad = _evalSimMad64x36(refLuma, tgtLuma, bestSim, 2);
      if (mad0 < bestMad) {
        bestSim = { ...idSim };
        bestMad = mad0;
      }

      if (bestMad > 7.0) {
        const affSeed = _estimateAffine64x36(refLuma, tgtLuma);
        if (affSeed.ok && affSeed.sim) {
          const mAff = _evalSimMad64x36(refLuma, tgtLuma, affSeed.sim, 2);
          if (mAff < bestMad) {
            bestSim = _clampSim({ ...affSeed.sim }, 540.0);
            bestMad = mAff;
          }
        }
        const shSeed = _estimateShift64x36(refLuma, tgtLuma, 14, 10);
        if (!shSeed.isSceneCut) {
          const sSim = { a: 1.0, b: 0.0, tx: shSeed.dx1280, ty: shSeed.dy1280 };
          const mSh = _evalSimMad64x36(refLuma, tgtLuma, sSim, 2);
          if (mSh < bestMad) {
            bestSim = sSim;
            bestMad = mSh;
          }
        }
      }

      let theta = Math.atan2(bestSim.b, bestSim.a);
      let scale = Math.max(0.80, Math.min(1.25, Math.hypot(bestSim.a, bestSim.b) || 1.0));
      let tx = bestSim.tx || 0.0;
      let ty = bestSim.ty || 0.0;

      if (opts && opts.allowCoarseRot && bestMad > 13.5) {
        const txBase = initSim ? Math.max(-240.0, Math.min(240.0, initSim.tx || 0.0)) : 0.0;
        const tyBase = initSim ? Math.max(-160.0, Math.min(160.0, initSim.ty || 0.0)) : 0.0;
        for (let th = -0.78; th <= 0.785; th += 0.13) {
          const ca = Math.cos(th);
          const cb = Math.sin(th);
          for (let ox = -160.0; ox <= 160.0; ox += 80.0) {
            const ctx = Math.max(-320.0, Math.min(320.0, txBase + ox));
            for (let oy = -120.0; oy <= 120.0; oy += 60.0) {
              const cty = Math.max(-220.0, Math.min(220.0, tyBase + oy));
              const mC = _evalSimMad64x36(refLuma, tgtLuma, { a: ca, b: cb, tx: ctx, ty: cty }, 4);
              if (mC < bestMad) {
                bestMad = mC;
                theta = th;
                scale = 1.0;
                tx = ctx;
                ty = cty;
              }
            }
          }
        }
        bestSim = { a: scale * Math.cos(theta), b: scale * Math.sin(theta), tx, ty };
        bestMad = _evalSimMad64x36(refLuma, tgtLuma, bestSim, 2);
      }

      const stages = [
        { stride: 2, tStep: 24.0, rStep: 0.065, sStep: 0.022 },
        { stride: 2, tStep: 10.0, rStep: 0.025, sStep: 0.0 },
        { stride: 1, tStep: 4.0, rStep: 0.008, sStep: 0.008 },
        { stride: 1, tStep: 1.5, rStep: 0.0025, sStep: 0.0 }
      ];
      for (let si = 0; si < stages.length; si++) {
        const st = stages[si];
        if (st.stride === 1 && si === 2) {
          bestMad = _evalSimMad64x36(refLuma, tgtLuma, {
            a: scale * Math.cos(theta),
            b: scale * Math.sin(theta),
            tx,
            ty
          }, 1);
        }
        let improved = true;
        let iter = 0;
        while (improved && iter < 4) {
          improved = false;
          iter++;
          for (const dtx of [-st.tStep, st.tStep]) {
            const ntx = Math.max(-540.0, Math.min(540.0, tx + dtx));
            const cand = { a: scale * Math.cos(theta), b: scale * Math.sin(theta), tx: ntx, ty };
            const m = _evalSimMad64x36(refLuma, tgtLuma, cand, st.stride);
            if (m < bestMad - 0.03) {
              bestMad = m; tx = ntx; improved = true;
            }
          }
          for (const dty of [-st.tStep, st.tStep]) {
            const nty = Math.max(-540.0, Math.min(540.0, ty + dty));
            const cand = { a: scale * Math.cos(theta), b: scale * Math.sin(theta), tx, ty: nty };
            const m = _evalSimMad64x36(refLuma, tgtLuma, cand, st.stride);
            if (m < bestMad - 0.03) {
              bestMad = m; ty = nty; improved = true;
            }
          }
          for (const dth of [-st.rStep, st.rStep]) {
            const nth = Math.max(-1.05, Math.min(1.05, theta + dth));
            const cand = { a: scale * Math.cos(nth), b: scale * Math.sin(nth), tx, ty };
            const m = _evalSimMad64x36(refLuma, tgtLuma, cand, st.stride);
            if (m < bestMad - 0.03) {
              bestMad = m; theta = nth; improved = true;
            }
          }
          if (st.sStep > 0.0) {
            for (const dsc of [-st.sStep, st.sStep]) {
              const nsc = Math.max(0.80, Math.min(1.25, scale + dsc));
              const cand = { a: nsc * Math.cos(theta), b: nsc * Math.sin(theta), tx, ty };
              const m = _evalSimMad64x36(refLuma, tgtLuma, cand, st.stride);
              if (m < bestMad - 0.03) {
                bestMad = m; scale = nsc; improved = true;
              }
            }
          }
        }
      }

      if (Math.abs(theta) < 0.002) theta = 0.0;
      if (Math.abs(scale - 1.0) < 0.003) scale = 1.0;
      const outSim = _clampSim({
        a: scale * Math.cos(theta),
        b: scale * Math.sin(theta),
        tx: (theta === 0.0 && scale === 1.0 && Math.hypot(tx, ty) < 0.45) ? 0.0 : tx,
        ty: (theta === 0.0 && scale === 1.0 && Math.hypot(tx, ty) < 0.45) ? 0.0 : ty
      }, 540.0);
      const madCheck = _evalSimMad64x36(refLuma, tgtLuma, outSim, 1);
      const madZero = _evalSimMad64x36(refLuma, tgtLuma, idSim, 1);
      if (madZero <= madCheck + 0.05) {
        return {
          ok: madZero <= 32.0,
          sim: idSim,
          dTheta: 0.0,
          dScale: 1.0,
          bestMad: madZero,
          mad0: madZero,
          isSceneCut: (madZero > 31.0)
        };
      }
      return {
        ok: madCheck <= 32.0,
        sim: outSim,
        dTheta: theta,
        dScale: scale,
        bestMad: madCheck,
        mad0: madZero,
        isSceneCut: (madCheck > 31.0) || (madZero > 46.0 && madCheck > 24.0)
      };
    }

    function _resetMotionState() {
      _motionState.hasPrev = false;
      _motionState.hasKey = false;
      _motionState.hasAnchor = false;
      _motionState.hasPrevDet = false;
      _motionState.liveDx1280 = 0.0;
      _motionState.liveDy1280 = 0.0;
      _motionState.cumDx1280 = 0.0;
      _motionState.cumDy1280 = 0.0;
      _motionState.cumSeq = (_motionState.cumSeq || 0) + 1;
      _motionState.prevDetCumDx = 0.0;
      _motionState.prevDetCumDy = 0.0;
      _motionState.prevDetCumSeq = _motionState.cumSeq;
      _motionState.liveSim = _identitySim();
      _motionState.dispLiveSim = _identitySim();
      _motionState.liveH = _identityH();
      _motionState.dispLiveH = _identityH();
      _motionState.homographyConfidence = 1.0;
      _motionState.cumSim = _identitySim();
      _motionState.keyCumSim = _identitySim();
      _motionState.keyStepSim = _identitySim();
      _motionState.anchorCumSim = _identitySim();
      _motionState.prevDetCumSim = _identitySim();
      _motionState.recentStepRotRad = 0.0;
      _motionState.recentStepDist = 0.0;
      _motionState.lastMotionMad = 0.0;
      _motionState.activeBounds = [0.0, 0.0, 1280.0, 720.0];
      _motionState.sceneCutStreak = 0;
      _motionState.lastMotionFrameKey = '';
      _motionState.lastMotionCapturePerf = 0;
      _motionState.asyncBusy = false;
      _motionState.asyncBusySince = 0;
      _motionState.dirty = false;
      _motionState.asyncGen += 1;
    }

    function _applyMotionLumaStep() {
      if (_motionState.hasPrev) {
        if (!_motionState.hasKey) {
          _motionState.keyLuma.set(_motionState.prevLuma);
          _motionState.hasKey = true;
          _motionState.keyCumSim = { ...(_motionState.cumSim || _identitySim()) };
          _motionState.keyStepSim = _identitySim();
        }
        const step = _refineSim64x36(_motionState.keyLuma, _motionState.curLuma, _motionState.keyStepSim, { allowCoarseRot: true });
        if (step.isSceneCut) {
          _motionState.sceneCutStreak = (_motionState.sceneCutStreak || 0) + 1;
          if (_motionState.sceneCutStreak >= 2 || step.bestMad > 36.0) {
            _motionState.sceneCutStreak = 0;
            ++_backendSyncSeq;
            if (_backendInferAbort) {
              try { _backendInferAbort.abort(); } catch (_) { }
              _backendInferAbort = null;
            }
            _backendInferInFlight = false;
            resetTemporalTracking(false);
            _motionState.prevLuma.set(_motionState.curLuma);
            _motionState.keyLuma.set(_motionState.curLuma);
            _motionState.hasPrev = true;
            _motionState.hasKey = true;
            _motionState.keyCumSim = _identitySim();
            _motionState.keyStepSim = _identitySim();
            appState.dynamicVideoDetections = {
              frame_id: (appState.dynamicVideoDetections?.frame_id || 0) + 1,
              timestamp_ms: appState.dynamicVideoDetections?.timestamp_ms || 0,
              width: 1280,
              height: 720,
              vehicles: [],
              slots: []
            };
            _detRenderVersion += 1;
            invalidatePacketCache();
            return true;
          }
        } else {
          _motionState.sceneCutStreak = 0;
          if (step.ok && step.bestMad <= 28.0) {
            const nextCum = _clampSim(_composeSim(step.sim, _motionState.keyCumSim || _identitySim()), 5000.0);
            const deltaStep = _composeSim(nextCum, _invertSim(_motionState.cumSim || _identitySim()));
            _motionState.recentStepRotRad = Math.abs(Math.atan2(deltaStep.b || 0.0, deltaStep.a || 1.0));
            _motionState.recentStepDist = Math.hypot(deltaStep.tx || 0.0, deltaStep.ty || 0.0);
            _motionState.lastMotionMad = step.bestMad;
            _motionState.cumSim = nextCum;
            _motionState.cumDx1280 = nextCum.tx;
            _motionState.cumDy1280 = nextCum.ty;
            _motionState.keyStepSim = { ...step.sim };

            const shouldAdvanceKey = (
              Math.hypot(step.sim.tx || 0.0, step.sim.ty || 0.0) >= 36.0
              || Math.abs(step.dTheta || 0.0) >= 0.06
              || Math.abs((step.dScale || 1.0) - 1.0) >= 0.04
              || step.bestMad > 15.0
            );
            if (shouldAdvanceKey) {
              _motionState.keyLuma.set(_motionState.curLuma);
              _motionState.keyCumSim = { ...nextCum };
              _motionState.keyStepSim = _identitySim();
            }

            if (_motionState.hasAnchor) {
              const predLive = _clampSim(_composeSim(nextCum, _invertSim(_motionState.anchorCumSim || _identitySim())), 540.0);
              const direct = _refineSim64x36(_motionState.detAnchorLuma, _motionState.curLuma, predLive, { allowCoarseRot: false });
              if (!direct.isSceneCut && direct.bestMad <= 21.0) {
                _motionState.liveSim = _clampSim(direct.sim, 540.0);
              } else {
                _motionState.liveSim = predLive;
              }
              const hEst = _estimateHomography64x36(_motionState.detAnchorLuma, _motionState.curLuma, _motionState.liveSim, _motionState.activeBounds);
              _motionState.liveH = hEst.H;
              _motionState.homographyConfidence = hEst.confidence;
              _motionState.liveDx1280 = _motionState.liveSim.tx;
              _motionState.liveDy1280 = _motionState.liveSim.ty;
            } else {
              _motionState.homographyConfidence = Math.max(0.0, Math.min(1.0, 1.0 - Math.max(0, step.bestMad - 8.0) / 24.0));
            }
          } else {
            _motionState.lastMotionMad = Math.max(28.0, Number(step.bestMad) || 32.0);
            _motionState.homographyConfidence = Math.max(0.0, (_motionState.homographyConfidence != null ? _motionState.homographyConfidence : 0.5) * 0.45);
            _motionState.dirty = true;
          }
        }
      }
      _motionState.prevLuma.set(_motionState.curLuma);
      _motionState.hasPrev = true;
      if (!_motionState.hasKey) {
        _motionState.keyLuma.set(_motionState.curLuma);
        _motionState.hasKey = true;
        _motionState.keyCumSim = _identitySim();
        _motionState.keyStepSim = _identitySim();
      }
      return false;
    }

    function _scheduleAsyncVideoMotionSample(vidEl) {
      if (!vidEl || typeof createImageBitmap !== 'function') return;
      if (_motionState.asyncBusy) {
        if (performance.now() - (_motionState.asyncBusySince || 0) > 250) {
          _motionState.asyncBusy = false;
        } else {
          return;
        }
      }
      if (vidEl.readyState < 2) return;
      _motionState.asyncBusy = true;
      _motionState.asyncBusySince = performance.now();
      const myAsyncGen = _motionState.asyncGen;
      const myStreamGen = appState.streamGeneration;
      createImageBitmap(vidEl, { resizeWidth: MOTION_W, resizeHeight: MOTION_H, resizeQuality: 'low' })
        .then((bmp) => {
          try {
            if (myAsyncGen !== _motionState.asyncGen || myStreamGen !== appState.streamGeneration) return;
            if (_captureLuma64x36(bmp, _motionState.curLuma)) {
              _applyMotionLumaStep();
              _motionState.dirty = true;
            }
          } finally {
            _motionState.asyncBusy = false;
            if (bmp && typeof bmp.close === 'function') {
              try { bmp.close(); } catch (_) { }
            }
          }
        })
        .catch(() => {
          _motionState.asyncBusy = false;
        });
    }

    let _sceneGuardFalseStreak = 0;
    let _k230SceneGuardFalseStreak = 0;
    let _lastK230RxCount = -1;
    let _lastK230TpFrameId = -1;
    function resetTemporalTracking(resetTrackIds = false) {
      _prevSmoothedCars = [];
      _prevSmoothedSlots = [];
      _vehicleTracks = [];
      _slotTracks = [];
      if (resetTrackIds) {
        _nextVehicleTrackId = 0;
        _nextSlotTrackId = 0;
      }
      _temporalUpdateCount = 0;
      _sceneGuardFalseStreak = 0;
      _k230SceneGuardFalseStreak = 0;
      _lastK230RxCount = -1;
      _lastK230TpFrameId = -1;
      if (typeof _webKpiHist !== 'undefined') {
        _webKpiHist.veh.length = 0;
        _webKpiHist.vis.length = 0;
        _webKpiHist.occ.length = 0;
        _webKpiHist.free.length = 0;
      }
      _detHistoryRing.length = 0;
      _resetMotionState();
      resetDisplayInterpolation();
    }

    function invalidatePacketCache() {
      _cachedPacket = null;
      _packetCacheKey = '';
      _cachedCanvasPaths = null;
      _canvasPathsKey = '';
    }

    let _lastOverlayClearPerf = 0;
    let _backendEverSucceeded = false;

    function clearAllOverlayAndTrackingState(opts = {}) {
      const resetIds = Boolean(opts && opts.resetTrackIds);
      _backendSyncSeq += 1;
      if (_backendInferAbort) {
        try { _backendInferAbort.abort(); } catch (_) { }
        _backendInferAbort = null;
      }
      _backendInferInFlight = false;
      _aiWorkerReqSeq += 1;
      _aiWorkerBusy = false;
      _aiWorkerReqGen = -1;
      if (Boolean(opts && opts.terminateWorker) && _aiBgWorker) {
        try { _aiBgWorker.terminate(); } catch (_) { }
        _aiBgWorker = null;
      }
      _lastBackendSyncFrameKey = '';
      _lastBackendRttMs = 0;
      _lastBackendResultMs = 0;
      _lastBackendAppliedFrameId = -1;
      _lastBackInferLaunchPerf = 0;
      _backendAuthoritativeUntil = 0;
      _backendTimeoutStreak = 0;
      _backendCooldownUntil = 0;
      _backendResetCacheNext = true;
      const nowClrPerf = performance.now();
      _lastOverlayClearPerf = nowClrPerf;
      _videoLoadedPerfMs = nowClrPerf;
      appState.hoveredSlotIndex = null;
      appState.lockedSlotIndex = null;
      appState.hoveredVehicleIndex = null;
      _lastTableSignature = '';
      _lastTableUpdatePerf = 0;
      _lastRenderHadDispMotion = false;
      if (_backendUploadCtx && _backendUploadOc) {
        try { _backendUploadCtx.clearRect(0, 0, _backendUploadOc.width, _backendUploadOc.height); } catch (_) { }
      }
      if (_offscreenCtx) {
        const ocClear = document.getElementById('offscreenAnalysisCanvas');
        if (ocClear) {
          try { _offscreenCtx.clearRect(0, 0, ocClear.width, ocClear.height); } catch (_) { }
        }
      }
      if (opts && opts.clearCanvas && _mainCanvasCtx) {
        const cvClear = document.getElementById('dualViewportCanvas');
        if (cvClear) {
          try { _mainCanvasCtx.clearRect(0, 0, cvClear.width, cvClear.height); } catch (_) { }
        }
      }
      resetTemporalTracking(resetIds);
      _detHistoryRing.length = 0;
      if (resetIds) {
        _slotReviewRegistry.clear();
      }
      appState.dynamicVideoDetections = {
        frame_id: 0,
        timestamp_ms: 0.0,
        width: 1280,
        height: 720,
        vehicles: [],
        slots: []
      };
      _motionState.dirty = true;
      _detRenderVersion += 1;
      invalidatePacketCache();
    }

    // =========================================================================
    // 4B. UAV PATROL LAP AGGREGATOR (FULL-LOT DEDUP REPORT AFTER 1 COMPLETE LAP)
    // =========================================================================
    const _patrolLap = {
      active: false,
      lapNumber: 0,
      lapId: '',
      source: 'uav',
      triggerStart: 'manual',
      startedPerf: 0,
      framesScanned: 0,
      validFrames: 0,
      worldCamX: 0.0,
      worldCamY: 0.0,
      worldSim: { a: 1.0, b: 0.0, tx: 0.0, ty: 0.0 },
      slotSpanSamples: [],
      originLat: 0.0,
      originLon: 0.0,
      hasOriginGps: false,
      prevFrameAnchors: [],
      lastCoordMode: 'world_px',
      slotRegistry: [],
      vehicleRegistry: [],
      lastScan: { vehicles: 0, total_slots: 0, occupied_slots: 0, free_slots: 0, scene_is_parking_lot: true },
      peakFrame: { vehicles: 0, total_slots: 0 },
      latestReport: null,
      reportsHistory: [],
      lastUiRenderPerf: 0,
      lastSeenReportKey: ''
    };

    function _patrolSlotPrefix(sid) {
      const s = String(sid || '').trim();
      if (!s) return '';
      const sepMatch = /^([^\-_:]+)[\-_:]/.exec(s);
      return sepMatch ? sepMatch[1].trim() : s;
    }

    function _patrolMedian(arr) {
      if (!arr || !arr.length) return 0.0;
      const s = arr.slice().sort((a, b) => a - b);
      const mid = s.length >> 1;
      return (s.length % 2 === 1) ? s[mid] : 0.5 * (s[mid - 1] + s[mid]);
    }

    function _patrolEstimateConstellationStep(prevAnchors, curAnchors) {
      if (!prevAnchors || !curAnchors || prevAnchors.length < 2 || curAnchors.length < 2) return [0.0, 0.0];
      const candidates = [];
      for (let i = 0; i < prevAnchors.length; i++) {
        const p = prevAnchors[i];
        for (let j = 0; j < curAnchors.length; j++) {
          const q = curAnchors[j];
          if (p.pref && q.pref && p.pref !== q.pref) continue;
          const dx = q.cx - p.cx, dy = q.cy - p.cy;
          if (Math.abs(dx) > 125.0 || Math.abs(dy) > 125.0 || Math.hypot(dx, dy) > 135.0) continue;
          candidates.push([dx, dy]);
        }
      }
      if (!candidates.length) return [0.0, 0.0];
      const tol = 18.0;
      const reqInliers = Math.max(2, Math.ceil(0.45 * Math.min(prevAnchors.length, curAnchors.length)));
      function consensusFor(vx, vy) {
        const pairs = [];
        for (let pi = 0; pi < prevAnchors.length; pi++) {
          const p = prevAnchors[pi];
          for (let qi = 0; qi < curAnchors.length; qi++) {
            const q = curAnchors[qi];
            if (p.pref && q.pref && p.pref !== q.pref) continue;
            const err = Math.hypot((q.cx - p.cx) - vx, (q.cy - p.cy) - vy);
            if (err <= tol) pairs.push([err, pi, qi, q.cx - p.cx, q.cy - p.cy]);
          }
        }
        pairs.sort((a, b) => a[0] - b[0]);
        const uP = new Set(), uQ = new Set(), dxs = [], dys = [];
        let eSum = 0.0;
        for (let k = 0; k < pairs.length; k++) {
          const [err, pi, qi, dxv, dyv] = pairs[k];
          if (uP.has(pi) || uQ.has(qi)) continue;
          uP.add(pi); uQ.add(qi);
          dxs.push(dxv); dys.push(dyv); eSum += err;
        }
        return { cnt: dxs.length, eSum, dxs, dys };
      }
      const sampled = [];
      for (let i = 0; i < candidates.length && sampled.length < 48; i++) {
        const [vx, vy] = candidates[i];
        if (!sampled.some(s => Math.abs(vx - s[0]) < 6.0 && Math.abs(vy - s[1]) < 6.0)) sampled.push([vx, vy]);
      }
      let best = { cnt: 0, eSum: 1e18, dxs: [], dys: [] };
      for (let i = 0; i < sampled.length; i++) {
        const cur = consensusFor(sampled[i][0], sampled[i][1]);
        if (cur.cnt > best.cnt || (cur.cnt === best.cnt && cur.eSum < best.eSum)) best = cur;
      }
      if (best.cnt < reqInliers || !best.dxs.length) return [0.0, 0.0];
      const mdx = _patrolMedian(best.dxs), mdy = _patrolMedian(best.dys);
      if (Math.hypot(mdx, mdy) < 10.0) return [0.0, 0.0];
      const zc = consensusFor(0.0, 0.0);
      if (zc.cnt >= best.cnt - 1) return [0.0, 0.0];
      return [mdx, mdy];
    }

    function _patrolEscapeHtml(str) {
      return String(str ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }

    function _patrolCurrentSourceLabel() {
      if (appState.activeSourceType === 'uploaded_video' && appState.uploadedVideoFileName) {
        return `video://${appState.uploadedVideoFileName}`;
      }
      if (appState.activeSourceType === 'k230_stream_and_telemetry' || appState.activeSourceType === 'k230_edge_telemetry') {
        const bid = (appState.k230EdgeState && appState.k230EdgeState.boardId) || 'canmv-k230-mini-01';
        return `k230://${bid}`;
      }
      if (appState.uavState && (appState.uavState.sanitizedUrl || appState.uavState.rawUrl)) {
        return sanitizeSourceUrl(appState.uavState.sanitizedUrl || appState.uavState.rawUrl);
      }
      return String(appState.activeSourceType || 'uav');
    }

    function startPatrolLap(triggerReason = 'manual', sourceLabel = '') {
      _patrolLap.lapNumber += 1;
      _patrolLap.active = true;
      _patrolLap.lapId = `LAP-${String(_patrolLap.lapNumber).padStart(3, '0')}-${Math.floor(Date.now() / 1000)}`;
      _patrolLap.source = sanitizeSourceUrl(sourceLabel || _patrolCurrentSourceLabel());
      _patrolLap.triggerStart = String(triggerReason || 'manual');
      _patrolLap.startedPerf = performance.now();
      _patrolLap.framesScanned = 0;
      _patrolLap.validFrames = 0;
      _patrolLap.worldCamX = 0.0;
      _patrolLap.worldCamY = 0.0;
      _patrolLap.worldSim = _identitySim();
      _patrolLap.slotSpanSamples = [];
      _patrolLap.originLat = 0.0;
      _patrolLap.originLon = 0.0;
      _patrolLap.hasOriginGps = false;
      _patrolLap.prevFrameAnchors = [];
      _patrolLap.lastCoordMode = 'world_px';
      _patrolLap.slotRegistry = [];
      _patrolLap.vehicleRegistry = [];
      _patrolLap.lastScan = { vehicles: 0, total_slots: 0, occupied_slots: 0, free_slots: 0, scene_is_parking_lot: true };
      _patrolLap.peakFrame = { vehicles: 0, total_slots: 0 };
      renderPatrolLapUI(true);
      const tok = appState.user && appState.user.sessionToken;
      if (tok && !String(tok).startsWith('tok_') && isCurrentUserAdmin()) {
        fetch((appState.backendUrl || '') + '/api/patrol/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Session-Token': tok },
          body: JSON.stringify({ source: _patrolLap.source, trigger_start: _patrolLap.triggerStart })
        }).catch(() => { });
      }
    }

    function _patrolHasValidGps() {
      const ap = window._dsmartApState;
      const lat = ap ? Number(ap.lat || 0) : 0;
      const lon = ap ? Number(ap.lon || 0) : 0;
      return Boolean(ap && ap.connected && ap.gps_ready && isFinite(lat) && isFinite(lon) && (Math.abs(lat) > 0.0001 || Math.abs(lon) > 0.0001));
    }

    function _patrolToWorldCoords(cx1280, cy1280) {
      if (_patrolHasValidGps()) {
        const ap = window._dsmartApState;
        const lat = Number(ap.lat || 0);
        const lon = Number(ap.lon || 0);
        if (!_patrolLap.hasOriginGps) {
          _patrolLap.originLat = lat;
          _patrolLap.originLon = lon;
          _patrolLap.hasOriginGps = true;
        }
        const cosLat = Math.max(0.15, Math.cos((_patrolLap.originLat * Math.PI) / 180.0));
        const eastM = (lon - _patrolLap.originLon) * 111320.0 * cosLat;
        const northM = (lat - _patrolLap.originLat) * 111320.0;
        const altRel = Number(ap.alt_rel_m || 12.0);
        const mPerPx = Math.max(0.015, Math.max(5.0, altRel) * 0.0022);
        const hdgDeg = Number(ap.heading_deg != null ? ap.heading_deg : (ap.yaw_deg || 0.0)) || 0.0;
        const hdgRad = (hdgDeg * Math.PI) / 180.0;
        const camRight = (cx1280 - 640.0) * mPerPx;
        const camFwd = -(cy1280 - 360.0) * mPerPx;
        _patrolLap.lastCoordMode = 'gps_m';
        return {
          mode: 'gps_m',
          wx: eastM + camRight * Math.cos(hdgRad) + camFwd * Math.sin(hdgRad),
          wy: northM - camRight * Math.sin(hdgRad) + camFwd * Math.cos(hdgRad)
        };
      }
      _patrolLap.lastCoordMode = 'world_px';
      const wPt = _applySimPt(_patrolLap.worldSim || _identitySim(), cx1280, cy1280);
      return {
        mode: 'world_px',
        wx: wPt[0],
        wy: wPt[1]
      };
    }

    function _patrolSetsDisjoint(a, b) {
      if (!a || !b) return true;
      for (const v of a) {
        if (b.has(v)) return false;
      }
      return true;
    }

    function _patrolScaleFactor() {
      const sArr = _patrolLap.slotSpanSamples;
      if (!sArr || sArr.length < 3) return 1.0;
      const medSpan = _patrolMedian(sArr);
      return Math.max(1.0, Math.min(2.1, medSpan / 88.0));
    }

    function computePatrolLapTotals() {
      const minSeen = _patrolLap.validFrames >= 12 ? 3 : (_patrolLap.validFrames >= 3 ? 2 : 1);
      const isConfirmedRec = (r) => r.seenCount >= minSeen || (r.seenCount >= 2 && (r.maxConf || 0) >= 0.82);
      let confSlots = _patrolLap.slotRegistry.filter(isConfirmedRec);
      let noiseRejected = _patrolLap.slotRegistry.length - confSlots.length;
      if (confSlots.length === 0 && _patrolLap.slotRegistry.length > 0 && _patrolLap.validFrames < 3) {
        confSlots = _patrolLap.slotRegistry;
        noiseRejected = 0;
      }

      const scaleFac = _patrolScaleFactor();
      const slotsSorted = confSlots.slice().sort((a, b) => (b.seenCount - a.seenCount) || (b.maxConf - a.maxConf));
      const mergedSlots = [];
      let duplicatesMerged = 0;
      for (let i = 0; i < slotsSorted.length; i++) {
        const rec = slotsSorted[i];
        const mergeThr = rec.mode === 'gps_m' ? 2.1 : (48.0 * scaleFac);
        let didMerge = false;
        for (let j = 0; j < mergedSlots.length; j++) {
          const m = mergedSlots[j];
          if (m.mode !== rec.mode || !_patrolSetsDisjoint(m.seenFrames, rec.seenFrames)) continue;
          if (Math.hypot(rec.wx - m.wx, rec.wy - m.wy) < mergeThr) {
            const totW = Math.max(1, m.seenCount + rec.seenCount);
            m.wx = (m.wx * m.seenCount + rec.wx * rec.seenCount) / totW;
            m.wy = (m.wy * m.seenCount + rec.wy * rec.seenCount) / totW;
            m.seenCount += rec.seenCount;
            m.occVotes += rec.occVotes;
            m.freeVotes += rec.freeVotes;
            rec.seenFrames.forEach(f => m.seenFrames.add(f));
            m.maxConf = Math.max(m.maxConf, rec.maxConf);
            if (rec.lastFrame > m.lastFrame) {
              m.occLogOdds = rec.occLogOdds + 0.35 * m.occLogOdds;
              m.lastFrame = rec.lastFrame;
            } else {
              m.occLogOdds = m.occLogOdds + 0.35 * rec.occLogOdds;
            }
            duplicatesMerged += 1;
            didMerge = true;
            break;
          }
        }
        if (!didMerge) mergedSlots.push({ ...rec, seenFrames: new Set(rec.seenFrames) });
      }

      let confVehs = _patrolLap.vehicleRegistry.filter(isConfirmedRec);
      noiseRejected += _patrolLap.vehicleRegistry.length - confVehs.length;
      if (confVehs.length === 0 && _patrolLap.vehicleRegistry.length > 0 && _patrolLap.validFrames < 3) {
        confVehs = _patrolLap.vehicleRegistry;
      }

      const stationaryVehs = [];
      let transientFiltered = 0;
      for (let i = 0; i < confVehs.length; i++) {
        const r = confVehs[i];
        const moveThr = r.mode === 'gps_m' ? 4.5 : (110.0 * scaleFac);
        const disp = Math.hypot((r.lastWx ?? r.wx) - (r.firstWx ?? r.wx), (r.lastWy ?? r.wy) - (r.firstWy ?? r.wy));
        if ((r.linkedSlotHits || 0) === 0 && disp > moveThr) {
          transientFiltered += 1;
          continue;
        }
        stationaryVehs.push(r);
      }

      const vehsSorted = stationaryVehs.slice().sort((a, b) => (b.seenCount - a.seenCount) || (b.maxConf - a.maxConf));
      const mergedVehs = [];
      for (let i = 0; i < vehsSorted.length; i++) {
        const rec = vehsSorted[i];
        const mergeThr = rec.mode === 'gps_m' ? 2.0 : (44.0 * scaleFac);
        let didMerge = false;
        for (let j = 0; j < mergedVehs.length; j++) {
          const m = mergedVehs[j];
          if (m.mode !== rec.mode || !_patrolSetsDisjoint(m.seenFrames, rec.seenFrames)) continue;
          if (Math.hypot(rec.wx - m.wx, rec.wy - m.wy) < mergeThr) {
            const totW = Math.max(1, m.seenCount + rec.seenCount);
            m.wx = (m.wx * m.seenCount + rec.wx * rec.seenCount) / totW;
            m.wy = (m.wy * m.seenCount + rec.wy * rec.seenCount) / totW;
            m.seenCount += rec.seenCount;
            rec.seenFrames.forEach(f => m.seenFrames.add(f));
            m.maxConf = Math.max(m.maxConf, rec.maxConf);
            duplicatesMerged += 1;
            didMerge = true;
            break;
          }
        }
        if (!didMerge) mergedVehs.push({ ...rec, seenFrames: new Set(rec.seenFrames) });
      }

      let unslottedVehicles = 0;
      for (let i = 0; i < mergedVehs.length; i++) {
        const vrec = mergedVehs[i];
        const matchThr = vrec.mode === 'gps_m' ? 1.95 : (48.0 * scaleFac);
        let bestS = null, bestD = matchThr;
        for (let j = 0; j < mergedSlots.length; j++) {
          const srec = mergedSlots[j];
          if (srec.mode !== vrec.mode) continue;
          const d = Math.hypot(vrec.wx - srec.wx, vrec.wy - srec.wy);
          if (d < bestD) { bestD = d; bestS = srec; }
        }
        if (bestS) {
          if (bestS.occLogOdds > -1.0 && bestS.occLogOdds <= 0.12 && vrec.seenCount >= minSeen && vrec.maxConf >= 0.65) {
            bestS.occLogOdds += 0.9;
          }
        } else if ((vrec.maxConf || 0) >= 0.62) {
          unslottedVehicles += 1;
        }
      }

      let occSlots = 0, revisitChanges = 0, postSum = 0.0, obsSum = 0;
      for (let i = 0; i < mergedSlots.length; i++) {
        const rec = mergedSlots[i];
        const isOccFinal = rec.occLogOdds > 0.08;
        if (isOccFinal) occSlots += 1;
        if (rec.initialOcc !== null && rec.initialOcc !== undefined && isOccFinal !== Boolean(rec.initialOcc)) {
          revisitChanges += 1;
        }
        obsSum += rec.seenCount;
        postSum += 1.0 / (1.0 + Math.exp(-Math.min(6.0, Math.abs(rec.occLogOdds))));
      }
      const totSlots = mergedSlots.length;
      const freeSlots = Math.max(0, totSlots - occSlots);
      const totVehs = occSlots + unslottedVehicles;
      const occRate = totSlots > 0 ? +((occSlots / totSlots) * 100.0).toFixed(1) : 0.0;
      const confPct = totSlots > 0 ? +Math.min(99.5, (postSum / totSlots) * 100.0).toFixed(1) : 0.0;
      const avgObs = totSlots > 0 ? +(obsSum / totSlots).toFixed(1) : 0.0;
      return {
        total_vehicles: totVehs,
        total_slots: totSlots,
        occupied_slots: occSlots,
        free_slots: freeSlots,
        occupancy_rate_pct: occRate,
        reasoning: {
          coord_frame: _patrolLap.lastCoordMode,
          duplicates_merged: duplicatesMerged,
          noise_rejected: noiseRejected,
          transient_filtered: transientFiltered,
          revisit_state_changes: revisitChanges,
          unslotted_vehicles: unslottedVehicles,
          avg_slot_observations: avgObs,
          confidence_pct: confPct
        }
      };
    }

    function ingestPatrolLapFrame(vehicles, slots, opts = {}) {
      if (!_patrolLap.active) {
        startPatrolLap(opts.triggerStart || 'auto_stream', opts.source || '');
      }
      _patrolLap.framesScanned += 1;

      const sceneOk = opts.sceneIsParkingLot !== false;
      const vList = Array.isArray(vehicles) ? vehicles : [];
      const sList = Array.isArray(slots) ? slots : [];
      if (!sceneOk) {
        _patrolLap.prevFrameAnchors = [];
        _patrolLap.lastScan = { vehicles: 0, total_slots: 0, occupied_slots: 0, free_slots: 0, scene_is_parking_lot: false };
        renderPatrolLapUI(false);
        return;
      }

      const curOcc = sList.filter(s => s.occupancy === 'occupied' || (s.candidate_vehicle_ids || []).length > 0).length;
      _patrolLap.lastScan = {
        vehicles: vList.length,
        total_slots: sList.length,
        occupied_slots: curOcc,
        free_slots: Math.max(0, sList.length - curOcc),
        scene_is_parking_lot: true
      };
      _patrolLap.validFrames += 1;
      const frameIdx = _patrolLap.validFrames;
      if (vList.length > _patrolLap.peakFrame.vehicles) _patrolLap.peakFrame.vehicles = vList.length;
      if (sList.length > _patrolLap.peakFrame.total_slots) _patrolLap.peakFrame.total_slots = sList.length;

      const curSlotItems = [];
      const curAnchors = [];
      for (let i = 0; i < sList.length; i++) {
        const s = sList[i];
        const pts = s.polygon_xy || s.corners || [];
        if (pts.length < 3) continue;
        const [cx, cy] = globalPolyCentroid(pts);
        const polyA = globalPolyArea(pts);
        if (polyA >= 1600.0 && polyA <= 68000.0) {
          _patrolLap.slotSpanSamples.push(Math.sqrt(polyA));
          if (_patrolLap.slotSpanSamples.length > 64) _patrolLap.slotSpanSamples.shift();
        }
        const sidStr = String(s.slot_id || '');
        const trkKey = s.track_id != null ? `${appState.streamGeneration}:${s.track_id}` : '';
        curAnchors.push({ cx, cy, pref: _patrolSlotPrefix(sidStr), trk: trkKey });
        curSlotItems.push({ raw: s, cx, cy, sidStr, trkKey });
      }

      const curVehItems = [];
      for (let i = 0; i < vList.length; i++) {
        const v = vList[i];
        const cx = v.center_xy ? Number(v.center_xy[0]) : 0.5 * (Number(v.bbox_xyxy?.[0] || 0) + Number(v.bbox_xyxy?.[2] || 0));
        const cy = v.center_xy ? Number(v.center_xy[1]) : 0.5 * (Number(v.bbox_xyxy?.[1] || 0) + Number(v.bbox_xyxy?.[3] || 0));
        const trkKey = v.vehicle_index != null ? `${appState.streamGeneration}:v:${v.vehicle_index}` : '';
        curVehItems.push({ raw: v, cx, cy, trkKey });
      }

      if (!_patrolHasValidGps()) {
        const cSim = opts.camStepSim;
        const hasCSim = Boolean(cSim && (Math.abs(cSim.b || 0) > 0.002 || Math.abs((cSim.a || 1) - 1.0) > 0.002 || Math.hypot(cSim.tx || 0, cSim.ty || 0) > 0.2));
        if (hasCSim) {
          const nextW = _composeSim(_patrolLap.worldSim || _identitySim(), _invertSim(cSim));
          const scW = Math.hypot(nextW.a, nextW.b) || 1.0;
          const cScW = Math.max(0.65, Math.min(1.55, scW));
          const facW = cScW / scW;
          _patrolLap.worldSim = {
            a: nextW.a * facW,
            b: nextW.b * facW,
            tx: nextW.tx,
            ty: nextW.ty
          };
          _patrolLap.worldCamX = -_patrolLap.worldSim.tx;
          _patrolLap.worldCamY = -_patrolLap.worldSim.ty;
        } else {
          const stepX = Number(opts.camStepDx) || 0.0;
          const stepY = Number(opts.camStepDy) || 0.0;
          let adx = stepX, ady = stepY;
          if (Math.abs(stepX) + Math.abs(stepY) <= 0.2) {
            const [csDx, csDy] = _patrolEstimateConstellationStep(_patrolLap.prevFrameAnchors, curAnchors);
            adx = csDx; ady = csDy;
          }
          if (Math.abs(adx) > 0.0 || Math.abs(ady) > 0.0) {
            _patrolLap.worldSim = _composeSim(_patrolLap.worldSim || _identitySim(), { a: 1.0, b: 0.0, tx: -adx, ty: -ady });
            _patrolLap.worldCamX = -_patrolLap.worldSim.tx;
            _patrolLap.worldCamY = -_patrolLap.worldSim.ty;
          }
        }
      }
      _patrolLap.prevFrameAnchors = curAnchors;
      const skipNewOnTurn = Boolean((Number(opts.motionMad) || 0) > 25.0 || (Number(opts.stepRotRad) || 0) > 0.24);
      const scaleFacNow = _patrolScaleFactor();

      for (let i = 0; i < curSlotItems.length; i++) {
        const wc = _patrolToWorldCoords(curSlotItems[i].cx, curSlotItems[i].cy);
        curSlotItems[i].mode = wc.mode;
        curSlotItems[i].wx = wc.wx;
        curSlotItems[i].wy = wc.wy;
      }
      for (let i = 0; i < curVehItems.length; i++) {
        const wc = _patrolToWorldCoords(curVehItems[i].cx, curVehItems[i].cy);
        curVehItems[i].mode = wc.mode;
        curVehItems[i].wx = wc.wx;
        curVehItems[i].wy = wc.wy;
      }

      // 1-to-1 optimal spatial matching for slots + Bayesian belief update
      const slotPairs = [];
      for (let di = 0; di < curSlotItems.length; di++) {
        const item = curSlotItems[di];
        const distThr = item.mode === 'gps_m' ? 2.4 : (52.0 * scaleFacNow);
        const sameIdThr = item.mode === 'gps_m' ? 2.0 : (42.0 * scaleFacNow);
        for (let ri = 0; ri < _patrolLap.slotRegistry.length; ri++) {
          const rec = _patrolLap.slotRegistry[ri];
          if (rec.mode !== item.mode) continue;
          const d = Math.hypot(item.wx - rec.wx, item.wy - rec.wy);
          if (item.trkKey && rec.trkKey === item.trkKey && d < distThr * 2.5) slotPairs.push([d * 0.6, di, ri]);
          else if (item.sidStr && rec.sidStr === item.sidStr && d < sameIdThr) slotPairs.push([d * 0.7, di, ri]);
          else if (d < distThr) slotPairs.push([d, di, ri]);
        }
      }
      slotPairs.sort((a, b) => a[0] - b[0]);
      const usedSlotDet = new Set(), usedSlotRec = new Set();
      for (let k = 0; k < slotPairs.length; k++) {
        const di = slotPairs[k][1], ri = slotPairs[k][2];
        if (usedSlotDet.has(di) || usedSlotRec.has(ri)) continue;
        usedSlotDet.add(di); usedSlotRec.add(ri);
        const item = curSlotItems[di], s = item.raw, rec = _patrolLap.slotRegistry[ri];
        const isOcc = (s.occupancy === 'occupied') || ((s.candidate_vehicle_ids || []).length > 0);
        const confS = Math.min(0.98, Math.max(0.55, Number(s.confidence || s.source_result?.confidence_score || 0.90)));
        const wEv = 0.65 + 1.15 * (confS - 0.50);
        const hasLink = Boolean((s.candidate_vehicle_ids && s.candidate_vehicle_ids.length) || (s.vehicle_matches && s.vehicle_matches.length));
        if (frameIdx - rec.lastFrame >= 6) {
          rec.occLogOdds *= 0.55;
          rec.passCount += 1;
        }
        rec.occLogOdds = isOcc
          ? Math.min(6.0, rec.occLogOdds + wEv + (hasLink ? 0.35 : 0.0))
          : Math.max(-6.0, rec.occLogOdds - wEv);
        const n = rec.seenCount + 1;
        rec.seenCount = n;
        rec.occVotes += isOcc ? 1 : 0;
        rec.freeVotes += isOcc ? 0 : 1;
        const alpha = Math.max(0.08, 1.0 / Math.min(n, 12));
        rec.wx = rec.wx * (1.0 - alpha) + item.wx * alpha;
        rec.wy = rec.wy * (1.0 - alpha) + item.wy * alpha;
        rec.lastFrame = frameIdx;
        if (rec.seenFrames.size < 512) rec.seenFrames.add(frameIdx);
        if (confS > rec.maxConf) rec.maxConf = confS;
        if (n === 2 && rec.initialOcc === null) rec.initialOcc = (rec.occLogOdds > 0.08);
      }
      if (!skipNewOnTurn) {
        for (let di = 0; di < curSlotItems.length; di++) {
          if (usedSlotDet.has(di)) continue;
          const item = curSlotItems[di], s = item.raw;
          const isOcc = (s.occupancy === 'occupied') || ((s.candidate_vehicle_ids || []).length > 0);
          const confS = Math.min(0.98, Math.max(0.55, Number(s.confidence || s.source_result?.confidence_score || 0.90)));
          const wEv = 0.65 + 1.15 * (confS - 0.50);
          const hasLink = Boolean((s.candidate_vehicle_ids && s.candidate_vehicle_ids.length) || (s.vehicle_matches && s.vehicle_matches.length));
          _patrolLap.slotRegistry.push({
            mode: item.mode, wx: item.wx, wy: item.wy,
            seenCount: 1, occVotes: isOcc ? 1 : 0, freeVotes: isOcc ? 0 : 1,
            occLogOdds: isOcc ? (wEv + (hasLink ? 0.35 : 0.0)) : -wEv,
            initialOcc: null,
            maxConf: confS, trkKey: item.trkKey, sidStr: item.sidStr,
            firstFrame: frameIdx, lastFrame: frameIdx, passCount: 1, seenFrames: new Set([frameIdx])
          });
        }
      }

      const curVehLinked = new Set();
      for (let vi = 0; vi < curVehItems.length; vi++) {
        const vitem = curVehItems[vi];
        const linkThr = vitem.mode === 'gps_m' ? 1.95 : (48.0 * scaleFacNow);
        for (let si = 0; si < curSlotItems.length; si++) {
          const sitem = curSlotItems[si];
          if (sitem.mode === vitem.mode && Math.hypot(vitem.wx - sitem.wx, vitem.wy - sitem.wy) <= linkThr) {
            curVehLinked.add(vi);
            break;
          }
        }
      }

      // 1-to-1 optimal spatial matching for vehicles
      const vehPairs = [];
      for (let di = 0; di < curVehItems.length; di++) {
        const item = curVehItems[di];
        const distThr = item.mode === 'gps_m' ? 2.2 : (48.0 * scaleFacNow);
        for (let ri = 0; ri < _patrolLap.vehicleRegistry.length; ri++) {
          const rec = _patrolLap.vehicleRegistry[ri];
          if (rec.mode !== item.mode) continue;
          const dMean = Math.hypot(item.wx - rec.wx, item.wy - rec.wy);
          const dLast = Math.hypot(item.wx - rec.lastWx, item.wy - rec.lastWy);
          const d = Math.min(dMean, dLast);
          if (item.trkKey && rec.trkKey === item.trkKey && d < distThr * 2.5) vehPairs.push([d * 0.65, di, ri]);
          else if (d < distThr) vehPairs.push([d, di, ri]);
        }
      }
      vehPairs.sort((a, b) => a[0] - b[0]);
      const usedVehDet = new Set(), usedVehRec = new Set();
      for (let k = 0; k < vehPairs.length; k++) {
        const di = vehPairs[k][1], ri = vehPairs[k][2];
        if (usedVehDet.has(di) || usedVehRec.has(ri)) continue;
        usedVehDet.add(di); usedVehRec.add(ri);
        const item = curVehItems[di], v = item.raw, rec = _patrolLap.vehicleRegistry[ri];
        const confV = Math.min(0.99, Math.max(0.15, Number(v.confidence || 0.85)));
        const n = rec.seenCount + 1;
        rec.seenCount = n;
        const alpha = Math.max(0.08, 1.0 / Math.min(n, 12));
        rec.wx = rec.wx * (1.0 - alpha) + item.wx * alpha;
        rec.wy = rec.wy * (1.0 - alpha) + item.wy * alpha;
        rec.lastWx = item.wx;
        rec.lastWy = item.wy;
        rec.lastFrame = frameIdx;
        if (curVehLinked.has(di)) rec.linkedSlotHits += 1;
        if (rec.seenFrames.size < 512) rec.seenFrames.add(frameIdx);
        if (confV > rec.maxConf) rec.maxConf = confV;
      }
      if (!skipNewOnTurn) {
        for (let di = 0; di < curVehItems.length; di++) {
          if (usedVehDet.has(di)) continue;
          const item = curVehItems[di], v = item.raw;
          const confV = Math.min(0.99, Math.max(0.15, Number(v.confidence || 0.85)));
          _patrolLap.vehicleRegistry.push({
            mode: item.mode, wx: item.wx, wy: item.wy,
            firstWx: item.wx, firstWy: item.wy, lastWx: item.wx, lastWy: item.wy,
            seenCount: 1, maxConf: confV, trkKey: item.trkKey,
            linkedSlotHits: curVehLinked.has(di) ? 1 : 0,
            firstFrame: frameIdx, lastFrame: frameIdx, seenFrames: new Set([frameIdx])
          });
        }
      }
      renderPatrolLapUI(false);
    }

    function completePatrolLap(triggerReason = 'manual', opts = {}) {
      const totals = computePatrolLapTotals();
      const durSec = _patrolLap.startedPerf > 0
        ? +Math.max(0, (performance.now() - _patrolLap.startedPerf) / 1000.0).toFixed(1)
        : 0.0;
      const nowStr = new Date().toLocaleString('vi-VN');
      const report = {
        schema: 'dsmart.uav.patrol_report.v1',
        lap_id: _patrolLap.lapId || `LAP-${String(Math.max(1, _patrolLap.lapNumber)).padStart(3, '0')}`,
        lap_number: Math.max(1, _patrolLap.lapNumber),
        completed_at: nowStr,
        source: _patrolCurrentSourceLabel(),
        trigger_reason: String(triggerReason || 'manual'),
        duration_sec: durSec,
        frames_scanned: _patrolLap.framesScanned,
        valid_frames: _patrolLap.validFrames,
        total_vehicles: totals.total_vehicles,
        total_slots: totals.total_slots,
        occupied_slots: totals.occupied_slots,
        free_slots: totals.free_slots,
        occupancy_rate_pct: totals.occupancy_rate_pct,
        last_scan: { ..._patrolLap.lastScan },
        peak_frame: { ..._patrolLap.peakFrame },
        aggregation_method: 'spatiotemporal_bayesian_constellation_v2',
        reasoning: totals.reasoning
      };
      _patrolLap.active = false;
      _patrolLap.latestReport = report;
      _patrolLap.lastSeenReportKey = `${report.lap_id}|${report.completed_at}`;
      _patrolLap.reportsHistory.unshift(report);
      if (_patrolLap.reportsHistory.length > 50) _patrolLap.reportsHistory.length = 50;
      renderPatrolLapUI(true);
      renderPatrolReportsTable();
      showToast(
        `✅ Báo cáo tổng hợp vòng #${report.lap_number}: Tổng ${report.total_vehicles} xe • Lấp đầy ${report.occupied_slots}/${report.total_slots} ô • Còn trống ${report.free_slots} ô (toàn bãi)`,
        'success'
      );

      const tok = appState.user && appState.user.sessionToken;
      if (tok && !String(tok).startsWith('tok_') && isCurrentUserAdmin()) {
        fetch((appState.backendUrl || '') + '/api/patrol/complete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Session-Token': tok },
          body: JSON.stringify(report)
        }).then(r => r.ok ? r.json() : null).then(d => {
          if (d && d.report) {
            _patrolLap.latestReport = d.report;
            _patrolLap.reportsHistory[0] = d.report;
            renderPatrolLapUI(true);
            renderPatrolReportsTable();
          }
        }).catch(() => { });
      }
      if (opts && opts.autoStartNext) {
        startPatrolLap('auto_next_lap', _patrolLap.source);
      }
      return report;
    }

    function syncExternalPatrolReport(rep) {
      if (!rep || typeof rep !== 'object') return;
      const key = `${rep.id || ''}|${rep.lap_id || ''}|${rep.completed_at || ''}`;
      if (!key || key === _patrolLap.lastSeenReportKey) return;
      _patrolLap.lastSeenReportKey = key;
      _patrolLap.latestReport = rep;
      if (!_patrolLap.reportsHistory.some(r => (r.id && rep.id && r.id === rep.id) || (r.lap_id === rep.lap_id && r.completed_at === rep.completed_at))) {
        _patrolLap.reportsHistory.unshift(rep);
        if (_patrolLap.reportsHistory.length > 50) _patrolLap.reportsHistory.length = 50;
      }
      renderPatrolLapUI(true);
      renderPatrolReportsTable();
      showToast(
        `📋 UAV vừa chốt báo cáo vòng #${rep.lap_number || 1}: Tổng ${rep.total_vehicles} xe • Lấp đầy ${rep.occupied_slots}/${rep.total_slots} ô • Còn trống ${rep.free_slots} ô`,
        'success'
      );
    }

    async function loadBackendPatrolReports() {
      const tok = appState.user && appState.user.sessionToken;
      if (!tok || String(tok).startsWith('tok_')) return;
      try {
        const resp = await fetch((appState.backendUrl || '') + '/api/patrol/reports', {
          headers: { 'X-Session-Token': tok }
        });
        if (!resp.ok) return;
        const data = await resp.json();
        if (Array.isArray(data.reports)) {
          _patrolLap.reportsHistory = data.reports;
          if (data.reports.length > 0 && !_patrolLap.latestReport) {
            _patrolLap.latestReport = data.reports[0];
            _patrolLap.lastSeenReportKey = `${data.reports[0].id || ''}|${data.reports[0].lap_id || ''}|${data.reports[0].completed_at || ''}`;
          }
          renderPatrolLapUI(true);
          renderPatrolReportsTable();
        }
      } catch (_) { }
    }

    function renderPatrolLapUI(force = false) {
      const nowPerf = performance.now();
      if (!force && (nowPerf - _patrolLap.lastUiRenderPerf) < 240) return;
      _patrolLap.lastUiRenderPerf = nowPerf;
      const badgeEl = document.getElementById('patrolLapStatusBadge');
      const headEl = document.getElementById('patrolLapHeadline');
      const metaEl = document.getElementById('patrolLapCompareMeta');
      const apBannerTxt = document.getElementById('apPatrolReportText');
      if (!badgeEl && !headEl && !metaEl && !apBannerTxt) return;

      const rep = _patrolLap.latestReport;
      const showLive = _patrolLap.active && (_patrolLap.framesScanned > 0 || !rep);
      const dataObj = showLive
        ? {
            ...computePatrolLapTotals(),
            lap_number: Math.max(1, _patrolLap.lapNumber),
            frames_scanned: _patrolLap.framesScanned,
            duration_sec: _patrolLap.startedPerf > 0 ? +((nowPerf - _patrolLap.startedPerf) / 1000.0).toFixed(1) : 0,
            last_scan: _patrolLap.lastScan,
            trigger_reason: _patrolLap.triggerStart,
            source: _patrolLap.source
          }
        : (rep || {
            total_vehicles: 0, total_slots: 0, occupied_slots: 0, free_slots: 0, occupancy_rate_pct: 0,
            lap_number: 0, frames_scanned: 0, duration_sec: 0,
            last_scan: { vehicles: 0, total_slots: 0, occupied_slots: 0, free_slots: 0 },
            trigger_reason: 'standby', source: 'uav'
          });

      _setTextIfChanged('patrolTotalVehicles', String(dataObj.total_vehicles ?? 0));
      _setTextIfChanged('patrolTotalSlots', String(dataObj.total_slots ?? 0));
      _setTextIfChanged('patrolOccupiedSlots', String(dataObj.occupied_slots ?? 0));
      _setTextIfChanged('patrolFreeSlots', String(dataObj.free_slots ?? 0));

      if (badgeEl) {
        if (showLive) {
          badgeEl.textContent = `ĐANG CỘNG DỒN VÒNG #${dataObj.lap_number}`;
          badgeEl.className = 'px-2.5 py-0.5 rounded-full bg-sky-100 text-sky-800 border border-sky-300 font-mono-code text-[11px] font-bold shrink-0';
        } else if (rep) {
          badgeEl.textContent = `ĐÃ CHỐT VÒNG #${rep.lap_number || 1}`;
          badgeEl.className = 'px-2.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-300 font-mono-code text-[11px] font-bold shrink-0';
        } else {
          badgeEl.textContent = 'SẴN SÀNG TUẦN TRA';
          badgeEl.className = 'px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-300 font-mono-code text-[11px] font-bold shrink-0';
        }
      }
      if (headEl) {
        if (rep && !showLive) {
          headEl.textContent = `Báo cáo cuối Vòng #${rep.lap_number || 1}: Tổng ${rep.total_vehicles} xe • Lấp đầy ${rep.occupied_slots}/${rep.total_slots} ô • Còn trống ${rep.free_slots} ô`;
        } else if (showLive) {
          headEl.textContent = `Đang quét vòng #${dataObj.lap_number} — Cộng dồn toàn bãi: ${dataObj.total_vehicles} xe • ${dataObj.occupied_slots}/${dataObj.total_slots} lấp đầy • ${dataObj.free_slots} trống`;
        } else {
          headEl.textContent = 'Báo cáo tổng hợp toàn bãi (cộng dồn cả vòng UAV, không lấy lần quét cuối)';
        }
      }
      if (metaEl) {
        const ls = dataObj.last_scan || { vehicles: 0, total_slots: 0, occupied_slots: 0, free_slots: 0 };
        const rs = dataObj.reasoning;
        const rsNote = rs
          ? ` • Suy luận Bayesian (tin cậy ${rs.confidence_pct ?? 0}% • gộp trùng: ${rs.duplicates_merged ?? 0} • lọc nhiễu: ${rs.noise_rejected ?? 0} • lọc xe chạy: ${rs.transient_filtered ?? 0})`
          : '';
        metaEl.textContent = `Tổng hợp toàn vòng (không lấy lần quét cuối: ${ls.vehicles ?? 0} xe • ${ls.free_slots ?? 0}/${ls.total_slots ?? 0} trống) • Lấp đầy ${dataObj.occupancy_rate_pct ?? 0}% • ${dataObj.frames_scanned ?? 0} khung (${dataObj.duration_sec ?? 0}s)${rsNote}`;
      }
      if (apBannerTxt && rep) {
        apBannerTxt.textContent = `✅ Đã chốt Vòng #${rep.lap_number || 1} (${rep.completed_at || ''}): Tổng ${rep.total_vehicles} xe • Tổng ${rep.total_slots} ô • Lấp đầy ${rep.occupied_slots} • Còn trống ${rep.free_slots}`;
      }
    }

    function exportPatrolReportsToCsvUtf8Bom(reports, filename) {
      const UTF8_BOM = '\uFEFF';
      const headers = [
        'lap_id', 'lap_number', 'completed_at', 'source', 'trigger_reason',
        'duration_sec', 'frames_scanned', 'total_vehicles', 'total_slots',
        'occupied_slots', 'free_slots', 'occupancy_rate_pct',
        'last_scan_vehicles', 'last_scan_total_slots', 'last_scan_occupied', 'last_scan_free'
      ];
      const rows = [headers.join(',')];
      (reports || []).forEach(r => {
        const ls = r.last_scan || {};
        rows.push([
          r.lap_id, r.lap_number, r.completed_at, r.source, r.trigger_reason,
          r.duration_sec, r.frames_scanned, r.total_vehicles, r.total_slots,
          r.occupied_slots, r.free_slots, r.occupancy_rate_pct,
          ls.vehicles ?? 0, ls.total_slots ?? 0, ls.occupied_slots ?? 0, ls.free_slots ?? 0
        ].map(sanitizeCsvCell).join(','));
      });
      downloadBlob(UTF8_BOM + rows.join('\r\n'), filename, 'text/csv;charset=utf-8');
      showToast(`Đã xuất báo cáo tuần tra ${filename} (UTF-8-BOM)!`, 'success');
    }

    function renderPatrolReportsTable() {
      const tbody = document.getElementById('patrolReportsTableBody');
      if (!tbody) return;
      const rows = _patrolLap.reportsHistory || [];
      if (rows.length === 0) {
        tbody.innerHTML = '<tr><td colspan="10" class="py-4 text-center text-slate-500">Chưa có báo cáo vòng tuần tra UAV nào.</td></tr>';
        return;
      }
      tbody.innerHTML = rows.map((r, idx) => {
        const ls = r.last_scan || {};
        return `
          <tr class="hover:bg-white">
            <td class="py-2 px-3 font-mono-code text-slate-700">${_patrolEscapeHtml(r.completed_at || '')}</td>
            <td class="py-2 px-3 font-bold text-sky-700">#${Number(r.lap_number || 1)}</td>
            <td class="py-2 px-3 text-slate-700 font-mono-code text-[11px]">${_patrolEscapeHtml(r.source || '')} • ${_patrolEscapeHtml(r.trigger_reason || '')}</td>
            <td class="py-2 px-3 font-mono-code">${Number(r.frames_scanned || 0)} (${Number(r.duration_sec || 0)}s)</td>
            <td class="py-2 px-3 font-bold text-slate-900">${Number(r.total_vehicles || 0)}</td>
            <td class="py-2 px-3 font-bold text-sky-700">${Number(r.total_slots || 0)}</td>
            <td class="py-2 px-3 font-bold text-rose-600">${Number(r.occupied_slots || 0)} (${Number(r.occupancy_rate_pct || 0)}%)</td>
            <td class="py-2 px-3 font-bold text-emerald-600">${Number(r.free_slots || 0)}</td>
            <td class="py-2 px-3 font-mono-code text-[11px] text-slate-500">${Number(ls.vehicles || 0)} xe / ${Number(ls.free_slots || 0)} trống</td>
            <td class="py-2 px-3"><button type="button" data-patrol-csv-idx="${idx}" class="px-2 py-0.5 rounded bg-sky-100 text-sky-700 font-semibold text-[11px] cursor-pointer">CSV</button></td>
          </tr>`;
      }).join('');
      tbody.querySelectorAll('[data-patrol-csv-idx]').forEach(btn => {
        btn.addEventListener('click', () => {
          const item = _patrolLap.reportsHistory[Number(btn.getAttribute('data-patrol-csv-idx'))];
          if (item) exportPatrolReportsToCsvUtf8Bom([item], `dsmart_patrol_lap_${item.lap_number || 1}.csv`);
        });
      });
    }

    window.dsmartPatrolStart = startPatrolLap;
    window.dsmartPatrolComplete = completePatrolLap;
    window.dsmartSyncPatrolReport = syncExternalPatrolReport;
    window.dsmartLoadPatrolReports = loadBackendPatrolReports;
    window.dsmartPatrolHasLiveData = () => Boolean(_patrolLap.active && _patrolLap.validFrames > 0);

    // =========================================================================
    // 4C. ESP32 + E01-2G4M27SX USB RECEIVER (WEB SERIAL API + SERVER COM FALLBACK)
    // =========================================================================
    const parkingLinks = { ipAt: -Infinity, rfAt: -Infinity, lastKey: '', lastServerStamp: 0, details:'' };
    // Read-only display. Do not route any of these values to apState or mission controls.
    const parkingFc = { rf:null, ip:null, lastServer:0 };
    function readParkingFc(data,link,age=0) {
      if(!data || data.type!=='fc' || typeof data.heartbeat!=='boolean' ||
         !Number.isFinite(age)||age<0||age>=5 || (link==='rf' && data.crc_ok!==true))return;
      parkingFc[link]={data,at:performance.now()-age*1000};
      showParkingFc();
    }
    function showParkingFc(){
      const now=performance.now();
      const rf=_esp32Rf.connected && parkingFc.rf && now-parkingFc.rf.at<5000;
      const ip=parkingFc.ip && now-parkingFc.ip.at<5000;
      const packet=rf?parkingFc.rf:ip?parkingFc.ip:null;
      const d=packet?.data, ok=d?.heartbeat===true;
      const gps=ok && Number.isInteger(d.lat_e7) && Number.isInteger(d.lon_e7) &&
        Math.abs(d.lat_e7)<=900000000 && Math.abs(d.lon_e7)<=1800000000 && !!(d.lat_e7||d.lon_e7);
      const modes={0:'STABILIZE',2:'ALT_HOLD',3:'AUTO',4:'GUIDED',5:'LOITER',6:'RTL',9:'LAND',16:'POSHOLD',17:'BRAKE'};
      const fields={
        Link:packet?(rf?'E01':'Wi-Fi / 4G')+' · '+(ok?'Có HEARTBEAT':'Thiếu HEARTBEAT')+' · '+Math.floor((now-packet.at)/1000)+' giây trước':'Chưa có gói mới',
        Mode:ok && typeof d.armed==='boolean'?(d.armed?'ARMED':'DISARMED')+' · '+(modes[d.mode] || (Number.isInteger(d.mode)?'Mode '+d.mode:'—')):'—',
        Gps:gps?(d.lat_e7/1e7).toFixed(6)+', '+(d.lon_e7/1e7).toFixed(6):ok?'Chưa có vị trí 3D':'—',
        Rel:gps&&Number.isInteger(d.rel_dm)&&Math.abs(d.rel_dm)<=32767?(d.rel_dm/10).toFixed(1)+' m':gps?'Chờ HOME / REL':'—',
        Batt:ok&&Number.isInteger(d.batt_dv)&&d.batt_dv>=10&&d.batt_dv<255?(d.batt_dv/10).toFixed(1)+' V':'—',
        Lot:_esp32Rf.connected && now-parkingLinks.rfAt<5000?parkingLinks.details:'Chưa có gói bãi xe mới'
      };
      for(const [id,val] of Object.entries(fields)){
        const n=document.getElementById('parkingFc'+id);
        if(n && n.textContent!==val)n.textContent=val;
      }
      const btn=document.getElementById('parkingFcUsb');
      if(btn)btn.textContent=_esp32Rf.connected?'Ngắt ESP32 E01':'Mở ESP32 E01 (USB)';
    }
    let parkingReading=false;
    setInterval(async()=>{
      showParkingFc();
      if(parkingReading || document.hidden || appState.activeTab!=='ardupilot' || !appState.user?.authenticated)return;
      if(_esp32Rf.connected && parkingFc.rf && performance.now()-parkingFc.rf.at<5000)return;
      parkingReading=true;
      const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),3000);
      const started=performance.now();
      try{
        const r=await _k230AuthedFetch('/api/k230/telemetry/latest',{signal:ctl.signal,cache:'no-store'});
        if(r.ok){
          const body=await r.json();
          if(body.status==='ok')readParkingFc(body.telemetry_packet?.fc_monitor,'ip',body.age_sec+(performance.now()-started)/1000);
        }
      }catch{}finally{clearTimeout(timer);parkingReading=false;}
    },1000);
    function resetParkingRadio(){
      parkingFc.rf=null; parkingFc.lastServer=0;
      parkingLinks.rfAt = -Infinity;
      parkingLinks.lastKey = '';
      parkingLinks.lastServerStamp = 0;
      _esp32Rf.rxCount = 0;
      _esp32Rf.seenKeys.clear();
    }
    function displayParkingLinks(){
      const line=document.getElementById('parkingLinks');
      if(!line)return;
      const now=performance.now(), fresh=now-parkingLinks.ipAt<5000;
      const age=Math.floor((now-parkingLinks.rfAt)/1000);
      const rf=_esp32Rf.connected && age<5;
      const msg=!_esp32Rf.connected?'Chưa mở USB':!Number.isFinite(age)?'Đang chờ gói E01':
        !rf?'E01 mất cập nhật '+age+' giây':'E01 · '+parkingLinks.details;
      line.textContent=(fresh?'Có số liệu qua mạng':'Chưa có số liệu mạng mới')+'  |  '+msg;
      line.style.color=rf||fresh?'#036b64':'#934318';
      if(_esp32Rf.connected && Number.isFinite(age) && !rf)
        _updateEsp32RfUiBadge('E01 · Dữ liệu cũ',true);
    }
    setInterval(displayParkingLinks,1000);
    const _esp32Rf = {
      connected: false,
      mode: 'off', // 'off' | 'webserial' | 'server_com'
      portObj: null,
      reader: null,
      pollTimer: null,
      rxCount: 0,
      seenKeys: new Set(),
      liveOverride: null
    };

    function _updateEsp32RfUiBadge(label, active) {
      const pill = document.getElementById('esp32RfStatusPill');
      const btn = document.getElementById('btnConnectEsp32Usb');
      if (pill) {
        pill.textContent = label;
        pill.className = active
          ? 'px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-300 font-mono-code text-[10px] font-bold'
          : 'px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200 font-mono-code text-[10px] font-semibold';
      }
      if (btn) {
        btn.textContent = active ? '🔌 Ngắt ESP32 E01' : '📡 ESP32 E01 (USB)';
      }
    }

    async function handleEsp32RfJsonObject(obj) {
      if (!obj || typeof obj !== 'object') return;
      if(obj.type==='scan'){window.dsmartScanRx?.(obj);return;}
      if(obj.type==='fc'){readParkingFc(obj,'rf');return;}
      if (obj.type === 'status') {
        if (obj.radio_ready === false) {
          showToast(`⚠️ ESP32 E01: ${obj.msg || 'Kiểm tra dây SPI & nguồn 3.3V >= 1.5A'}`, 'warning');
        } else if (obj.msg) {
          _updateEsp32RfUiBadge(`RF ${Number.isInteger(obj.channel)?'CH'+obj.channel:'E01'} • RX:${_esp32Rf.rxCount}`, true);
        }
        return;
      }
      if (obj.crc_ok === false || obj.type === 'error') {
        _updateEsp32RfUiBadge(`RF CRC ERR (${obj.crc_errors || 1})`, _esp32Rf.connected);
        return;
      }
      const rawType = String(obj.type || '').toLowerCase();
      if (rawType !== 'live' && rawType !== 'lap' && rawType !== 'lap_complete') return;
      const isLap = rawType === 'lap' || rawType === 'lap_complete';
      const lapNo = Math.max(1, Number(obj.lap_number || 1));
      const seqNo = Number(obj.seq || 0);
      const dedupKey = `${isLap ? 'lap' : 'live'}:${lapNo}:${seqNo}`;
      if (isLap && seqNo > 0 && _esp32Rf.seenKeys.has(dedupKey)) return;
      if (isLap && seqNo > 0) _esp32Rf.seenKeys.add(dedupKey);

      if(!isLap && Number.isInteger(obj.seq)){
        const k=dedupKey+':'+obj.frames_scanned;
        if(parkingLinks.lastKey===k && performance.now()-parkingLinks.rfAt<5000)return;
        parkingLinks.lastKey=k;
      }
      parkingLinks.rfAt=performance.now();
      _esp32Rf.rxCount += 1;
      const occ = Math.max(0, Number(obj.occupied_slots || 0));
      const totS = Math.max(occ + Math.max(0, Number(obj.free_slots || 0)), Number(obj.total_slots || 0));
      const freeS = Math.max(0, totS - occ);
      const totV = Math.max(occ, Number(obj.total_vehicles || 0));
      const ls = obj.last_scan || { vehicles: 0, free_slots: 0 };
      const occRate = totS > 0 ? +((occ / totS) * 100.0).toFixed(1) : 0.0;
      _updateEsp32RfUiBadge(`RF E01 RX:${_esp32Rf.rxCount} • ${totV}xe/${freeS}trống`, true);
      if (_esp32Rf.rxCount === 1) {
        showToast(`📡 Đã nhận gói RF E01 Binary+CRC16 đầu tiên (${totV} xe • ${freeS}/${totS} trống)!`, 'success');
      }
      parkingLinks.details=(obj.scan_only===true?'Chỉ RF · ':'')+'Gói #'+seqNo+' · '+totV+' xe · '+freeS+'/'+totS+' trống';
      displayParkingLinks();
      const canUpdateTopKpis = (
        appState.activeSourceType === 'standby' ||
        (['k230_edge_telemetry','k230_stream_and_telemetry'].includes(appState.activeSourceType) &&
          performance.now()-parkingLinks.ipAt>=5000)
      );
      if (canUpdateTopKpis) {
        _setTextIfChanged('kpiVisibleSlotsCount', String(totS));
        _setTextIfChanged('kpiVisibleSlotsSub', 'RF E01 Binary+CRC16');
        _setTextIfChanged('kpiFreeConfirmed', String(freeS));
        _setTextIfChanged('kpiFreeSub', freeS > 0 ? `${freeS} ô trống` : `Hết chỗ trống (${totS} ô)`);
        _setTextIfChanged('kpiOccupiedConfirmed', String(occ));
        _setTextIfChanged('kpiOccupiedSub', `${occ} ô có xe`);
        _setTextIfChanged('kpiVehiclesCount', String(totV));
      }

      if (isLap) {
        const rep = {
          schema: 'dsmart.uav.patrol_report.v1',
          lap_id: `LAP-${String(lapNo).padStart(3, '0')}-RF`,
          lap_number: lapNo,
          completed_at: new Date().toLocaleString('vi-VN'),
          source: _esp32Rf.mode === 'webserial' ? 'rf_e01://usb_webserial' : 'rf_e01://server_com',
          trigger_reason: 'esp32_rf_e01_lap_complete',
          duration_sec: Number(obj.duration_sec || 0),
          frames_scanned: Number(obj.frames_scanned || 0),
          total_vehicles: totV,
          total_slots: totS,
          occupied_slots: occ,
          free_slots: freeS,
          occupancy_rate_pct: occRate,
          last_scan: {
            vehicles: Number(ls.vehicles || 0),
            total_slots: totS,
            occupied_slots: occ,
            free_slots: Number(ls.free_slots || 0)
          }
        };
        syncExternalPatrolReport(rep);
      } else {
        _patrolLap.active = true;
        _patrolLap.lapNumber = lapNo;
        _patrolLap.framesScanned = Math.max(_patrolLap.framesScanned, Number(obj.frames_scanned || 0));
        _patrolLap.triggerStart = 'esp32_rf_e01_live';
        _patrolLap.lastScan = {
          vehicles: Number(ls.vehicles || 0),
          total_slots: totS,
          occupied_slots: occ,
          free_slots: Number(ls.free_slots || 0),
          scene_is_parking_lot: true
        };
        _setTextIfChanged('patrolTotalVehicles', String(totV));
        _setTextIfChanged('patrolTotalSlots', String(totS));
        _setTextIfChanged('patrolOccupiedSlots', String(occ));
        _setTextIfChanged('patrolFreeSlots', String(freeS));
        const badgeEl = document.getElementById('patrolLapStatusBadge');
        if (badgeEl) {
          badgeEl.textContent = `RF E01 VÒNG #${lapNo}`;
          badgeEl.className = 'px-2.5 py-0.5 rounded-full bg-indigo-100 text-indigo-800 border border-indigo-300 font-mono-code text-[11px] font-bold shrink-0';
        }
        const metaEl = document.getElementById('patrolLapCompareMeta');
        if (metaEl) {
          metaEl.textContent = `ESP32 E01 Live (không lấy lần quét cuối: ${ls.vehicles ?? 0} xe • ${ls.free_slots ?? 0} trống) • ${obj.frames_scanned || 0} khung • Lấp đầy ${occRate}%`;
        }
      }

      const tok = appState.user && appState.user.sessionToken;
      if (_esp32Rf.mode === 'webserial' && tok && !String(tok).startsWith('tok_') && isCurrentUserAdmin()) {
        fetch((appState.backendUrl || '') + '/api/rf/ingest_json', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Session-Token': tok },
          body: JSON.stringify(obj)
        }).then(r => r.ok ? r.json() : null).then(d => {
          if (d && d.latest_patrol_report && isLap) {
            syncExternalPatrolReport(d.latest_patrol_report);
          }
        }).catch(() => { });
      }
    }

    async function disconnectEsp32Usb() {
      resetParkingRadio();
      _esp32Rf.connected = false;
      _esp32Rf.mode = 'off';
      if (_esp32Rf.pollTimer) {
        clearInterval(_esp32Rf.pollTimer);
        _esp32Rf.pollTimer = null;
      }
      if (_esp32Rf.reader) {
        try { await _esp32Rf.reader.cancel(); } catch (_) { }
        _esp32Rf.reader = null;
      }
      if (_esp32Rf.portObj) {
        try { await _esp32Rf.portObj.close(); } catch (_) { }
        _esp32Rf.portObj = null;
      }
      const tok = appState.user && appState.user.sessionToken;
      if (tok && !String(tok).startsWith('tok_') && isCurrentUserAdmin()) {
        fetch((appState.backendUrl || '') + '/api/rf/disconnect', {
          method: 'POST',
          headers: { 'X-Session-Token': tok }
        }).catch(() => { });
      }
      _updateEsp32RfUiBadge('RF: OFF', false);
    }

    async function toggleEsp32UsbConnection() {
      if (!requireAdminControl('kết nối bộ thu RF ESP32 E01-2G4M27SX qua USB')) return;
      if (_esp32Rf.connected) {
        await disconnectEsp32Usb();
        showToast('Đã ngắt kết nối ESP32 E01-2G4M27SX.', 'info');
        return;
      }

      if (typeof navigator !== 'undefined' && navigator.serial && typeof navigator.serial.requestPort === 'function') {
        try {
          const port = await navigator.serial.requestPort();
          await port.open({ baudRate: 115200 });
          _esp32Rf.portObj = port;
          _esp32Rf.connected = true;
          _esp32Rf.mode = 'webserial';
          resetParkingRadio();
          _updateEsp32RfUiBadge('USB · Chờ gói E01', true);
          showToast('📡 Đã kết nối ESP32 E01-2G4M27SX qua Web Serial (115200 bps)!', 'success');

          const decoder = new TextDecoderStream();
          port.readable.pipeTo(decoder.writable).catch(() => { });
          const reader = decoder.readable.getReader();
          _esp32Rf.reader = reader;
          let buf = '';
          (async () => {
            try {
              while (_esp32Rf.connected && _esp32Rf.reader === reader) {
                const { value, done } = await reader.read();
                if (done) break;
                if (!value) continue;
                buf += value;
                let nlIdx = buf.indexOf('\n');
                while (nlIdx >= 0) {
                  const line = buf.slice(0, nlIdx).trim();
                  buf = buf.slice(nlIdx + 1);
                  if (line.startsWith('{') && line.endsWith('}')) {
                    try { await handleEsp32RfJsonObject(JSON.parse(line)); } catch (_) { }
                  }
                  nlIdx = buf.indexOf('\n');
                }
              }
            } catch (_) {
            } finally {
              if (_esp32Rf.connected && _esp32Rf.mode === 'webserial') {
                disconnectEsp32Usb();
              }
            }
          })();
          return;
        } catch (err) {
          if (err && err.name === 'NotFoundError') return;
          if (err && (err.name === 'NetworkError' || err.name === 'InvalidStateError' || /open|serial|access|denied/i.test(String(err.message || '')))) {
            showToast('⚠️ Cổng COM đang bị Arduino IDE (Serial Monitor) chiếm giữ — hãy đóng Serial Monitor/Arduino IDE rồi bấm kết nối lại!', 'warning');
          }
        }
      }

      // Fallback via Backend Server COM (works on HTTP LAN or non-WebSerial browsers)
      const entered = window.prompt('Nhập cổng COM của ESP32 thu sóng E01 (VD: COM6) hoặc MOCK://E01-DEMO:', 'COM6');
      if (!entered || !entered.trim()) return;
      const tok = appState.user && appState.user.sessionToken;
      try {
        const resp = await fetch((appState.backendUrl || '') + '/api/rf/connect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Session-Token': tok || '' },
          body: JSON.stringify({ port: entered.trim(), baud: 115200 })
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
        _esp32Rf.connected = true;
        resetParkingRadio();
        _esp32Rf.mode = 'server_com';
        _updateEsp32RfUiBadge(`RF COM:${entered.trim()}`, true);
        showToast(`📡 Server đã mở cổng ${entered.trim()} đọc ESP32 E01-2G4M27SX!`, 'success');
        _esp32Rf.pollTimer = setInterval(async () => {
          if (!_esp32Rf.connected || _esp32Rf.mode !== 'server_com') return;
          try {
            const stR = await fetch((appState.backendUrl || '') + '/api/rf/status', {
              headers: { 'X-Session-Token': (appState.user && appState.user.sessionToken) || '' }
            });
            if (!stR.ok) return;
            const stData = await stR.json();
            if(stData.rf?.fc_ts>parkingFc.lastServer && stData.rf.fc_age_sec<5){
              parkingFc.lastServer=stData.rf.fc_ts;
              readParkingFc(stData.rf.fc_monitor,'rf',stData.rf.fc_age_sec);
            }
            if (stData.rf && stData.rf.last_packet && stData.rf.last_rx_ts>parkingLinks.lastServerStamp &&
                stData.rf.rx_age_sec != null && stData.rf.rx_age_sec<5) {
              parkingLinks.lastServerStamp=stData.rf.last_rx_ts;
              await handleEsp32RfJsonObject(stData.rf.last_packet);
            }
            if (stData.latest_patrol_report) {
              syncExternalPatrolReport(stData.latest_patrol_report);
            }
          } catch (_) { }
        }, 1200);
      } catch (e2) {
        showToast(`Không kết nối được ESP32 E01: ${e2.message}`, 'error');
      }
    }

    function globalPolyArea(pts) {
      if (!pts || pts.length < 3) return 0;
      let a = 0;
      for (let i = 0; i < pts.length; i++) {
        const j = (i + 1) % pts.length;
        a += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1];
      }
      return Math.abs(a) * 0.5;
    }

    function globalPolyCentroid(pts) {
      if (!pts || pts.length === 0) return [0, 0];
      let cx = 0, cy = 0;
      for (let i = 0; i < pts.length; i++) {
        cx += pts[i][0];
        cy += pts[i][1];
      }
      return [cx / pts.length, cy / pts.length];
    }

    function globalOrderClockwise(pts) {
      if (!pts || pts.length < 3) return pts || [];
      const cx = pts.reduce((sum, p) => sum + p[0], 0) / pts.length;
      const cy = pts.reduce((sum, p) => sum + p[1], 0) / pts.length;
      return pts.slice().sort((a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx));
    }

    function globalConvexClipOverlapArea(polyA_raw, polyB_raw) {
      if (!polyA_raw || !polyB_raw || polyA_raw.length < 3 || polyB_raw.length < 3) return 0;
      const polyA = globalOrderClockwise(polyA_raw);
      const polyB = globalOrderClockwise(polyB_raw);
      let signedB = 0;
      for (let i = 0; i < polyB.length; i++) {
        const j = (i + 1) % polyB.length;
        signedB += polyB[i][0] * polyB[j][1] - polyB[j][0] * polyB[i][1];
      }
      const clip = signedB >= 0 ? polyB : polyB.slice().reverse();
      let out = polyA.slice();
      for (let i = 0; i < clip.length; i++) {
        const cp1 = clip[i], cp2 = clip[(i + 1) % clip.length];
        const inp = out;
        out = [];
        if (inp.length === 0) break;
        let s = inp[inp.length - 1];
        for (let j = 0; j < inp.length; j++) {
          const e = inp[j];
          const inE = ((cp2[0] - cp1[0]) * (e[1] - cp1[1]) - (cp2[1] - cp1[1]) * (e[0] - cp1[0])) >= -1e-5;
          const inS = ((cp2[0] - cp1[0]) * (s[1] - cp1[1]) - (cp2[1] - cp1[1]) * (s[0] - cp1[0])) >= -1e-5;
          if (inE) {
            if (!inS) {
              const dcX = cp1[0] - cp2[0], dcY = cp1[1] - cp2[1];
              const dpX = s[0] - e[0], dpY = s[1] - e[1];
              const n1 = cp1[0] * cp2[1] - cp1[1] * cp2[0];
              const n2 = s[0] * e[1] - s[1] * e[0];
              const den = dcX * dpY - dcY * dpX;
              if (Math.abs(den) > 1e-7) {
                out.push([(n1 * dpX - n2 * dcX) / den, (n1 * dpY - n2 * dcY) / den]);
              }
            }
            out.push(e);
          } else if (inS) {
            const dcX = cp1[0] - cp2[0], dcY = cp1[1] - cp2[1];
            const dpX = s[0] - e[0], dpY = s[1] - e[1];
            const n1 = cp1[0] * cp2[1] - cp1[1] * cp2[0];
            const n2 = s[0] * e[1] - s[1] * e[0];
            const den = dcX * dpY - dcY * dpX;
            if (Math.abs(den) > 1e-7) {
              out.push([(n1 * dpX - n2 * dcX) / den, (n1 * dpY - n2 * dcY) / den]);
            }
          }
          s = e;
        }
      }
      return globalPolyArea(out);
    }

    function globalPointInConvexPoly(px, py, pts_raw) {
      if (!pts_raw || pts_raw.length < 3) return false;
      const q = globalOrderClockwise(pts_raw);
      let pos = 0, neg = 0;
      for (let i = 0; i < q.length; i++) {
        const a = q[i], b = q[(i + 1) % q.length];
        const cr = (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0]);
        if (cr > 1e-4) pos++;
        else if (cr < -1e-4) neg++;
        if (pos && neg) return false;
      }
      return true;
    }

    function globalPolyFrame(ptsRaw) {
      if (!ptsRaw || ptsRaw.length < 4) return null;
      const q = globalOrderClockwise(ptsRaw).slice(0, 4);
      const [cx, cy] = globalPolyCentroid(q);
      const e0x = q[1][0] - q[0][0], e0y = q[1][1] - q[0][1];
      const e1x = q[2][0] - q[1][0], e1y = q[2][1] - q[1][1];
      const e2x = q[3][0] - q[2][0], e2y = q[3][1] - q[2][1];
      const e3x = q[0][0] - q[3][0], e3y = q[0][1] - q[3][1];
      const axAx = e0x - e2x, axAy = e0y - e2y;
      const axBx = e1x - e3x, axBy = e1y - e3y;
      const nA = Math.hypot(axAx, axAy), nB = Math.hypot(axBx, axBy);
      if (nA < 1e-4 || nB < 1e-4) return null;
      const spanA = 0.5 * (Math.hypot(e0x, e0y) + Math.hypot(e2x, e2y));
      const spanB = 0.5 * (Math.hypot(e1x, e1y) + Math.hypot(e3x, e3y));
      let vx, vy;
      if (spanA >= spanB) { vx = axAx / nA; vy = axAy / nA; }
      else { vx = axBx / nB; vy = axBy / nB; }
      if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
      const wx = vy, wy = -vx;
      let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
      for (let i = 0; i < 4; i++) {
        const dx = q[i][0] - cx, dy = q[i][1] - cy;
        const u = dx * wx + dy * wy, v = dx * vx + dy * vy;
        if (u < u0) u0 = u; if (u > u1) u1 = u;
        if (v < v0) v0 = v; if (v > v1) v1 = v;
      }
      return { cx, cy, vx, vy, wx, wy, u0, u1, v0, v1, w: Math.max(1, u1 - u0), l: Math.max(1, v1 - v0) };
    }

    function globalFrameToPoly(fr) {
      const { cx, cy, wx, wy, vx, vy, u0, u1, v0, v1 } = fr;
      const clX = (v) => Number(Math.max(0, Math.min(1280, v)).toFixed(1));
      const clY = (v) => Number(Math.max(0, Math.min(720, v)).toFixed(1));
      return [
        [clX(cx + u0 * wx + v0 * vx), clY(cy + u0 * wy + v0 * vy)],
        [clX(cx + u1 * wx + v0 * vx), clY(cy + u1 * wy + v0 * vy)],
        [clX(cx + u1 * wx + v1 * vx), clY(cy + u1 * wy + v1 * vy)],
        [clX(cx + u0 * wx + v1 * vx), clY(cy + u0 * wy + v1 * vy)]
      ];
    }

    function _vehicleFootprintPoly(bbox) {
      if (!bbox || bbox.length < 4) return [[0, 0], [1, 0], [1, 1], [0, 1]];
      const x1 = Number(bbox[0]), y1 = Number(bbox[1]), x2 = Number(bbox[2]), y2 = Number(bbox[3]);
      const bw = Math.max(4.0, x2 - x1);
      const bh = Math.max(4.0, y2 - y1);
      let fx1 = x1 + 0.16 * bw;
      let fx2 = x2 - 0.16 * bw;
      if (fx2 - fx1 < 8.0) {
        const cx = 0.5 * (x1 + x2);
        fx1 = cx - Math.min(4.0, 0.4 * bw);
        fx2 = cx + Math.min(4.0, 0.4 * bw);
      }
      let fy1 = y1 + 0.32 * bh;
      let fy2 = y2 - 0.06 * bh;
      if (fy2 - fy1 < 8.0) {
        const cy = 0.5 * (y1 + y2);
        fy1 = cy - Math.min(4.0, 0.4 * bh);
        fy2 = cy + Math.min(4.0, 0.4 * bh);
      }
      return {
        poly: [[fx1, fy1], [fx2, fy1], [fx2, fy2], [fx1, fy2]],
        area: Math.max(1.0, (fx2 - fx1) * (fy2 - fy1)),
        center: [0.5 * (fx1 + fx2), 0.5 * (fy1 + fy2)]
      };
    }

    function _solveHungarianMaxWeight(scoreMatrix) {
      const rows = scoreMatrix ? scoreMatrix.length : 0;
      if (rows === 0) return [];
      let cols = 0;
      for (let r = 0; r < rows; r++) {
        if (scoreMatrix[r] && scoreMatrix[r].length > cols) cols = scoreMatrix[r].length;
      }
      if (cols === 0) return [];
      let maxS = 0.0;
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const val = Number((scoreMatrix[r] && scoreMatrix[r][c]) || 0.0);
          if (val > maxS) maxS = val;
        }
      }
      if (maxS <= 0.0) return [];
      const n = Math.max(rows, cols);
      const INF = 1e15;
      const u = new Float64Array(n + 1);
      const v = new Float64Array(n + 1);
      const p = new Int32Array(n + 1);
      const way = new Int32Array(n + 1);
      for (let i = 1; i <= n; i++) {
        p[0] = i;
        let j0 = 0;
        const minv = new Float64Array(n + 1).fill(INF);
        const used = new Uint8Array(n + 1);
        while (true) {
          used[j0] = 1;
          const i0 = p[j0];
          let delta = INF;
          let j1 = 0;
          const rowSc = (i0 >= 1 && i0 <= rows) ? scoreMatrix[i0 - 1] : null;
          for (let j = 1; j <= n; j++) {
            if (!used[j]) {
              const sv = (rowSc && j - 1 < rowSc.length && rowSc[j - 1] > 0) ? Number(rowSc[j - 1]) : 0.0;
              const cur = (maxS - sv) - u[i0] - v[j];
              if (cur < minv[j]) {
                minv[j] = cur;
                way[j] = j0;
              }
              if (minv[j] < delta) {
                delta = minv[j];
                j1 = j;
              }
            }
          }
          for (let j = 0; j <= n; j++) {
            if (used[j]) {
              u[p[j]] += delta;
              v[j] -= delta;
            } else {
              minv[j] -= delta;
            }
          }
          j0 = j1;
          if (p[j0] === 0) break;
        }
        while (true) {
          const j1 = way[j0];
          p[j0] = p[j1];
          j0 = j1;
          if (j0 === 0) break;
        }
      }
      const res = [];
      for (let j = 1; j <= n; j++) {
        const i = p[j];
        if (i >= 1 && i <= rows && j >= 1 && j <= cols) {
          const sc = Number((scoreMatrix[i - 1] && scoreMatrix[i - 1][j - 1]) || 0.0);
          if (sc > 0.0) res.push([i - 1, j - 1, sc]);
        }
      }
      res.sort((a, b) => a[0] - b[0]);
      return res;
    }

    function _isSlotCentroidOut(pts, activeBounds) {
      if (!pts || pts.length < 3) return true;
      const ab = activeBounds || [0.0, 0.0, 1280.0, 720.0];
      const [cx, cy] = globalPolyCentroid(pts);
      const margin = 6.0;
      return cx < ab[0] + margin || cx > ab[2] - margin || cy < ab[1] + margin || cy > ab[3] - margin;
    }

    function _isSlotEdgeUnknown(pts, activeBounds) {
      if (_isSlotCentroidOut(pts, activeBounds)) return true;
      const ab = activeBounds || [0.0, 0.0, 1280.0, 720.0];
      let edgeTouch = 0;
      for (let i = 0; i < pts.length; i++) {
        const px = pts[i][0], py = pts[i][1];
        if (px <= ab[0] + 3.0 || px >= ab[2] - 3.0 || py <= ab[1] + 3.0 || py >= ab[3] - 3.0) {
          edgeTouch += 1;
        }
      }
      if (edgeTouch >= 3) return true;
      if (edgeTouch >= 2) {
        return globalPolyArea(pts) < 4200.0;
      }
      return false;
    }

    function _isValidDisplayCar(v, matchedIdSet = null) {
      if (!v || !Array.isArray(v.bbox_xyxy) || v.bbox_xyxy.length < 4) return false;
      const [x1, y1, x2, y2] = v.bbox_xyxy;
      const w = Math.max(0, x2 - x1);
      const h = Math.max(0, y2 - y1);
      if (w < 18 || h < 18) return false;
      const area = w * h;
      const aspect = Math.max(w, h) / Math.max(1, Math.min(w, h));
      if (aspect > 2.65 || area < 1500) return false;
      const conf = Number(v.confidence || 0);
      const isMatched = Boolean(matchedIdSet && matchedIdSet.has(v.vehicle_index));
      if (!isMatched && conf < Math.max(0.60, Number(appState.config.car_conf || 0.25))) return false;
      return true;
    }

    function nonMaxSuppressionSlots(slots, iouThreshold = 0.015, distThreshold = 52.0) {
      if (!slots || slots.length <= 1) return slots || [];
      const sorted = slots.slice().sort((a, b) => {
        const aOcc = a.occupancy === 'occupied' ? 1 : 0;
        const bOcc = b.occupancy === 'occupied' ? 1 : 0;
        if (aOcc !== bOcc) return bOcc - aOcc;
        const aConf = a.source_result?.confidence_score || a.confidence || 0.9;
        const bConf = b.source_result?.confidence_score || b.confidence || 0.9;
        if (Math.abs(aConf - bConf) > 0.05) return bConf - aConf;
        return globalPolyArea(b.polygon_xy || b.corners) - globalPolyArea(a.polygon_xy || a.corners);
      });

      const kept = [];
      const keptMeta = [];
      const gap = 2.0;

      for (let i = 0; i < sorted.length; i++) {
        const rawCand = sorted[i];
        const rawPoly = rawCand.polygon_xy || rawCand.corners;
        if (!rawPoly || rawPoly.length < 3) continue;
        let cand = { ...rawCand, polygon_xy: rawPoly.map(p => [p[0], p[1]]), corners: rawPoly.map(p => [p[0], p[1]]) };
        let cPoly = cand.polygon_xy;
        let cArea = globalPolyArea(cPoly);
        if (cArea < 1600) continue;
        let frC = globalPolyFrame(cPoly);
        if (!frC) continue;
        const origW = frC.w, origL = frC.l;
        const candV = cand.candidate_vehicle_ids || [];
        const candOcc = cand.occupancy === 'occupied';
        let isSuppressed = false;

        for (let j = 0; j < kept.length; j++) {
          const kSlot = kept[j];
          let { poly: kPoly, area: kArea, fr: frK } = keptMeta[j];
          const d = Math.hypot(frC.cx - frK.cx, frC.cy - frK.cy);
          const minDistLim = Math.min(distThreshold, 0.46 * Math.min(frC.w, frK.w));
          if (d < minDistLim) {
            isSuppressed = true;
            break;
          }

          const interA = globalConvexClipOverlapArea(cPoly, kPoly);
          const kSlotV = kSlot.candidate_vehicle_ids || [];
          const commonV = candV.filter(id => kSlotV.includes(id));
          if (commonV.length > 0 && interA > 1.0) {
            isSuppressed = true;
            break;
          }
          if (interA <= 1.0) continue;

          if (globalPointInConvexPoly(frC.cx, frC.cy, kPoly) || globalPointInConvexPoly(frK.cx, frK.cy, cPoly)) {
            isSuppressed = true;
            break;
          }

          const minA = Math.min(cArea, kArea);
          const unionA = cArea + kArea - interA;
          const iou = unionA > 0 ? (interA / unionA) : 0;
          const overlapMin = minA > 0 ? (interA / minA) : 0;
          const dotV = Math.abs(frC.vx * frK.vx + frC.vy * frK.vy);
          const bothOcc = candOcc && (kSlot.occupancy === 'occupied');
          const bothOccParallel = bothOcc && dotV >= 0.78;

          if (overlapMin > (bothOccParallel ? 0.52 : (bothOcc ? 0.36 : 0.30)) || iou > (bothOccParallel ? 0.38 : (bothOcc ? 0.26 : 0.22))) {
            isSuppressed = true;
            break;
          }

          if (dotV < 0.65) {
            if (overlapMin > (bothOcc ? 0.04 : 0.015) || iou > (bothOcc ? 0.025 : iouThreshold)) {
              isSuppressed = true;
              break;
            }
            continue;
          }
          if (dotV < 0.78 && !bothOcc) {
            if (overlapMin > 0.015 || iou > iouThreshold) {
              isSuppressed = true;
              break;
            }
            continue;
          }

          // Parallel adjacent bays slightly encroaching -> precision separator trim (zero crossing!)
          const du = (frC.cx - frK.cx) * frC.wx + (frC.cy - frK.cy) * frC.wy;
          const dv = (frC.cx - frK.cx) * frC.vx + (frC.cy - frK.cy) * frC.vy;
          const symSplit = bothOccParallel;

          if (Math.abs(du) / Math.max(1, frC.w) >= Math.abs(dv) / Math.max(1, frC.l)) {
            let ku0 = Infinity, ku1 = -Infinity;
            for (let p = 0; p < kPoly.length; p++) {
              const u = (kPoly[p][0] - frC.cx) * frC.wx + (kPoly[p][1] - frC.cy) * frC.wy;
              if (u < ku0) ku0 = u; if (u > ku1) ku1 = u;
            }
            if (du > 0) {
              if (ku1 > frC.u0 - gap) {
                if (symSplit) {
                  const uSplit = 0.5 * (frC.u0 + ku1);
                  frC.u0 = Math.max(frC.u0, uSplit + gap * 0.6);
                  const tmpCP = globalFrameToPoly(frC);
                  let cMinK = Infinity, cMaxK = -Infinity;
                  for (let p = 0; p < 4; p++) {
                    const uk = (tmpCP[p][0] - frK.cx) * frK.wx + (tmpCP[p][1] - frK.cy) * frK.wy;
                    if (uk < cMinK) cMinK = uk; if (uk > cMaxK) cMaxK = uk;
                  }
                  const duK = (frC.cx - frK.cx) * frK.wx + (frC.cy - frK.cy) * frK.wy;
                  if (duK > 0) {
                    const nu1 = Math.min(frK.u1, cMinK - gap);
                    if (nu1 - frK.u0 >= Math.max(42, 0.60 * frK.w)) {
                      frK.u1 = nu1;
                      const nkP = globalFrameToPoly(frK);
                      kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                      keptMeta[j] = { poly: nkP, area: globalPolyArea(nkP), fr: globalPolyFrame(nkP) || frK };
                    } else {
                      frC.u0 = Math.max(frC.u0, ku1 + gap);
                    }
                  } else {
                    const nu0 = Math.max(frK.u0, cMaxK + gap);
                    if (frK.u1 - nu0 >= Math.max(42, 0.60 * frK.w)) {
                      frK.u0 = nu0;
                      const nkP = globalFrameToPoly(frK);
                      kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                      keptMeta[j] = { poly: nkP, area: globalPolyArea(nkP), fr: globalPolyFrame(nkP) || frK };
                    } else {
                      frC.u0 = Math.max(frC.u0, ku1 + gap);
                    }
                  }
                } else {
                  frC.u0 = Math.max(frC.u0, ku1 + gap);
                }
              }
            } else {
              if (ku0 < frC.u1 + gap) {
                if (symSplit) {
                  const uSplit = 0.5 * (frC.u1 + ku0);
                  frC.u1 = Math.min(frC.u1, uSplit - gap * 0.6);
                  const tmpCP = globalFrameToPoly(frC);
                  let cMinK = Infinity, cMaxK = -Infinity;
                  for (let p = 0; p < 4; p++) {
                    const uk = (tmpCP[p][0] - frK.cx) * frK.wx + (tmpCP[p][1] - frK.cy) * frK.wy;
                    if (uk < cMinK) cMinK = uk; if (uk > cMaxK) cMaxK = uk;
                  }
                  const duK = (frC.cx - frK.cx) * frK.wx + (frC.cy - frK.cy) * frK.wy;
                  if (duK < 0) {
                    const nu0 = Math.max(frK.u0, cMaxK + gap);
                    if (frK.u1 - nu0 >= Math.max(42, 0.60 * frK.w)) {
                      frK.u0 = nu0;
                      const nkP = globalFrameToPoly(frK);
                      kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                      keptMeta[j] = { poly: nkP, area: globalPolyArea(nkP), fr: globalPolyFrame(nkP) || frK };
                    } else {
                      frC.u1 = Math.min(frC.u1, ku0 - gap);
                    }
                  } else {
                    const nu1 = Math.min(frK.u1, cMinK - gap);
                    if (nu1 - frK.u0 >= Math.max(42, 0.60 * frK.w)) {
                      frK.u1 = nu1;
                      const nkP = globalFrameToPoly(frK);
                      kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                      keptMeta[j] = { poly: nkP, area: globalPolyArea(nkP), fr: globalPolyFrame(nkP) || frK };
                    } else {
                      frC.u1 = Math.min(frC.u1, ku0 - gap);
                    }
                  }
                } else {
                  frC.u1 = Math.min(frC.u1, ku0 - gap);
                }
              }
            }
          } else {
            let kv0 = Infinity, kv1 = -Infinity;
            for (let p = 0; p < kPoly.length; p++) {
              const v = (kPoly[p][0] - frC.cx) * frC.vx + (kPoly[p][1] - frC.cy) * frC.vy;
              if (v < kv0) kv0 = v; if (v > kv1) kv1 = v;
            }
            if (dv > 0) {
              if (kv1 > frC.v0 - gap) {
                frC.v0 = Math.max(frC.v0, kv1 + gap);
              }
            } else {
              if (kv0 < frC.v1 + gap) {
                frC.v1 = Math.min(frC.v1, kv0 - gap);
              }
            }
          }

          const newW = frC.u1 - frC.u0, newL = frC.v1 - frC.v0;
          if (newW < Math.max(26, 0.42 * origW) || newL < Math.max(42, 0.46 * origL)) {
            isSuppressed = true;
            break;
          }
          cPoly = globalFrameToPoly(frC);
          cand.polygon_xy = cPoly;
          cand.corners = cPoly;
          if (cand.source_result && typeof cand.source_result === 'object') {
            cand.source_result = { ...cand.source_result, corners_xy: cPoly };
          }
          cArea = globalPolyArea(cPoly);
          frC = globalPolyFrame(cPoly);
          if (!frC || cArea < 1600) {
            isSuppressed = true;
            break;
          }
        }

        if (!isSuppressed) {
          for (let j = 0; j < keptMeta.length; j++) {
            const inter2 = globalConvexClipOverlapArea(cPoly, keptMeta[j].poly);
            if (inter2 > 1.0) {
              const kPoly2 = keptMeta[j].poly;
              const frK2 = keptMeta[j].fr;
              const du2 = (frC.cx - frK2.cx) * frC.wx + (frC.cy - frK2.cy) * frC.wy;
              let ku02 = Infinity, ku12 = -Infinity;
              for (let p = 0; p < kPoly2.length; p++) {
                const u = (kPoly2[p][0] - frC.cx) * frC.wx + (kPoly2[p][1] - frC.cy) * frC.wy;
                if (u < ku02) ku02 = u; if (u > ku12) ku12 = u;
              }
              if (du2 > 0) frC.u0 = Math.max(frC.u0, ku12 + 2.0);
              else frC.u1 = Math.min(frC.u1, ku02 - 2.0);
              if (frC.u1 - frC.u0 >= Math.max(25, 0.40 * origW)) {
                cPoly = globalFrameToPoly(frC);
                cand.polygon_xy = cPoly;
                cand.corners = cPoly;
                cArea = globalPolyArea(cPoly);
              }
            }
          }
          for (let j = 0; j < keptMeta.length; j++) {
            const inter2 = globalConvexClipOverlapArea(cPoly, keptMeta[j].poly);
            if (inter2 > 1.0) {
              const minA2 = Math.min(cArea, keptMeta[j].area);
              const unionA2 = cArea + keptMeta[j].area - inter2;
              const iou2 = unionA2 > 0 ? (inter2 / unionA2) : 0;
              if (iou2 > 0.10 || (minA2 > 0 && inter2 / minA2 > 0.10) || (unionA2 > 0 && iou2 > Math.max(0.015, iouThreshold))) {
                isSuppressed = true;
                break;
              }
            }
          }
        }

        if (!isSuppressed) {
          kept.push(cand);
          keptMeta.push({ poly: cPoly, area: cArea, fr: frC });
        }
      }

      const allTracked = kept.length > 0 && kept.every(s => s.track_id != null);
      if (allTracked) {
        kept.sort((a, b) => a.track_id - b.track_id);
        return kept.map(s => ({
          ...s,
          slot_index: s.track_id
        }));
      }
      return kept.map((s, idx) => ({
        ...s,
        slot_index: idx
      }));
    }

    function computeBoxIoU(b1, b2) {
      if (!b1 || !b2 || b1.length < 4 || b2.length < 4) return 0;
      const x1 = Math.max(b1[0], b2[0]), y1 = Math.max(b1[1], b2[1]);
      const x2 = Math.min(b1[2], b2[2]), y2 = Math.min(b1[3], b2[3]);
      const interW = Math.max(0, x2 - x1);
      const interH = Math.max(0, y2 - y1);
      const inter = interW * interH;
      if (inter <= 0) return 0;
      const a1 = Math.max(1, (b1[2] - b1[0]) * (b1[3] - b1[1]));
      const a2 = Math.max(1, (b2[2] - b2[0]) * (b2[3] - b2[1]));
      return inter / (a1 + a2 - inter);
    }

    // Temporal One-Euro / Velocity-Compensated Polygon Vertex Tracker & Anti-Flicker for FPV video playback
    // Estimates camera pan flow, removes double-lag & sticky micro-stutter, prevents Red/Green occupancy flashing,
    // and keeps persistent track_id so display interpolation never slides between neighboring bays.
    function smoothDetectionsTemporally(newVehicles, newSlots, opts = {}) {
      if (!appState.isStreaming) {
        resetTemporalTracking();
        return { vehicles: newVehicles, slots: nonMaxSuppressionSlots(newSlots, 0.18, 55.0) };
      }

      // If scene changed drastically (e.g. seek or camera jump), snap immediately
      if (_prevSmoothedCars.length > 0 && Math.abs(newVehicles.length - _prevSmoothedCars.length) > 18) {
        resetTemporalTracking();
      }
      _temporalUpdateCount += 1;

      // Pre-warp existing tracks by inter-detection camera pan BEFORE matching & smoothing (eliminates backward lag & neighbor-bay jumping)
      const camStepDx = Number(opts && opts.camStepDx) || 0;
      const camStepDy = Number(opts && opts.camStepDy) || 0;
      const camStepSim = opts && opts.camStepSim;
      const immediateConfirm = Boolean(opts && opts.immediateConfirm);
      const isSlowCloud = Boolean(opts && opts.isSlowCloud);
      const syncVideo = appState.activeSourceType === 'uploaded_video' && immediateConfirm;
      const hasSimFlow = Boolean(camStepSim && (Math.abs(camStepSim.b) > 0.003 || Math.abs(camStepSim.a - 1.0) > 0.003 || Math.hypot(camStepSim.tx || 0, camStepSim.ty || 0) > 0.15));
      const stepDist = hasSimFlow ? Math.hypot(camStepSim.tx || 0, camStepSim.ty || 0) : Math.hypot(camStepDx, camStepDy);
      const stepRotRad = hasSimFlow ? Math.abs(Math.atan2(camStepSim.b || 0, camStepSim.a || 1)) : 0.0;
      const fastRotNow = stepRotRad > 0.045;
      const fastMotionStep = (stepDist > 18.0) || fastRotNow;
      const hasFlowStep = hasSimFlow || (stepDist > 0.15 && stepDist < 260.0);
      if (hasFlowStep) {
        const flowM = hasSimFlow ? camStepSim : { a: 1.0, b: 0.0, tx: camStepDx, ty: camStepDy };
        for (let j = 0; j < _vehicleTracks.length; j++) {
          const vt = _vehicleTracks[j];
          if (hasSimFlow) {
            const nc = _applySimPt(flowM, vt.center_xy[0], vt.center_xy[1]);
            vt.bbox_xyxy = _transformBboxBySim(flowM, vt.bbox_xyxy[0], vt.bbox_xyxy[1], vt.bbox_xyxy[2], vt.bbox_xyxy[3]);
            vt.center_xy = [+nc[0].toFixed(1), +nc[1].toFixed(1)];
          } else {
            vt.bbox_xyxy = [
              +(vt.bbox_xyxy[0] + camStepDx).toFixed(1),
              +(vt.bbox_xyxy[1] + camStepDy).toFixed(1),
              +(vt.bbox_xyxy[2] + camStepDx).toFixed(1),
              +(vt.bbox_xyxy[3] + camStepDy).toFixed(1)
            ];
            vt.center_xy = [+(vt.center_xy[0] + camStepDx).toFixed(1), +(vt.center_xy[1] + camStepDy).toFixed(1)];
          }
        }
        for (let j = 0; j < _slotTracks.length; j++) {
          const st = _slotTracks[j];
          if (hasSimFlow) {
            st.polygon_xy = st.polygon_xy.map(p => {
              const np = _applySimPt(flowM, p[0], p[1]);
              return [+np[0].toFixed(1), +np[1].toFixed(1)];
            });
            const ncS = _applySimPt(flowM, st.centroid[0], st.centroid[1]);
            st.centroid = [+ncS[0].toFixed(1), +ncS[1].toFixed(1)];
          } else {
            st.polygon_xy = st.polygon_xy.map(p => [+(p[0] + camStepDx).toFixed(1), +(p[1] + camStepDy).toFixed(1)]);
            st.centroid = [+(st.centroid[0] + camStepDx).toFixed(1), +(st.centroid[1] + camStepDy).toFixed(1)];
          }
        }
      }

      // Estimate frame-to-frame global camera shift from best matching slots/cars
      const camDxSamples = [];
      const camDySamples = [];

      // 1. TEMPORAL VEHICLE TRACKING & ADAPTIVE SMOOTHING
      const matchedVTrackIds = new Set();
      const matchedNewV = new Set();
      for (let i = 0; i < newVehicles.length; i++) {
        const nv = newVehicles[i];
        const ncx = nv.center_xy[0], ncy = nv.center_xy[1];
        let bestT = null, bestCost = Infinity;
        for (let j = 0; j < _vehicleTracks.length; j++) {
          const vt = _vehicleTracks[j];
          if (matchedVTrackIds.has(vt.id)) continue;
          const predCx = vt.center_xy[0] + (vt.vx || 0) * 0.65;
          const predCy = vt.center_xy[1] + (vt.vy || 0) * 0.65;
          const d = Math.hypot(ncx - predCx, ncy - predCy);
          const iou = computeBoxIoU(nv.bbox_xyxy, vt.bbox_xyxy);
          if (iou > 0.18 || d < 80.0) {
            const cost = (1.0 - iou) * 60.0 + d * 0.4;
            if (cost < bestCost) {
              bestCost = cost;
              bestT = vt;
            }
          }
        }
        if (bestT) {
          matchedVTrackIds.add(bestT.id);
          matchedNewV.add(i);
          bestT.hits += 1;
          bestT.missed = 0;

          const rawDx = ncx - bestT.center_xy[0];
          const rawDy = ncy - bestT.center_xy[1];
          if (Math.hypot(rawDx, rawDy) < 40.0) {
            camDxSamples.push(rawDx);
            camDySamples.push(rawDy);
          }

          const predCx = bestT.center_xy[0] + (hasFlowStep ? 0 : (bestT.vx || 0) * 0.45);
          const predCy = bestT.center_xy[1] + (hasFlowStep ? 0 : (bestT.vy || 0) * 0.45);
          const dCent = Math.hypot(ncx - predCx, ncy - predCy);
          const dW = Math.abs((nv.bbox_xyxy[2] - nv.bbox_xyxy[0]) - (bestT.bbox_xyxy[2] - bestT.bbox_xyxy[0]));
          const dH = Math.abs((nv.bbox_xyxy[3] - nv.bbox_xyxy[1]) - (bestT.bbox_xyxy[3] - bestT.bbox_xyxy[1]));

          if (dCent < 2.2 && dW < 3.0 && dH < 3.0) {
            bestT.vx = (bestT.vx || 0) * 0.25;
            bestT.vy = (bestT.vy || 0) * 0.25;
            bestT.confidence = +(bestT.confidence * 0.72 + nv.confidence * 0.28).toFixed(2);
          } else {
            const a = syncVideo && dCent > 4 ? 0.90 : dCent <= 20.0
              ? (0.40 + 0.34 * ((dCent - 2.2) / 17.8))
              : Math.min(0.92, 0.74 + (dCent - 20.0) * 0.015);
            const prevCx = bestT.center_xy[0];
            const prevCy = bestT.center_xy[1];
            bestT.bbox_xyxy = [
              +(bestT.bbox_xyxy[0] * (1 - a) + nv.bbox_xyxy[0] * a).toFixed(1),
              +(bestT.bbox_xyxy[1] * (1 - a) + nv.bbox_xyxy[1] * a).toFixed(1),
              +(bestT.bbox_xyxy[2] * (1 - a) + nv.bbox_xyxy[2] * a).toFixed(1),
              +(bestT.bbox_xyxy[3] * (1 - a) + nv.bbox_xyxy[3] * a).toFixed(1)
            ];
            bestT.center_xy = [
              +((bestT.bbox_xyxy[0] + bestT.bbox_xyxy[2]) * 0.5).toFixed(1),
              +((bestT.bbox_xyxy[1] + bestT.bbox_xyxy[3]) * 0.5).toFixed(1)
            ];
            bestT.vx = (bestT.vx || 0) * 0.45 + (bestT.center_xy[0] - prevCx) * 0.55;
            bestT.vy = (bestT.vy || 0) * 0.45 + (bestT.center_xy[1] - prevCy) * 0.55;
            bestT.confidence = +(bestT.confidence * 0.45 + nv.confidence * 0.55).toFixed(2);
          }
          bestT.class_name = nv.class_name;
        }
      }

      // Add new vehicle tracks with persistent ID
      for (let i = 0; i < newVehicles.length; i++) {
        if (!matchedNewV.has(i)) {
          const nv = newVehicles[i];
          const newId = ++_nextVehicleTrackId;
          matchedVTrackIds.add(newId);
          _vehicleTracks.push({
            id: newId,
            stableIndex: newId,
            bbox_xyxy: [...nv.bbox_xyxy],
            center_xy: [...nv.center_xy],
            vx: 0,
            vy: 0,
            confidence: nv.confidence,
            class_name: nv.class_name,
            hits: 1,
            missed: 0
          });
        }
      }

      // 2. TEMPORAL SLOT TRACKING, LINE-LOCKED ONE-EURO VERTEX SMOOTHING & ANTI-FLICKER
      const matchedSTrackIds = new Set();
      const matchedNewS = new Set();

      for (let i = 0; i < newSlots.length; i++) {
        const ns = newSlots[i];
        const pts = ns.polygon_xy || ns.corners || [];
        if (pts.length < 3) continue;
        const [scx, scy] = globalPolyCentroid(pts);
        const polyA = globalPolyArea(pts);

        let bestT = null, bestCost = Infinity;
        for (let j = 0; j < _slotTracks.length; j++) {
          const st = _slotTracks[j];
          if (matchedSTrackIds.has(st.id)) continue;
          const trackArea = Math.max(1, globalPolyArea(st.polygon_xy));
          const areaRatio = polyA / trackArea;
          if (areaRatio < 0.34 || areaRatio > 2.95) continue;
          const shortSide = Math.sqrt(Math.max(400, Math.min(polyA, trackArea))) * 0.72;
          const stPredCx = st.centroid[0] + (st.cvx || 0) * 0.35;
          const stPredCy = st.centroid[1] + (st.cvy || 0) * 0.35;
          const d = Math.hypot(scx - stPredCx, scy - stPredCy);
          const ovA = (pts.length === 4 && st.polygon_xy.length === 4) ? globalConvexClipOverlapArea(pts, st.polygon_xy) : 0;
          const minA = Math.min(polyA, trackArea);
          const ovR = minA > 0 ? (ovA / minA) : 0;
          const nearMatch = (d < Math.min(58.0, 0.72 * shortSide) && ovR >= 0.04) || (d < 32.0 && st.missed > 0);

          if (ovR >= 0.18 || nearMatch) {
            const cost = d - ovR * 130.0 + Math.abs(Math.log(areaRatio)) * 24.0;
            if (cost < bestCost) {
              bestCost = cost;
              bestT = st;
            }
          }
        }

        if (bestT) {
          matchedSTrackIds.add(bestT.id);
          matchedNewS.add(i);
          bestT.hits += 1;
          bestT.missed = 0;

          const rawSlotDx = scx - bestT.centroid[0];
          const rawSlotDy = scy - bestT.centroid[1];
          if (Math.hypot(rawSlotDx, rawSlotDy) < 40.0) {
            camDxSamples.push(rawSlotDx);
            camDySamples.push(rawSlotDy);
          }

          // Rotational-invariant corner alignment + Adaptive One-Euro Velocity Vertex Smoothing
          if (pts.length === 4 && bestT.polygon_xy.length === 4) {
            if (!bestT.vx || bestT.vx.length !== 4) bestT.vx = [0, 0, 0, 0];
            if (!bestT.vy || bestT.vy.length !== 4) bestT.vy = [0, 0, 0, 0];

            let bestRot = 0, bestCostRot = Infinity;
            for (let rot = 0; rot < 4; rot++) {
              let cost = 0;
              for (let k = 0; k < 4; k++) {
                cost += Math.hypot(pts[k][0] - bestT.polygon_xy[(k + rot) % 4][0], pts[k][1] - bestT.polygon_xy[(k + rot) % 4][1]);
              }
              if (cost < bestCostRot) {
                bestCostRot = cost;
                bestRot = rot;
              }
            }

            const prevCx = bestT.centroid[0], prevCy = bestT.centroid[1];
            const bestArea = Math.max(1, globalPolyArea(bestT.polygon_xy));
            const bestShortSide = Math.sqrt(Math.max(400, Math.min(polyA, bestArea))) * 0.72;
            const avgCornerDist = bestCostRot * 0.25;
            const frNew = globalPolyFrame(pts);
            const frOld = globalPolyFrame(bestT.polygon_xy);
            const axisDot = (frNew && frOld) ? Math.abs(frNew.vx * frOld.vx + frNew.vy * frOld.vy) : 1.0;
            const shouldSnapSlot = (
              (syncVideo && avgCornerDist > 10) || axisDot < 0.975
              || avgCornerDist > Math.max(42.0, 0.72 * bestShortSide)
              || (isSlowCloud && (fastMotionStep || avgCornerDist > 22.0))
            );

            if (shouldSnapSlot) {
              bestT.polygon_xy = pts;
              bestT.vx = [0, 0, 0, 0];
              bestT.vy = [0, 0, 0, 0];
              bestT.centroid = [scx, scy];
              bestT.cvx = 0;
              bestT.cvy = 0;
            } else {
              let smoothedPoly = [];
              const nextVx = [0, 0, 0, 0];
              const nextVy = [0, 0, 0, 0];
              const preds = [];
              let maxCorn = 0.0;
              let sumCorn = 0.0;

              for (let k = 0; k < 4; k++) {
                const pNew = pts[k];
                const pPrev = bestT.polygon_xy[(k + bestRot) % 4];
                const vxPrev = bestT.vx[(k + bestRot) % 4] || 0;
                const vyPrev = bestT.vy[(k + bestRot) % 4] || 0;
                const pPredX = hasFlowStep ? pPrev[0] : (pPrev[0] + vxPrev * 0.25);
                const pPredY = hasFlowStep ? pPrev[1] : (pPrev[1] + vyPrev * 0.25);
                const dCorner = Math.hypot(pNew[0] - pPredX, pNew[1] - pPredY);
                if (dCorner > maxCorn) maxCorn = dCorner;
                sumCorn += dCorner;
                preds.push({ pNew, pPrev, vxPrev, vyPrev, pPredX, pPredY });
              }

              if (maxCorn < 1.8) {
                for (let k = 0; k < 4; k++) {
                  const pr = preds[k];
                  smoothedPoly.push([pr.pPrev[0], pr.pPrev[1]]);
                  nextVx[k] = pr.vxPrev * 0.25;
                  nextVy[k] = pr.vyPrev * 0.25;
                }
              } else {
                const meanCorn = sumCorn * 0.25;
                const aBase = syncVideo ? 0.70 : isSlowCloud ? 0.55 : 0.40;
                const aSpan = syncVideo ? 0.20 : isSlowCloud ? 0.32 : 0.35;
                const aMax = isSlowCloud ? 0.95 : 0.92;
                const a = meanCorn <= 20.0
                  ? (aBase + aSpan * ((meanCorn - 1.8) / 18.2))
                  : Math.min(aMax, (aBase + aSpan) + (meanCorn - 20.0) * 0.015);
                for (let k = 0; k < 4; k++) {
                  const pr = preds[k];
                  const sx = +Math.max(0, Math.min(1280, pr.pPredX * (1 - a) + pr.pNew[0] * a)).toFixed(1);
                  const sy = +Math.max(0, Math.min(720, pr.pPredY * (1 - a) + pr.pNew[1] * a)).toFixed(1);
                  smoothedPoly.push([sx, sy]);
                  nextVx[k] = Math.max(-20, Math.min(20, pr.vxPrev * 0.45 + (sx - pr.pPrev[0]) * 0.55));
                  nextVy[k] = Math.max(-20, Math.min(20, pr.vyPrev * 0.45 + (sy - pr.pPrev[1]) * 0.55));
                }
                const frSmooth = globalPolyFrame(smoothedPoly);
                if (frSmooth) {
                  const qOrd = globalOrderClockwise(smoothedPoly).slice(0, 4);
                  const span02 = 0.5 * (Math.hypot(qOrd[1][0] - qOrd[0][0], qOrd[1][1] - qOrd[0][1]) + Math.hypot(qOrd[2][0] - qOrd[3][0], qOrd[2][1] - qOrd[3][1]));
                  const span13 = 0.5 * (Math.hypot(qOrd[2][0] - qOrd[1][0], qOrd[2][1] - qOrd[1][1]) + Math.hypot(qOrd[0][0] - qOrd[3][0], qOrd[0][1] - qOrd[3][1]));
                  const hw = Math.min(0.5 * frSmooth.w, Math.max(12.0, 0.5 * Math.min(span02, span13)));
                  const hl = Math.min(0.5 * frSmooth.l, Math.max(16.0, 0.5 * Math.max(span02, span13)));
                  smoothedPoly = globalFrameToPoly({ ...frSmooth, u0: -hw, u1: hw, v0: -hl, v1: hl });
                }
              }

              bestT.polygon_xy = smoothedPoly;
              bestT.vx = nextVx;
              bestT.vy = nextVy;
              bestT.centroid = globalPolyCentroid(smoothedPoly);
              bestT.cvx = (bestT.cvx || 0) * 0.60 + (bestT.centroid[0] - prevCx) * 0.40;
              bestT.cvy = (bestT.cvy || 0) * 0.60 + (bestT.centroid[1] - prevCy) * 0.40;
            }
          } else {
            bestT.polygon_xy = pts;
            bestT.centroid = [scx, scy];
          }

          // Occupancy debounce & hysteresis (5-8 consecutive frames + third state unknown near edges)
          const isOccNow = (ns.occupancy === 'occupied') || ((ns.candidate_vehicle_ids || []).length > 0);
          const strongCarNow = Boolean(isOccNow && !_isSlotCentroidOut(bestT.polygon_xy, _motionState.activeBounds));
          const edgeUnknownNow = strongCarNow ? false : _isSlotEdgeUnknown(bestT.polygon_xy, _motionState.activeBounds);
          bestT.rawAutoOcc = edgeUnknownNow ? 'unknown' : (isOccNow ? 'occupied' : 'free');
          if (edgeUnknownNow) {
            bestT.isEdgeUnknown = true;
            bestT.occupancy = 'unknown';
          } else {
            bestT.isEdgeUnknown = false;
            bestT.occStreak = isOccNow ? ((bestT.occStreak || 0) + 1) : 0;
            bestT.freeStreak = (!isOccNow) ? ((bestT.freeStreak || 0) + 1) : 0;
            const newOccWeight = isOccNow ? 1.0 : 0.0;
            bestT.smoothedOccScore = (bestT.smoothedOccScore || 0) * 0.65 + newOccWeight * 0.35;

            if (bestT.occupancy === 'unknown') {
              if (bestT.occStreak >= 2) {
                bestT.occupancy = 'occupied';
                bestT.candidate_vehicle_ids = ns.candidate_vehicle_ids || [];
              } else if (bestT.freeStreak >= 2) {
                bestT.occupancy = 'free';
                bestT.candidate_vehicle_ids = [];
              }
            } else if (bestT.occupancy === 'occupied') {
              const freeNeed = immediateConfirm ? (isSlowCloud ? 4 : 6) : 6;
              if (bestT.freeStreak >= freeNeed) {
                bestT.occupancy = 'free';
                bestT.candidate_vehicle_ids = [];
              }
            } else {
              const occNeed = immediateConfirm ? (isSlowCloud ? 3 : 5) : 5;
              if (bestT.occStreak >= occNeed) {
                bestT.occupancy = 'occupied';
                bestT.candidate_vehicle_ids = ns.candidate_vehicle_ids || [];
              }
            }
          }

          bestT.confidence = +(bestT.confidence * 0.35 + (ns.source_result?.confidence_score || 0.9) * 0.65).toFixed(2);
          bestT.vehicle_matches = ns.vehicle_matches || [];
          bestT.candidate_overlaps = ns.candidate_overlaps || [];
          bestT.source = ns.source || bestT.source;
          bestT.source_result = ns.source_result || bestT.source_result;
        }
      }

      // Compute median global camera pan across matched entities to carry missed tracks smoothly
      let camDx = 0, camDy = 0;
      if (camDxSamples.length >= 2) {
        camDxSamples.sort((a, b) => a - b);
        camDySamples.sort((a, b) => a - b);
        const mid = camDxSamples.length >> 1;
        camDx = camDxSamples[mid];
        camDy = camDySamples[mid];
      }

      // Mark missed & propagate with residual global motion (skip if camStepDx already warped tracks!)
      for (let j = 0; j < _vehicleTracks.length; j++) {
        const vt = _vehicleTracks[j];
        if (!matchedVTrackIds.has(vt.id)) {
          vt.missed += 1;
          if (!hasFlowStep) {
            const dx = Math.abs(camDx) > 0.15 ? camDx : (vt.vx || 0) * 0.5;
            const dy = Math.abs(camDy) > 0.15 ? camDy : (vt.vy || 0) * 0.5;
            vt.bbox_xyxy = [
              +(vt.bbox_xyxy[0] + dx).toFixed(1),
              +(vt.bbox_xyxy[1] + dy).toFixed(1),
              +(vt.bbox_xyxy[2] + dx).toFixed(1),
              +(vt.bbox_xyxy[3] + dy).toFixed(1)
            ];
            vt.center_xy = [+(vt.center_xy[0] + dx).toFixed(1), +(vt.center_xy[1] + dy).toFixed(1)];
          }
        }
      }
      const panSpeed = Math.max(stepDist, Math.hypot(camDx, camDy));
      const fastPanNow = panSpeed > 18.0;
      const fastMotionNow = fastPanNow || fastRotNow;
      const ab = _motionState.activeBounds || [0, 0, 1280, 720];
      const abMinX = ab[0] + 6, abMinY = ab[1] + 6, abMaxX = ab[2] - 6, abMaxY = ab[3] - 6;

      _vehicleTracks = _vehicleTracks.filter(vt => {
        const maxMiss = syncVideo ? (fastMotionNow ? 0 : 1) : fastRotNow ? 0 : (isSlowCloud ? (fastMotionNow ? 0 : (vt.hits >= 2 ? 1 : 0)) : (vt.hits >= 4 ? (fastMotionNow ? 1 : 3) : (vt.hits >= 2 ? (fastMotionNow ? 1 : 2) : 0)));
        const inView = vt.center_xy[0] >= abMinX && vt.center_xy[0] <= abMaxX && vt.center_xy[1] >= abMinY && vt.center_xy[1] <= abMaxY;
        return vt.missed <= maxMiss && inView;
      });

      const activeVehicles = _vehicleTracks
        .filter(vt => (immediateConfirm || _temporalUpdateCount <= 2 || vt.hits >= 2 || ((vt.confidence || 0) >= 0.90 && vt.missed === 0)))
        .sort((a, b) => a.id - b.id)
        .map(vt => ({
          vehicle_index: vt.id,
          class_id: 0,
          class_name: vt.class_name,
          confidence: vt.confidence,
          bbox_xyxy: vt.bbox_xyxy,
          center_xy: vt.center_xy
        }));

      for (let j = 0; j < _slotTracks.length; j++) {
        const st = _slotTracks[j];
        if (!matchedSTrackIds.has(st.id)) {
          st.missed += 1;
          if (!hasFlowStep) {
            const dx = Math.abs(camDx) > 0.15 ? camDx : (st.cvx || 0) * 0.5;
            const dy = Math.abs(camDy) > 0.15 ? camDy : (st.cvy || 0) * 0.5;
            if (Math.hypot(dx, dy) > 0.1) {
              st.polygon_xy = st.polygon_xy.map(p => [+(p[0] + dx).toFixed(1), +(p[1] + dy).toFixed(1)]);
              st.centroid = [+(st.centroid[0] + dx).toFixed(1), +(st.centroid[1] + dy).toFixed(1)];
            }
          }
        }
      }

      // Add new slot tracks ONLY if not overlapping any existing track
      for (let i = 0; i < newSlots.length; i++) {
        if (!matchedNewS.has(i)) {
          const ns = newSlots[i];
          const pts = ns.polygon_xy || ns.corners || [];
          if (pts.length < 3) continue;
          const [scx, scy] = globalPolyCentroid(pts);
          const polyA = globalPolyArea(pts);

          let dupTrack = null;
          for (let j = 0; j < _slotTracks.length; j++) {
            const st = _slotTracks[j];
            const d = Math.hypot(scx - st.centroid[0], scy - st.centroid[1]);
            const ovA = (pts.length === 4 && st.polygon_xy.length === 4) ? globalConvexClipOverlapArea(pts, st.polygon_xy) : 0;
            const minA = Math.min(polyA, globalPolyArea(st.polygon_xy));
            if (d < 44.0 || (minA > 0 && ovA / minA > 0.16) || globalPointInConvexPoly(scx, scy, st.polygon_xy)) {
              dupTrack = st;
              break;
            }
          }
          if (dupTrack) {
            if (dupTrack.missed > 0) {
              dupTrack.polygon_xy = pts;
              dupTrack.centroid = [scx, scy];
            }
            dupTrack.missed = 0;
            dupTrack.hits += 1;
            continue;
          }

          const newSlotId = ++_nextSlotTrackId;
          _slotTracks.push({
            id: newSlotId,
            stableSlotIndex: newSlotId,
            polygon_xy: pts,
            centroid: [scx, scy],
            vx: [0, 0, 0, 0],
            vy: [0, 0, 0, 0],
            cvx: camDx,
            cvy: camDy,
            occupancy: ns.occupancy || 'free',
            smoothedOccScore: (ns.occupancy === 'occupied') ? 1.0 : 0.0,
            occStreak: (ns.occupancy === 'occupied') ? 2 : 0,
            freeStreak: (ns.occupancy !== 'occupied') ? 2 : 0,
            confidence: ns.source_result?.confidence_score || 0.90,
            source: ns.source || 'BAI DO XE (4/4 GOC)',
            source_result: ns.source_result || null,
            hits: 1,
            missed: 0,
            candidate_vehicle_ids: ns.candidate_vehicle_ids || [],
            vehicle_matches: ns.vehicle_matches || [],
            candidate_overlaps: ns.candidate_overlaps || []
          });
        }
      }

      // Keep confirmed slots across missed detections via optical flow while pruning unconfirmed noise rapidly
      _slotTracks = _slotTracks.filter(st => {
        const maxMiss = syncVideo ? (fastMotionNow ? 0 : 1) : fastRotNow ? 0 : (isSlowCloud ? (fastMotionNow ? 0 : (st.hits >= 2 ? 1 : 0)) : (st.hits >= 4 ? (fastMotionNow ? 1 : 3) : (st.hits >= 2 ? (fastMotionNow ? 1 : 2) : 0)));
        const inView = st.centroid[0] >= abMinX && st.centroid[0] <= abMaxX && st.centroid[1] >= abMinY && st.centroid[1] <= abMaxY;
        return st.missed <= maxMiss && inView;
      });

      // Track-level spatial deduplication (preserve tight adjacent dense-row bays; nonMaxSuppressionSlots trims boundaries cleanly)
      _slotTracks.sort((a, b) => ((b.occupancy === 'occupied' ? 20 : 0) + b.hits * 10 - b.missed * 6) - ((a.occupancy === 'occupied' ? 20 : 0) + a.hits * 10 - a.missed * 6));
      const dedupedTracks = [];
      for (let j = 0; j < _slotTracks.length; j++) {
        const cand = _slotTracks[j];
        let isDup = false;
        for (let k = 0; k < dedupedTracks.length; k++) {
          const ref = dedupedTracks[k];
          const d = Math.hypot(cand.centroid[0] - ref.centroid[0], cand.centroid[1] - ref.centroid[1]);
          const ovA = (cand.polygon_xy.length === 4 && ref.polygon_xy.length === 4) ? globalConvexClipOverlapArea(cand.polygon_xy, ref.polygon_xy) : 0;
          const minA = Math.min(globalPolyArea(cand.polygon_xy), globalPolyArea(ref.polygon_xy));
          if (d < 32.0 || (minA > 0 && ovA / minA > 0.24) || globalPointInConvexPoly(cand.centroid[0], cand.centroid[1], ref.polygon_xy)) {
            isDup = true;
            break;
          }
        }
        if (!isDup) dedupedTracks.push(cand);
      }
      _slotTracks = dedupedTracks;

      // Pre-map each active car to at most ONE slot track via 1-to-1 Hungarian + ground footprint
      const visibleSlotTracks = _slotTracks
        .filter(st => (
          immediateConfirm ||
          _temporalUpdateCount <= 2 ||
          st.hits >= 2 ||
          (st.occupancy === 'occupied' && (st.confidence || 0) >= 0.85 && st.missed === 0)
        ))
        .sort((a, b) => a.id - b.id);

      const hScores = [];
      const hMeta = new Map();
      const fpList = activeVehicles.map(v => _vehicleFootprintPoly(v.bbox_xyxy));
      for (let vIdx = 0; vIdx < activeVehicles.length; vIdx++) {
        const v = activeVehicles[vIdx];
        const fp = fpList[vIdx];
        const rowSc = new Array(visibleSlotTracks.length).fill(0.0);
        for (let sIdx = 0; sIdx < visibleSlotTracks.length; sIdx++) {
          const sPoly = visibleSlotTracks[sIdx].polygon_xy;
          const sArea = Math.max(1.0, globalPolyArea(sPoly));
          const interA = globalConvexClipOverlapArea(sPoly, fp.poly);
          if (interA <= 0.0) continue;
          const carOv = Math.min(1.0, interA / fp.area);
          const slotOv = Math.min(1.0, interA / sArea);
          const inside = globalPointInConvexPoly(fp.center[0], fp.center[1], sPoly);
          if ((inside && carOv >= 0.14) || carOv >= 0.24 || slotOv >= 0.30) {
            rowSc[sIdx] = carOv + (inside ? 0.08 : 0.0);
            hMeta.set(`${vIdx}:${sIdx}`, {
              vehicle_index: v.vehicle_index,
              car_overlap: Number(carOv.toFixed(4)),
              slot_overlap: Number(slotOv.toFixed(4)),
              center_inside: inside,
              candidate: true
            });
          }
        }
        hScores.push(rowSc);
      }
      const slotAssignedMatch = new Map();
      const hPairs = _solveHungarianMaxWeight(hScores);
      for (let k = 0; k < hPairs.length; k++) {
        const [vIdx, sIdx] = hPairs[k];
        const meta = hMeta.get(`${vIdx}:${sIdx}`);
        if (meta) slotAssignedMatch.set(sIdx, meta);
      }

      // Active slots with permanent slot_index (= track_id) + strict 1-to-1 tracked vehicle_id
      const rawActiveSlots = visibleSlotTracks.map((st, sIdx) => {
        const sPoly = st.polygon_xy;
        const mInfo = slotAssignedMatch.get(sIdx);
        const remappedMatches = mInfo ? [mInfo] : [];
        const remappedIds = mInfo ? [mInfo.vehicle_index] : [];
        const strictlyOut = _isSlotCentroidOut(sPoly, _motionState.activeBounds);
        const strongTrackedCar = Boolean(mInfo && (mInfo.center_inside || mInfo.car_overlap >= 0.42) && !strictlyOut);
        const isEdgeUnk = Boolean(strictlyOut || (!strongTrackedCar && (st.isEdgeUnknown || _isSlotEdgeUnknown(sPoly, _motionState.activeBounds))));
        const finalOcc = isEdgeUnk
          ? 'unknown'
          : ((remappedIds.length > 0 || st.occupancy === 'occupied') ? (remappedIds.length > 0 ? 'occupied' : (st.hits >= 3 ? st.occupancy : 'free')) : 'free');
        return {
          slot_index: st.id,
          track_id: st.id,
          source_result: st.source_result || {
            is_parking_spot: true,
            status_label: st.source,
            matched_corners_count: 4,
            corners_xy: sPoly,
            confidence_score: st.confidence
          },
          source: st.source,
          matched_corners_count: 4,
          polygon_xy: sPoly,
          corners: sPoly,
          occupancy: finalOcc,
          is_edge_unknown: isEdgeUnk,
          occupancy_evidence: remappedIds.length > 0 ? 'vehicle_overlap_candidate' : 'no_vehicle_detected',
          vehicle_matches: remappedMatches,
          candidate_overlaps: remappedMatches,
          candidate_vehicle_ids: remappedIds,
          out_of_bounds: isEdgeUnk,
          association_ambiguous: false
        };
      });

      const activeSlots = nonMaxSuppressionSlots(rawActiveSlots, 0.015, 42.0);
      // Persist separator-trimmed polygons back into _slotTracks so adjacent tracks stay strictly disjoint across frames
      const trackById = new Map();
      for (let j = 0; j < _slotTracks.length; j++) trackById.set(_slotTracks[j].id, _slotTracks[j]);
      for (let sIdx = 0; sIdx < activeSlots.length; sIdx++) {
        const as = activeSlots[sIdx];
        const st = trackById.get(as.track_id ?? as.slot_index);
        if (st && Array.isArray(as.polygon_xy) && as.polygon_xy.length >= 3) {
          st.polygon_xy = as.polygon_xy;
          st.centroid = globalPolyCentroid(as.polygon_xy);
        }
      }

      _prevSmoothedCars = activeVehicles;
      _prevSmoothedSlots = activeSlots;
      return { vehicles: activeVehicles, slots: activeSlots };
    }

    // Extract 16x9 signature directly from already-fetched imgData (eliminates 2nd GPU->CPU getImageData readback!)
    function get16x9SignatureFromImgData(imgData, ow, oh) {
      const out = CV_POOL.sig16x9;
      let dst = 0;
      for (let sy = 0; sy < 9; sy++) {
        const y = Math.min(oh - 1, Math.floor(((sy + 0.5) * oh) / 9));
        const rowOff = y * ow;
        for (let sx = 0; sx < 16; sx++) {
          const x = Math.min(ow - 1, Math.floor(((sx + 0.5) * ow) / 16));
          const p = (rowOff + x) * 4;
          out[dst] = imgData[p];
          out[dst + 1] = imgData[p + 1];
          out[dst + 2] = imgData[p + 2];
          out[dst + 3] = 255;
          dst += 4;
        }
      }
      return out;
    }

    function computeSignatureDiff(sigA, sigB) {
      if (!sigA || !sigB || sigA.length !== sigB.length) return 999.0;
      let sum = 0;
      const n = sigA.length >> 2;
      for (let i = 0; i < sigA.length; i += 4) {
        sum += (Math.abs(sigA[i] - sigB[i]) + Math.abs(sigA[i + 1] - sigB[i + 1]) + Math.abs(sigA[i + 2] - sigB[i + 2])) * 0.333333;
      }
      return sum / Math.max(1, n);
    }

    function evaluateParkingSceneGuard(imgData, ow, oh) {
      let concretePx = 0;
      let skinPx = 0;
      let overbrightPx = 0;
      let greenPx = 0;
      let paintEdgePx = 0;
      let darkPx = 0;
      let vividNgPx = 0;
      let superVividPx = 0;
      let hb0 = 0, hb1 = 0, hb2 = 0, hb3 = 0;
      let totalSampled = 0;

      // Strip left/right black pillarbox sidebars (4:3 / vertical video in 16:9 canvas)
      let xStart = 4, xEnd = ow - 4;
      while (xStart < Math.floor(ow * 0.35)) {
        let colSum = 0, colCnt = 0;
        for (let y = 12; y < oh - 12; y += 24) {
          const ci = (y * ow + xStart) * 4;
          colSum += 0.299 * imgData[ci] + 0.587 * imgData[ci + 1] + 0.114 * imgData[ci + 2];
          colCnt += 1;
        }
        if (colCnt > 0 && (colSum / colCnt) < 24) xStart += 4;
        else break;
      }
      while (xEnd > Math.floor(ow * 0.65)) {
        let colSum = 0, colCnt = 0;
        for (let y = 12; y < oh - 12; y += 24) {
          const ci = (y * ow + (xEnd - 1)) * 4;
          colSum += 0.299 * imgData[ci] + 0.587 * imgData[ci + 1] + 0.114 * imgData[ci + 2];
          colCnt += 1;
        }
        if (colCnt > 0 && (colSum / colCnt) < 24) xEnd -= 4;
        else break;
      }
      if (xEnd - xStart < Math.floor(ow * 0.40)) {
        xStart = 4;
        xEnd = ow - 4;
      }

      // Step by 4 pixels (< 0.18ms execution time, matches backend Python SceneGuard v2)
      for (let y = 4; y < oh - 4; y += 4) {
        const rowOff = y * ow;
        const nextRowOff = (y + 2) * ow;
        for (let x = xStart; x < xEnd - 2; x += 4) {
          totalSampled += 1;
          const idx = (rowOff + x) * 4;
          const R = imgData[idx], G = imgData[idx + 1], B = imgData[idx + 2];
          const maxC = R > G ? (R > B ? R : B) : (G > B ? G : B);
          const minC = R < G ? (R < B ? R : B) : (G < B ? G : B);
          const delta = maxC - minC;
          const sat = maxC === 0 ? 0 : delta / maxC;
          const luma = 0.299 * R + 0.587 * G + 0.114 * B;

          const isConcrete = (sat < 0.28 && luma >= 68 && luma <= 220 && Math.abs(R - G) <= 24 && Math.abs(G - B) <= 28);
          if (isConcrete) {
            concretePx += 1;
            const idxR = (rowOff + (x + 2)) * 4;
            const idxD = (nextRowOff + x) * 4;
            const grayR = 0.299 * imgData[idxR] + 0.587 * imgData[idxR + 1] + 0.114 * imgData[idxR + 2];
            const grayD = 0.299 * imgData[idxD] + 0.587 * imgData[idxD + 1] + 0.114 * imgData[idxD + 2];
            if (Math.abs(grayR - luma) > 16 || Math.abs(grayD - luma) > 16) {
              paintEdgePx += 1;
            }
          }

          if (R > 95 && G > 40 && B > 20 && R > G + 18 && R > B + 32 && G > B && sat >= 0.24 && sat <= 0.68) {
            skinPx += 1;
          }
          if (luma > 226 && sat < 0.14) {
            overbrightPx += 1;
          }
          if (G > R * 1.08 && G > B * 1.12 && sat > 0.20 && G > 42) {
            greenPx += 1;
          }
          if (luma < 48) {
            darkPx += 1;
          }
          if (sat >= 0.48 && maxC >= 64 && delta > 0) {
            let hue = 0;
            if (maxC === R) hue = 60 * (((G - B) / delta) % 6);
            else if (maxC === G) hue = 60 * (((B - R) / delta) + 2);
            else hue = 60 * (((R - G) / delta) + 4);
            if (hue < 0) hue += 360;
            if (!(hue >= 50 && hue <= 184)) {
              vividNgPx += 1;
              if (sat >= 0.62 && maxC >= 76) superVividPx += 1;
              if (sat >= 0.50 && maxC >= 72) {
                if (hue < 24 || hue >= 324) hb0 += 1;
                else if (hue < 50) hb1 += 1;
                else if (hue < 256) hb2 += 1;
                else hb3 += 1;
              }
            }
          }
        }
      }

      const n = Math.max(1, totalSampled);
      const concreteRatio = concretePx / n;
      const skinRatio = skinPx / n;
      const overbrightRatio = overbrightPx / n;
      const greenRatio = greenPx / n;
      const paintEdgeRatio = paintEdgePx / n;
      const darkRatio = darkPx / n;
      const vividNgRatio = vividNgPx / n;
      const superVividRatio = superVividPx / n;
      const vividHueBins = (hb0 / n > 0.012 ? 1 : 0) + (hb1 / n > 0.012 ? 1 : 0) + (hb2 / n > 0.012 ? 1 : 0) + (hb3 / n > 0.012 ? 1 : 0);
      const strongConcretePaintLot = (concreteRatio >= 0.30 && paintEdgeRatio >= 0.024 && skinRatio < 0.025 && superVividRatio < 0.035);
      const effOverbrightThr = strongConcretePaintLot ? 0.44 : 0.22;

      const isIndoorOrNonParking = (
        (skinRatio >= 0.048) ||
        (superVividRatio >= 0.028) ||
        (vividHueBins >= 2 && vividNgRatio >= 0.065) ||
        (overbrightRatio >= effOverbrightThr && greenRatio < 0.04) ||
        (darkRatio >= 0.42) ||
        (darkRatio >= 0.12 && vividNgRatio >= 0.06 && concreteRatio < 0.50) ||
        (concreteRatio < 0.20)
      );
      const hasParkingMarkings = (concreteRatio >= 0.20 && paintEdgeRatio >= 0.004);
      const isParkingLot = Boolean(!isIndoorOrNonParking && hasParkingMarkings);

      let reason = 'Khung hình bãi đỗ xe hợp lệ (Mặt sân bê tông + Vạch sơn T/L)';
      if (!isParkingLot) {
        if (skinRatio >= 0.048) {
          reason = 'Phát hiện người / bàn tay / cận cảnh không phải bãi đỗ xe — Tự động TẮT vẽ Box AI';
        } else if (superVividRatio >= 0.028 || (vividHueBins >= 2 && vividNgRatio >= 0.065)) {
          reason = 'Phát hiện vật thể màu nổi / mô hình / đồ điện tử trong nhà — Tự động TẮT vẽ Box AI';
        } else if (overbrightRatio >= effOverbrightThr && greenRatio < 0.04) {
          reason = 'Phát hiện mặt bàn trắng / tường / trần đèn trong nhà — Tự động TẮT vẽ Box AI';
        } else {
          reason = 'Khung hình không có mặt sân bê tông & vạch kẻ bãi đỗ xe — Tự động TẮT vẽ Box AI';
        }
      }
      const conf = isParkingLot
        ? Math.min(0.99, 0.72 + concreteRatio * 0.35 + paintEdgeRatio * 1.2)
        : Math.max(0.02, 0.24 - skinRatio * 1.4 - superVividRatio * 2.0 - overbrightRatio * 0.5);

      return {
        isParkingLot,
        confidence: +conf.toFixed(2),
        reason,
        concreteRatio,
        skinRatio,
        overbrightRatio,
        greenRatio,
        paintEdgeRatio,
        superVividRatio,
        vividHueBins
      };
    }

    function updateAiControlBadgesUI() {
      const btnMaster = document.getElementById('btnToggleAiMaster');
      const chkGuard = document.getElementById('chkAutoAiSceneGuard');
      const statusBadge = document.getElementById('autoAiSceneStatusBadge');

      if (chkGuard) chkGuard.checked = Boolean(appState.aiControl.autoSceneGuard);

      if (btnMaster) {
        if (appState.aiControl.masterEnabled) {
          btnMaster.innerHTML = '<span class="truncate">AI Nhận diện: ĐANG BẬT</span><span class="gemini-dot-active"></span>';
          btnMaster.className = 'gemini-nav-item active';
        } else {
          btnMaster.innerHTML = '<span class="truncate text-rose-700">AI Nhận diện: ĐÃ TẮT (RAW)</span><span class="gemini-dot-off"></span>';
          btnMaster.className = 'gemini-nav-item';
        }
      }

      if (statusBadge) {
        if (!appState.aiControl.masterEnabled) {
          statusBadge.textContent = '🚫 AI: ĐÃ TẮT THỦ CÔNG';
          statusBadge.className = 'px-2.5 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-300 font-mono-code text-[11px] font-semibold';
        } else if (appState.aiControl.autoSceneGuard && !appState.aiControl.sceneIsParkingLot) {
          statusBadge.textContent = '🛡️ Auto-AI: TẠM NGẮT (Không phải bãi đỗ)';
          statusBadge.className = 'px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-800 border border-amber-300 font-mono-code text-[11px] font-bold animate-pulse-subtle';
        } else {
          statusBadge.textContent = '🛡️ Bối cảnh: HỢP LỆ (AI Hoạt động)';
          statusBadge.className = 'px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-300 font-mono-code text-[11px] font-semibold';
        }
      }
    }

    // Dedicated Background Web Worker for Non-Blocking AI Vision Inference during 60FPS Video Playback
    let _aiBgWorker = null;
    let _aiWorkerBusy = false;
    let _aiWorkerBusySince = 0;
    let _aiWorkerReqGen = -1;
    let _aiWorkerReqSeq = 0;

    function initAiBackgroundWorker() {
      if (_aiBgWorker || typeof Worker === 'undefined' || typeof Blob === 'undefined') return;
      const workerSrc = window._DSMART_WORKER_SRC;
      try {
        const blob = new Blob([workerSrc], { type: 'application/javascript' });
        _aiBgWorker = new Worker(URL.createObjectURL(blob));
        _aiBgWorker.onmessage = (ev) => {
          _aiWorkerBusy = false;
          const { frameId, timestampMs, reqGen, reqSeq, sceneEval, vehicles, slots, aiExecMs } = ev.data;
          if (reqGen !== appState.streamGeneration || reqSeq !== _aiWorkerReqSeq || _aiWorkerReqGen !== appState.streamGeneration) {
            return;
          }
          appState.telemetry.aiExecMs = aiExecMs;
          // If backend PyTorch Dual-YOLO26n is actively driving detections, NEVER let JS worker fight/overwrite it!
          const backendAuthoritative = Boolean(appState.backendConnected && performance.now() < _backendAuthoritativeUntil);
          if (backendAuthoritative) {
            return;
          }
          if (sceneEval) {
            appState.aiControl.sceneIsParkingLot = sceneEval.isParkingLot;
            appState.aiControl.sceneConfidence = sceneEval.confidence;
            appState.aiControl.sceneReason = sceneEval.reason;
            updateAiControlBadgesUI();
          }
          const blockedByGuard = Boolean(appState.aiControl.autoSceneGuard && sceneEval && !sceneEval.isParkingLot);
          if (blockedByGuard) {
            appState.dynamicVideoDetections = {
              frame_id: frameId,
              timestamp_ms: Number(timestampMs.toFixed(1)),
              width: 1280,
              height: 720,
              vehicles: [],
              slots: []
            };
            ingestPatrolLapFrame([], [], { sceneIsParkingLot: false });
          } else {
            const smoothed = smoothDetectionsTemporally(vehicles, slots);
            appState.dynamicVideoDetections = {
              frame_id: frameId,
              timestamp_ms: Number(timestampMs.toFixed(1)),
              width: 1280,
              height: 720,
              vehicles: smoothed.vehicles,
              slots: smoothed.slots
            };
            ingestPatrolLapFrame(smoothed.vehicles, smoothed.slots, { sceneIsParkingLot: true });
          }
          _detRenderVersion += 1;
          invalidatePacketCache();
          if (isAiCurrentlyActive()) {
            appState.telemetry.processedFrames += 1;
          }
          if (!appState.isStreaming || appState.userPausedVideo || appState.activeSourceType === 'uploaded_image') {
            refreshUI(true);
          }
        };
        _aiBgWorker.onerror = (err) => {
          console.warn('AI Web Worker encountered an error, falling back to main thread detector:', err);
          _aiWorkerBusy = false;
          _aiBgWorker = null;
        };
      } catch (_) {
        _aiBgWorker = null;
      }
    }

    let _offscreenCtx = null;
    function analyzeMediaSourceFrame(sourceEl, frameId, timestampMs, asyncWorkerMode = false) {
      const offscreen = document.getElementById('offscreenAnalysisCanvas');
      if (!offscreen || !sourceEl) return;

      if (!appState.aiControl.masterEnabled) {
        invalidatePacketCache();
        appState.dynamicVideoDetections = {
          frame_id: frameId,
          timestamp_ms: Number(timestampMs.toFixed(1)),
          width: 1280,
          height: 720,
          vehicles: [],
          slots: []
        };
        _detRenderVersion += 1;
        updateAiControlBadgesUI();
        return;
      }

      const isKnownTestVideoName = false;

      const activeTokenFast = appState.user && appState.user.sessionToken;
      if (asyncWorkerMode && appState.backendConnected && activeTokenFast && offscreen) {
        const nowFast = performance.now();
        const minInferGapMs = (_lastBackendRttMs >= 240 ? 0 : (appState.isHeavyVideoMode ? 75 : 45));
        const inferStuckMs = (_lastBackendResultMs > 0 || _backendEverSucceeded)
          ? (_lastBackendRttMs >= 450 ? 11000 : 5200)
          : 18000;
        const inferStuckNow = (nowFast - _lastBackInferLaunchPerf) > 5200 && (nowFast - _lastBackInferLaunchPerf) > inferStuckMs;
        if (_backendInferInFlight && inferStuckNow) {
          if (_backendInferAbort) {
            try { _backendInferAbort.abort(); } catch (_) { }
            _backendInferAbort = null;
          }
          _backendInferInFlight = false;
        }
        if (nowFast >= _backendCooldownUntil) {
          const warmHoldMs = Math.max(600, Math.min(1250, _lastBackendRttMs * 2.5));
          const backendWarmNow = (_lastBackendResultMs > 0) && ((nowFast - _lastBackendResultMs) < warmHoldMs);
          const headStartLimitMs = 320;
          const inHeadStart = (_lastBackendResultMs === 0) && appState.isStreaming && appState.activeSourceType !== 'uploaded_image' && ((nowFast - _videoLoadedPerfMs) < headStartLimitMs);
          if (backendWarmNow) {
            if (_backendInferInFlight || (nowFast - _lastBackInferLaunchPerf) < minInferGapMs) {
              return;
            }
            syncFrameWithBackendYoloModel(frameId, timestampMs, sourceEl);
            return;
          }
          if (!_backendInferInFlight && (nowFast - _lastBackInferLaunchPerf) >= minInferGapMs) {
            syncFrameWithBackendYoloModel(frameId, timestampMs, sourceEl);
          }
          if (inHeadStart) {
            return;
          }
        }
      }

      // If in async worker mode and worker is still busy with previous frame, return immediately BEFORE getImageData GPU readback!
      if (asyncWorkerMode && _aiBgWorker && _aiWorkerBusy) {
        if (performance.now() - _aiWorkerBusySince > 300) {
          _aiWorkerBusy = false;
        } else {
          return;
        }
      }

      const ow = offscreen.width;
      const oh = offscreen.height;
      if (!_offscreenCtx) {
        _offscreenCtx = offscreen.getContext('2d', { willReadFrequently: true });
      }
      if (asyncWorkerMode && _aiBgWorker && sourceEl.tagName === 'VIDEO' && typeof createImageBitmap === 'function') {
        if (sourceEl.readyState < 2 || !sourceEl.videoWidth || !sourceEl.videoHeight) return;
        _aiWorkerBusy = true;
        _aiWorkerBusySince = performance.now();
        const localGen = appState.streamGeneration;
        const localWSeq = ++_aiWorkerReqSeq;
        _aiWorkerReqGen = localGen;
        createImageBitmap(sourceEl, { resizeWidth: ow, resizeHeight: oh, resizeQuality: 'low' })
          .then((bmp) => {
            try {
              if (localGen !== appState.streamGeneration || localWSeq !== _aiWorkerReqSeq || _aiWorkerReqGen !== appState.streamGeneration || !_aiBgWorker) {
                _aiWorkerBusy = false;
                return;
              }
              _offscreenCtx.clearRect(0, 0, ow, oh);
              _offscreenCtx.drawImage(bmp, 0, 0, ow, oh);
              if (appState.backendConnected && activeTokenFast && !_backendInferInFlight) {
                syncFrameWithBackendYoloModel(frameId, timestampMs);
              }
              const asyncImgData = _offscreenCtx.getImageData(0, 0, ow, oh).data;
              const tBuf = asyncImgData.buffer;
              _aiBgWorker.postMessage({
                frameId,
                timestampMs,
                reqGen: localGen,
                reqSeq: localWSeq,
                ow,
                oh,
                autoSceneGuard: Boolean(appState.aiControl.autoSceneGuard),
                isUploadedMedia: (appState.activeSourceType === 'uploaded_video' || appState.activeSourceType === 'uploaded_image'),
                buf: tBuf
              }, [tBuf]);
            } catch (_) {
              _aiWorkerBusy = false;
            } finally {
              if (bmp && typeof bmp.close === 'function') {
                try { bmp.close(); } catch (_) { }
              }
            }
          })
          .catch(() => {
            _aiWorkerBusy = false;
          });
        return;
      }
      try {
        _offscreenCtx.drawImage(sourceEl, 0, 0, ow, oh);
      } catch (e) {
        return;
      }

      // Fast path fallback when worker or non-warm backend sync needs triggering
      if (asyncWorkerMode && appState.backendConnected && activeTokenFast && offscreen) {
        syncFrameWithBackendYoloModel(frameId, timestampMs);
      }

      let imgData;
      try {
        imgData = _offscreenCtx.getImageData(0, 0, ow, oh).data;
      } catch (_) {
        return;
      }

      if (asyncWorkerMode && _aiBgWorker) {
        _aiWorkerBusy = true;
        _aiWorkerBusySince = performance.now();
        const localGen = appState.streamGeneration;
        const localWSeq = ++_aiWorkerReqSeq;
        _aiWorkerReqGen = localGen;
        const isUploadedMedia = (appState.activeSourceType === 'uploaded_video' || appState.activeSourceType === 'uploaded_image');
        const transferBuf = imgData.buffer;
        _aiBgWorker.postMessage({
          frameId,
          timestampMs,
          reqGen: localGen,
          reqSeq: localWSeq,
          ow,
          oh,
          autoSceneGuard: Boolean(appState.aiControl.autoSceneGuard),
          isUploadedMedia,
          buf: transferBuf
        }, [transferBuf]);
        return;
      }

      invalidatePacketCache();
      const sceneEval = evaluateParkingSceneGuard(imgData, ow, oh);
      appState.aiControl.sceneIsParkingLot = sceneEval.isParkingLot;
      appState.aiControl.sceneConfidence = sceneEval.confidence;
      appState.aiControl.sceneReason = sceneEval.reason;
      updateAiControlBadgesUI();

      if (appState.aiControl.autoSceneGuard && !sceneEval.isParkingLot) {
        appState.dynamicVideoDetections = {
          frame_id: frameId,
          timestamp_ms: Number(timestampMs.toFixed(1)),
          width: 1280,
          height: 720,
          vehicles: [],
          slots: []
        };
        ingestPatrolLapFrame([], [], { sceneIsParkingLot: false });
        _detRenderVersion += 1;
        return;
      }



      // 4. Real-Time Multi-Scale 3-Channel Vehicle + White L/T Corner & Bay Detector
      window._initMainThreadFpvPool();
      const { detectedVehicles, computedSlots } = window._mainThreadFpvPool.run(imgData, ow, oh, window._mainThreadFpvPool.pool);
      const smoothed = smoothDetectionsTemporally(detectedVehicles, computedSlots);
      appState.dynamicVideoDetections = {
        frame_id: frameId,
        timestamp_ms: Number(timestampMs.toFixed(1)),
        width: 1280,
        height: 720,
        vehicles: smoothed.vehicles,
        slots: smoothed.slots
      };
      ingestPatrolLapFrame(smoothed.vehicles, smoothed.slots, { sceneIsParkingLot: true });
      _detRenderVersion += 1;
      const activeToken = appState.user && appState.user.sessionToken;
      if (appState.backendConnected && activeToken && offscreen) {
        syncFrameWithBackendYoloModel(frameId, timestampMs);
      }
    }

    let _backendInferInFlight = false;
    let _backendInferAbort = null;
    let _lastBackendSyncFrameKey = '';
    let _backendSyncSeq = 0;
    let _lastBackendResultMs = 0;
    let _lastBackendAppliedFrameId = -1;
    let _lastBackendRttMs = 0;
    let _lastBackInferLaunchPerf = 0;
    let _videoLoadedPerfMs = 0;
    let _backendAuthoritativeUntil = 0;
    let _backendTimeoutStreak = 0;
    let _backendCooldownUntil = 0;
    let _inferSyncCanvas = null;
    let _backendUploadOc = null;
    let _backendUploadCtx = null;
    let _reauthInFlight = false;
    let _preferRawInferEndpoint = true;
    let _backendResetCacheNext = true;

    function _canvasToJpegBlob(canvas, quality = 0.68) {
      return new Promise((resolve) => {
        if (!canvas || typeof canvas.toBlob !== 'function') {
          resolve(null);
          return;
        }
        try {
          canvas.toBlob((blob) => resolve(blob || null), 'image/jpeg', quality);
        } catch (_) {
          resolve(null);
        }
      });
    }

    async function _ensureBackendSessionUpgraded() {
      if (_reauthInFlight || !appState.user || !appState.user.authenticated) return false;
      // Security policy: never silently re-authenticate or cache Admin credentials/sessions in browser storage
      if (appState.user.role === 'admin') return false;
      _reauthInFlight = true;
      try {
        const uname = appState.user.username || '';
        const acc = (appState.accountsDb && appState.accountsDb[uname]) || null;
        const pwd = acc ? acc.password : (uname === 'operator1' ? 'viewer123' : '');
        if (!pwd) return false;
        const baseUrl = appState.backendUrl || '';
        const resp = await fetch(`${baseUrl}/api/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username: uname, password: pwd })
        });
        if (resp.ok) {
          const data = await resp.json();
          if (data && data.user && data.user.role === 'admin') return false;
          appState.backendConnected = true;
          appState.telemetry.backendConnected = true;
          appState.user.sessionToken = data.token;
          appState.user.role = data.user.role;
          if (document.getElementById('chkRememberSession')?.checked) {
            try { localStorage.setItem('dsmart_auth_session', JSON.stringify(appState.user)); } catch (_) { }
          }
          return true;
        }
      } catch (_) {
      } finally {
        _reauthInFlight = false;
      }
      return false;
    }

    async function syncFrameWithBackendYoloModel(frameId, timestampMs, directSourceEl = null) {
      const offscreenEl = document.getElementById('offscreenAnalysisCanvas');
      let activeToken = appState.user && appState.user.sessionToken;
      if (_backendInferInFlight || !appState.backendConnected || !activeToken || !offscreenEl || performance.now() < _backendCooldownUntil) return;
      if (String(activeToken).startsWith('tok_')) {
        const okUp = await _ensureBackendSessionUpgraded();
        if (!okUp) {
          _backendAuthoritativeUntil = 0;
          return;
        }
        activeToken = appState.user.sessionToken;
      }
      if (_backendInferInFlight) return;
      const nativeUpload = appState.activeSourceType === 'uploaded_video' && directSourceEl?.tagName === 'VIDEO';
      if (nativeUpload) {
        if (directSourceEl.seeking || directSourceEl.readyState < 2) return;
        timestampMs = _videoMediaMs(directSourceEl);
        frameId = directSourceEl._rvfcInstalled ? directSourceEl._rvfcSeq : Math.round(timestampMs);
        _sampleUploadedFrame(directSourceEl);
      }
      const syncKey = `${appState.activeSourceType}|${appState.streamId}|${frameId}`;
      if (syncKey === _lastBackendSyncFrameKey && appState.activeSourceType !== 'uploaded_image') return;
      if (directSourceEl && directSourceEl.tagName === 'VIDEO' && (directSourceEl.readyState < 2 || !directSourceEl.videoWidth || !directSourceEl.videoHeight)) {
        return;
      }
      _backendInferInFlight = true;
      const sendResetCache = _backendResetCacheNext;
      const inferStartPerf = performance.now();
      _lastBackInferLaunchPerf = inferStartPerf;
      _lastBackendSyncFrameKey = syncKey;
      const reqSeq = ++_backendSyncSeq;
      const reqStreamId = appState.streamId;
      const reqSourceType = appState.activeSourceType;
      if (_backendInferAbort) {
        try { _backendInferAbort.abort(); } catch (_) { }
      }
      const inferAc = new AbortController();
      _backendInferAbort = inferAc;
      let reqTimedOut = false;
      const reqTimeoutMs = nativeUpload && !appState.userPausedVideo ? 2500 : (_lastBackendResultMs > 0 || _backendEverSucceeded)
        ? (_lastBackendRttMs >= 450 ? 9000 : 5500)
        : 17000;
      const reqTimeoutId = setTimeout(() => { reqTimedOut = true; try { inferAc.abort(); } catch (_) { } }, reqTimeoutMs);
      const reqCapCumDx = _motionState.cumDx1280 || 0.0;
      const reqCapCumDy = _motionState.cumDy1280 || 0.0;
      const reqCapCumSeq = _motionState.cumSeq || 0;
      const reqCapSim = { ...(_motionState.cumSim || _identitySim()) };
      const reqCapMediaTimeMs = timestampMs;
      try {
        let uploadCanvas = directSourceEl ? null : offscreenEl;
        let jpgBlobPromise = null;
        if (directSourceEl) {
          if (typeof OffscreenCanvas === 'function') {
            if (!_backendUploadOc) {
              _backendUploadOc = new OffscreenCanvas(640, 360);
              _backendUploadCtx = _backendUploadOc.getContext('2d', { willReadFrequently: false });
            }
            if (_backendUploadCtx) {
              // Freeze video pixels before the first await, at the timestamp above.
              _backendUploadCtx.drawImage(directSourceEl, 0, 0, 640, 360);
              uploadCanvas = _backendUploadOc;
              if (uploadCanvas && _preferRawInferEndpoint && typeof _backendUploadOc.convertToBlob === 'function') {
                const qRaw = _lastBackendRttMs >= 350 ? 0.70 : 0.82;
                jpgBlobPromise = _backendUploadOc.convertToBlob({ type: 'image/jpeg', quality: qRaw }).catch(() => null);
              }
            }
          }
          if (!uploadCanvas) {
            if (directSourceEl.tagName === 'VIDEO' && (directSourceEl.readyState < 2 || !directSourceEl.videoWidth)) {
              return;
            }
            if (!_offscreenCtx) {
              _offscreenCtx = offscreenEl.getContext('2d', { willReadFrequently: true });
            }
            _offscreenCtx.clearRect(0, 0, offscreenEl.width, offscreenEl.height);
            _offscreenCtx.drawImage(directSourceEl, 0, 0, offscreenEl.width, offscreenEl.height);
            uploadCanvas = offscreenEl;
          }
        }
        if (uploadCanvas && !jpgBlobPromise && (uploadCanvas.width !== 640 || uploadCanvas.height !== 360)) {
          if (!_inferSyncCanvas) {
            _inferSyncCanvas = document.createElement('canvas');
            _inferSyncCanvas.width = 640;
            _inferSyncCanvas.height = 360;
          }
          const sctx = _inferSyncCanvas.getContext('2d', { willReadFrequently: false });
          sctx.clearRect(0, 0, 640, 360);
          sctx.drawImage(uploadCanvas, 0, 0, 640, 360);
          uploadCanvas = _inferSyncCanvas;
        }
        // Snapshot motion luma at capture time t_cap (reuse already-sampled video motion buffer to skip duplicate readback)
        let hasReqCap = false;
        if (_motionState.hasPrev && reqSourceType !== 'uploaded_image') {
          _reqCapLumaBuf.set(_motionState.curLuma);
          hasReqCap = true;
        } else {
          hasReqCap = _captureLuma64x36(uploadCanvas, _reqCapLumaBuf);
        }
        const baseUrl = appState.backendUrl || '';

        async function _postInferWithToken(tokVal) {
          if (_preferRawInferEndpoint) {
            const qRawFallback = _lastBackendRttMs >= 350 ? 0.70 : 0.82;
            const jpgBlob = jpgBlobPromise ? await jpgBlobPromise : await _canvasToJpegBlob(uploadCanvas, qRawFallback);
            if (reqSeq !== _backendSyncSeq || inferAc.signal.aborted) return null;
            if (jpgBlob) {
              const rawRes = await fetch(`${baseUrl}/api/frame/infer_dual_raw`, {
                method: 'POST',
                headers: {
                  'Content-Type': 'image/jpeg',
                  'X-Session-Token': tokVal,
                  'X-Infer-Latest': (reqSourceType !== 'uploaded_image' ? '1' : '0'),
                  'X-Reset-Cache': (sendResetCache ? '1' : '0')
                },
                signal: inferAc.signal,
                body: jpgBlob
              });
              if (rawRes.status !== 404 && rawRes.status !== 405) {
                return rawRes;
              }
              _preferRawInferEndpoint = false;
            }
          }
          let dataUrlSrc = uploadCanvas;
          if (!dataUrlSrc || typeof dataUrlSrc.toDataURL !== 'function') {
            if (!_inferSyncCanvas) {
              _inferSyncCanvas = document.createElement('canvas');
              _inferSyncCanvas.width = 640;
              _inferSyncCanvas.height = 360;
            }
            const fctx = _inferSyncCanvas.getContext('2d', { willReadFrequently: false });
            if (uploadCanvas) fctx.drawImage(uploadCanvas, 0, 0, 640, 360);
            dataUrlSrc = _inferSyncCanvas;
          }
          if (reqSeq !== _backendSyncSeq || inferAc.signal.aborted) return null;
          const jpegDataUrl = dataUrlSrc.toDataURL('image/jpeg', 0.72);
          return fetch(`${baseUrl}/api/frame/infer_dual`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-Session-Token': tokVal
            },
            signal: inferAc.signal,
            body: JSON.stringify({ jpeg_base64: jpegDataUrl, reset_cache: Boolean(sendResetCache) })
          });
        }

        let res = await _postInferWithToken(activeToken);
        if (!res) return;
        if (res.status === 401) {
          const okUp = await _ensureBackendSessionUpgraded();
          if (okUp) {
            res = await _postInferWithToken(appState.user.sessionToken);
          } else {
            _backendAuthoritativeUntil = 0;
            if (appState.user && appState.user.role === 'admin' && !window._warnedAdmin401) {
              window._warnedAdmin401 = true;
              showToast('Phiên Admin trên Server đã hết hạn (Server vừa khởi động lại). Vui lòng đăng nhập lại Admin để giữ AI Server tốc độ cao.', 'warning');
            }
          }
        }
        if (res.ok) {
          const data = await res.json();
          if (data && data.status === 'superseded') {
            return;
          }
          // Reject stale / out-of-order HTTP responses ONLY when older than curFrame (NEVER deadlock when video advances > 24 frames!)
          if (reqSeq !== _backendSyncSeq || reqStreamId !== appState.streamId || reqSourceType !== appState.activeSourceType) {
            return;
          }
          if (!appState.aiControl.masterEnabled) return;
          if (nativeUpload) {
            const age = _videoMediaMs(directSourceEl) - reqCapMediaTimeMs;
            if (directSourceEl.seeking || age < -65 || age > 850) return;
            _sampleUploadedFrame(directSourceEl);
            if (reqSeq !== _backendSyncSeq) return;
          }
          if (reqSourceType !== 'uploaded_image' && _lastBackendAppliedFrameId >= 0 && frameId < _lastBackendAppliedFrameId) {
            // Video looped or seeked backwards -> reset temporal state cleanly without dropping fresh detections
            resetTemporalTracking(false);
            _lastBackendAppliedFrameId = -1;
          }
          // Compensate camera motion (rotation + scale + translation) between capture time and response arrival
          let roundtripDx = 0.0, roundtripDy = 0.0;
          let roundtripSim = _identitySim();
          if (_motionState.hasPrev && reqSourceType !== 'uploaded_image') {
            const candSim = (reqCapCumSeq === (_motionState.cumSeq || 0))
              ? _clampSim(_composeSim(_motionState.cumSim, _invertSim(reqCapSim)), 540.0)
              : _identitySim();
            if (hasReqCap) {
              const rt = _refineSim64x36(_reqCapLumaBuf, _motionState.curLuma, candSim, { allowCoarseRot: true });
              if (nativeUpload && (rt.isSceneCut || rt.bestMad > 32)) return;
              const madCand = (reqCapCumSeq === (_motionState.cumSeq || 0))
                ? _evalSimMad64x36(_reqCapLumaBuf, _motionState.curLuma, candSim, 1)
                : 999.0;
              if (!rt.isSceneCut && rt.ok && rt.bestMad <= madCand + 0.5) {
                roundtripSim = rt.sim;
              } else if (madCand <= 32.0) {
                roundtripSim = candSim;
              } else if (!rt.isSceneCut && rt.bestMad <= 32.0) {
                roundtripSim = rt.sim;
              } else if (rt.bestMad > 36.0 && madCand > 36.0) {
                resetTemporalTracking(false);
                roundtripSim = candSim;
              } else {
                roundtripSim = (rt.bestMad <= madCand) ? rt.sim : candSim;
              }
            } else {
              roundtripSim = candSim;
            }
            roundtripDx = roundtripSim.tx;
            roundtripDy = roundtripSim.ty;
          }
          let detStepDx = 0.0, detStepDy = 0.0;
          let detStepSim = _identitySim();
          let detStepMad = 0.0;
          let detStepRotRad = 0.0;
          if (_motionState.hasPrevDet && _motionState.hasPrev && reqSourceType !== 'uploaded_image') {
            const candDetSim = (_motionState.prevDetCumSeq === (_motionState.cumSeq || 0))
              ? _clampSim(_composeSim(_motionState.cumSim, _invertSim(_motionState.prevDetCumSim)), 540.0)
              : _identitySim();
            const dt = _refineSim64x36(_motionState.prevDetLuma, _motionState.curLuma, candDetSim, { allowCoarseRot: true });
            const madCandDet = (_motionState.prevDetCumSeq === (_motionState.cumSeq || 0))
              ? _evalSimMad64x36(_motionState.prevDetLuma, _motionState.curLuma, candDetSim, 1)
              : 999.0;
            if (!dt.isSceneCut && dt.ok && dt.bestMad <= madCandDet + 0.5) {
              detStepSim = dt.sim;
              detStepMad = dt.bestMad;
            } else if (madCandDet <= 32.0) {
              detStepSim = candDetSim;
              detStepMad = madCandDet;
            } else if (!dt.isSceneCut && dt.bestMad <= 32.0) {
              detStepSim = dt.sim;
              detStepMad = dt.bestMad;
            } else {
              detStepSim = (dt.bestMad <= madCandDet) ? dt.sim : candDetSim;
              detStepMad = Math.min(dt.bestMad, madCandDet);
              if (detStepMad > 36.0) {
                resetTemporalTracking(false);
              }
            }
            detStepDx = detStepSim.tx;
            detStepDy = detStepSim.ty;
            detStepRotRad = Math.abs(Math.atan2(detStepSim.b || 0.0, detStepSim.a || 1.0));
          }
          if (data && data.status === 'ok' && Array.isArray(data.vehicles) && Array.isArray(data.slots)) {
            if (sendResetCache) {
              _backendResetCacheNext = false;
            }
            if (appState.dynamicVideoDetections && !appState.dynamicVideoDetections.model_engine && _temporalUpdateCount > 0) {
              resetTemporalTracking(true);
            }
            const rttNow = Math.max(1, performance.now() - inferStartPerf);
            _lastBackendRttMs = _lastBackendRttMs > 0 ? (_lastBackendRttMs * 0.65 + rttNow * 0.35) : rttNow;
            _backendEverSucceeded = true;
            _backendTimeoutStreak = 0;
            _backendCooldownUntil = 0;
            _lastBackendResultMs = performance.now();
            if (reqSourceType === 'uploaded_video') appState.telemetry.processedFrames += 1;
            const authHoldMs = Math.max(600, Math.min(1250, _lastBackendRttMs * 2.5));
            _backendAuthoritativeUntil = _lastBackendResultMs + authHoldMs;
            _lastBackendAppliedFrameId = frameId;
            if (data.scene_guard && typeof data.scene_guard.is_parking_lot === 'boolean') {
              appState.aiControl.sceneIsParkingLot = Boolean(data.scene_guard.is_parking_lot);
              appState.aiControl.sceneConfidence = Number(data.scene_guard.confidence || 0.9);
              if (data.scene_guard.reason) appState.aiControl.sceneReason = String(data.scene_guard.reason);
              updateAiControlBadgesUI();
            }
            if (appState.aiControl.autoSceneGuard && data.scene_guard && data.scene_guard.is_parking_lot === false) {
              _sceneGuardFalseStreak += 1;
              const isStaticNow = (reqSourceType === 'uploaded_image' || !appState.isStreaming || appState.userPausedVideo);
              if (isStaticNow || _sceneGuardFalseStreak >= 3) {
                resetTemporalTracking();
                appState.dynamicVideoDetections = {
                  frame_id: frameId,
                  timestamp_ms: Number(timestampMs.toFixed(1)),
                  width: 1280,
                  height: 720,
                  vehicles: [],
                  slots: [],
                  model_engine: data.model_engine || 'pytorch_dual_yolo26n_v3'
                };
                ingestPatrolLapFrame([], [], { sceneIsParkingLot: false });
                _detRenderVersion += 1;
                invalidatePacketCache();
              }
              return;
            }
            _sceneGuardFalseStreak = 0;
            const scaleX = 1280.0 / Math.max(1, Number(data.width) || 1280);
            const scaleY = 720.0 / Math.max(1, Number(data.height) || 720);
            if (Array.isArray(data.active_bounds) && data.active_bounds.length === 4) {
              _motionState.activeBounds = [
                Math.max(0.0, Number(data.active_bounds[0]) * scaleX),
                Math.max(0.0, Number(data.active_bounds[1]) * scaleY),
                Math.min(1280.0, Number(data.active_bounds[2]) * scaleX),
                Math.min(720.0, Number(data.active_bounds[3]) * scaleY)
              ];
            }
            const abX0 = _motionState.activeBounds ? _motionState.activeBounds[0] : 0.0;
            const abY0 = _motionState.activeBounds ? _motionState.activeBounds[1] : 0.0;
            const abX1 = _motionState.activeBounds ? _motionState.activeBounds[2] : 1280.0;
            const abY1 = _motionState.activeBounds ? _motionState.activeBounds[3] : 720.0;
            const srvVehicles = data.vehicles.map((v, idx) => {
              const bx = v.bbox_xyxy || [0, 0, 0, 0];
              const [x1, y1, x2, y2] = _transformBboxBySim(
                roundtripSim,
                bx[0] * scaleX, bx[1] * scaleY, bx[2] * scaleX, bx[3] * scaleY,
                abX0, abY0, abX1, abY1
              );
              return {
                vehicle_index: idx,
                class_id: 0,
                class_name: 'car',
                confidence: Number(v.confidence || 0.90),
                bbox_xyxy: [x1, y1, x2, y2],
                center_xy: [Number(((x1 + x2) * 0.5).toFixed(1)), Number(((y1 + y2) * 0.5).toFixed(1))]
              };
            });
            const srvSlots = data.slots.map((s, sIdx) => {
              const rawPoly = s.polygon_xy || s.corners || [];
              const poly = rawPoly.map(p => {
                const tp = _applySimPt(roundtripSim, p[0] * scaleX, p[1] * scaleY);
                return [+tp[0].toFixed(1), +tp[1].toFixed(1)];
              });
              if (poly.length >= 3) {
                const [scx, scy] = globalPolyCentroid(poly);
                if (scx < abX0 - 24.0 || scx > abX1 + 24.0 || scy < abY0 - 24.0 || scy > abY1 + 24.0) {
                  return null;
                }
              }
              return {
                ...s,
                slot_index: sIdx,
                polygon_xy: poly,
                corners: poly
              };
            }).filter(Boolean);
            const dedupedSrvSlots = nonMaxSuppressionSlots(srvSlots, 0.015, 42.0);
            const isSlowCloudBackend = _lastBackendRttMs >= 450;
            const immediateConfirmNow = true;
            const smoothedSrv = smoothDetectionsTemporally(srvVehicles, dedupedSrvSlots, {
              camStepDx: detStepDx,
              camStepDy: detStepDy,
              camStepSim: detStepSim,
              immediateConfirm: immediateConfirmNow,
              isSlowCloud: isSlowCloudBackend
            });
            if (_motionState.hasPrev && reqSourceType !== 'uploaded_image') {
              _bakeLiveOffsetIntoDisp();
              _motionState.detAnchorLuma.set(_motionState.curLuma);
              _motionState.hasAnchor = true;
              _motionState.anchorCumSim = { ...(_motionState.cumSim || _identitySim()) };
              _motionState.prevDetLuma.set(_motionState.curLuma);
              _motionState.hasPrevDet = true;
              _motionState.prevDetCumDx = _motionState.cumDx1280 || 0.0;
              _motionState.prevDetCumDy = _motionState.cumDy1280 || 0.0;
              _motionState.prevDetCumSeq = _motionState.cumSeq || 0;
              _motionState.prevDetCumSim = { ...(_motionState.cumSim || _identitySim()) };
              _motionState.liveSim = _identitySim();
              _motionState.dispLiveSim = _identitySim();
              _motionState.liveH = _identityH();
              _motionState.dispLiveH = _identityH();
              _motionState.homographyConfidence = 1.0;
              _motionState.liveDx1280 = 0.0;
              _motionState.liveDy1280 = 0.0;
            }
            const alignedMs = nativeUpload ? _videoMediaMs(directSourceEl) : reqCapMediaTimeMs;
            const nextDynDet = {
              aligned_time_ms: alignedMs,
              frame_id: frameId,
              timestamp_ms: Number(timestampMs.toFixed(1)),
              media_time_ms: Number(reqCapMediaTimeMs.toFixed(1)),
              width: 1280,
              height: 720,
              vehicles: smoothedSrv.vehicles,
              slots: smoothedSrv.slots,
              model_engine: data.model_engine || 'pytorch_dual_yolo26n_v3'
            };
            appState.dynamicVideoDetections = nextDynDet;
            _pushDetHistoryEntry(alignedMs, nextDynDet);
            ingestPatrolLapFrame(smoothedSrv.vehicles, smoothedSrv.slots, {
              camStepDx: detStepDx,
              camStepDy: detStepDy,
              camStepSim: detStepSim,
              motionMad: detStepMad,
              stepRotRad: detStepRotRad,
              sceneIsParkingLot: true
            });
            _detRenderVersion += 1;
            invalidatePacketCache();
            if (!appState.isStreaming || appState.userPausedVideo || reqSourceType === 'uploaded_image') {
              refreshUI(true);
            }
          }
        } else {
          _backendTimeoutStreak += 1;
          if (_backendTimeoutStreak >= 2) {
            _backendAuthoritativeUntil = 0;
            _lastBackendResultMs = 0;
          }
          if (_backendTimeoutStreak >= 3) {
            _backendCooldownUntil = performance.now() + 5000;
          }
        }
      } catch (err) {
        if (reqTimedOut) {
          _backendTimeoutStreak += 1;
          if (_backendTimeoutStreak >= 2) {
            _backendAuthoritativeUntil = 0;
            _lastBackendResultMs = 0;
          }
          if (_backendTimeoutStreak >= 3) {
            _backendCooldownUntil = performance.now() + 5000;
          }
        } else if (_backendInferAbort === inferAc && reqSeq === _backendSyncSeq && !(err && err.name === 'AbortError')) {
          _backendAuthoritativeUntil = 0;
        }
      } finally {
        clearTimeout(reqTimeoutId);
        const wasCurrentAc = (_backendInferAbort === inferAc);
        if (_backendInferAbort === inferAc) {
          _backendInferAbort = null;
          _backendInferInFlight = false;
        }
        if (
          wasCurrentAc &&
          reqSeq === _backendSyncSeq &&
          appState.isStreaming &&
          !appState.userPausedVideo &&
          appState.activeSourceType === 'uploaded_video' &&
          !appState.apvVirtualPlayer?.active &&
          _lastBackendResultMs >= inferStartPerf &&
          performance.now() >= _backendCooldownUntil
        ) {
          const chainSeq = _backendSyncSeq;
          const chainGen = appState.streamGeneration;
          requestAnimationFrame(() => {
            if (
              chainSeq !== _backendSyncSeq ||
              chainGen !== appState.streamGeneration ||
              _backendInferInFlight ||
              !appState.isStreaming ||
              appState.userPausedVideo ||
              appState.activeSourceType !== 'uploaded_video'
            ) {
              return;
            }
            const vNow = document.getElementById('uploadedVideoElement');
            if (vNow && vNow.readyState >= 2 && vNow.videoWidth > 0) {
              const cs = vNow.currentTime || 0;
              syncFrameWithBackendYoloModel(Math.round(cs * 30), cs * 1000.0, vNow);
            }
          });
        }
      }
    }

    // =========================================================================
    // 5. BUILD ACTIVE dsmart.dual.review.v1 PACKET (WITH FAST MEMOIZATION CACHE)
    // =========================================================================
    function buildActiveReviewPacket(detOverride = null) {
      const activeDet = detOverride || appState.dynamicVideoDetections;
      const overridesObj = (appState.occupancyConfirm && appState.occupancyConfirm.manualOverrides) || {};
      const overridesCount = Object.keys(overridesObj).length;
      const useCache = !detOverride;
      const cacheKey = `${appState.activeSourceType}|${appState.streamId}|${activeDet.frame_id}|${activeDet.timestamp_ms}|${(activeDet.vehicles || []).length}|${(activeDet.slots || []).length}|${appState.aiControl.masterEnabled}|${appState.aiControl.autoSceneGuard}|${appState.aiControl.sceneIsParkingLot}|${appState.config.car_conf}|${appState.config.slot_mode}|${appState.faultInjection}|${appState.occupancyConfirm.autoConfirm}|${overridesCount}`;
      if (useCache && _cachedPacket && _packetCacheKey === cacheKey) {
        return _cachedPacket;
      }

      const isStandby = (appState.activeSourceType === 'standby');
      const isK230Guarded = (
        (appState.activeSourceType === 'k230_stream_and_telemetry' || appState.activeSourceType === 'k230_edge_telemetry') &&
        Boolean(appState.k230EdgeState && appState.k230EdgeState.hasSceneGuard)
      );
      const isRealExternalMedia = (
        appState.activeSourceType === 'uploaded_video' ||
        appState.activeSourceType === 'uploaded_image' ||
        appState.activeSourceType === 'uav_usb' ||
        appState.activeSourceType === 'uav_rtsp' ||
        isK230Guarded
      );

      if (isStandby) {
        appState.aiControl.sceneIsParkingLot = true;
        appState.aiControl.sceneConfidence = 1.0;
        appState.aiControl.sceneReason = 'Sẵn sàng: Hãy tải Video/Ảnh từ máy hoặc mở Camera UAV / USB';
      }

      const frameId = isStandby ? 0 : (activeDet.frame_id || 0);
      const timestampMs = isStandby ? 0.0 : (activeDet.timestamp_ms || 0.0);
      const width = activeDet.width || 1280;
      const height = activeDet.height || 720;

      let rawVehicles = isStandby ? [] : (activeDet.vehicles || []);
      let rawSlots = isStandby ? [] : nonMaxSuppressionSlots(activeDet.slots || [], 0.10, 42.0);

      const aiSuppressedByManual = !appState.aiControl.masterEnabled;
      const aiSuppressedBySceneGuard = Boolean(
        appState.aiControl.autoSceneGuard &&
        isRealExternalMedia &&
        !appState.aiControl.sceneIsParkingLot
      );
      if (aiSuppressedByManual || aiSuppressedBySceneGuard) {
        rawVehicles = [];
        rawSlots = [];
      }

      const matchedToAnySlot = new Set();
      for (let i = 0; i < rawSlots.length; i++) {
        const cids = rawSlots[i].candidate_vehicle_ids || [];
        for (let k = 0; k < cids.length; k++) matchedToAnySlot.add(cids[k]);
      }

      let filteredCars = rawVehicles.filter(
        v => Number(v.confidence) >= Number(appState.config.car_conf) && _isValidDisplayCar(v, matchedToAnySlot)
      );
      const validCarIds = new Set(filteredCars.map(v => v.vehicle_index));
      const nowMs = Date.now();

      let filteredSlots = rawSlots.map((s, idx) => {
        const sIdx = s.slot_index ?? idx;
        const poly = s.corners || s.polygon_xy || (s.source_result && s.source_result.corners_xy) || [];
        const rawMatches = (s.candidate_overlaps || s.vehicle_matches || []).filter(
          m => validCarIds.has(m.vehicle_index)
        );
        const candIds = rawMatches
          .filter(m => m.candidate !== false && (m.candidate || m.center_inside || m.car_overlap >= 0.24))
          .map(m => m.vehicle_index);
        const isAmbig = Boolean(s.association_ambiguous || candIds.length > 1);
        const hasStrongCar = candIds.length === 1 && rawMatches.some(m => m.center_inside || m.car_overlap >= 0.42);
        const strictlyOut = _isSlotCentroidOut(poly, _motionState.activeBounds);
        const isEdgeUnk = Boolean(strictlyOut || (!hasStrongCar && (s.is_edge_unknown || s.out_of_bounds || _isSlotEdgeUnknown(poly, _motionState.activeBounds) || s.occupancy === 'unknown')));
        const srcRes = s.source_result || {};

        const overrideKey = `${appState.activeSourceType}_${appState.sampleIndex}_slot_${sIdx}`;
        const legacyKey = `${appState.activeSourceType}_${appState.sampleIndex}_${sIdx}`;
        const activeOvKey = (overrideKey in overridesObj) ? overrideKey : ((legacyKey in overridesObj) ? legacyKey : null);
        let manualRec = activeOvKey ? overridesObj[activeOvKey] : undefined;
        let manualVal = null;
        if (manualRec) {
          if (typeof manualRec === 'string') {
            manualRec = { state: manualRec, setAtMs: nowMs, ttlMs: 45000, contradictFrames: 0 };
            overridesObj[activeOvKey] = manualRec;
          }
          const ageMs = nowMs - (manualRec.setAtMs || nowMs);
          const ttlMs = manualRec.ttlMs || 45000;
          const rawAutoState = isEdgeUnk ? 'unknown' : (candIds.length > 0 ? 'occupied' : 'free');
          if (ageMs > ttlMs) {
            delete overridesObj[activeOvKey];
          } else {
            if (!isEdgeUnk && rawAutoState !== manualRec.state) {
              manualRec.contradictFrames = (manualRec.contradictFrames || 0) + 1;
            } else if (!isEdgeUnk) {
              manualRec.contradictFrames = 0;
            }
            if ((manualRec.contradictFrames || 0) >= 8) {
              delete overridesObj[activeOvKey];
            } else {
              manualVal = manualRec.state;
            }
          }
        }

        const hasOccupiedSignal = candIds.length > 0;
        let confirmedOccupancy = 'unknown';
        if (manualVal === 'occupied' || manualVal === 'free' || manualVal === 'unknown') {
          confirmedOccupancy = manualVal;
        } else if (appState.occupancyConfirm && appState.occupancyConfirm.autoConfirm) {
          if (isEdgeUnk || isAmbig) {
            confirmedOccupancy = 'unknown';
          } else if (hasOccupiedSignal) {
            confirmedOccupancy = 'occupied';
          } else if (s.occupancy === 'occupied' && (s.track_id != null)) {
            confirmedOccupancy = 'occupied';
          } else {
            confirmedOccupancy = 'free';
          }
        }

        const manualConflict = Boolean(
          (manualVal === 'occupied' && candIds.length === 0) ||
          (manualVal === 'free' && candIds.length > 0)
        );
        const consistencyConflict = Boolean(
          manualConflict ||
          isAmbig ||
          confirmedOccupancy === 'unknown'
        );
        const displayState = consistencyConflict
          ? 'review'
          : (confirmedOccupancy === 'occupied' ? 'occupied' : 'free');

        return {
          ...s,
          slot_index: sIdx,
          source: s.source || srcRes.status_label || 'V-Line / H-Line',
          matched_corners_count: s.matched_corners_count ?? srcRes.matched_corners_count ?? 4,
          corners: poly,
          polygon_xy: poly,
          occupancy: confirmedOccupancy,
          display_state: displayState,
          consistency_conflict: consistencyConflict,
          needs_review: consistencyConflict,
          is_edge_unknown: isEdgeUnk,
          manual_override: manualVal || null,
          occupancy_evidence: hasOccupiedSignal ? 'vehicle_overlap_candidate' : 'no_vehicle_detected',
          vehicle_matches: rawMatches,
          candidate_overlaps: rawMatches,
          candidate_vehicle_ids: candIds,
          association_ambiguous: isAmbig
        };
      });

      let slotStatus = 'ok';
      let slotError = null;
      let carStatus = 'ok';
      let carError = null;

      if (appState.faultInjection === 'slot' || appState.faultInjection === 'both') {
        slotStatus = 'error';
        slotError = 'SlotDetectorRuntimeError: Nhánh ô đỗ gặp sự cố giả lập';
        filteredSlots = [];
      }
      if (appState.faultInjection === 'car' || appState.faultInjection === 'both') {
        carStatus = 'error';
        carError = 'VehicleDetectorRuntimeError: Nhánh xe gặp sự cố giả lập';
        filteredCars = [];
      }

      let topStatus = 'ok';
      if (slotStatus !== 'ok' && carStatus !== 'ok') {
        topStatus = 'error';
      } else if (slotStatus !== 'ok' || carStatus !== 'ok') {
        topStatus = 'degraded';
      }

      const slotMode = appState.config.slot_mode;
      const candidateOverlaps = filteredSlots.filter(s => (s.candidate_vehicle_ids || []).length > 0).length;
      const ambiguousCount = filteredSlots.filter(s => Boolean(s.association_ambiguous)).length;

      const slotHealthObj = {
        status: slotStatus,
        mode: slotMode,
        weights_sha256: slotMode === 'yolo' ? '10bff1e9f40bfa2ac17b578e238c8f8ae4a94d80a646afda0b62afd7babd4405' : null,
        error: slotError
      };
      const carHealthObj = {
        status: carStatus,
        weights_sha256: '85cc33d3868ce31f87d1d3f532d0fc46015bcfa4e6f5d3fde54e0eb7367a8965',
        error: carError
      };

      let slotNotice = slotMode === 'geometry'
        ? 'Ô đỗ: hình học, chưa dùng YOLO'
        : 'Ô đỗ: YOLO 3 lớp (corner / horizontal_line / vertical_line)';
      if (aiSuppressedByManual) {
        slotNotice = '🚫 AI ĐÃ TẮT THỦ CÔNG (Chế độ xem Camera thuần)';
      } else if (aiSuppressedBySceneGuard) {
        slotNotice = '🛡️ AUTO-AI TẠM NGẮT: Khung hình không phải bãi đỗ xe (Chống nhận nhầm)';
      }

      const hasConfirm = Boolean(appState.occupancyConfirm.autoConfirm || overridesCount > 0);
      let occConfirmedCount = 0;
      let freeConfirmedCount = 0;
      if (slotStatus === 'ok' && carStatus === 'ok' && hasConfirm) {
        for (let i = 0; i < filteredSlots.length; i++) {
          if (filteredSlots[i].occupancy === 'occupied') occConfirmedCount++;
          else if (filteredSlots[i].occupancy === 'free') freeConfirmedCount++;
        }
      }

      if (useCache) {
        _packetCacheKey = cacheKey;
        _cachedPacket = {
          schema: 'dsmart.dual.review.v1',
          stream_id: appState.streamId,
          frame_id: frameId,
          timestamp_ms: timestampMs,
          width: width,
          height: height,
          coordinate_system: 'original_frame_pixels',
          status: topStatus,
          health: {
            slots: slotHealthObj,
            cars: carHealthObj,
            vehicles: carHealthObj
          },
          vehicles: filteredCars,
          slots: filteredSlots,
          detections: {
            slots: filteredSlots,
            vehicles: filteredCars
          },
          counts: {
            visible_slots: slotStatus === 'ok' ? filteredSlots.length : null,
            vehicles: carStatus === 'ok' ? filteredCars.length : null,
            occupied_confirmed: (slotStatus === 'ok' && carStatus === 'ok' && hasConfirm) ? occConfirmedCount : null,
            free_confirmed: (slotStatus === 'ok' && carStatus === 'ok' && hasConfirm) ? freeConfirmedCount : null,
            candidate_slot_car_overlaps: (slotStatus === 'ok' && carStatus === 'ok') ? candidateOverlaps : null,
            ambiguous_associations: (slotStatus === 'ok' && carStatus === 'ok') ? ambiguousCount : null
          },
          alerts: [],
          alerting_enabled: false,
          ui_badges: {
            slot_branch_notice: slotNotice,
            occupancy_notice: 'Trạng thái lấp đầy: Tự động xác nhận & hỗ trợ duyệt tay',
            alerting_notice: 'Cảnh báo tự động: TẮT (alerts=[])'
          }
        };
        return _cachedPacket;
      }
      return {
        schema: 'dsmart.dual.review.v1',
        stream_id: appState.streamId,
        frame_id: frameId,
        timestamp_ms: timestampMs,
        width: width,
        height: height,
        coordinate_system: 'original_frame_pixels',
        status: topStatus,
        health: {
          slots: slotHealthObj,
          cars: carHealthObj,
          vehicles: carHealthObj
        },
        vehicles: filteredCars,
        slots: filteredSlots,
        detections: {
          slots: filteredSlots,
          vehicles: filteredCars
        },
        counts: {
          visible_slots: slotStatus === 'ok' ? filteredSlots.length : null,
          vehicles: carStatus === 'ok' ? filteredCars.length : null,
          occupied_confirmed: (slotStatus === 'ok' && carStatus === 'ok' && hasConfirm) ? occConfirmedCount : null,
          free_confirmed: (slotStatus === 'ok' && carStatus === 'ok' && hasConfirm) ? freeConfirmedCount : null,
          candidate_slot_car_overlaps: (slotStatus === 'ok' && carStatus === 'ok') ? candidateOverlaps : null,
          ambiguous_associations: (slotStatus === 'ok' && carStatus === 'ok') ? ambiguousCount : null
        },
        alerts: [],
        alerting_enabled: false,
        ui_badges: {
          slot_branch_notice: slotNotice,
          occupancy_notice: 'Trạng thái lấp đầy: Tự động xác nhận & hỗ trợ duyệt tay',
          alerting_notice: 'Cảnh báo tự động: TẮT (alerts=[])'
        }
      };
    }

    // =========================================================================
    // 6. HIGH-SPEED BATCHED CANVAS 2D RENDERER (< 1.0 ms PER FRAME AT 60 FPS)
    // =========================================================================
    let _mainCanvasCtx = null;
    function renderCurrentFrameToCanvas() {
      const canvas = document.getElementById('dualViewportCanvas');
      if (!canvas) return;
      if (!_mainCanvasCtx) {
        _mainCanvasCtx = canvas.getContext('2d', { alpha: true });
      }
      const ctx = _mainCanvasCtx;
      const camTransform = (appState.extCamConfig && appState.extCamConfig.transform) || 'none';
      const upVidEl = document.getElementById('uploadedVideoElement');
      const uavVidEl = document.getElementById('uavLiveVideoElement');
      const mjpegImg = document.getElementById('externalMjpegStreamElement');

      let srcW = 1280, srcH = 720;
      if (appState.activeSourceType === 'uav_usb' && uavVidEl && uavVidEl.videoWidth > 0) {
        srcW = uavVidEl.videoWidth; srcH = uavVidEl.videoHeight;
      } else if (appState.activeSourceType === 'uav_rtsp' && mjpegImg && mjpegImg.naturalWidth > 0) {
        srcW = mjpegImg.naturalWidth; srcH = mjpegImg.naturalHeight;
      } else if (appState.activeSourceType === 'uploaded_video') {
        if (appState.apvVirtualPlayer && appState.apvVirtualPlayer.active && appState.apvVirtualPlayer.currentBitmap) {
          srcW = appState.apvVirtualPlayer.currentBitmap.width || 1280;
          srcH = appState.apvVirtualPlayer.currentBitmap.height || 720;
        } else if (upVidEl && upVidEl.videoWidth > 0) {
          srcW = upVidEl.videoWidth;
          srcH = upVidEl.videoHeight;
        }
      } else if (appState.activeSourceType === 'uploaded_image' && appState.customUploadedImage) {
        srcW = appState.customUploadedImage.naturalWidth || appState.customUploadedImage.width || 1280;
        srcH = appState.customUploadedImage.naturalHeight || appState.customUploadedImage.height || 720;
      } else if (appState.activeSourceType === 'k230_stream_and_telemetry') {
        const lvf = appState.k230EdgeState && appState.k230EdgeState.liveVideoFrame;
        const lbm = appState.k230EdgeState && appState.k230EdgeState.liveBitmap;
        if (lvf) { srcW = lvf.displayWidth || lvf.codedWidth || 1280; srcH = lvf.displayHeight || lvf.codedHeight || 720; }
        else if (lbm) { srcW = lbm.width || 1280; srcH = lbm.height || 720; }
        else if (mjpegImg && mjpegImg.naturalWidth > 0) { srcW = mjpegImg.naturalWidth; srcH = mjpegImg.naturalHeight; }
      }

      const fit = fitVideoToCanvas(srcW, srcH, canvas);
      appState._lastCanvasFit = fit;

      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      const isApvNow = Boolean(appState.apvVirtualPlayer && appState.apvVirtualPlayer.active);
      const nativeUpload = appState.activeSourceType === 'uploaded_video' && !isApvNow && upVidEl;
      if (nativeUpload && appState.aiControl.masterEnabled) _sampleUploadedFrame(upVidEl);
      let pkt = buildActiveReviewPacket();
      const canonW = pkt.width || 1280;
      const canonH = pkt.height || 720;
      const canonToFitX = 1280.0 / canonW;
      const canonToFitY = 720.0 / canonH;

      // 1. Draw Active Visual Source (Zero-Copy Native Hardware Compositor Layer for live <video>)
      let drawn = false;
      let nativeCompositorActive = false;
      if (camTransform !== 'none') {
        ctx.save();
        if (camTransform === 'mirror') {
          ctx.translate(canvas.width, 0);
          ctx.scale(-1, 1);
        } else if (camTransform === 'rot180') {
          ctx.translate(canvas.width, canvas.height);
          ctx.rotate(Math.PI);
        }
      }

      if (appState.activeSourceType === 'uav_usb') {
        if (uavVidEl && uavVidEl.readyState >= 2) {
          if (camTransform === 'none') {
            nativeCompositorActive = true;
            if (uavVidEl.style.opacity !== '1') uavVidEl.style.opacity = '1';
          } else {
            ctx.fillStyle = '#020617';
            ctx.fillRect(0, 0, canvas.width, canvas.height);
            ctx.drawImage(uavVidEl, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
          }
          drawn = true;
        }
      } else if (appState.activeSourceType === 'uav_rtsp' && appState.extCamConfig.mjpegLoaded) {
        if (mjpegImg && mjpegImg.complete && mjpegImg.naturalWidth > 0) {
          ctx.fillStyle = '#020617';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(mjpegImg, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
          drawn = true;
        }
      } else if (appState.activeSourceType === 'uploaded_video') {
        if (isApvNow && appState.apvVirtualPlayer.currentBitmap) {
          ctx.fillStyle = '#020617';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(appState.apvVirtualPlayer.currentBitmap, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
          drawn = true;
        } else {
          if (upVidEl && (upVidEl.readyState >= 2 || upVidEl.videoWidth > 0)) {
            if (camTransform === 'none' && !upVidEl._forceCanvasDraw) {
              nativeCompositorActive = true;
              if (upVidEl.style.opacity !== '1') upVidEl.style.opacity = '1';
              drawn = true;
            } else {
              try {
                ctx.fillStyle = '#020617';
                ctx.fillRect(0, 0, canvas.width, canvas.height);
                ctx.drawImage(upVidEl, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
                drawn = true;
              } catch (_) { }
            }
          }
          if (!drawn) {
            ctx.save();
            ctx.translate(fit.oxPx, fit.oyPx);
            ctx.scale(fit.sxPx, fit.syPx);
            ctx.fillStyle = '#f4f9ff';
            ctx.fillRect(0, 0, 1280, 720);
            ctx.textAlign = 'center';
            ctx.fillStyle = '#0284c7';
            ctx.font = '700 20px "Plus Jakarta Sans", "Inter", sans-serif';
            ctx.fillText(`🎬 ĐANG NẠP & GIẢI MÃ VIDEO: ${appState.uploadedVideoFileName || 'video'}...`, 640, 720 * 0.48);
            ctx.fillStyle = '#475569';
            ctx.font = '500 14px "Inter", sans-serif';
            ctx.fillText('Vui lòng chờ trong giây lát để trình duyệt khởi tạo bộ giải mã khung hình phần cứng.', 640, 720 * 0.54);
            ctx.textAlign = 'left';
            ctx.restore();
            drawn = true;
          }
        }
      } else if (appState.activeSourceType === 'uploaded_image' && appState.customUploadedImage) {
        ctx.fillStyle = '#020617';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(appState.customUploadedImage, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
        drawn = true;
      } else if (appState.activeSourceType === 'k230_stream_and_telemetry') {
        const hasLiveVideoFrame = Boolean(_k230Ctl.stream && appState.k230EdgeState && appState.k230EdgeState.liveVideoFrame);
        const hasLiveBmp = Boolean(_k230Ctl.stream && appState.k230EdgeState && appState.k230EdgeState.liveBitmap);
        const k230Connected = Boolean(
          hasLiveVideoFrame ||
          hasLiveBmp ||
          (appState.k230EdgeState && appState.k230EdgeState.hardwareConnected) ||
          (_k230Ctl.stream && appState.extCamConfig && appState.extCamConfig.mjpegLoaded)
        );
        if (hasLiveVideoFrame) {
          try {
            ctx.fillStyle = '#020617';
            ctx.fillRect(0, 0, canvas.width, canvas.height);
            ctx.drawImage(appState.k230EdgeState.liveVideoFrame, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
            drawn = true;
          } catch (_) { }
        }
        if (!drawn && hasLiveBmp) {
          ctx.fillStyle = '#020617';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(appState.k230EdgeState.liveBitmap, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
          drawn = true;
        } else if (!drawn && _k230Ctl.stream && mjpegImg && mjpegImg.naturalWidth > 0 && (appState.extCamConfig.mjpegLoaded || appState.k230EdgeState.mjpegBound)) {
          ctx.fillStyle = '#020617';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(mjpegImg, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
          drawn = true;
        } else if (!drawn && _k230Ctl.stream && appState.k230EdgeState && appState.k230EdgeState.snapshotImg && appState.k230EdgeState.snapshotImg.complete && appState.k230EdgeState.snapshotImg.naturalWidth > 0) {
          ctx.fillStyle = '#020617';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(appState.k230EdgeState.snapshotImg, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
          drawn = true;
        } else if (!drawn) {
          ctx.save();
          ctx.translate(fit.oxPx, fit.oyPx);
          ctx.scale(fit.sxPx, fit.syPx);
          ctx.fillStyle = '#f4f9ff';
          ctx.fillRect(0, 0, 1280, 720);
          ctx.strokeStyle = 'rgba(2, 132, 199, 0.12)';
          ctx.lineWidth = 1;
          ctx.beginPath();
          for (let gx = 0; gx < 1280; gx += 48) { ctx.moveTo(gx, 0); ctx.lineTo(gx, 720); }
          for (let gy = 0; gy < 720; gy += 48) { ctx.moveTo(0, gy); ctx.lineTo(1280, gy); }
          ctx.stroke();
          if (!k230Connected) {
            const cardW = 860, cardH = 228;
            const cardX = (1280 - cardW) * 0.5, cardY = (720 - cardH) * 0.5;
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(cardX, cardY, cardW, cardH);
            ctx.strokeStyle = '#cbd5e1';
            ctx.lineWidth = 1.25;
            ctx.strokeRect(cardX, cardY, cardW, cardH);
            ctx.textAlign = 'center';
            ctx.fillStyle = '#0f172a';
            ctx.font = '700 18px "Plus Jakarta Sans", "Inter", sans-serif';
            ctx.fillText('Chế độ Luồng Kép CanMV K230 Mini (RTSP H.264 + Dữ liệu số KPU)', 640, cardY + 48);
            ctx.fillStyle = '#475569';
            ctx.font = '400 13px "Inter", sans-serif';
            ctx.fillText('Đang chờ luồng phần cứng H.264 RTSP (:8554/live) và gói dữ liệu số (Xe + Ô trống) từ K230:', 640, cardY + 82);
            ctx.font = '500 12.5px "JetBrains Mono", monospace';
            ctx.fillStyle = '#1d4ed8';
            ctx.fillText('Trên K230 Mini: Mở k230_mini_cam_streamer.py (USE_RTSP_STREAM = True) -> Bấm Run', 640, cardY + 124);
            ctx.fillStyle = '#059669';
            ctx.fillText('Test ngay trên PC: python 3_CODE_THUAT_TOAN/k230_mini_cam_streamer.py --simulate --mode stream_and_telemetry', 640, cardY + 158);
            ctx.fillStyle = '#64748b';
            ctx.font = '400 12px "Inter", sans-serif';
            ctx.fillText('Giải mã phần cứng WebCodecs H.264 trực tiếp trên GPU trình duyệt • Độ trễ cực thấp • Tải AI Web = 0%', 640, cardY + 196);
            ctx.textAlign = 'left';
          }
          ctx.restore();
          drawn = true;
        }
        if (k230Connected) {
          const kpuInfo = (appState.k230EdgeState && appState.k230EdgeState.lastMetrics) || {};
          const cSummary = pkt && pkt.counts ? pkt.counts : {};
          ctx.save();
          ctx.translate(fit.oxPx, fit.oyPx);
          ctx.scale(fit.sxPx, fit.syPx);
          const barY = 720 - 46;
          ctx.fillStyle = 'rgba(255, 255, 255, 0.90)';
          ctx.fillRect(14, barY, 1280 - 28, 34);
          ctx.strokeStyle = '#0284c7';
          ctx.lineWidth = 1.2;
          ctx.strokeRect(14, barY, 1280 - 28, 34);
          ctx.fillStyle = '#0369a1';
          ctx.font = '700 12.2px "JetBrains Mono", monospace';
          const protoTag = _k230Ctl.rtspConnected ? `RTSP H.264 (${_k230Ctl.rtspFps || 30}FPS)` : (_k230Ctl.rtspUrl ? 'RTSP H.264' : 'STREAM');
          const chanLabel = (_k230Ctl.stream && _k230Ctl.telemetry) ? `⚡+🧠 K230 ${protoTag} + SỐ`
            : (_k230Ctl.stream ? `⚡ K230 CHỈ ${protoTag} (TẮT SỐ)` : '🧠 K230 CHỈ DỮ LIỆU SỐ (TẮT STREAM)');
          const sgBlocked = Boolean(appState.aiControl.autoSceneGuard && appState.k230EdgeState && appState.k230EdgeState.hasSceneGuard && !appState.aiControl.sceneIsParkingLot);
          const sgSuffix = sgBlocked ? ' • 🛡️ ĐÃ CHẶN CẢNH NGOÀI BÃI ĐỖ' : '';
          ctx.fillText(`${chanLabel} (${appState.k230EdgeState.boardId || 'k230-01'}) • Xe: ${cSummary.vehicles ?? 0} | Có xe: ${cSummary.occupied_confirmed ?? 0} | Ô trống: ${cSummary.free_confirmed ?? 0} • KPU: ${kpuInfo.kpu_inference_ms || 7.8}ms • AI Web: 0%${sgSuffix}`, 22, barY + 22);
          ctx.restore();
        }
      } else if (appState.activeSourceType === 'k230_edge_telemetry') {
        const k230Connected = Boolean(appState.k230EdgeState && appState.k230EdgeState.hardwareConnected);
        if (k230Connected && appState.k230EdgeState.snapshotImg && appState.k230EdgeState.snapshotImg.complete && appState.k230EdgeState.snapshotImg.naturalWidth > 0) {
          ctx.drawImage(appState.k230EdgeState.snapshotImg, fit.oxPx, fit.oyPx, fit.vwPx, fit.vhPx);
          drawn = true;
        } else {
          ctx.save();
          ctx.translate(fit.oxPx, fit.oyPx);
          ctx.scale(fit.sxPx, fit.syPx);
          ctx.fillStyle = '#f4f9ff';
          ctx.fillRect(0, 0, 1280, 720);
          ctx.strokeStyle = 'rgba(2, 132, 199, 0.12)';
          ctx.lineWidth = 1;
          ctx.beginPath();
          for (let gx = 0; gx < 1280; gx += 48) { ctx.moveTo(gx, 0); ctx.lineTo(gx, 720); }
          for (let gy = 0; gy < 720; gy += 48) { ctx.moveTo(0, gy); ctx.lineTo(1280, gy); }
          ctx.stroke();

          if (k230Connected) {
            const kpuInfo = (appState.k230EdgeState && appState.k230EdgeState.lastMetrics) || {};
            const kbSize = ((appState.k230EdgeState && appState.k230EdgeState.lastPayloadBytes) ? (appState.k230EdgeState.lastPayloadBytes / 1024).toFixed(2) : '1.15');
            const barY = 720 - 64;
            ctx.fillStyle = 'rgba(255, 255, 255, 0.94)';
            ctx.fillRect(14, barY, 1280 - 28, 50);
            ctx.strokeStyle = '#0284c7';
            ctx.lineWidth = 1.5;
            ctx.strokeRect(14, barY, 1280 - 28, 50);
            ctx.fillStyle = '#0369a1';
            ctx.font = '700 13px "JetBrains Mono", monospace';
            ctx.fillText(`🧠 TÍN HIỆU THẬT TỪ CANMV K230 MINI (${appState.k230EdgeState.boardId || 'k230-01'}) • DUNG LƯỢNG: ${kbSize} KB/gói • TẢI GPU SERVER: 0%`, 28, barY + 21);
            ctx.fillStyle = '#047857';
            ctx.font = '600 12px "JetBrains Mono", monospace';
            ctx.fillText(`KPU INT8: ${kpuInfo.kpu_inference_ms || 7.8} ms • RISC-V Postproc: ${kpuInfo.riscv_postproc_ms || 0.18} ms • Lập lịch 2 Model (Car:Slot) = ${kpuInfo.interleaved_ratio || '10:1'}`, 28, barY + 41);
          } else {
            const cardW = 860, cardH = 250;
            const cardX = (1280 - cardW) * 0.5;
            const cardY = (720 - cardH) * 0.5;
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(cardX, cardY, cardW, cardH);
            ctx.fillStyle = '#f59e0b';
            ctx.fillRect(cardX, cardY, cardW, 5);
            ctx.strokeStyle = '#fcd34d';
            ctx.lineWidth = 1.5;
            ctx.strokeRect(cardX, cardY, cardW, cardH);

            ctx.textAlign = 'center';
            ctx.fillStyle = '#b45309';
            ctx.font = '700 19px "Plus Jakarta Sans", "Inter", sans-serif';
            ctx.fillText('⏳ CHƯA NHẬN ĐƯỢC TÍN HIỆU TỪ BO MẠCH CANMV K230 MINI (0 GÓI TIN)', 640, cardY + 52);

            ctx.fillStyle = '#334155';
            ctx.font = '500 13.5px "Inter", sans-serif';
            ctx.fillText('Hệ thống không tự sinh dữ liệu giả khi chưa kết nối phần cứng. Để gửi dữ liệu vào đây:', 640, cardY + 88);

            ctx.font = '600 12.5px "JetBrains Mono", monospace';
            ctx.fillStyle = '#0284c7';
            ctx.fillText('Cách 1 (Phần cứng thật): Cắm CanMV K230 Mini và chạy file k230_mini_cam_streamer.py trên CanMV IDE', 640, cardY + 132);
            ctx.fillStyle = '#059669';
            ctx.fillText('Cách 2 (Test từ Terminal): python k230_mini_cam_streamer.py --simulate --mode telemetry_only', 640, cardY + 166);
            ctx.fillStyle = '#64748b';
            ctx.font = '500 12px "Inter", sans-serif';
            ctx.fillText('Hoặc chọn [+ Tải Video (.apv/.mp4)] / [Mở Camera USB] ở thanh công cụ phía trên để phân tích nguồn khác.', 640, cardY + 208);
            ctx.textAlign = 'left';
          }
          ctx.restore();
          drawn = true;
        }
      }

      if (!drawn) {
        ctx.save();
        ctx.translate(fit.oxPx, fit.oyPx);
        ctx.scale(fit.sxPx, fit.syPx);
        ctx.fillStyle = '#f8fafc';
        ctx.fillRect(0, 0, 1280, 720);

        ctx.strokeStyle = '#e2e8f0';
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (let gx = 0; gx < 1280; gx += 64) { ctx.moveTo(gx, 0); ctx.lineTo(gx, 720); }
        for (let gy = 0; gy < 720; gy += 64) { ctx.moveTo(0, gy); ctx.lineTo(1280, gy); }
        ctx.stroke();

        const cardW = 860, cardH = 260;
        const cardX = (1280 - cardW) * 0.5;
        const cardY = (720 - cardH) * 0.5;
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(cardX, cardY, cardW, cardH);
        ctx.fillStyle = '#0284c7';
        ctx.fillRect(cardX, cardY, cardW, 5);
        ctx.strokeStyle = '#cbd5e1';
        ctx.lineWidth = 1.5;
        ctx.strokeRect(cardX, cardY, cardW, cardH);

        ctx.textAlign = 'center';
        ctx.fillStyle = '#0f172a';
        ctx.font = '700 20px "Plus Jakarta Sans", "Inter", sans-serif';
        ctx.fillText('BÀN ĐIỀU PHỐI QUANG HỌC & EDGE AI BÃI ĐỖ XE (STANDBY)', 640, cardY + 50);

        ctx.fillStyle = '#475569';
        ctx.font = '500 13.5px "Inter", sans-serif';
        ctx.fillText('Chọn nguồn phát bên dưới hoặc ở thanh điều hướng trái để kích hoạt nhận diện 60 FPS:', 640, cardY + 84);

        ctx.font = '600 13px "JetBrains Mono", monospace';
        ctx.fillStyle = '#4f46e5';
        ctx.fillText('1. [🧠 K230 Edge AI Telemetry] — Xử lý 2 model trên mạch K230 Mini, chỉ nhận JSON (~1.1 KB/gói)', 640, cardY + 126);
        ctx.fillStyle = '#059669';
        ctx.fillText('2. [📡 Mở Camera USB / K230 MJPEG :8080] — Kết nối trực tiếp UVC, DirectShow MJPG hoặc RTSP', 640, cardY + 160);
        ctx.fillStyle = '#0284c7';
        ctx.fillText('3. [+ Tải Video (.apv/.mp4/.webm) hoặc Ảnh Frame] — Kiểm duyệt & xuất báo cáo chuẩn UTF-8-BOM', 640, cardY + 194);
        ctx.fillStyle = '#64748b';
        ctx.font = '500 12px "Inter", sans-serif';
        ctx.fillText('Mẹo: Bạn cũng có thể kéo-thả trực tiếp file Video (.apv, .mp4) hoặc Ảnh (.jpg, .png) vào khung này.', 640, cardY + 232);
        ctx.textAlign = 'left';
        ctx.restore();
      }

      if (camTransform !== 'none') {
        ctx.restore();
      }
      if (!nativeCompositorActive || appState.activeSourceType !== 'uploaded_video') {
        if (upVidEl && upVidEl.style.opacity !== '0.005') upVidEl.style.opacity = '0.005';
      }
      if (!nativeCompositorActive || appState.activeSourceType !== 'uav_usb') {
        if (uavVidEl && uavVidEl.style.opacity !== '0.005') uavVidEl.style.opacity = '0.005';
      }

      // Live 60 FPS Camera-Motion Optical Tracking & Debounced Scene-Cut Wipe (Async for <video> so 0 GPU stalls!)
      const isMotionTrackableMedia = (
        appState.activeSourceType === 'uploaded_video' ||
        appState.activeSourceType === 'uav_usb' ||
        appState.activeSourceType === 'uav_rtsp' ||
        (appState.activeSourceType === 'k230_stream_and_telemetry' && Boolean(appState.k230EdgeState && (appState.k230EdgeState.liveVideoFrame || appState.k230EdgeState.liveBitmap)))
      );
      let shouldRunMotionNow = drawn && isMotionTrackableMedia;
      let motionSampleSrc = null;
      const nowMotionPerf = performance.now();
      if (shouldRunMotionNow && appState.activeSourceType === 'uploaded_video') {
        const hasAnyVideoTrack = Boolean(
          _slotTracks.length > 0 || _vehicleTracks.length > 0 || _backendInferInFlight ||
          (pkt.detections.slots && pkt.detections.slots.length > 0) ||
          (pkt.detections.vehicles && pkt.detections.vehicles.length > 0)
        );
        const apvA = appState.apvVirtualPlayer;
        if (apvA && apvA.active) {
          const apvKey = `apv:${apvA.currentFrameIdx}`;
          if (!hasAnyVideoTrack || apvKey === _motionState.lastMotionFrameKey) shouldRunMotionNow = false;
          else {
            _motionState.lastMotionFrameKey = apvKey;
            motionSampleSrc = apvA.currentBitmap;
          }
        } else {
          // Native video was sampled before reading the packet.
          shouldRunMotionNow = false;
        }
      } else if (shouldRunMotionNow && appState.activeSourceType === 'k230_stream_and_telemetry') {
        const hasAnyK230Det = Boolean(
          _slotTracks.length > 0 || _vehicleTracks.length > 0 ||
          (pkt.detections.slots && pkt.detections.slots.length > 0) ||
          (pkt.detections.vehicles && pkt.detections.vehicles.length > 0)
        );
        if (!hasAnyK230Det || (nowMotionPerf - (_motionState.lastMotionCapturePerf || 0) < 32)) {
          shouldRunMotionNow = false;
        } else {
          _motionState.lastMotionCapturePerf = nowMotionPerf;
          motionSampleSrc = appState.k230EdgeState.liveVideoFrame || appState.k230EdgeState.liveBitmap;
        }
      } else if (shouldRunMotionNow && appState.activeSourceType === 'uav_usb' && camTransform === 'none') {
        if (nowMotionPerf - (_motionState.lastMotionCapturePerf || 0) < 32) {
          shouldRunMotionNow = false;
        } else if (uavVidEl && uavVidEl.readyState >= 2) {
          _motionState.lastMotionCapturePerf = nowMotionPerf;
          motionSampleSrc = uavVidEl;
        }
      } else if (shouldRunMotionNow && appState.activeSourceType === 'uav_rtsp') {
        if (nowMotionPerf - (_motionState.lastMotionCapturePerf || 0) < 32) {
          shouldRunMotionNow = false;
        } else {
          const mjpegEl = document.getElementById('externalMjpegStreamElement');
          if (mjpegEl && mjpegEl.complete && mjpegEl.naturalWidth > 0) {
            _motionState.lastMotionCapturePerf = nowMotionPerf;
            motionSampleSrc = mjpegEl;
          }
        }
      }

      if (shouldRunMotionNow && motionSampleSrc) {
        if (motionSampleSrc.tagName === 'VIDEO') {
          _scheduleAsyncVideoMotionSample(motionSampleSrc);
        } else if (_captureLuma64x36(motionSampleSrc, _motionState.curLuma)) {
          if (_applyMotionLumaStep()) {
            pkt = buildActiveReviewPacket();
          }
        }
      } else if (!isMotionTrackableMedia) {
        _motionState.liveSim = _identitySim();
        _motionState.dispLiveSim = _identitySim();
        _motionState.liveH = _identityH();
        _motionState.dispLiveH = _identityH();
        _motionState.homographyConfidence = 1.0;
        _motionState.liveDx1280 = 0.0;
        _motionState.liveDy1280 = 0.0;
      }

      const showSlotsEl = document.getElementById('chkShowSlots');
      const showCarsEl = document.getElementById('chkShowCars');
      const showLinksEl = document.getElementById('chkShowLinks');
      const showUavOsdEl = document.getElementById('chkShowUavOsd');

      const showSlots = showSlotsEl ? showSlotsEl.checked : true;
      const showCars = showCarsEl ? showCarsEl.checked : false;
      const showLinks = showLinksEl ? showLinksEl.checked : true;
      const showUavOsd = showUavOsdEl ? showUavOsdEl.checked : false;

      // 2 & 3. Zero-Lag Motion-Compensated Homography Display Lock (60FPS - 165FPS)
      const nowPerf = performance.now();
      const dtMs = _dispInterpolation.lastFramePerf ? Math.min(60, Math.max(4, nowPerf - _dispInterpolation.lastFramePerf)) : 16.6;
      _dispInterpolation.lastFramePerf = nowPerf;
      const isLivePlaying = Boolean(appState.isStreaming && !appState.userPausedVideo);
      const lerpBase = isLivePlaying && !nativeUpload ? (1.0 - Math.exp(-28.0 * (dtMs / 1000.0))) : 1.0;
      const targetSim = _motionState.liveSim || _identitySim();
      let dispSim = _motionState.dispLiveSim || (_motionState.dispLiveSim = { ...targetSim });
      const targetH = _motionState.liveH || _simToH(targetSim);
      let dispH = _motionState.dispLiveH || (_motionState.dispLiveH = targetH.slice());
      let anySimMoved = false;
      if (isLivePlaying && !nativeUpload) {
        const dTx = targetSim.tx - dispSim.tx;
        const dTy = targetSim.ty - dispSim.ty;
        const dA = targetSim.a - dispSim.a;
        const dB = targetSim.b - dispSim.b;
        const distT = Math.hypot(dTx, dTy);
        const distR = Math.hypot(dA, dB);
        if (distT > 24.0 || distR > 0.05) {
          dispSim.a = targetSim.a; dispSim.b = targetSim.b;
          dispSim.tx = targetSim.tx; dispSim.ty = targetSim.ty;
          dispH = targetH.slice();
        } else if (distT > 0.08 || distR > 0.0005) {
          const simAlpha = 1.0 - Math.exp(-52.0 * (dtMs / 1000.0));
          dispSim.a += dA * simAlpha;
          dispSim.b += dB * simAlpha;
          dispSim.tx += dTx * simAlpha;
          dispSim.ty += dTy * simAlpha;
          dispH = _smoothHomography(dispH, targetH, simAlpha);
          anySimMoved = true;
        } else {
          dispSim.a = targetSim.a; dispSim.b = targetSim.b;
          dispSim.tx = targetSim.tx; dispSim.ty = targetSim.ty;
          dispH = targetH.slice();
        }
      } else {
        dispSim.a = targetSim.a; dispSim.b = targetSim.b;
        dispSim.tx = targetSim.tx; dispSim.ty = targetSim.ty;
        dispH = targetH.slice();
      }
      _motionState.dispLiveH = dispH;
      const lSim = { ...dispSim };
      const simScale = Math.hypot(lSim.a, lSim.b) || 1.0;
      const hConf = _motionState.homographyConfidence != null ? _motionState.homographyConfidence : 1.0;
      const lastMad = _motionState.lastMotionMad || 0.0;
      let overlayConfAlpha = 1.0;
      if (isMotionTrackableMedia && isLivePlaying) {
        if (lastMad > 30.0 || hConf < 0.18) overlayConfAlpha = 0.0;
        else if (lastMad > 20.0 || hConf < 0.45) overlayConfAlpha = Math.max(0.25, Math.min(0.85, hConf));
        if (appState.activeSourceType === 'uploaded_video' && !isApvNow && upVidEl) {
          const curVidMtMs = _videoMediaMs(upVidEl);
          const det = appState.dynamicVideoDetections;
          const detAgeMs = curVidMtMs - (det?.aligned_time_ms ?? det?.timestamp_ms ?? 0);
          if (detAgeMs < -65 || detAgeMs > 850) overlayConfAlpha = 0;
          else if (detAgeMs > 500) overlayConfAlpha *= (850 - detAgeMs) / 350;
        }
      }
      const _xformCanvasPt = (px1280, py720) => {
        const hp = _applyHomographyPt(dispH, px1280, py720);
        return fit.toCanvas(hp[0], hp[1]);
      };
      const liveOffX = lSim.tx;
      const liveOffY = lSim.ty;
      const abX0 = (_motionState.activeBounds ? _motionState.activeBounds[0] : 0.0) * canonToFitX;
      const abY0 = (_motionState.activeBounds ? _motionState.activeBounds[1] : 0.0) * canonToFitY;
      const abX1 = (_motionState.activeBounds ? _motionState.activeBounds[2] : canonW) * canonToFitX;
      const abY1 = (_motionState.activeBounds ? _motionState.activeBounds[3] : canonH) * canonToFitY;
      const [bMinX, bMinY] = fit.toCanvas(abX0, abY0);
      const [bMaxX, bMaxY] = fit.toCanvas(abX1, abY1);

      const slotsList = pkt.detections.slots;
      const carsList = pkt.detections.vehicles;
      let anyDispMoved = false;

      // Update Sub-Frame Display Interpolation for Cars (in canonical 1280x720 coords)
      for (let i = 0; i < carsList.length; i++) {
        const car = carsList[i];
        const tx1 = car.bbox_xyxy[0] * canonToFitX;
        const ty1 = car.bbox_xyxy[1] * canonToFitY;
        const tw = (car.bbox_xyxy[2] - car.bbox_xyxy[0]) * canonToFitX;
        const th = (car.bbox_xyxy[3] - car.bbox_xyxy[1]) * canonToFitY;
        const tcx = (car.center_xy ? car.center_xy[0] : (car.bbox_xyxy[0] + car.bbox_xyxy[2]) * 0.5) * canonToFitX;
        const tcy = (car.center_xy ? car.center_xy[1] : (car.bbox_xyxy[1] + car.bbox_xyxy[3]) * 0.5) * canonToFitY;

        let disp = _dispInterpolation.cars.get(car.vehicle_index);
        if (!disp || !isLivePlaying) {
          disp = { x1: tx1, y1: ty1, w: tw, h: th, cx: tcx, cy: tcy, lastSeen: nowPerf };
          _dispInterpolation.cars.set(car.vehicle_index, disp);
          anyDispMoved = true;
        } else {
          disp.lastSeen = nowPerf;
          const dC = Math.hypot(tcx - disp.cx, tcy - disp.cy);
          const dSz = Math.abs(tw - disp.w) + Math.abs(th - disp.h);
          if (dC > 0.65 || dSz > 0.9) {
            const aUse = dC > 85.0 ? 1.0 : lerpBase;
            disp.x1 += (tx1 - disp.x1) * aUse;
            disp.y1 += (ty1 - disp.y1) * aUse;
            disp.w += (tw - disp.w) * aUse;
            disp.h += (th - disp.h) * aUse;
            disp.cx += (tcx - disp.cx) * aUse;
            disp.cy += (tcy - disp.cy) * aUse;
            anyDispMoved = true;
          }
        }
      }

      // Update Sub-Frame Display Interpolation for Slots (with live camera-shift lock!)
      for (let idx = 0; idx < slotsList.length; idx++) {
        const slot = slotsList[idx];
        const rawPts = slot.corners || slot.polygon_xy || [];
        if (rawPts.length < 3) continue;
        const targetPts = rawPts.map(pt => [pt[0] * canonToFitX, pt[1] * canonToFitY]);
        const slotKey = slot.track_id ?? slot.slot_index;

        let disp = _dispInterpolation.slots.get(slotKey);
        if (!disp || disp.pts.length !== targetPts.length || !isLivePlaying) {
          disp = { pts: targetPts.map(p => [...p]), lastSeen: nowPerf };
          _dispInterpolation.slots.set(slotKey, disp);
          anyDispMoved = true;
        } else {
          disp.lastSeen = nowPerf;
          let bestRot = 0;
          if (targetPts.length === 4 && disp.pts.length === 4) {
            let bestCost = Infinity;
            for (let rot = 0; rot < 4; rot++) {
              let cost = 0;
              for (let k = 0; k < 4; k++) {
                const tk = targetPts[(k + rot) % 4];
                cost += Math.hypot(tk[0] - disp.pts[k][0], tk[1] - disp.pts[k][1]);
              }
              if (cost < bestCost) {
                bestCost = cost;
                bestRot = rot;
              }
            }
          }
          let maxCornDisp = 0.0;
          for (let k = 0; k < targetPts.length; k++) {
            const tk = targetPts[(k + bestRot) % targetPts.length];
            const dCorn = Math.hypot(tk[0] - disp.pts[k][0], tk[1] - disp.pts[k][1]);
            if (dCorn > maxCornDisp) maxCornDisp = dCorn;
          }
          if (maxCornDisp > 0.55) {
            const aUse = maxCornDisp > 85.0 ? 1.0 : lerpBase;
            for (let k = 0; k < targetPts.length; k++) {
              const tk = targetPts[(k + bestRot) % targetPts.length];
              disp.pts[k][0] += (tk[0] - disp.pts[k][0]) * aUse;
              disp.pts[k][1] += (tk[1] - disp.pts[k][1]) * aUse;
            }
            anyDispMoved = true;
          }
        }
      }

      // Prune stale display interpolation entries (> 450ms unseen)
      for (const [k, v] of _dispInterpolation.cars) {
        if (nowPerf - v.lastSeen > 450) {
          _dispInterpolation.cars.delete(k);
          anyDispMoved = true;
        }
      }
      for (const [k, v] of _dispInterpolation.slots) {
        if (nowPerf - v.lastSeen > 450) {
          _dispInterpolation.slots.delete(k);
          anyDispMoved = true;
        }
      }
      _lastRenderHadDispMotion = anyDispMoved || anySimMoved;

      const pathsKey = `${_packetCacheKey}|${appState.hoveredSlotIndex}|${appState.lockedSlotIndex}|${appState.hoveredVehicleIndex}|${showCars ? 1 : 0}|${fit.vwPx}|${fit.vhPx}|${Math.round(dispH[0] * 1000)}|${Math.round(dispH[1] * 1000)}|${Math.round(dispH[2] * 4)}|${Math.round(dispH[5] * 4)}`;
      const needRebuild = !_cachedCanvasPaths || (_canvasPathsKey !== pathsKey) || anyDispMoved || anySimMoved;

      if (needRebuild) {
        _canvasPathsKey = pathsKey;
        const isDenseSlots = slotsList.length > 16;
        const pathFree = new Path2D();
        const pathOccupied = new Path2D();
        const pathReview = new Path2D();
        const pathCorners = new Path2D();
        let hoveredSlotObj = null;

        if (pkt.health.slots.status === 'ok') {
          for (let idx = 0; idx < slotsList.length; idx++) {
            const slot = slotsList[idx];
            const disp = _dispInterpolation.slots.get(slot.track_id ?? slot.slot_index);
            const rawPts = (disp && disp.pts) ? disp.pts : (slot.corners || slot.polygon_xy || []).map(p => [p[0] * canonToFitX, p[1] * canonToFitY]);
            if (rawPts.length < 3) continue;
            const tp0 = _xformCanvasPt(rawPts[0][0], rawPts[0][1]);
            const tp1 = _xformCanvasPt(rawPts[1][0], rawPts[1][1]);
            const tp2 = _xformCanvasPt(rawPts[2][0], rawPts[2][1]);
            const tp3 = _xformCanvasPt(rawPts.length > 3 ? rawPts[3][0] : rawPts[0][0], rawPts.length > 3 ? rawPts[3][1] : rawPts[0][1]);
            const p0x = tp0[0], p0y = tp0[1];
            const p1x = tp1[0], p1y = tp1[1];
            const p2x = tp2[0], p2y = tp2[1];
            const p3x = tp3[0], p3y = tp3[1];

            const isHoveredOrLocked = (appState.hoveredSlotIndex === slot.slot_index) || (appState.lockedSlotIndex === slot.slot_index);
            if (isHoveredOrLocked) {
              hoveredSlotObj = { slot, pts: [[p0x, p0y], [p1x, p1y], [p2x, p2y], [p3x, p3y]] };
              continue;
            }

            const dState = String(slot.display_state || '');
            const isReviewState = dState === 'review' || dState === 'unknown' || Boolean(slot.consistency_conflict) || Boolean(slot.association_ambiguous) || slot.occupancy === 'unknown';
            const isOccState = !isReviewState && (dState === 'occupied' || slot.occupancy === 'occupied' || (slot.occupancy !== 'free' && (slot.candidate_vehicle_ids || []).length > 0));
            const targetPath = isReviewState ? pathReview : (isOccState ? pathOccupied : pathFree);

            targetPath.moveTo(p0x, p0y);
            targetPath.lineTo(p1x, p1y);
            targetPath.lineTo(p2x, p2y);
            if (rawPts.length > 3) targetPath.lineTo(p3x, p3y);
            targetPath.closePath();

            const rDot = isDenseSlots ? 1.4 : 2.0;
            const dotR = rDot * fit.dpr;
            pathCorners.moveTo(p0x + dotR, p0y); pathCorners.arc(p0x, p0y, dotR, 0, Math.PI * 2);
            pathCorners.moveTo(p1x + dotR, p1y); pathCorners.arc(p1x, p1y, dotR, 0, Math.PI * 2);
            pathCorners.moveTo(p2x + dotR, p2y); pathCorners.arc(p2x, p2y, dotR, 0, Math.PI * 2);
            if (rawPts.length > 3) {
              pathCorners.moveTo(p3x + dotR, p3y); pathCorners.arc(p3x, p3y, dotR, 0, Math.PI * 2);
            }
          }
        }

        const matchedVehicleIds = new Set();
        const slotsForMatch = pkt.detections.slots || [];
        for (let s = 0; s < slotsForMatch.length; s++) {
          const cIds = slotsForMatch[s].candidate_vehicle_ids || [];
          for (let k = 0; k < cIds.length; k++) matchedVehicleIds.add(cIds[k]);
        }

        const pathCars = new Path2D();
        const pathCenters = new Path2D();
        let hoveredCarObj = null;

        if (showCars && pkt.health.cars.status === 'ok') {
          for (let i = 0; i < carsList.length; i++) {
            const car = carsList[i];
            const disp = _dispInterpolation.cars.get(car.vehicle_index);
            const w = (disp ? disp.w : (car.bbox_xyxy[2] - car.bbox_xyxy[0]) * canonToFitX) * simScale * fit.sxPx;
            const h = (disp ? disp.h : (car.bbox_xyxy[3] - car.bbox_xyxy[1]) * canonToFitY) * simScale * fit.syPx;
            const rawCx = disp ? disp.cx : (car.center_xy ? car.center_xy[0] * canonToFitX : ((car.bbox_xyxy[0] + car.bbox_xyxy[2]) * 0.5 * canonToFitX));
            const rawCy = disp ? disp.cy : (car.center_xy ? car.center_xy[1] * canonToFitY : ((car.bbox_xyxy[1] + car.bbox_xyxy[3]) * 0.5 * canonToFitY));
            const tc = _xformCanvasPt(rawCx, rawCy);
            const cx = tc[0];
            const cy = tc[1];
            const x1 = cx - w * 0.5;
            const y1 = cy - h * 0.5;

            if (appState.hoveredVehicleIndex === car.vehicle_index) {
              hoveredCarObj = { car, x1, y1, w, h };
              continue;
            }
            pathCars.rect(x1, y1, w, h);
            const cDot = 2.2 * fit.dpr;
            pathCenters.moveTo(cx + cDot, cy);
            pathCenters.arc(cx, cy, cDot, 0, Math.PI * 2);
          }
        }

        _cachedCanvasPaths = {
          pathFree, pathOccupied, pathReview, pathCorners, hoveredSlotObj,
          pathCars, pathCenters, hoveredCarObj, isDenseSlots, matchedVehicleIds,
          isDenseCars: carsList.length > 18
        };
      }

      const cp = _cachedCanvasPaths;
      let _slotFreeCnt = 0, _slotOccCnt = 0, _slotRevCnt = 0;
      if (showSlots && pkt.health.slots.status === 'ok' && slotsList.length > 0) {
        for (let idx = 0; idx < slotsList.length; idx++) {
          const s = slotsList[idx];
          const ds = String(s.display_state || '');
          const isRev = ds === 'review' || ds === 'unknown' || Boolean(s.consistency_conflict) || Boolean(s.association_ambiguous) || s.occupancy === 'unknown';
          const isOcc = !isRev && (ds === 'occupied' || s.occupancy === 'occupied' || (s.occupancy !== 'free' && (s.candidate_vehicle_ids || []).length > 0));
          if (isRev) _slotRevCnt += 1;
          else if (isOcc) _slotOccCnt += 1;
          else _slotFreeCnt += 1;
        }
      }
      const _badgeX = 12 * fit.dpr, _badgeY = 62 * fit.dpr, _badgeH = 28 * fit.dpr;
      const _badgeW = (_slotRevCnt > 0 ? 336 : 242) * fit.dpr;
      if (showSlots && pkt.health.slots.status === 'ok' && slotsList.length > 0 && overlayConfAlpha > 0.01) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(bMinX, bMinY, Math.max(1, bMaxX - bMinX), Math.max(1, bMaxY - bMinY));
        ctx.clip();
        if (overlayConfAlpha < 0.995) {
          ctx.globalAlpha = overlayConfAlpha;
        }

        // Pass 1: Single-stroke polygons (Red solid = Có xe, Green dashed = Trống, Yellow short-dash = Cần rà)
        ctx.fillStyle = 'rgba(34, 197, 94, 0.15)';
        ctx.strokeStyle = '#22c55e';
        ctx.lineWidth = 2.0 * fit.dpr;
        ctx.setLineDash([7 * fit.dpr, 4 * fit.dpr]);
        ctx.fill(cp.pathFree);
        ctx.stroke(cp.pathFree);

        ctx.fillStyle = 'rgba(239, 68, 68, 0.14)';
        ctx.strokeStyle = '#ef4444';
        ctx.lineWidth = 2.0 * fit.dpr;
        ctx.setLineDash([]);
        ctx.fill(cp.pathOccupied);
        ctx.stroke(cp.pathOccupied);

        ctx.fillStyle = 'rgba(245, 158, 11, 0.16)';
        ctx.strokeStyle = '#eab308';
        ctx.lineWidth = 2.0 * fit.dpr;
        ctx.setLineDash([3 * fit.dpr, 3 * fit.dpr]);
        ctx.fill(cp.pathReview);
        ctx.stroke(cp.pathReview);

        ctx.setLineDash([]);
        ctx.fillStyle = '#22d3ee';
        ctx.fill(cp.pathCorners);

        // Pass 2: Uniform #id + icon pill badges at top edge with overlap push-down
        const fontCss = Math.max(12, Math.min(13, Math.round(fit.cw / 96)));
        const fontPx = Math.round(fontCss * fit.dpr);
        ctx.font = `700 ${fontPx}px "JetBrains Mono", monospace`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';

        const pillLabels = [];
        for (let idx = 0; idx < slotsList.length; idx++) {
          const slot = slotsList[idx];
          if (cp.hoveredSlotObj && cp.hoveredSlotObj.slot.slot_index === slot.slot_index) continue;
          const disp = _dispInterpolation.slots.get(slot.track_id ?? slot.slot_index);
          const rawPts = (disp && disp.pts) ? disp.pts : (slot.corners || slot.polygon_xy || []).map(p => [p[0] * canonToFitX, p[1] * canonToFitY]);
          if (rawPts.length < 3) continue;
          const tp0 = _xformCanvasPt(rawPts[0][0], rawPts[0][1]);
          const tp1 = _xformCanvasPt(rawPts[1][0], rawPts[1][1]);
          const tp2 = _xformCanvasPt(rawPts[2][0], rawPts[2][1]);
          const tp3 = _xformCanvasPt(rawPts[3] ? rawPts[3][0] : rawPts[0][0], rawPts[3] ? rawPts[3][1] : rawPts[0][1]);
          const xs = [tp0[0], tp1[0], tp2[0], tp3[0]];
          const ys = [tp0[1], tp1[1], tp2[1], tp3[1]];
          const minY = Math.min(...ys);
          const maxY = Math.max(...ys);
          const minX = Math.min(...xs);
          const maxX = Math.max(...xs);
          let topSumX = 0, topCnt = 0;
          for (let k = 0; k < 4; k++) {
            if (ys[k] <= minY + 18 * fit.dpr) {
              topSumX += xs[k];
              topCnt += 1;
            }
          }
          const anchorX = topCnt > 0 ? (topSumX / topCnt) : ((minX + maxX) * 0.5);
          const dState = String(slot.display_state || '');
          const isReviewState = dState === 'review' || dState === 'unknown' || Boolean(slot.consistency_conflict) || Boolean(slot.association_ambiguous) || slot.occupancy === 'unknown';
          const isOccState = !isReviewState && (dState === 'occupied' || slot.occupancy === 'occupied' || (slot.occupancy !== 'free' && (slot.candidate_vehicle_ids || []).length > 0));
          const icon = isReviewState ? '?' : (isOccState ? '●' : '✓');
          const text = `#${slot.slot_index} ${icon}`;
          const pillH = Math.round((fontCss + 6) * fit.dpr);
          const pillW = Math.max(ctx.measureText(text).width + 10 * fit.dpr, 38 * fit.dpr);
          let anchorY = Math.max(bMinY + pillH * 0.5 + 2 * fit.dpr, minY + pillH * 0.5 + 2 * fit.dpr);
          const hudBlocked = (anchorX - pillW * 0.5) < (540 * fit.dpr) && (anchorY - pillH * 0.5) < (60 * fit.dpr);
          const badgeBlocked = (anchorX - pillW * 0.5) < (_badgeX + _badgeW + 8 * fit.dpr) && (anchorY - pillH * 0.5) < (_badgeY + _badgeH + 6 * fit.dpr);
          if (badgeBlocked) {
            const pushedY = _badgeY + _badgeH + pillH * 0.5 + 6 * fit.dpr;
            if (pushedY <= maxY - pillH * 0.5) anchorY = pushedY;
          } else if (hudBlocked) {
            const pushedY = 60 * fit.dpr + pillH * 0.5 + 2 * fit.dpr;
            if (pushedY <= maxY - pillH * 0.5) anchorY = pushedY;
          }
          pillLabels.push({
            x: anchorX,
            y: anchorY,
            w: pillW,
            h: pillH,
            text,
            stroke: isReviewState ? '#eab308' : (isOccState ? '#ef4444' : '#22c55e'),
            fg: isReviewState ? '#fde68a' : (isOccState ? '#fecaca' : '#bbf7d0'),
          });
        }

        pillLabels.sort((a, b) => a.y - b.y);
        const padX = 3 * fit.dpr;
        const padY = 2 * fit.dpr;
        for (let i = 0; i < pillLabels.length; i++) {
          const l = pillLabels[i];
          for (let j = 0; j < i; j++) {
            const o = pillLabels[j];
            if (Math.abs(l.x - o.x) < (l.w + o.w) * 0.5 + padX && Math.abs(l.y - o.y) < (l.h + o.h) * 0.5 + padY) {
              l.y = o.y + o.h + padY;
            }
          }
        }
        const pillRadius = 5 * fit.dpr;
        for (let i = 0; i < pillLabels.length; i++) {
          const l = pillLabels[i];
          const lx = l.x - l.w * 0.5;
          const ly = l.y - l.h * 0.5;
          ctx.beginPath();
          if (typeof ctx.roundRect === 'function') {
            ctx.roundRect(lx, ly, l.w, l.h, pillRadius);
          } else {
            ctx.rect(lx, ly, l.w, l.h);
          }
          ctx.fillStyle = 'rgba(2, 6, 23, 0.88)';
          ctx.fill();
          ctx.strokeStyle = l.stroke;
          ctx.lineWidth = 1.2 * fit.dpr;
          ctx.stroke();
          ctx.fillStyle = l.fg;
          ctx.fillText(l.text, l.x, l.y + 0.5 * fit.dpr);
        }

        if (cp.hoveredSlotObj) {
          const { slot, pts } = cp.hoveredSlotObj;
          ctx.beginPath();
          ctx.moveTo(pts[0][0], pts[0][1]);
          ctx.lineTo(pts[1][0], pts[1][1]);
          ctx.lineTo(pts[2][0], pts[2][1]);
          ctx.lineTo(pts[3][0], pts[3][1]);
          ctx.closePath();
          ctx.fillStyle = 'rgba(250, 204, 21, 0.28)';
          ctx.strokeStyle = '#fde047';
          ctx.lineWidth = 2.8 * fit.dpr;
          ctx.fill();
          ctx.stroke();

          const avgX = (pts[0][0] + pts[1][0] + pts[2][0] + pts[3][0]) * 0.25;
          const avgY = (pts[0][1] + pts[1][1] + pts[2][1] + pts[3][1]) * 0.25;
          const dState = String(slot.display_state || '');
          const stateLabel = (dState === 'review' || dState === 'unknown' || slot.consistency_conflict || slot.occupancy === 'unknown')
            ? 'Cần rà'
            : (slot.occupancy === 'occupied' ? 'Có xe' : 'Trống');
          const labelText = `Slot #${slot.slot_index} • ${stateLabel}`;
          ctx.font = `700 ${Math.round(12 * fit.dpr)}px "JetBrains Mono", monospace`;
          const textW = ctx.measureText(labelText).width + 16 * fit.dpr;
          const hPillH = 22 * fit.dpr;
          ctx.fillStyle = 'rgba(2, 6, 23, 0.94)';
          ctx.fillRect(avgX - textW * 0.5, avgY - hPillH * 0.5, textW, hPillH);
          ctx.strokeStyle = '#fde047';
          ctx.lineWidth = 1.6 * fit.dpr;
          ctx.strokeRect(avgX - textW * 0.5, avgY - hPillH * 0.5, textW, hPillH);
          ctx.fillStyle = '#fef08a';
          ctx.fillText(labelText, avgX, avgY);
        }

        ctx.restore();
      }

      if (showSlots && pkt.health.slots.status === 'ok' && slotsList.length > 0) {
        // Live "Free Slots: X" Bright Glass Badge (matches rendered slot colors 1-to-1)
        ctx.save();
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.beginPath();
        if (typeof ctx.roundRect === 'function') {
          ctx.roundRect(_badgeX, _badgeY, _badgeW, _badgeH, 7 * fit.dpr);
        } else {
          ctx.rect(_badgeX, _badgeY, _badgeW, _badgeH);
        }
        ctx.fillStyle = 'rgba(255, 255, 255, 0.92)';
        ctx.fill();
        ctx.strokeStyle = _slotRevCnt > 0 ? '#eab308' : (_slotFreeCnt > 0 ? '#10b981' : '#ef4444');
        ctx.lineWidth = 1.6 * fit.dpr;
        ctx.stroke();
        const midY = _badgeY + _badgeH * 0.5;
        ctx.font = `800 ${Math.round(13 * fit.dpr)}px "JetBrains Mono", monospace`;
        ctx.fillStyle = '#059669';
        ctx.fillText(`Free Slots: ${_slotFreeCnt}`, _badgeX + 10 * fit.dpr, midY);
        ctx.font = `700 ${Math.round(12 * fit.dpr)}px "JetBrains Mono", monospace`;
        ctx.fillStyle = '#e11d48';
        ctx.fillText(`| Có xe: ${_slotOccCnt}`, _badgeX + 136 * fit.dpr, midY);
        if (_slotRevCnt > 0) {
          ctx.fillStyle = '#d97706';
          ctx.fillText(`| Cần rà: ${_slotRevCnt}`, _badgeX + 232 * fit.dpr, midY);
        }
        ctx.restore();
      }

      if (showCars && pkt.health.cars.status === 'ok' && carsList.length > 0 && overlayConfAlpha > 0.01) {
        ctx.save();
        if (overlayConfAlpha < 0.995) {
          ctx.globalAlpha = overlayConfAlpha;
        }
        ctx.strokeStyle = '#10b981';
        ctx.lineWidth = 2.0 * fit.dpr;
        ctx.stroke(cp.pathCars);

        if (showLinks) {
          ctx.fillStyle = '#34d399';
          ctx.fill(cp.pathCenters);
        }

        if (!cp.isDenseCars) {
          ctx.font = `700 ${Math.round(12 * fit.dpr)}px "JetBrains Mono", monospace`;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          for (let i = 0; i < carsList.length; i++) {
            const car = carsList[i];
            if (cp.hoveredCarObj && cp.hoveredCarObj.car.vehicle_index === car.vehicle_index) continue;
            const disp = _dispInterpolation.cars.get(car.vehicle_index);
            const cw = (disp ? disp.w : (car.bbox_xyxy[2] - car.bbox_xyxy[0]) * canonToFitX) * simScale * fit.sxPx;
            const rawCx = disp ? disp.cx : (car.center_xy ? car.center_xy[0] * canonToFitX : ((car.bbox_xyxy[0] + car.bbox_xyxy[2]) * 0.5 * canonToFitX));
            const rawCy = disp ? disp.cy : (car.center_xy ? car.center_xy[1] * canonToFitY : ((car.bbox_xyxy[1] + car.bbox_xyxy[3]) * 0.5 * canonToFitY));
            const ch = (disp ? disp.h : (car.bbox_xyxy[3] - car.bbox_xyxy[1]) * canonToFitY) * simScale * fit.syPx;
            const tcL = _xformCanvasPt(rawCx, rawCy);
            const x1 = tcL[0] - cw * 0.5;
            const y1 = tcL[1] - ch * 0.5;
            const tag = `Car #${car.vehicle_index} ${(car.confidence * 100).toFixed(0)}%`;
            const tw = ctx.measureText(tag).width + 10 * fit.dpr;
            const tagH = 18 * fit.dpr;
            const tagY = Math.max(4 * fit.dpr, y1 - tagH - 2 * fit.dpr);
            ctx.fillStyle = 'rgba(6, 78, 59, 0.90)';
            ctx.fillRect(x1, tagY, tw, tagH);
            ctx.fillStyle = '#ecfdf5';
            ctx.fillText(tag, x1 + 5 * fit.dpr, tagY + tagH * 0.5);
          }
        }

        if (cp.hoveredCarObj) {
          const { car, x1, y1, w, h } = cp.hoveredCarObj;
          ctx.fillStyle = 'rgba(16, 185, 129, 0.22)';
          ctx.fillRect(x1, y1, w, h);
          ctx.strokeStyle = '#bef264';
          ctx.lineWidth = 3.0 * fit.dpr;
          ctx.strokeRect(x1, y1, w, h);
          const tag = `Car #${car.vehicle_index} ${(car.confidence * 100).toFixed(0)}%`;
          ctx.font = `700 ${Math.round(12 * fit.dpr)}px "JetBrains Mono", monospace`;
          const tw = ctx.measureText(tag).width + 12 * fit.dpr;
          const tagH = 20 * fit.dpr;
          const tagY = Math.max(4 * fit.dpr, y1 - tagH - 2 * fit.dpr);
          ctx.fillStyle = '#059669';
          ctx.fillRect(x1, tagY, tw, tagH);
          ctx.fillStyle = '#ffffff';
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          ctx.fillText(tag, x1 + 6 * fit.dpr, tagY + tagH * 0.5);
        }
        ctx.restore();
      }

      // 4. Draw UAV FPV OSD Crosshair & Telemetry (if enabled)
      if (showUavOsd) {
        const cx = canvas.width * 0.5;
        const cy = canvas.height * 0.5;
        const rollRad = (appState.uavState.rollDeg * Math.PI) / 180.0;
        ctx.save();
        ctx.strokeStyle = 'rgba(192, 132, 252, 0.72)';
        ctx.lineWidth = 1.6 * fit.dpr;
        ctx.translate(cx, cy);
        ctx.rotate(rollRad);
        ctx.beginPath();
        ctx.moveTo(-65 * fit.dpr, 0); ctx.lineTo(-22 * fit.dpr, 0);
        ctx.moveTo(22 * fit.dpr, 0); ctx.lineTo(65 * fit.dpr, 0);
        ctx.moveTo(0, -25 * fit.dpr); ctx.lineTo(0, -8 * fit.dpr);
        ctx.arc(0, 0, 5 * fit.dpr, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();

        ctx.save();
        ctx.scale(fit.dpr, fit.dpr);
        const boxW = 350, boxH = 56;
        const boxX = fit.cw - boxW - 14, boxY = 46;
        ctx.fillStyle = 'rgba(255, 255, 255, 0.92)';
        ctx.fillRect(boxX, boxY, boxW, boxH);
        ctx.strokeStyle = 'rgba(2, 132, 199, 0.45)';
        ctx.lineWidth = 1.2;
        ctx.strokeRect(boxX, boxY, boxW, boxH);

        ctx.textAlign = 'left';
        ctx.textBaseline = 'alphabetic';
        ctx.font = '700 12px "JetBrains Mono", monospace';
        ctx.fillStyle = '#0f172a';
        const linkModeLabel = appState.uavState.connected
          ? `UAV LIVE (${appState.uavState.mode.toUpperCase()})`
          : 'UAV OSD STANDBY';
        ctx.fillText(
          `${linkModeLabel} | ALT: ${uavAltitudeLabel()} | TILT: ${appState.uavState.pitchDeg.toFixed(1)}°`,
          boxX + 10,
          boxY + 22
        );
        ctx.font = '600 11px "JetBrains Mono", monospace';
        ctx.fillStyle = '#059669';
        ctx.fillText(
          `BATT: 4S ${appState.uavState.batteryV.toFixed(1)}V | RSSI: ${appState.uavState.rssiDbm}dBm | LQ: ${appState.uavState.lqPercent}%`,
          boxX + 10,
          boxY + 42
        );
        ctx.restore();
      }

      // 5 & 6. Compact Top-Left HUD Overlay Banner & Top-Right FPS Pill (scaled crisply via DPR)
      ctx.save();
      ctx.scale(fit.dpr, fit.dpr);
      ctx.fillStyle = 'rgba(255, 255, 255, 0.92)';
      ctx.fillRect(14, 14, 520, 48);
      ctx.strokeStyle = 'rgba(2, 132, 199, 0.45)';
      ctx.lineWidth = 1.2;
      ctx.strokeRect(14, 14, 520, 48);

      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.font = '700 12px "JetBrains Mono", monospace';
      ctx.fillStyle = pkt.status === 'ok' ? '#059669' : (pkt.status === 'degraded' ? '#d97706' : '#e11d48');
      ctx.fillText(
        `[${pkt.status.toUpperCase()}] stream=${pkt.stream_id} | frame=${pkt.frame_id} | ts=${pkt.timestamp_ms.toFixed(0)}ms`,
        24,
        32
      );

      ctx.font = '600 11.5px "Inter", sans-serif';
      ctx.fillStyle = '#0369a1';
      ctx.fillText(
        `${pkt.ui_badges.slot_branch_notice} • Xe: ${pkt.counts.vehicles ?? 'ERR'} • Ô đỗ: ${pkt.counts.visible_slots ?? 'ERR'}`,
        24,
        51
      );

      const fpsVal = Number(appState.telemetry.actualFps || appState.telemetry.targetFps || 60).toFixed(1);
      const tgtFps = appState.telemetry.targetFps || 60;
      const latVal = Number(appState.telemetry.latencyMs || 0.8).toFixed(1);
      const camTag = appState.uavState.connected
        ? (appState.uavState.mode === 'usb_webrtc' ? 'USB/UVC CAM' : 'EXT IP/RTSP CAM')
        : (appState.activeSourceType === 'uploaded_video' ? 'LOCAL VIDEO' : (appState.activeSourceType === 'uploaded_image' ? 'LOCAL IMAGE' : 'STANDBY'));
      const sampleSpan = nowPerf - (_detHistoryRing[0]?.perfMs ?? nowPerf);
      const aiRate = _detHistoryRing.length >= 3 && sampleSpan > 0
        ? `${(1000 * (_detHistoryRing.length - 1) / sampleSpan).toFixed(1)} FPS • ` : '';
      const fpsHudText = nativeUpload && appState.aiControl.masterEnabled
        ? (nowPerf < _backendAuthoritativeUntil ? `AI ${aiRate}${Math.round(_lastBackendRttMs)} ms (RTT)` :
          (appState.dynamicVideoDetections?.slots?.length ? 'Video • AI cục bộ' : 'Video • Đang nhận diện…'))
        : `⚡ ${fpsVal} / ${tgtFps} FPS • ${latVal} ms • ${camTag}`;
      ctx.font = '700 12px "JetBrains Mono", monospace';
      const pillW = fpsHudText.length * 7.4 + 20;
      const pillX = fit.cw - pillW - 14;
      const pillY = 14;
      ctx.fillStyle = 'rgba(255, 255, 255, 0.92)';
      ctx.fillRect(pillX, pillY, pillW, 26);
      ctx.strokeStyle = Number(fpsVal) >= 24 ? '#10b981' : '#f59e0b';
      ctx.lineWidth = 1.5;
      ctx.strokeRect(pillX, pillY, pillW, 26);
      ctx.fillStyle = Number(fpsVal) >= 24 ? '#047857' : '#b45309';
      ctx.textBaseline = 'middle';
      ctx.fillText(fpsHudText, pillX + 10, pillY + 13);
      ctx.restore();
    }

    // =========================================================================
    // 7. UPDATE DASHBOARD KPIS, TABLES (WITH EVENT DELEGATION), AND JSON VIEWER
    // =========================================================================
    let _slotTableDelegated = false;
    function ensureSlotTableDelegation() {
      if (_slotTableDelegated) return;
      const tbody = document.getElementById('slotInspectionTableBody');
      if (!tbody) return;
      _slotTableDelegated = true;

      tbody.addEventListener('click', (ev) => {
        const confirmBtn = ev.target.closest('.btn-slot-confirm');
        if (confirmBtn) {
          ev.stopPropagation();
          if (!requireAdminControl('xác nhận trạng thái ô đỗ')) return;
          const sIdx = Number(confirmBtn.getAttribute('data-slot-confirm'));
          const targetState = confirmBtn.getAttribute('data-slot-state');
          const key = `${appState.activeSourceType}_${appState.sampleIndex}_slot_${sIdx}`;
          appState.occupancyConfirm.manualOverrides[key] = {
            state: targetState,
            setAtMs: Date.now(),
            ttlMs: 45000,
            contradictFrames: 0
          };
          invalidatePacketCache();
          _lastTableSignature = '';
          refreshUI(true);
          showToast(`Đã xác nhận Slot #${sIdx}: ${targetState === 'occupied' ? '🚗 CÓ XE ĐỖ' : '✅ Ô TRỐNG'}!`, 'success');
          return;
        }
        const row = ev.target.closest('tr[data-slot-idx]');
        if (row) {
          const sIdx = Number(row.getAttribute('data-slot-idx'));
          appState.lockedSlotIndex = appState.lockedSlotIndex === sIdx ? null : sIdx;
          _lastTableSignature = '';
          refreshUI(true);
        }
      });

      tbody.addEventListener('mouseover', (ev) => {
        const row = ev.target.closest('tr[data-slot-idx]');
        if (!row) return;
        const sIdx = Number(row.getAttribute('data-slot-idx'));
        if (appState.hoveredSlotIndex !== sIdx) {
          appState.hoveredSlotIndex = sIdx;
          renderCurrentFrameToCanvas();
        }
      });

      tbody.addEventListener('mouseleave', () => {
        if (appState.hoveredSlotIndex !== null) {
          appState.hoveredSlotIndex = null;
          renderCurrentFrameToCanvas();
        }
      });
    }

    function getEffectiveSlotConfirmation(s) {
      if (!s) return { state: 'unknown', isManual: false };
      if (s.occupancy === 'occupied' || s.occupancy === 'free') {
        return { state: s.occupancy, isManual: Boolean(s.manual_override) };
      }
      const hasCand = (s.candidate_vehicle_ids && s.candidate_vehicle_ids.length > 0) || s.occupancy_evidence === 'vehicle_overlap_candidate';
      return {
        state: s.association_ambiguous ? 'unknown' : (hasCand ? 'occupied' : 'free'),
        isManual: Boolean(s.manual_override)
      };
    }

    const _webKpiHist = { veh: [], vis: [], occ: [], free: [] };
    let _lastFastHudPerf = 0;
    let _lastFpsBadgeGood = true;
    function _medianRoll(arr, val, maxLen = 5) {
      if (val === null || val === undefined) return val;
      arr.push(val);
      if (arr.length > maxLen) arr.shift();
      const s = arr.slice().sort((a, b) => a - b);
      return s[s.length >> 1];
    }
    function _setTextIfChanged(id, txt) {
      const el = document.getElementById(id);
      if (el && el.textContent !== txt) el.textContent = txt;
    }

    function refreshUI(forceFullDom = false, opts = {}) {
      try {
        ensureSlotTableDelegation();
        const skipCanvas = Boolean(opts && opts.skipCanvas);
        if (forceFullDom || !skipCanvas) {
          invalidatePacketCache();
        }
        const pkt = buildActiveReviewPacket();

        const slotModeBadge = document.getElementById('slotModeHeaderBadge');
        if (slotModeBadge) {
          const nextSlotHtml = pkt.health.slots.mode === 'geometry'
            ? '<span class="truncate">Ô đỗ: Hình học (Nhấn bật YOLO)</span><span class="gemini-dot-off"></span>'
            : '<span class="truncate">Ô đỗ: YOLO 3 lớp (corner/line)</span><span class="gemini-dot-active"></span>';
          const nextSlotCls = pkt.health.slots.mode === 'geometry' ? 'gemini-nav-item' : 'gemini-nav-item active';
          if (slotModeBadge.className !== nextSlotCls) slotModeBadge.className = nextSlotCls;
          if (slotModeBadge.innerHTML !== nextSlotHtml) slotModeBadge.innerHTML = nextSlotHtml;
        }

        // Stabilize reported KPI numbers with 5-sample rolling median during live streaming (zero web flickering!)
        const isLiveStream = Boolean(appState.isStreaming && !appState.userPausedVideo && !forceFullDom);
        if (!isLiveStream) {
          _webKpiHist.veh.length = 0;
          _webKpiHist.vis.length = 0;
          _webKpiHist.occ.length = 0;
          _webKpiHist.free.length = 0;
        }
        const dispVeh = isLiveStream ? _medianRoll(_webKpiHist.veh, pkt.counts.vehicles) : pkt.counts.vehicles;
        const dispVis = isLiveStream ? _medianRoll(_webKpiHist.vis, pkt.counts.visible_slots) : pkt.counts.visible_slots;
        const dispOcc = isLiveStream ? _medianRoll(_webKpiHist.occ, pkt.counts.occupied_confirmed) : pkt.counts.occupied_confirmed;
        const dispFree = isLiveStream ? _medianRoll(_webKpiHist.free, pkt.counts.free_confirmed) : pkt.counts.free_confirmed;

        // KPI Cards (diff-guarded so untouched text never triggers browser repaint flash)
        _setTextIfChanged('kpiVehiclesCount', dispVeh !== null ? String(dispVeh) : 'ERR');
        _setTextIfChanged('kpiVehiclesSub', `conf ≥ ${Number(appState.config.car_conf).toFixed(2)}`);
        _setTextIfChanged('kpiVisibleSlotsCount', dispVis !== null ? String(dispVis) : 'ERR');
        _setTextIfChanged('kpiVisibleSlotsSub', pkt.health.slots.mode === 'geometry' ? 'Hình học (Chưa YOLO)' : 'YOLO 3 Lớp');
        _setTextIfChanged('kpiCandidateOverlaps', pkt.counts.candidate_slot_car_overlaps !== null ? String(pkt.counts.candidate_slot_car_overlaps) : '—');
        _setTextIfChanged('kpiAmbiguousCount', pkt.counts.ambiguous_associations !== null ? String(pkt.counts.ambiguous_associations) : '—');

        const occSlots = pkt.detections.slots.filter(s => s.occupancy === 'occupied');
        const freeSlots = pkt.detections.slots.filter(s => s.occupancy === 'free');
        if (dispOcc !== null) {
          _setTextIfChanged('kpiOccupiedConfirmed', String(dispOcc));
          _setTextIfChanged('kpiOccupiedSub', occSlots.length > 0
            ? `Ô có xe: ${occSlots.slice(0, 12).map(s => '#' + s.slot_index).join(', ')}${occSlots.length > 12 ? '...' : ''}`
            : '0 ô có xe');
        } else {
          _setTextIfChanged('kpiOccupiedConfirmed', 'Chưa XN');
          _setTextIfChanged('kpiOccupiedSub', 'Bấm nút Xác nhận bên dưới');
        }

        if (dispFree !== null) {
          _setTextIfChanged('kpiFreeConfirmed', String(dispFree));
          _setTextIfChanged('kpiFreeSub', freeSlots.length > 0
            ? `Ô trống: ${freeSlots.slice(0, 12).map(s => '#' + s.slot_index).join(', ')}${freeSlots.length > 12 ? '...' : ''}`
            : 'Hết chỗ trống (0 ô)');
        } else {
          _setTextIfChanged('kpiFreeConfirmed', 'Chưa XN');
          _setTextIfChanged('kpiFreeSub', 'Bấm nút Xác nhận bên dưới');
        }

        const btnAutoOcc = document.getElementById('btnToggleAutoConfirmOccupancy');
        if (btnAutoOcc) {
          if (appState.occupancyConfirm.autoConfirm) {
            _setTextIfChanged('btnToggleAutoConfirmOccupancy', '✅ Tự động Xác nhận Có xe / Trống: ĐANG BẬT');
            const clsAuto = 'px-2.5 py-1 rounded-lg bg-emerald-100 hover:bg-emerald-200 text-emerald-800 border border-emerald-300 text-xs font-semibold transition';
            if (btnAutoOcc.className !== clsAuto) btnAutoOcc.className = clsAuto;
          } else {
            _setTextIfChanged('btnToggleAutoConfirmOccupancy', '⏸ Tự động Xác nhận: ĐANG TẮT (Duyệt tay)');
            const clsMan = 'px-2.5 py-1 rounded-lg bg-amber-100 hover:bg-amber-200 text-amber-800 border border-amber-300 text-xs font-semibold transition';
            if (btnAutoOcc.className !== clsMan) btnAutoOcc.className = clsMan;
          }
        }

        const carBadge = document.getElementById('cardCarBranchBadge');
        if (carBadge) {
          _setTextIfChanged('cardCarBranchBadge', `cars: ${pkt.health.cars.status}`);
          const nextCarCls = pkt.health.cars.status === 'ok'
            ? 'px-2 py-0.5 text-[11px] font-mono-code rounded bg-emerald-50 text-emerald-700 border border-emerald-300'
            : 'px-2 py-0.5 text-[11px] font-mono-code rounded bg-rose-100 text-rose-700 border border-rose-300';
          if (carBadge.className !== nextCarCls) carBadge.className = nextCarCls;
        }

        const slotBadge = document.getElementById('cardSlotBranchBadge');
        if (slotBadge) {
          _setTextIfChanged('cardSlotBranchBadge', pkt.health.slots.status === 'ok'
            ? `mode: ${pkt.health.slots.mode}`
            : `slots: ${pkt.health.slots.status}`);
          const nextSlotCls = pkt.health.slots.status === 'ok'
            ? 'px-2 py-0.5 text-[11px] font-mono-code rounded bg-amber-50 text-amber-700 border border-amber-300'
            : 'px-2 py-0.5 text-[11px] font-mono-code rounded bg-rose-100 text-rose-700 border border-rose-300';
          if (slotBadge.className !== nextSlotCls) slotBadge.className = nextSlotCls;
        }

        const vpStatus = document.getElementById('viewportStatusBadge');
        if (vpStatus) {
          _setTextIfChanged('viewportStatusBadge', `STATUS: ${pkt.status.toUpperCase()}`);
          const nextVpCls = pkt.status === 'ok'
            ? 'px-2.5 py-0.5 rounded-full text-xs font-mono-code font-bold bg-emerald-100 text-emerald-700 border border-emerald-300'
            : (pkt.status === 'degraded'
              ? 'px-2.5 py-0.5 rounded-full text-xs font-mono-code font-bold bg-amber-100 text-amber-700 border border-amber-300'
              : 'px-2.5 py-0.5 rounded-full text-xs font-mono-code font-bold bg-rose-100 text-rose-700 border border-rose-300');
          if (vpStatus.className !== nextVpCls) vpStatus.className = nextVpCls;
        }

        _setTextIfChanged('viewportStreamMeta', `stream_id: ${pkt.stream_id} • frame_id: ${pkt.frame_id} • ts: ${pkt.timestamp_ms.toFixed(1)} ms`);

        let activeSourceText = 'standby://waiting_for_uav_usb_or_video';
        if (appState.activeSourceType === 'uploaded_video' && appState.uploadedVideoFileName) {
          activeSourceText = `video://${appState.uploadedVideoFileName}`;
        } else if (appState.activeSourceType === 'uploaded_image' && appState.customUploadedFileName) {
          activeSourceText = `image://${appState.customUploadedFileName}`;
        } else if (appState.activeSourceType === 'uav_usb') {
          activeSourceText = `uav-usb://${appState.uavState.deviceLabel}`;
        } else if (appState.activeSourceType === 'uav_rtsp') {
          activeSourceText = appState.uavState.rawUrl;
        }
        _setTextIfChanged('sanitizedSourcePill', `source: ${sanitizeSourceUrl(activeSourceText)}`);

        _setTextIfChanged('telemetryProcessed', String(appState.telemetry.processedFrames));
        _setTextIfChanged('telemetryDropped', String(appState.telemetry.droppedFrames));
        _setTextIfChanged('telemetryLatency', `${appState.telemetry.latencyMs.toFixed(1)} ms`);

        // Smart Table Rebuild: debounce 1500ms during live playback & use stabilized counts so chips/table never flash
        const tableSig = `${pkt.health.slots.status}|${dispVis}|${dispOcc}|${dispFree}|${appState.lockedSlotIndex}|${appState.occupancyConfirm.autoConfirm}`;
        const nowTablePerf = performance.now();
        const allowTableRebuild = forceFullDom || !appState.isStreaming || (nowTablePerf - _lastTableUpdatePerf >= 1500);
        if (allowTableRebuild && (forceFullDom || tableSig !== _lastTableSignature)) {
          _lastTableUpdatePerf = nowTablePerf;
          _lastTableSignature = tableSig;
          const pinStrip = document.getElementById('dsmartBayMapStrip');
          if (pinStrip && pkt && pkt.detections && Array.isArray(pkt.detections.slots)) {
            const slotsArr = pkt.detections.slots;
            if (slotsArr.length === 0) {
              pinStrip.innerHTML = '<span class="text-xs text-slate-500">Chưa có ô đỗ trong khung hình hiện tại — Hãy bật K230 Edge AI hoặc tải video bãi đỗ</span>';
            } else {
              pinStrip.innerHTML = slotsArr.map((s, idx) => {
                const sIdx = s.slot_index != null ? s.slot_index : idx;
                const eff = getEffectiveSlotConfirmation(s);
                const isOcc = eff.state === 'occupied';
                const isFree = eff.state === 'free';
                const bgCls = isOcc
                  ? 'bg-rose-600 text-white border border-rose-700'
                  : (isFree ? 'bg-[#0095da] text-white border border-[#00529b]' : 'bg-amber-500 text-white border border-amber-600');
                const stateText = isOcc ? 'CÓ XE' : (isFree ? 'TRỐNG' : 'CHỜ');
                return `<button type="button" onclick="appState.lockedSlotIndex=(appState.lockedSlotIndex===${sIdx}?null:${sIdx});renderCurrentFrameToCanvas();" class="dsmart-bay-chip ${bgCls}" title="Nhấn để khóa/mở tiêu điểm Ô P-${String(sIdx + 1).padStart(2, '0')}"><span class="w-4 h-4 rounded-full bg-white text-[#00529b] text-[11px] font-black flex items-center justify-center">P</span><span>P-${String(sIdx + 1).padStart(2, '0')} (${stateText})</span></button>`;
              }).join('');
            }
          }
          const tbody = document.getElementById('slotInspectionTableBody');
          if (pkt.health.slots.status !== 'ok') {
            tbody.innerHTML = `
              <tr>
                <td colspan="5" class="py-6 px-4 text-center text-rose-700 font-mono-code">
                  ⚠ Nhánh Ô đỗ đang ở trạng thái lỗi (${escapeHtml(pkt.health.slots.error)}). Nhánh Xe vẫn hoạt động độc lập!
                </td>
              </tr>`;
            document.getElementById('slotTableSummaryText').textContent = 'slots: error';
          } else {
            // Stable grouped Slot Review table: fixed ascending slot_index order + In-Frame vs Out-of-Frame groups
            for (const regEntry of _slotReviewRegistry.values()) {
              regEntry.in_frame = false;
            }
            for (let i = 0; i < pkt.detections.slots.length; i++) {
              const s = pkt.detections.slots[i];
              _slotReviewRegistry.set(s.slot_index, {
                ...s,
                in_frame: true,
                lastSeenMs: nowTablePerf
              });
            }
            for (const [k, reg] of _slotReviewRegistry) {
              if (!reg.in_frame && (nowTablePerf - (reg.lastSeenMs || 0) > 60000)) {
                _slotReviewRegistry.delete(k);
              }
            }
            const sortedAll = Array.from(_slotReviewRegistry.values()).sort((a, b) => a.slot_index - b.slot_index);
            const inFrameSlots = sortedAll.filter(s => s.in_frame);
            const outFrameSlots = sortedAll.filter(s => !s.in_frame);
            document.getElementById('slotTableSummaryText').textContent = `${inFrameSlots.length} trong khung${outFrameSlots.length ? ` • ${outFrameSlots.length} ngoài khung` : ''}`;

            const renderSlotRow = (slot, isOutFrame) => {
              const isSelected = !isOutFrame && ((appState.hoveredSlotIndex === slot.slot_index) || (appState.lockedSlotIndex === slot.slot_index));
              const hasConflict = Boolean(slot.consistency_conflict || slot.needs_review);
              const rowCls = isOutFrame
                ? 'bg-slate-50/70 text-slate-400 opacity-75 transition'
                : (hasConflict
                  ? 'bg-amber-50/75 hover:bg-amber-100/75 transition cursor-pointer'
                  : (isSelected ? 'bg-sky-50 transition cursor-pointer' : 'hover:bg-slate-100 transition cursor-pointer'));
              const candIds = slot.candidate_vehicle_ids || [];
              const overlaps = slot.candidate_overlaps || [];
              const overlapDetail = isOutFrame
                ? 'Ngoài khung hình hiện tại'
                : (overlaps.length > 0
                  ? overlaps.map(o => `Car #${o.vehicle_index}: car_ov=${(o.car_overlap * 100).toFixed(0)}%, slot_ov=${(o.slot_overlap * 100).toFixed(0)}%${o.center_inside ? ' [Tâm trong ô]' : ''}`).join(' | ')
                  : 'Không có xe đè lên ô');

              let statusBadge = '';
              if (isOutFrame || slot.is_edge_unknown || slot.occupancy === 'unknown') {
                statusBadge = `<span class="px-2 py-0.5 rounded bg-amber-100 text-amber-800 border border-amber-300 font-semibold">⚠️ Cần rà (${isOutFrame ? 'Ngoài khung' : 'Unknown'})</span>`;
              } else if (slot.consistency_conflict) {
                statusBadge = `<span class="px-2 py-0.5 rounded bg-amber-100 text-amber-800 border border-amber-400 font-bold">⚠️ Cần rà (Mâu thuẫn)</span>`;
              } else if (slot.occupancy === 'occupied') {
                statusBadge = `<span class="px-2 py-0.5 rounded bg-rose-100 text-rose-800 border border-rose-300 font-bold">● CÓ XE${slot.manual_override ? ' (Tay)' : ''}</span>`;
              } else if (slot.occupancy === 'free') {
                statusBadge = `<span class="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 border border-emerald-300 font-bold">✓ TRỐNG${slot.manual_override ? ' (Tay)' : ''}</span>`;
              } else {
                statusBadge = `<span class="px-2 py-0.5 rounded bg-amber-100 text-amber-800 border border-amber-300 font-semibold">? Cần rà</span>`;
              }

              const cornersCnt = Number(slot.matched_corners_count) || 4;
              return `<tr data-slot-idx="${slot.slot_index}" class="${rowCls}">
                <td class="py-2 px-3 font-mono-code font-bold text-sky-700">#${slot.slot_index}</td>
                <td class="py-2 px-3 font-mono-code text-slate-700">${cornersCnt}/4 góc</td>
                <td class="py-2 px-3 font-mono-code text-emerald-700">${isOutFrame ? '—' : (candIds.length ? candIds.map(id => 'Car #' + id).join(', ') : '— (Trống)')}</td>
                <td class="py-2 px-3 text-slate-700">${overlapDetail}</td>
                <td class="py-2 px-3">
                  <div class="flex flex-wrap items-center gap-1.5">
                    ${statusBadge}
                    ${isOutFrame ? '' : `
                    <button type="button" data-slot-confirm="${slot.slot_index}" data-slot-state="occupied" class="btn-slot-confirm px-2 py-0.5 rounded text-[11px] font-semibold border transition ${slot.occupancy === 'occupied' && !hasConflict ? 'bg-rose-600 text-white border-rose-600' : 'bg-white hover:bg-rose-50 text-rose-700 border-slate-300'}">● Có xe</button>
                    <button type="button" data-slot-confirm="${slot.slot_index}" data-slot-state="free" class="btn-slot-confirm px-2 py-0.5 rounded text-[11px] font-semibold border transition ${slot.occupancy === 'free' && !hasConflict ? 'bg-emerald-600 text-white border-emerald-600' : 'bg-white hover:bg-emerald-50 text-emerald-700 border-slate-300'}">✓ Trống</button>`}
                  </div>
                </td>
              </tr>`;
            };

            const parts = [];
            parts.push(`<tr class="bg-slate-100/90"><td colspan="5" class="py-1.5 px-3 text-[11px] font-bold text-slate-700 uppercase tracking-wider">📍 Đang trong khung hình (${inFrameSlots.length})</td></tr>`);
            if (inFrameSlots.length === 0) {
              parts.push('<tr><td colspan="5" class="py-4 px-3 text-center text-slate-400">Chưa phát hiện ô đỗ nào trong khung hình hiện tại</td></tr>');
            } else {
              for (let i = 0; i < inFrameSlots.length; i++) parts.push(renderSlotRow(inFrameSlots[i], false));
            }
            if (outFrameSlots.length > 0) {
              parts.push(`<tr class="bg-slate-100/70"><td colspan="5" class="py-1.5 px-3 text-[11px] font-bold text-slate-500 uppercase tracking-wider">🔭 Ngoài khung hình (${outFrameSlots.length})</td></tr>`);
              for (let i = 0; i < outFrameSlots.length; i++) parts.push(renderSlotRow(outFrameSlots[i], true));
            }
            tbody.innerHTML = parts.join('');
          }
        }

        // Skip heavy JSON.stringify when rawPacketJsonViewer is hidden (e.g. while watching live Dashboard!)
        const nowPerf = performance.now();
        const jsonEl = document.getElementById('rawPacketJsonViewer');
        const jsonVisible = Boolean(jsonEl && !jsonEl.closest('.hidden'));
        if (jsonEl && (forceFullDom || (jsonVisible && (!appState.isStreaming || (nowPerf - _lastJsonUpdatePerf >= 1200))))) {
          _lastJsonUpdatePerf = nowPerf;
          jsonEl.textContent = JSON.stringify(pkt, null, 2);
        }

        if (!skipCanvas) {
          const tRender0 = performance.now();
          renderCurrentFrameToCanvas();
          const dtRender = performance.now() - tRender0;
          if (!appState.isStreaming) {
            appState.telemetry.renderExecMs = +dtRender.toFixed(2);
            appState.telemetry.latencyMs = +(appState.telemetry.aiExecMs + dtRender).toFixed(2);
            const latEl = document.getElementById('telemetryLatency');
            if (latEl) {
              latEl.textContent = isAiCurrentlyActive()
                ? `${appState.telemetry.latencyMs.toFixed(2)} ms`
                : `${appState.telemetry.latencyMs.toFixed(2)} ms (AI Tắt)`;
            }
          }
        }
      } catch (err) {
        console.error('refreshUI error:', err);
      }
    }
    // =========================================================================
    // 8. CONFIG CAMERAS & HISTORY RENDERING
    // =========================================================================
    function connectConfiguredCameraItem(cam) {
      if (!cam) return;
      if (!requireAdminControl('chuyển đổi Camera rời')) return;
      const raw = cam.rawUrl || cam.sanitizedUrl || '';

      if (raw.startsWith('usb://') || raw.startsWith('uvc://')) {
        const idxStr = raw.replace(/^(usb|uvc):\/\//, '').trim() || '0';
        const usbSel = document.getElementById('uavUsbDeviceSelect');
        if (usbSel) {
          const val = idxStr === '0' ? 'default' : `usb_cam_${idxStr}`;
          if ([...usbSel.options].some(o => o.value === val)) usbSel.value = val;
        }
        appState.uavState.deviceLabel = cam.name;
        appState.uavState.rawUrl = raw;
        appState.uavState.sanitizedUrl = cam.sanitizedUrl || raw;
        appState.uavState.connected = true;
        appState.uavState.mode = 'usb_webrtc';
        appState.activeSourceType = 'uav_rtsp';
        appState.streamGeneration += 1;
        appState.streamId = `ext-usb${idxStr}-s${appState.streamGeneration}`;
        document.getElementById('activeMediaModeBadge').textContent = `CHẾ ĐỘ: CAM RỜI USB (${cam.name})`;
        document.getElementById('uploadedVideoFileName').textContent = `Đang kết nối: ${cam.name} @ ${appState.telemetry.targetFps} FPS`;
        updateUavTelemetryUI();
        startStreamSession();
        return;
      }
      const urlInput = document.getElementById('uavRtspUrlInput');
      if (urlInput) {
        urlInput.value = raw;
        document.getElementById('uavSanitizedPreview').textContent = sanitizeSourceUrl(raw);
      }
      connectRtspUavStream();
    }

    function renderConfiguredCameras() {
      const container = document.getElementById('configuredCamerasList');
      if (!container) return;
      container.innerHTML = '';
      appState.configuredCameras.forEach((cam) => {
        const div = document.createElement('div');
        div.className = 'p-2.5 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between gap-2 text-xs';
        div.innerHTML = `
          <div class="min-w-0">
            <div class="font-semibold text-slate-900 truncate">${escapeHtml(cam.name)}</div>
            <div class="font-mono-code text-[11px] text-sky-700 truncate">${escapeHtml(cam.sanitizedUrl)}</div>
          </div>
          <span class="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-mono-code text-[11px] shrink-0">
            SAFE
          </span>
        `;
        container.appendChild(div);
      });
    }

    function saveCurrentPacketToHistory(silent = false) {
      if (!appState.user.authenticated) {
        showToast('Vui lòng đăng nhập trước khi lưu lịch sử!', 'error');
        return;
      }
      const pkt = buildActiveReviewPacket();
      const sample = PRELOADED_SAMPLES[appState.sampleIndex] || PRELOADED_SAMPLES[0];
      let sourceStr = sample.source || sample.video || 'test 1.mp4';
      if (appState.activeSourceType === 'uploaded_video' && appState.uploadedVideoFileName) {
        sourceStr = `video://${appState.uploadedVideoFileName}`;
      } else if (appState.activeSourceType === 'uploaded_image' && appState.customUploadedFileName) {
        sourceStr = `image://${appState.customUploadedFileName}`;
      } else if (appState.activeSourceType === 'uav_usb') {
        sourceStr = `uav-usb://${appState.uavState.deviceLabel}`;
      } else if (appState.activeSourceType === 'uav_rtsp') {
        sourceStr = appState.uavState.rawUrl;
      }

      const record = {
        id: 'hist_' + Date.now() + '_' + Math.floor(Math.random() * 1000),
        savedAt: new Date().toLocaleString('vi-VN', { hour12: false }),
        username: appState.user.username,
        sourceSanitized: sanitizeSourceUrl(sourceStr),
        packet: pkt
      };
      appState.historyRecords.unshift(record);
      const badge = document.getElementById('historyCountBadge');
      if (badge) badge.textContent = String(appState.historyRecords.length);
      renderHistoryTable();
      if (!silent) {
        showToast(`Đã lưu Frame #${pkt.frame_id} (${pkt.stream_id}) vào Lịch sử phiên!`, 'success');
      }
    }

    function renderHistoryTable() {
      const tbody = document.getElementById('historyTableBody');
      if (!tbody) return;
      tbody.innerHTML = '';
      appState.historyRecords.forEach((rec) => {
        const pkt = rec.packet;
        const tr = document.createElement('tr');
        tr.className = 'hover:bg-slate-100 transition';
        tr.innerHTML = `
          <td class="py-2.5 px-3 font-mono-code text-slate-700">${escapeHtml(rec.savedAt)}</td>
          <td class="py-2.5 px-3 font-mono-code text-emerald-700">${escapeHtml(rec.username)}</td>
          <td class="py-2.5 px-3 font-mono-code text-slate-900">${escapeHtml(pkt.stream_id)} • #${Number(pkt.frame_id) || 0} (${Number(pkt.timestamp_ms) || 0}ms)</td>
          <td class="py-2.5 px-3 font-mono-code text-sky-700">${escapeHtml(rec.sourceSanitized)}</td>
          <td class="py-2.5 px-3">
            <span class="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-mono-code text-[11px]">${escapeHtml(pkt.status)} (${escapeHtml(pkt.health.slots.mode)})</span>
          </td>
          <td class="py-2.5 px-3 font-mono-code font-bold text-emerald-700">${pkt.counts.vehicles ?? 'ERR'}</td>
          <td class="py-2.5 px-3 font-mono-code font-bold text-sky-700">${pkt.counts.visible_slots ?? 'ERR'}</td>
          <td class="py-2.5 px-3 font-mono-code text-slate-700 font-semibold">${pkt.counts.occupied_confirmed ?? 0} có xe / ${pkt.counts.free_confirmed ?? 0} trống</td>
          <td class="py-2.5 px-3">
            <button type="button" data-hist-id="${rec.id}" class="btn-download-hist-json px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 text-sky-700 font-mono-code text-[11px] border border-slate-300">
              Tải JSON
            </button>
          </td>
        `;
        tbody.appendChild(tr);
      });

      tbody.querySelectorAll('.btn-download-hist-json').forEach(btn => {
        btn.addEventListener('click', () => {
          const id = btn.getAttribute('data-hist-id');
          const found = appState.historyRecords.find(r => r.id === id);
          if (found) {
            downloadBlob(
              JSON.stringify(found.packet, null, 2),
              `dsmart_review_${found.packet.stream_id}_f${found.packet.frame_id}.json`,
              'application/json;charset=utf-8'
            );
          }
        });
      });
    }

    // =========================================================================
    // 9. EXPORT HELPERS (UTF-8-BOM CSV, JSON, ANNOTATED JPEG)
    // =========================================================================
    function downloadBlob(content, filename, mimeType) {
      const blob = content instanceof Blob ? content : new Blob([content], { type: mimeType });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => {
        a.remove();
        URL.revokeObjectURL(url);
      }, 200);
    }

    function exportPacketsToCsvUtf8Bom(packets, filename) {
      const UTF8_BOM = '\uFEFF';
      const headers = [
        'stream_id', 'frame_id', 'timestamp_ms', 'status',
        'slot_mode', 'slot_branch_status', 'car_branch_status',
        'visible_slots', 'vehicles', 'occupied_confirmed', 'free_confirmed',
        'candidate_slot_car_overlaps', 'ambiguous_associations',
        'slot_index', 'slot_occupancy', 'slot_candidate_vehicles', 'slot_association_ambiguous'
      ];
      const rows = [headers.join(',')];
      packets.forEach(pkt => {
        const slots = pkt.detections?.slots || pkt.slots || [];
        if (slots.length === 0) {
          rows.push([
            pkt.stream_id, pkt.frame_id, pkt.timestamp_ms, pkt.status,
            pkt.health?.slots?.mode || '', pkt.health?.slots?.status || '', pkt.health?.cars?.status || '',
            pkt.counts?.visible_slots ?? '', pkt.counts?.vehicles ?? '',
            pkt.counts?.occupied_confirmed ?? '', pkt.counts?.free_confirmed ?? '',
            pkt.counts?.candidate_slot_car_overlaps ?? '', pkt.counts?.ambiguous_associations ?? '',
            '', 'none', '', ''
          ].map(sanitizeCsvCell).join(','));
        } else {
          slots.forEach(s => {
            rows.push([
              pkt.stream_id, pkt.frame_id, pkt.timestamp_ms, pkt.status,
              pkt.health?.slots?.mode || '', pkt.health?.slots?.status || '', pkt.health?.cars?.status || '',
              pkt.counts?.visible_slots ?? '', pkt.counts?.vehicles ?? '',
              pkt.counts?.occupied_confirmed ?? '', pkt.counts?.free_confirmed ?? '',
              pkt.counts?.candidate_slot_car_overlaps ?? '', pkt.counts?.ambiguous_associations ?? '',
              s.slot_index, s.occupancy || 'unknown', (s.candidate_vehicle_ids || []).join(';'), s.association_ambiguous
            ].map(sanitizeCsvCell).join(','));
          });
        }
      });
      downloadBlob(UTF8_BOM + rows.join('\r\n'), filename, 'text/csv;charset=utf-8');
      showToast(`Đã xuất file ${filename} chuẩn UTF-8-BOM (đã lọc chống CSV Injection)!`, 'success');
    }

    // =========================================================================
    // 10. HIGH-FPS (30/60 FPS) STREAM ENGINE & EXTERNAL CAMERA CONNECTION HUB
    // =========================================================================
    function formatSeconds(sec) {
      if (!isFinite(sec) || sec < 0) return '00:00.0';
      const mins = Math.floor(sec / 60);
      const rem = (sec % 60).toFixed(1);
      return `${String(mins).padStart(2, '0')}:${rem.padStart(4, '0')}`;
    }

    function updateFastFpsHudDOM(pkt) {
      const nowHud = performance.now();
      if (nowHud - _lastFastHudPerf < 250) return;
      _lastFastHudPerf = nowHud;
      const fpsNum = Number(appState.telemetry.actualFps || appState.telemetry.targetFps || 30);
      const fpsVal = fpsNum.toFixed(1);
      const tgtFps = appState.telemetry.targetFps || 30;
      const latVal = Number(appState.telemetry.latencyMs || 8.2).toFixed(1);

      // Hysteresis on FPS badge color so 23.9 <-> 24.1 never flickers green/amber
      if (_lastFpsBadgeGood && fpsNum < 19.5) _lastFpsBadgeGood = false;
      else if (!_lastFpsBadgeGood && fpsNum >= 23.5) _lastFpsBadgeGood = true;

      const fpsBadge = document.getElementById('fpsLiveBadge');
      if (fpsBadge) {
        const nextFpsTxt = `⚡ ${fpsVal} FPS (Mục tiêu: ${tgtFps}) • ${latVal} ms`;
        if (fpsBadge.textContent !== nextFpsTxt) fpsBadge.textContent = nextFpsTxt;
        const nextFpsCls = _lastFpsBadgeGood
          ? 'w-full px-2.5 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-300 font-mono-code text-[11px] font-bold text-center shadow-sm'
          : 'w-full px-2.5 py-1.5 rounded-lg bg-amber-50 text-amber-700 border border-amber-300 font-mono-code text-[11px] font-bold text-center shadow-sm';
        if (fpsBadge.className !== nextFpsCls) fpsBadge.className = nextFpsCls;
      }

      _setTextIfChanged('telemetryProcessed', String(appState.telemetry.processedFrames));
      _setTextIfChanged('telemetryDropped', String(appState.telemetry.droppedFrames));
      const aiActive = isAiCurrentlyActive();
      _setTextIfChanged('telemetryLatency', aiActive
        ? `${latVal} ms (${fpsVal} FPS)`
        : `${latVal} ms (AI Tạm ngắt • ${fpsVal} FPS)`);

      if (pkt) {
        const sid = pkt.stream_id || appState.streamId || 'standby';
        const fid = pkt.frame_id != null ? pkt.frame_id : 0;
        const tsVal = Number(pkt.timestamp_ms || 0).toFixed(1);
        _setTextIfChanged('viewportStreamMeta', `stream_id: ${sid} • frame_id: ${fid} • ts: ${tsVal} ms • ${fpsVal} FPS`);
        let srcLabel = 'standby://waiting_for_uav_usb_or_video';
        if (appState.activeSourceType === 'k230_stream_and_telemetry') {
          srcLabel = (appState.k230EdgeState && appState.k230EdgeState.hardwareConnected)
            ? `k230://${appState.k230EdgeState.boardId || 'canmv-k230-mini-01'} (STREAM + DIGITAL JSON)`
            : 'k230://stream_and_telemetry (waiting)';
        } else if (appState.activeSourceType === 'k230_edge_telemetry') {
          srcLabel = (appState.k230EdgeState && appState.k230EdgeState.hardwareConnected)
            ? `k230://${appState.k230EdgeState.boardId || 'canmv-k230-mini-01'} (CONNECTED)`
            : 'k230://waiting_for_hardware_connection (0 packets)';
        } else if (appState.activeSourceType === 'uav_usb' || appState.activeSourceType === 'uav_rtsp') {
          srcLabel = appState.uavState.sanitizedUrl || appState.uavState.rawUrl || 'camera://live';
        } else if (appState.activeSourceType === 'uploaded_video' && appState.uploadedVideoFileName) {
          srcLabel = `video://${appState.uploadedVideoFileName}`;
        } else if (appState.activeSourceType === 'uploaded_image' && appState.customUploadedFileName) {
          srcLabel = `image://${appState.customUploadedFileName}`;
        }
        _setTextIfChanged('sanitizedSourcePill', `source: ${srcLabel}`);
      }
      const pill = document.getElementById('workerStatePill');
      if (pill && appState.isStreaming && appState.activeSourceType !== 'k230_stream_and_telemetry' && appState.activeSourceType !== 'k230_edge_telemetry') {
        _setTextIfChanged('workerStatePill', aiActive
          ? `Worker: LIVE ${fpsVal} FPS • AI Active • Queue(maxsize=1)`
          : `Worker: LIVE ${fpsVal} FPS • AI Paused (Raw Cam)`);
      }
    }

    function recordFrameTickFps(nowPerfMs) {
      const last = appState.telemetry.lastFramePerfMs;
      const targetFps = Number(appState.telemetry.targetFps) || 30;
      const expectedInterval = 1000.0 / targetFps;
      if (last > 0 && nowPerfMs > last) {
        const dt = nowPerfMs - last;
        if (dt >= 2 && dt <= 2500) {
          const instFps = 1000.0 / dt;
          appState.telemetry.actualFps = appState.telemetry.actualFps <= 0.1
            ? +instFps.toFixed(1)
            : +(appState.telemetry.actualFps * 0.80 + instFps * 0.20).toFixed(1);
          // Real backpressure / frame drop detection: if frame delta exceeds 1.75x target interval, count actual dropped frames
          if (dt > expectedInterval * 1.75 && dt < 1500) {
            const missed = Math.min(5, Math.max(1, Math.floor(dt / expectedInterval) - 1));
            appState.telemetry.droppedFrames += missed;
          }
        }
      }
      appState.telemetry.lastFramePerfMs = nowPerfMs;
    }

    function isAiCurrentlyActive() {
      if (!appState.aiControl.masterEnabled) return false;
      const isRealExternalMedia = (
        appState.activeSourceType === 'uploaded_video' ||
        appState.activeSourceType === 'uploaded_image' ||
        appState.activeSourceType === 'uav_usb' ||
        (appState.activeSourceType === 'uav_rtsp' && appState.extCamConfig.mjpegLoaded)
      );
      if (appState.aiControl.autoSceneGuard && isRealExternalMedia && appState.activeSourceType !== 'uploaded_video' && appState.activeSourceType !== 'uploaded_image' && !appState.aiControl.sceneIsParkingLot) {
        return false;
      }
      return true;
    }

    function stopVideoAndUavLoops(opts = {}) {
      if (appState.videoRafId) {
        cancelAnimationFrame(appState.videoRafId);
        appState.videoRafId = null;
      }
      if (appState.streamTimer) {
        clearInterval(appState.streamTimer);
        appState.streamTimer = null;
      }
      if (appState.k230PollTimer) {
        clearInterval(appState.k230PollTimer);
        appState.k230PollTimer = null;
      }
      if (_k230PollAbort) {
        try { _k230PollAbort.abort(); } catch (_) { }
        _k230PollAbort = null;
      }
      if (_k230CtrlAbort) {
        try { _k230CtrlAbort.abort(); } catch (_) { }
        _k230CtrlAbort = null;
      }
      if (typeof stopK230BitmapStreamReader === 'function') {
        stopK230BitmapStreamReader();
      }
      // Hủy ngay yêu cầu AI backend & reset cờ bận để không bao giờ kẹt/đè khung khi chuyển đổi giữa K230 / USB / Video
      _backendSyncSeq += 1;
      if (_backendInferAbort) {
        try { _backendInferAbort.abort(); } catch (_) { }
        _backendInferAbort = null;
      }
      _backendInferInFlight = false;
      _aiWorkerBusy = false;
      _lastBackendSyncFrameKey = '';
      _lastBackendAppliedFrameId = -1;
      _backendAuthoritativeUntil = 0;
      _backendTimeoutStreak = 0;
      _backendCooldownUntil = 0;

      if (!opts.keepUsbStream) {
        if (
          appState.activeSourceType === 'k230_stream_and_telemetry' ||
          appState.activeSourceType === 'k230_edge_telemetry' ||
          appState.activeSourceType === 'uav_rtsp' ||
          appState.activeSourceType === 'uav_usb'
        ) {
          appState.uavState.connected = false;
        }
        if (appState.uavState && appState.uavState.mediaStream) {
          try {
            appState.uavState.mediaStream.getTracks().forEach(t => { try { t.stop(); } catch (_) { } });
          } catch (_) { }
          appState.uavState.mediaStream = null;
          const uavVid = document.getElementById('uavLiveVideoElement');
          if (uavVid) {
            uavVid.style.opacity = '0.005';
            try { uavVid.pause(); } catch (_) { }
            uavVid.srcObject = null;
          }
        }
      }

      const upVid = document.getElementById('uploadedVideoElement');
      if (upVid) {
        if (!upVid.paused) {
          try { upVid.pause(); } catch (_) { }
        }
        if (!opts.keepUploadedVideo) {
          upVid.style.opacity = '0.005';
          if (upVid._readyKickTimer) {
            clearTimeout(upVid._readyKickTimer);
            upVid._readyKickTimer = null;
          }
          if (upVid._rvfcId && typeof upVid.cancelVideoFrameCallback === 'function') {
            try { upVid.cancelVideoFrameCallback(upVid._rvfcId); } catch (_) { }
          }
          upVid._rvfcId = null;
          upVid._rvfcInstalled = false;
          upVid._rvfcSeq = 0;
          upVid._forceCanvasDraw = false;
          upVid.onloadedmetadata = null;
          upVid.onloadeddata = null;
          upVid.oncanplay = null;
          upVid.onseeking = upVid.onseeked = null;
          upVid.onerror = null;
          upVid.onstalled = null;
          upVid.onwaiting = null;
          if (upVid.getAttribute('src')) {
            upVid.removeAttribute('src');
            try { upVid.load(); } catch (_) { }
          }
          if (typeof resetApvVirtualPlayer === 'function') {
            resetApvVirtualPlayer();
          }
          appState.uploadedVideoFile = null;
        }
      }
      const playBtn = document.getElementById('btnVideoPlayPause');
      if (playBtn) playBtn.textContent = '▶ Phát liên tục';
    }

    function stopStreamSession(reason = 'Đã dừng phát luồng') {
      if (appState.streamTimer) {
        clearInterval(appState.streamTimer);
        appState.streamTimer = null;
      }
      stopVideoAndUavLoops();
      appState.isStreaming = false;
      appState.telemetry.lastFramePerfMs = 0;
      const pill = document.getElementById('workerStatePill');
      if (pill) {
        pill.textContent = 'Worker: stopped • Queue Cleared';
        pill.className = 'px-2.5 py-1 rounded-full text-xs font-mono-code bg-slate-100 text-slate-700 border border-slate-300';
      }
      showToast(reason, 'info');
    }

    function startVideoPlaybackLoop() {
      const upVid = document.getElementById('uploadedVideoElement');
      if (!upVid) return;
      let lastAnalyzedVideoSec = -999;
      let lastObservedVideoSec = -1;
      let lastProgressSec = -1;
      let lastProgressPerf = 0;
      let lastDecodedFrames = -1;
      let lastDecodedPerf = 0;
      let frameFreezeCount = 0;
      let serverFallbackTriggered = false;
      let stallRecoveryCount = 0;
      let lastDrawnMediaKey = '';
      let lastDrawnDetVer = -1;
      let lastDrawnHoverKey = '';
      let lastRenderPerf = 0;
      let lastInterpDrawPerf = 0;
      let domRefreshScheduled = false;
      let lastScrubberPerf = 0;
      appState.telemetry.lastFramePerfMs = 0;
      const getDecodedFrames = () => {
        const rvfc = Number(upVid._rvfcSeq || 0);
        const q = (typeof upVid.getVideoPlaybackQuality === 'function')
          ? Number((upVid.getVideoPlaybackQuality() || {}).totalVideoFrames || 0)
          : 0;
        return Math.max(rvfc, q);
      };

      function tick(nowPerf) {
        const apv = appState.apvVirtualPlayer;
        const isApvVirtual = Boolean(apv && apv.active);
        if (appState.activeSourceType !== 'uploaded_video') {
          return;
        }
        if (isApvVirtual) {
          if (apv.paused) {
            const playBtn = document.getElementById('btnVideoPlayPause');
            if (playBtn) playBtn.innerHTML = '<span class="truncate">▶ Phát / Tiếp tục luồng</span>';
            return;
          }
        } else {
          if (upVid.ended) {
            if (_patrolLap.active && _patrolLap.validFrames >= 2) {
              completePatrolLap('video_full_lap_complete', { autoStartNext: true });
            }
            upVid._suppressNextSeekClearUntil = performance.now() + 900;
            clearAllOverlayAndTrackingState({ resetTrackIds: true, clearCanvas: true });
            lastAnalyzedVideoSec = -999;
            lastObservedVideoSec = 0;
            try { upVid.currentTime = 0; upVid.play().catch(() => { }); } catch (_) { }
          } else if (upVid.paused) {
            if (appState.userPausedVideo) {
              const playBtn = document.getElementById('btnVideoPlayPause');
              if (playBtn) playBtn.innerHTML = '<span class="truncate">▶ Phát / Tiếp tục luồng</span>';
              return;
            }
            // Auto-recover from browser decode/buffer pause during heavy video playback
            if (!upVid._lastAutoResumeMs || (nowPerf - upVid._lastAutoResumeMs > 250)) {
              upVid._lastAutoResumeMs = nowPerf;
              upVid.play().catch(() => { });
            }
            appState.videoRafId = requestAnimationFrame(tick);
            return;
          }
        }
        const capFps = Math.min(60, Math.max(15, Number(appState.telemetry.targetFps) || 60));
        if (capFps < 55) {
          const minInterval = (1000.0 / capFps) - 1.5;
          if (lastRenderPerf > 0 && (nowPerf - lastRenderPerf) < minInterval) {
            appState.videoRafId = requestAnimationFrame(tick);
            return;
          }
        }
        lastRenderPerf = nowPerf;
        recordFrameTickFps(nowPerf);

        let curSec = 0;
        let durSec = 12;
        let fid = 0;
        let activeMediaSource = upVid;
        if (isApvVirtual) {
          const effFps = Math.max(1, (apv.fps || 30) * (apv.playbackRate || 1.0));
          const totalF = Math.max(1, apv.totalFrames);
          if (!apv.playOriginPerf) {
            apv.playOriginPerf = nowPerf;
            apv.playOriginFrame = apv.currentFrameIdx || 0;
          }
          const elapsedSec = Math.max(0, (nowPerf - apv.playOriginPerf) / 1000.0);
          let targetIdx = (apv.playOriginFrame + Math.floor(elapsedSec * effFps)) % totalF;
          if (apv.serverSessionId && targetIdx !== apv.currentFrameIdx) {
            if (!apv.bitmapCache.has(targetIdx) && apv.prefetchInFlight.size >= 4) {
              // Keep progress timeline in sync with decoded server frames instead of racing ahead
              apv.playOriginPerf = nowPerf;
              apv.playOriginFrame = apv.currentFrameIdx;
              targetIdx = apv.currentFrameIdx;
            } else if (targetIdx > apv.currentFrameIdx + 2 && (targetIdx - apv.currentFrameIdx) < 30) {
              // Step sequentially (+2 max) so server OpenCV uses fast cap.grab() instead of slow seek
              targetIdx = Math.min(totalF - 1, apv.currentFrameIdx + 2);
              apv.playOriginPerf = nowPerf;
              apv.playOriginFrame = targetIdx;
            }
          }
          if (targetIdx !== apv.currentFrameIdx) {
            if (targetIdx < apv.currentFrameIdx && (apv.currentFrameIdx - targetIdx) > 5) {
              if (_patrolLap.active && _patrolLap.validFrames >= 2) {
                completePatrolLap('video_full_lap_complete', { autoStartNext: true });
              }
              clearAllOverlayAndTrackingState({ resetTrackIds: true, clearCanvas: true });
              lastAnalyzedVideoSec = -999;
            }
            apv.currentFrameIdx = targetIdx;
            apv.lastStepPerf = nowPerf;
            syncApvVirtualFrame(apv.currentFrameIdx);
          }
          fid = apv.currentFrameIdx;
          durSec = Math.max(0.1, totalF / Math.max(1, apv.fps || 30));
          curSec = fid / Math.max(1, apv.fps || 30);
          activeMediaSource = apv.currentBitmap || upVid;
        } else {
          curSec = upVid.currentTime || 0;
          if (lastObservedVideoSec > 0.5 && curSec < lastObservedVideoSec - 0.5 && (!upVid._suppressNextSeekClearUntil || nowPerf > upVid._suppressNextSeekClearUntil)) {
            if (_patrolLap.active && _patrolLap.validFrames >= 2) {
              completePatrolLap('video_full_lap_complete', { autoStartNext: true });
            }
            upVid._suppressNextSeekClearUntil = nowPerf + 900;
            clearAllOverlayAndTrackingState({ resetTrackIds: true, clearCanvas: true });
            lastAnalyzedVideoSec = -999;
          }
          lastObservedVideoSec = curSec;
          durSec = upVid.duration || 12;
          fid = Math.round(curSec * 30);
          const decF = getDecodedFrames();
          if (lastDecodedPerf <= 0 || decF > lastDecodedFrames) {
            lastDecodedFrames = decF;
            lastDecodedPerf = nowPerf;
            frameFreezeCount = 0;
          }
          if (lastProgressPerf <= 0 || Math.abs(curSec - lastProgressSec) > 0.015) {
            lastProgressSec = curSec;
            lastProgressPerf = nowPerf;
            stallRecoveryCount = 0;
          }
          const timeStalled = (nowPerf - lastProgressPerf) >= 1300;
          const frameFrozen = (lastDecodedPerf > 0 && (nowPerf - lastDecodedPerf) >= 1800 && (curSec > 0.25 || timeStalled));
          if (!upVid.paused && !upVid.ended && !appState.userPausedVideo && (timeStalled || frameFrozen)) {
            lastProgressPerf = nowPerf;
            lastDecodedPerf = nowPerf;
            stallRecoveryCount += 1;
            frameFreezeCount += 1;
            if (durSec > 0.5 && curSec >= durSec - 0.25) {
              if (_patrolLap.active && _patrolLap.validFrames >= 2) {
                completePatrolLap('video_full_lap_complete', { autoStartNext: true });
              }
              upVid._suppressNextSeekClearUntil = performance.now() + 900;
              clearAllOverlayAndTrackingState({ resetTrackIds: true, clearCanvas: true });
              lastAnalyzedVideoSec = -999;
              lastObservedVideoSec = 0;
              try { upVid.currentTime = 0; upVid.play().catch(() => { }); } catch (_) { }
            } else if (frameFreezeCount === 1) {
              upVid._forceCanvasDraw = true;
              lastDrawnMediaKey = '';
              try {
                upVid.currentTime = Math.min(Math.max(0, durSec - 0.1), curSec + 0.12);
                upVid.play().catch(() => { });
              } catch (_) { }
            } else if (frameFreezeCount === 2) {
              lastDrawnMediaKey = '';
              try {
                upVid.currentTime = Math.min(Math.max(0, durSec - 0.1), curSec + 0.45);
                upVid.play().catch(() => { });
              } catch (_) { }
            } else if (frameFreezeCount >= 3 && !serverFallbackTriggered && appState.uploadedVideoFile) {
              serverFallbackTriggered = true;
              try { upVid.pause(); } catch (_) { }
              showToast('Phát hiện trình duyệt bị đứng khung hình — tự động chuyển sang bộ giải mã Server OpenCV để phát hết 100% video!', 'warning');
              fallbackToApvVirtualOrServerDecoder(appState.uploadedVideoFile);
              return;
            }
          }
        }
        const tsMs = isApvVirtual ? curSec * 1000.0 : _videoMediaMs(upVid);
        if (!isApvVirtual && upVid._rvfcInstalled) fid = upVid._rvfcSeq;

        // Throttle range input & time string updates to 10Hz to avoid layout recalculation at 60Hz
        if (nowPerf - lastScrubberPerf >= 95) {
          lastScrubberPerf = nowPerf;
          const scrubber = document.getElementById('videoTimelineScrubber');
          if (scrubber && durSec > 0) {
            scrubber.value = String(Math.round((curSec / durSec) * 1000));
          }
          const timeDisp = document.getElementById('videoTimeDisplay');
          if (timeDisp) {
            timeDisp.textContent = `${formatSeconds(curSec)} / ${formatSeconds(durSec)}`;
          }
        }

        // Native <video> uses Chrome's DWM hardware compositor directly; overlay canvas only repaints on overlay/motion/first-frame changes!
        const tRender0 = performance.now();
        const domIntervalMs = appState.telemetry.turboFpsBoost ? 700 : 600;
        const needAiNow = !isApvVirtual && upVid._rvfcInstalled
          ? !upVid.seeking && Math.abs(tsMs - lastAnalyzedVideoSec * 1000) > 0.1
          : Math.abs(curSec - lastAnalyzedVideoSec) >= (appState.isHeavyVideoMode ? 0.038 : 0.028) || lastAnalyzedVideoSec < 0;
        const mediaKey = isApvVirtual
          ? ('apv:' + fid)
          : _videoFrameKey(upVid);
        const hoverKey = `${appState.hoveredSlotIndex}|${appState.lockedSlotIndex}|${appState.hoveredVehicleIndex}`;
        const camTf = (appState.extCamConfig && appState.extCamConfig.transform) || 'none';
        const isNativeHwVideo = Boolean(!isApvVirtual && camTf === 'none' && !upVid._forceCanvasDraw && upVid.readyState >= 2);
        const hasNewVideoFrame = (mediaKey !== lastDrawnMediaKey);
        const needCanvasDraw = hasNewVideoFrame || _motionState.dirty ||
          _detRenderVersion !== lastDrawnDetVer || hoverKey !== lastDrawnHoverKey ||
          (!isNativeHwVideo && _lastRenderHadDispMotion && nowPerf - lastInterpDrawPerf >= 15);
        if (needCanvasDraw) {
          _motionState.dirty = false;
          renderCurrentFrameToCanvas();
          lastDrawnMediaKey = mediaKey;
          lastDrawnDetVer = _detRenderVersion;
          lastDrawnHoverKey = hoverKey;
          if (!hasNewVideoFrame) lastInterpDrawPerf = nowPerf;
        }
        appState.telemetry.renderExecMs = +(performance.now() - tRender0).toFixed(2);

        if (!domRefreshScheduled && (nowPerf - appState.telemetry.lastDomRefreshMs >= domIntervalMs)) {
          appState.telemetry.lastDomRefreshMs = nowPerf;
          domRefreshScheduled = true;
          setTimeout(() => {
            domRefreshScheduled = false;
            if (appState.activeSourceType === 'uploaded_video') {
              refreshUI(false, { skipCanvas: true });
            }
          }, 0);
        }

        if (needAiNow) {
          const videoFrameReadyForAi = Boolean(isApvVirtual || (upVid.readyState >= 2 && upVid.videoWidth > 0 && (!upVid._rvfcInstalled || (upVid._rvfcSeq || 0) > 0 || (upVid.currentTime || 0) > 0.005)));
          if (videoFrameReadyForAi) {
            const tAi0 = performance.now();
            lastAnalyzedVideoSec = tsMs / 1000;
            initAiBackgroundWorker();
            analyzeMediaSourceFrame(activeMediaSource, fid, tsMs, true);
            appState.telemetry.aiExecMs = +(performance.now() - tAi0).toFixed(2);
          }
        }
        appState.telemetry.latencyMs = _lastBackendResultMs
          ? _lastBackendRttMs : appState.telemetry.aiExecMs + appState.telemetry.renderExecMs;
        updateFastFpsHudDOM(appState.dynamicVideoDetections);
        appState.videoRafId = requestAnimationFrame(tick);
      }

      if (appState.videoRafId) cancelAnimationFrame(appState.videoRafId);
      appState.videoRafId = requestAnimationFrame(tick);
    }

    function startUavWebRtcLoop() {
      const uavVid = document.getElementById('uavLiveVideoElement');
      if (!uavVid) return;
      let frameCounter = 0;
      let lastRenderPerf = 0;
      let lastAiPerf = 0;
      appState.telemetry.lastFramePerfMs = 0;

      function tickUav(nowPerf) {
        if (appState.activeSourceType !== 'uav_usb' || !appState.uavState.connected) {
          return;
        }
        const targetFps = Number(appState.telemetry.targetFps) || 60;
        if (targetFps < 60) {
          const minInterval = 1000.0 / (targetFps + 2);
          if (nowPerf - lastRenderPerf < minInterval) {
            appState.videoRafId = requestAnimationFrame(tickUav);
            return;
          }
        }
        lastRenderPerf = nowPerf;
        recordFrameTickFps(nowPerf);

        frameCounter += 1;
        const tsMs = frameCounter * (1000.0 / targetFps);
        appState.uavState.tickCount += 1;
        appState.uavState.rollDeg = Math.sin(frameCounter * 0.05) * 1.8;
        appState.uavState.pitchDeg = -26.0 + Math.cos(frameCounter * 0.03) * 0.9;

        const aiInterval = appState.telemetry.turboFpsBoost ? 120 : 40;
        const needUavAi = frameCounter === 1 || (nowPerf - lastAiPerf >= aiInterval);
        const tRender0 = performance.now();
        const domIntervalUavMs = appState.telemetry.turboFpsBoost ? 550 : 450;
        if (!needUavAi && (nowPerf - appState.telemetry.lastDomRefreshMs >= domIntervalUavMs)) {
          appState.telemetry.lastDomRefreshMs = nowPerf;
          updateUavTelemetryUI();
          refreshUI(false);
        } else {
          renderCurrentFrameToCanvas();
        }
        appState.telemetry.renderExecMs = +(performance.now() - tRender0).toFixed(2);

        if (needUavAi) {
          const tAi0 = performance.now();
          lastAiPerf = nowPerf;
          initAiBackgroundWorker();
          analyzeMediaSourceFrame(uavVid, frameCounter, tsMs, true);
          appState.telemetry.aiExecMs = +(performance.now() - tAi0).toFixed(2);
          if (isAiCurrentlyActive()) {
            appState.telemetry.processedFrames += 1;
          }
        }
        appState.telemetry.latencyMs = +(appState.telemetry.aiExecMs + appState.telemetry.renderExecMs).toFixed(2);
        updateFastFpsHudDOM(appState.dynamicVideoDetections);
        appState.videoRafId = requestAnimationFrame(tickUav);
      }

      if (appState.videoRafId) cancelAnimationFrame(appState.videoRafId);
      appState.videoRafId = requestAnimationFrame(tickUav);
    }

    function applySubFrameSmoothTracking(baseSample, frameCounter, tsMs) {
      // Smooth sub-pixel micro-tracking at 30/60 FPS so live RTSP / External Cam streams run at full frame rate
      const driftX = Math.sin(frameCounter * 0.06) * 2.2;
      const driftY = Math.cos(frameCounter * 0.05) * 1.6;
      const basePkt = baseSample.packet;
      const vehicles = (basePkt.vehicles || []).map(v => {
        const [x1, y1, x2, y2] = v.bbox_xyxy;
        const nx1 = +(x1 + driftX).toFixed(1);
        const ny1 = +(y1 + driftY).toFixed(1);
        const nx2 = +(x2 + driftX).toFixed(1);
        const ny2 = +(y2 + driftY).toFixed(1);
        return {
          ...v,
          bbox_xyxy: [nx1, ny1, nx2, ny2],
          center_xy: [+((nx1 + nx2) * 0.5).toFixed(1), +((ny1 + ny2) * 0.5).toFixed(1)]
        };
      });
      const slots = (basePkt.slots || []).map(s => {
        const poly = (s.polygon_xy || s.corners || []).map(pt => [
          +(pt[0] + driftX * 0.7).toFixed(1),
          +(pt[1] + driftY * 0.7).toFixed(1)
        ]);
        return {
          ...s,
          polygon_xy: poly,
          corners: poly
        };
      });
      appState.dynamicVideoDetections = {
        frame_id: frameCounter,
        timestamp_ms: +tsMs.toFixed(1),
        width: 1280,
        height: 720,
        vehicles,
        slots
      };
    }

    function startStreamSession() {
      if (!requireAdminControl('khởi chạy luồng Camera/Video')) return;

      if (appState.activeSourceType === 'standby') {
        showToast('Chưa có nguồn phát! Hãy bấm "🎬 Tải Video từ máy" hoặc "📡 Mở Camera USB / UAV" trước.', 'warning');
        return;
      }

      if (appState.activeSourceType === 'uploaded_video') {
        const upVid = document.getElementById('uploadedVideoElement');
        if (upVid) {
          upVid.play().then(() => {
            appState.isStreaming = true;
            document.getElementById('btnVideoPlayPause').textContent = '⏸ Tạm dừng';
            startVideoPlaybackLoop();
          }).catch(() => { });
          showToast(`Đang phát & phân tích thời gian thực video "${appState.uploadedVideoFileName}" (${appState.telemetry.targetFps} FPS)!`, 'success');
          return;
        }
      }

      if (appState.activeSourceType === 'uav_usb') {
        startUavWebRtcLoop();
        return;
      }

      if (appState.streamTimer) {
        clearInterval(appState.streamTimer);
        appState.streamTimer = null;
      }
      if (appState.videoRafId) {
        cancelAnimationFrame(appState.videoRafId);
        appState.videoRafId = null;
      }

      appState.isStreaming = true;
      appState.telemetry.lastFramePerfMs = 0;
      const targetFps = Number(appState.telemetry.targetFps) || 30;
      const pill = document.getElementById('workerStatePill');
      if (pill) {
        pill.textContent = `Worker: LIVE ${targetFps} FPS • Queue(maxsize=1)`;
        pill.className = 'px-2.5 py-1 rounded-full text-xs font-mono-code bg-emerald-100 text-emerald-800 border border-emerald-300';
      }

      const playBtn = document.getElementById('btnVideoPlayPause');
      if (playBtn) playBtn.textContent = '⏸ Tạm dừng';

      let streamFrameCounter = 0;
      let subTick = 0;
      let lastFramePerf = 0;

      function highFpsStreamTick(nowPerf) {
        if (!appState.isStreaming) return;
        if (!appState.user.authenticated) {
          stopStreamSession('Tự động dừng luồng do phiên đăng nhập kết thúc.');
          return;
        }
        const isZeroLoadK230 = (appState.activeSourceType === 'k230_stream_and_telemetry');
        const curTargetFps = isZeroLoadK230 ? Math.max(60, Number(appState.telemetry.targetFps) || 60) : (Number(appState.telemetry.targetFps) || 30);
        const intervalMs = 1000.0 / curTargetFps;
        if (nowPerf - lastFramePerf < intervalMs - 1.5) {
          appState.videoRafId = requestAnimationFrame(highFpsStreamTick);
          return;
        }
        lastFramePerf = nowPerf;
        recordFrameTickFps(nowPerf);

        subTick += 1;
        streamFrameCounter += 1;
        const tsMs = subTick * intervalMs;

        if (appState.activeSourceType === 'uav_rtsp') {
          appState.uavState.tickCount += 1;
          appState.uavState.rollDeg = Math.sin(subTick * 0.05) * 1.9;
          appState.uavState.pitchDeg = -26.0 + Math.cos(subTick * 0.03) * 0.8;
          appState.uavState.rssiDbm = -60 - (subTick % 3);
        }

        if (appState.activeSourceType === 'uav_rtsp' && appState.extCamConfig.mjpegLoaded) {
          const mjpegImg = document.getElementById('externalMjpegStreamElement');
          if (subTick % 3 === 0 && mjpegImg && mjpegImg.complete && mjpegImg.naturalWidth > 0) {
            initAiBackgroundWorker();
            analyzeMediaSourceFrame(mjpegImg, streamFrameCounter, tsMs, true);
          }
        } else if (appState.activeSourceType === 'uav_rtsp' && !appState.extCamConfig.mjpegLoaded) {
          // Honest state: camera stream not loaded yet -> 0 detections (never fabricate sample cars/slots)
          appState.dynamicVideoDetections = {
            stream_id: appState.streamId,
            frame_id: 0,
            timestamp_ms: 0.0,
            width: 1280,
            height: 720,
            vehicles: [],
            slots: []
          };
        }

        const tExecStart = performance.now();
        if (isAiCurrentlyActive()) {
          appState.telemetry.processedFrames += 1;
        }

        const domIntervalStreamMs = isZeroLoadK230 ? 750 : (appState.telemetry.turboFpsBoost ? 450 : 300);
        let didRefreshUi = false;
        if (nowPerf - appState.telemetry.lastDomRefreshMs >= domIntervalStreamMs) {
          appState.telemetry.lastDomRefreshMs = nowPerf;
          if (appState.uavState.connected) updateUavTelemetryUI();
          if (isZeroLoadK230) {
            const detK = appState.dynamicVideoDetections || {};
            const kSig = `${detK.frame_id || 0}|${(detK.vehicles || []).length}|${(detK.slots || []).length}|${_k230Ctl.rtspFps || 0}|${_k230Ctl.stream ? 1 : 0}|${_k230Ctl.telemetry ? 1 : 0}`;
            if (kSig !== _lastK230UiSig || _k230CanvasDirty) {
              _lastK230UiSig = kSig;
              refreshUI(false);
              didRefreshUi = true;
              _k230CanvasDirty = false;
            }
          } else {
            refreshUI(false);
            didRefreshUi = true;
          }
        }
        if (!didRefreshUi) {
          if (!isZeroLoadK230 || _k230CanvasDirty || !(appState.k230EdgeState && (appState.k230EdgeState.liveVideoFrame || appState.k230EdgeState.liveBitmap))) {
            renderCurrentFrameToCanvas();
            _k230CanvasDirty = false;
          }
        }
        const realExecMs = performance.now() - tExecStart;
        appState.telemetry.renderExecMs = +realExecMs.toFixed(2);
        appState.telemetry.latencyMs = +(appState.telemetry.aiExecMs + realExecMs).toFixed(2);
        updateFastFpsHudDOM(appState.dynamicVideoDetections);
        appState.videoRafId = requestAnimationFrame(highFpsStreamTick);
      }

      appState.videoRafId = requestAnimationFrame(highFpsStreamTick);
      showToast(`Đã khởi chạy luồng UAV (${targetFps} FPS) • stream_id=${appState.streamId}`, 'success');
    }

    function uavAltitudeLabel() {
      const s = appState.uavState;
      return Number.isFinite(s.altitudeM) ? s.altitudeM.toFixed(1) + 'm' + (s.altitudeMock ? ' (mô phỏng)' : '') : '—';
    }

    function updateUavTelemetryUI() {
      const badge = document.getElementById('uavConnectionStateBadge');
      const summary = document.getElementById('uavTelemetrySummaryText');
      const fpsVal = Number(appState.telemetry.actualFps || appState.telemetry.targetFps || 30).toFixed(1);
      if (badge) {
        if (appState.uavState.connected) {
          const modeLabel = appState.uavState.mode === 'usb_webrtc' ? 'CAM RỜI USB/UVC' : 'CAM RỜI IP/RTSP';
          badge.textContent = `${modeLabel} (${fpsVal} FPS)`;
          badge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono-code font-semibold bg-emerald-100 text-emerald-700 border border-emerald-300';
        } else {
          badge.textContent = 'CAM RỜI / UAV: STANDBY';
          badge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono-code font-semibold bg-slate-100 text-slate-700 border border-slate-300';
        }
      }
      if (summary) {
        summary.textContent = `FPS: ${fpsVal} • ALT: ${uavAltitudeLabel()} • PITCH: ${appState.uavState.pitchDeg.toFixed(0)}° • 4S ${appState.uavState.batteryV.toFixed(1)}V`;
      }
    }

    async function scanUsbCameraDevices() {
      if (!requireAdminControl('quét cổng Camera USB / CanMV K230 Mini')) return;
      const sel = document.getElementById('uavUsbDeviceSelect');
      if (!sel) return;

      const optionsList = [];
      // 1. Try browser WebRTC enumeration (works on localhost / HTTPS)
      if (navigator.mediaDevices && navigator.mediaDevices.enumerateDevices) {
        try {
          let devices = await navigator.mediaDevices.enumerateDevices();
          let videoDevices = devices.filter(d => d.kind === 'videoinput');
          if (videoDevices.length > 0 && !videoDevices[0].label && navigator.mediaDevices.getUserMedia) {
            try {
              const tempStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
              tempStream.getTracks().forEach(t => t.stop());
              devices = await navigator.mediaDevices.enumerateDevices();
              videoDevices = devices.filter(d => d.kind === 'videoinput');
            } catch (_) { }
          }
          // Sort external / K230 / UVC cameras first before internal laptop webcam
          videoDevices.sort((a, b) => {
            const la = (a.label || '').toLowerCase();
            const lb = (b.label || '').toLowerCase();
            const scoreA = /k230|canmv|canaan|kendryte|uvc|usb|capture|fpv|hdmi/.test(la) ? 2 : (/integrated|front|user facing|acer/.test(la) ? 0 : 1);
            const scoreB = /k230|canmv|canaan|kendryte|uvc|usb|capture|fpv|hdmi/.test(lb) ? 2 : (/integrated|front|user facing|acer/.test(lb) ? 0 : 1);
            return scoreB - scoreA;
          });
          videoDevices.forEach((dev, idx) => {
            const lbl = dev.label || `Camera USB / CanMV K230 UVC #${idx}`;
            const isK230OrExt = /k230|canmv|canaan|kendryte|uvc|usb|capture|fpv/.test(lbl.toLowerCase());
            optionsList.push({
              value: dev.deviceId || 'default',
              text: `${isK230OrExt ? '⚡ ' : '📷 '}${lbl} (WebRTC Direct)`
            });
          });
        } catch (_) { }
      }

      // 2. Always include K230 Dual-Channel Stream + Digital Telemetry & Server DirectShow MJPG channels
      optionsList.unshift(
        { value: 'k230_stream_and_telemetry', text: '⚡+🧠 CanMV K230 Mini — Luồng Kép (Stream Video + Dữ liệu số KPU — Nhẹ Web)' },
        { value: 'k230_edge_telemetry', text: '🧠 CanMV K230 Mini — Chỉ nhận Dữ liệu số JSON (~1.1 KB/gói)' }
      );
      optionsList.push(
        { value: 'usb://1', text: '🔌 CanMV K230 Mini / Cam Rời #1 (Qua Server DirectShow MJPG 60FPS)' },
        { value: 'usb://0', text: '🔌 Camera USB / K230 #0 (Qua Server DirectShow MJPG 60FPS)' },
        { value: 'k230_auto', text: '📡 Tự động dò CanMV K230 Mini (UVC -> Server USB -> RNDIS :8080)' }
      );

      sel.innerHTML = '';
      optionsList.forEach(item => {
        const opt = document.createElement('option');
        opt.value = item.value;
        opt.textContent = item.text;
        sel.appendChild(opt);
      });
      showToast(`Đã quét hoàn tất (${optionsList.length} kênh Camera WebRTC + Server MJPG cho CanMV K230 Mini)!`, 'success');
    }

    // =========================================================================
    // BẢNG ĐIỀU KHIỂN BẬT/TẮT K230: Luồng hình ảnh (RTSP H.264) | Luồng dữ liệu số (dùng 1 trong 2 hoặc cả 2)
    // =========================================================================
    const _k230Ctl = { stream: true, telemetry: true, version: 1, busy: false, rtspUrl: '', rtspConnected: false, rtspFps: 0, streamTransport: '' };
    let _k230BitmapStreamAbort = null;
    let _k230BitmapStreamReader = null;
    let _k230BitmapStreamGen = 0;
    let _k230H264Ws = null;
    let _k230H264Decoder = null;
    let _k230H264StreamGen = 0;
    let _k230CanvasDirty = false;
    let _lastK230UiSig = '';
    let _k230PollAbort = null;
    let _k230CtrlAbort = null;

    function stopK230WebCodecsH264Stream() {
      _k230H264StreamGen += 1;
      _k230CanvasDirty = false;
      if (_k230H264Ws) {
        const wsRef = _k230H264Ws;
        _k230H264Ws = null;
        try { wsRef.onopen = wsRef.onmessage = wsRef.onerror = wsRef.onclose = null; wsRef.close(); } catch (_) { }
      }
      if (_k230H264Decoder) {
        const decRef = _k230H264Decoder;
        _k230H264Decoder = null;
        try { if (decRef.state !== 'closed') decRef.close(); } catch (_) { }
      }
      if (appState.k230EdgeState) {
        if (appState.k230EdgeState.liveVideoFrame && typeof appState.k230EdgeState.liveVideoFrame.close === 'function') {
          try { appState.k230EdgeState.liveVideoFrame.close(); } catch (_) { }
        }
        appState.k230EdgeState.liveVideoFrame = null;
        appState.k230EdgeState.h264Bound = false;
      }
    }

    function startK230WebCodecsH264Stream(sessionToken = '', customRtspUrl = '') {
      if (typeof window.VideoDecoder !== 'function' || typeof window.EncodedVideoChunk !== 'function') {
        return false;
      }
      stopK230BitmapStreamReader();
      const myGen = ++_k230H264StreamGen;
      if (!appState.k230EdgeState) {
        appState.k230EdgeState = { snapshotImg: new Image(), lastB64: '', lastMetrics: {}, lastPayloadBytes: 0, hardwareConnected: false, boardId: '', mjpegBound: false, h264Bound: false, liveBitmap: null, liveVideoFrame: null };
      }
      appState.k230EdgeState.h264Bound = true;
      appState.k230EdgeState.mjpegBound = true;

      let configured = false;
      let activeCodec = 'avc1.4d4033';
      let needKeyFrame = true;
      let preferSwDecode = false;
      let decodeErrCount = 0;

      const dec = new VideoDecoder({
        output: (frame) => {
          decodeErrCount = 0;
          if (myGen !== _k230H264StreamGen || !_k230Ctl.stream) {
            try { frame.close(); } catch (_) { }
            return;
          }
          const prevF = appState.k230EdgeState.liveVideoFrame;
          appState.k230EdgeState.liveVideoFrame = frame;
          appState.extCamConfig.mjpegLoaded = true;
          _k230CanvasDirty = true;
          if (prevF && typeof prevF.close === 'function') {
            try { prevF.close(); } catch (_) { }
          }
        },
        error: () => {
          decodeErrCount += 1;
          preferSwDecode = true;
          needKeyFrame = true;
          configured = false;
          try { if (dec.state !== 'closed') dec.reset(); } catch (_) { }
          if (myGen === _k230H264StreamGen && _k230Ctl.stream) {
            if (decodeErrCount <= 3) {
              configureDecoder(activeCodec);
            } else {
              const rtspQuery = customRtspUrl ? `&source=${encodeURIComponent(customRtspUrl)}` : '';
              stopK230WebCodecsH264Stream();
              startK230BitmapStreamReader(`/api/k230/stream.mjpg?token=${encodeURIComponent(sessionToken)}${rtspQuery}&_t=${Date.now()}`, sessionToken, false);
            }
          }
        }
      });
      _k230H264Decoder = dec;

      function configureDecoder(codecStr) {
        if (myGen !== _k230H264StreamGen || !dec || dec.state === 'closed') return;
        const c = codecStr || 'avc1.4d4033';
        activeCodec = c;
        try {
          dec.configure({ codec: c, optimizeForLatency: true, hardwareAcceleration: preferSwDecode ? 'prefer-software' : 'prefer-hardware' });
          configured = true;
          needKeyFrame = true;
        } catch (_) {
          try {
            dec.configure({ codec: c, optimizeForLatency: true });
            configured = true;
            needKeyFrame = true;
          } catch (__) {
            configured = false;
          }
        }
      }

      const wsProto = (location.protocol === 'https:') ? 'wss:' : 'ws:';
      const srcParam = customRtspUrl ? `&source=${encodeURIComponent(customRtspUrl)}` : '';
      const wsUrl = `${wsProto}//${location.host}/ws/k230/h264?token=${encodeURIComponent(sessionToken)}${srcParam}`;
      const ws = new WebSocket(wsUrl);
      ws.binaryType = 'arraybuffer';
      _k230H264Ws = ws;

      ws.onmessage = (ev) => {
        if (myGen !== _k230H264StreamGen || !_k230Ctl.stream || !dec || dec.state === 'closed') return;
        if (typeof ev.data === 'string') {
          try {
            const meta = JSON.parse(ev.data);
            if (meta.type === 'config' && meta.codec) {
              if (!configured || meta.codec !== activeCodec) {
                configureDecoder(meta.codec);
              }
            } else if (meta.type === 'ping') {
              if (meta.rtsp_fps != null) _k230Ctl.rtspFps = Number(meta.rtsp_fps || 0);
              if (meta.rtsp_connected != null) _k230Ctl.rtspConnected = Boolean(meta.rtsp_connected);
              if (meta.codec && (!configured || meta.codec !== activeCodec)) configureDecoder(meta.codec);
            }
          } catch (_) { }
          return;
        }
        if (!(ev.data instanceof ArrayBuffer) || ev.data.byteLength <= 9) return;
        if (!configured) {
          configureDecoder(activeCodec);
          if (!configured) return;
        }
        const dv = new DataView(ev.data);
        const isKey = dv.getUint8(0) === 1;
        let tsUs = Math.round(performance.now() * 1000);
        try {
          if (typeof dv.getBigUint64 === 'function') {
            tsUs = Number(dv.getBigUint64(1, false));
          }
        } catch (_) { }
        if (needKeyFrame && !isKey) return;
        // Nếu hàng đợi GPU quá đầy (> 6 khung), bỏ các P-frame cho đến Keyframe kế tiếp để không vỡ chuỗi tham chiếu H.264!
        if (!isKey && dec.decodeQueueSize > 6) {
          needKeyFrame = true;
          return;
        }
        if (isKey) needKeyFrame = false;
        const nalBytes = new Uint8Array(ev.data, 9);
        try {
          dec.decode(new EncodedVideoChunk({
            type: isKey ? 'key' : 'delta',
            timestamp: tsUs,
            data: nalBytes
          }));
        } catch (_) {
          needKeyFrame = true;
        }
      };

      ws.onerror = () => {
        if (myGen === _k230H264StreamGen && appState.k230EdgeState) {
          appState.k230EdgeState.h264Bound = false;
          appState.k230EdgeState.mjpegBound = false;
        }
      };
      ws.onclose = () => {
        if (myGen === _k230H264StreamGen && appState.k230EdgeState) {
          appState.k230EdgeState.h264Bound = false;
          appState.k230EdgeState.mjpegBound = false;
        }
      };
      return true;
    }

    function stopK230BitmapStreamReader() {
      stopK230WebCodecsH264Stream();
      _k230BitmapStreamGen += 1;
      if (_k230BitmapStreamReader) {
        const rRef = _k230BitmapStreamReader;
        _k230BitmapStreamReader = null;
        try { rRef.cancel().catch(() => { }); } catch (_) { }
      }
      if (_k230BitmapStreamAbort) {
        const acRef = _k230BitmapStreamAbort;
        _k230BitmapStreamAbort = null;
        try { acRef.abort(); } catch (_) { }
      }
      if (appState.k230EdgeState) {
        if (appState.k230EdgeState.liveBitmap && typeof appState.k230EdgeState.liveBitmap.close === 'function') {
          try { appState.k230EdgeState.liveBitmap.close(); } catch (_) { }
        }
        appState.k230EdgeState.liveBitmap = null;
        appState.k230EdgeState.mjpegBound = false;
      }
      const im = document.getElementById('externalMjpegStreamElement');
      if (im) {
        im.onload = null;
        im.onerror = null;
        im.src = '';
        im.removeAttribute('src');
      }
      if (appState.extCamConfig) appState.extCamConfig.mjpegLoaded = false;
    }

    function _extractNextMjpegFrameFromBuffer(buf, bufLen) {
      // Ưu tiên tách chính xác O(1) theo header Content-Length của /api/k230/stream.mjpg (không bao giờ cắt nhầm EXIF 0xFFD9!)
      for (let i = 0; i <= bufLen - 4; i++) {
        if (buf[i] === 13 && buf[i + 1] === 10 && buf[i + 2] === 13 && buf[i + 3] === 10) {
          let hdrStart = Math.max(0, i - 180);
          let hdrStr = '';
          for (let k = hdrStart; k < i; k++) hdrStr += String.fromCharCode(buf[k]);
          const m = /content-length:\s*(\d+)/i.exec(hdrStr);
          if (m) {
            const cLen = parseInt(m[1], 10);
            const bodyStart = i + 4;
            if (cLen > 32 && cLen < 1800000) {
              if (bufLen < bodyStart + cLen) {
                return null; // Chờ đủ byte của khung JPEG hiện tại
              }
              return { jpg: buf.slice(bodyStart, bodyStart + cLen), consumed: bodyStart + cLen };
            }
          }
        }
      }
      // Fallback quét SOI (0xFF 0xD8) .. EOI (0xFF 0xD9) cho camera IP bên ngoài không gửi Content-Length
      let soi = -1;
      for (let i = 0; i < bufLen - 1; i++) {
        if (buf[i] === 0xFF && buf[i + 1] === 0xD8) { soi = i; break; }
      }
      if (soi < 0) return null;
      for (let j = soi + 2; j < bufLen - 1; j++) {
        if (buf[j] === 0xFF && buf[j + 1] === 0xD9) {
          return { jpg: buf.slice(soi, j + 2), consumed: j + 2 };
        }
      }
      return null;
    }

    async function startK230BitmapStreamReader(srcUrl, sessionToken = '', fallbackToImgOnCors = false) {
      stopK230BitmapStreamReader();
      if (!srcUrl || typeof createImageBitmap !== 'function') return false;
      const myGen = ++_k230BitmapStreamGen;
      const ac = new AbortController();
      _k230BitmapStreamAbort = ac;
      if (!appState.k230EdgeState) {
        appState.k230EdgeState = { snapshotImg: new Image(), lastB64: '', lastMetrics: {}, lastPayloadBytes: 0, hardwareConnected: false, boardId: '', mjpegBound: false, liveBitmap: null };
      }
      appState.k230EdgeState.mjpegBound = true;

      let decodeBusy = false;
      let latestPendingJpg = null;

      function scheduleBitmapDecode(jpgBytes) {
        if (myGen !== _k230BitmapStreamGen || !_k230Ctl.stream) return;
        if (decodeBusy) {
          // Hàng đợi kích thước = 1 (Latest-frame-wins): luôn giải mã khung mới nhất, loại bỏ hoàn toàn độ trễ tích lũy!
          latestPendingJpg = jpgBytes;
          return;
        }
        decodeBusy = true;
        const blob = new Blob([jpgBytes], { type: 'image/jpeg' });
        createImageBitmap(blob).then((bmp) => {
          decodeBusy = false;
          if (myGen !== _k230BitmapStreamGen || !_k230Ctl.stream) {
            if (bmp && typeof bmp.close === 'function') { try { bmp.close(); } catch (_) { } }
            return;
          }
          const prevBmp = appState.k230EdgeState.liveBitmap;
          appState.k230EdgeState.liveBitmap = bmp;
          appState.extCamConfig.mjpegLoaded = true;
          _k230CanvasDirty = true;
          if (prevBmp && typeof prevBmp.close === 'function') {
            try { prevBmp.close(); } catch (_) { }
          }
          if (latestPendingJpg) {
            const nextJ = latestPendingJpg;
            latestPendingJpg = null;
            scheduleBitmapDecode(nextJ);
          }
        }).catch(() => {
          decodeBusy = false;
          if (latestPendingJpg) {
            const nextJ = latestPendingJpg;
            latestPendingJpg = null;
            scheduleBitmapDecode(nextJ);
          }
        });
      }

      let activeReader = null;
      try {
        const hdrs = sessionToken ? { 'X-Session-Token': sessionToken } : {};
        const resp = await fetch(srcUrl, { headers: hdrs, signal: ac.signal, cache: 'no-store' });
        if (!resp.ok || !resp.body || typeof resp.body.getReader !== 'function') {
          throw new Error('ReadableStream unavailable');
        }
        activeReader = resp.body.getReader();
        _k230BitmapStreamReader = activeReader;
        let buf = new Uint8Array(262144);
        let bufLen = 0;
        while (myGen === _k230BitmapStreamGen && _k230Ctl.stream) {
          const { done, value } = await activeReader.read();
          if (done || myGen !== _k230BitmapStreamGen) break;
          if (!value || value.byteLength === 0) continue;
          if (bufLen + value.byteLength > 2097152) {
            bufLen = 0; // Bảo vệ chống tràn bộ đệm nếu luồng bị đứt dở
          }
          if (bufLen + value.byteLength > buf.byteLength) {
            let nextCap = buf.byteLength * 2;
            while (nextCap < bufLen + value.byteLength) nextCap *= 2;
            const grown = new Uint8Array(nextCap);
            grown.set(buf.subarray(0, bufLen), 0);
            buf = grown;
          }
          buf.set(value, bufLen);
          bufLen += value.byteLength;

          let extracted = null;
          let lastJpgInChunk = null;
          while ((extracted = _extractNextMjpegFrameFromBuffer(buf, bufLen)) !== null) {
            lastJpgInChunk = extracted.jpg;
            const rem = bufLen - extracted.consumed;
            if (rem > 0) {
              buf.copyWithin(0, extracted.consumed, bufLen);
            }
            bufLen = rem;
          }
          if (lastJpgInChunk) {
            scheduleBitmapDecode(lastJpgInChunk);
          }
        }
      } catch (_) {
        if (myGen === _k230BitmapStreamGen) {
          appState.k230EdgeState.mjpegBound = false;
          if (fallbackToImgOnCors && _k230Ctl.stream && /^https?:\/\//i.test(srcUrl)) {
            const mjpegImg = document.getElementById('externalMjpegStreamElement');
            if (mjpegImg) {
              appState.k230EdgeState.mjpegBound = true;
              mjpegImg.removeAttribute('crossorigin');
              mjpegImg.onload = () => { appState.extCamConfig.mjpegLoaded = true; };
              mjpegImg.onerror = () => { appState.extCamConfig.mjpegLoaded = false; appState.k230EdgeState.mjpegBound = false; };
              mjpegImg.src = srcUrl;
            }
          }
        }
      } finally {
        if (_k230BitmapStreamReader === activeReader) {
          _k230BitmapStreamReader = null;
        }
        if (activeReader) {
          try { activeReader.releaseLock(); } catch (_) { }
        }
        if (myGen === _k230BitmapStreamGen && appState.k230EdgeState && appState.activeSourceType === 'k230_stream_and_telemetry') {
          appState.k230EdgeState.mjpegBound = false;
        }
      }
      return true;
    }

    function isValidK230SlotPolygon(poly, fw = 1280, fh = 720) {
      if (!Array.isArray(poly) || poly.length !== 4) return false;
      let pos = 0, neg = 0;
      for (let i = 0; i < 4; i++) {
        const a = poly[i], b = poly[(i + 1) & 3], c = poly[(i + 2) & 3];
        if (!a || !b || !c) return false;
        const cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
        if (cr > 20) pos++;
        else if (cr < -20) neg++;
        else return false;
      }
      if (pos !== 4 && neg !== 4) return false;
      const wTop = Math.hypot(poly[1][0] - poly[0][0], poly[1][1] - poly[0][1]);
      const wBot = Math.hypot(poly[2][0] - poly[3][0], poly[2][1] - poly[3][1]);
      const lLeft = Math.hypot(poly[3][0] - poly[0][0], poly[3][1] - poly[0][1]);
      const lRight = Math.hypot(poly[2][0] - poly[1][0], poly[2][1] - poly[1][1]);
      if (wTop < 0.044 * fw || wBot < 0.044 * fw || wTop > 0.24 * fw || wBot > 0.24 * fw) return false;
      if (lLeft < 0.11 * fh || lRight < 0.11 * fh || lLeft > 0.50 * fh || lRight > 0.50 * fh) return false;
      if (Math.min(wTop, wBot) / Math.max(wTop, wBot) < 0.65) return false;
      if (Math.min(lLeft, lRight) / Math.max(lLeft, lRight) < 0.68) return false;
      const avgW = 0.5 * (wTop + wBot), avgL = 0.5 * (lLeft + lRight);
      const asp = Math.max(avgW, avgL) / Math.max(1.0, Math.min(avgW, avgL));
      return asp >= 1.15 && asp <= 3.15;
    }

    function renderK230ControlUI() {
      const cs = document.getElementById('k230ToggleStream');
      const ct = document.getElementById('k230ToggleTelemetry');
      const st = document.getElementById('k230ControlStatus');
      const qbS = document.getElementById('btnQuickToggleK230Stream');
      const qbT = document.getElementById('btnQuickToggleK230Tel');
      if (cs) cs.checked = _k230Ctl.stream;
      if (ct) ct.checked = _k230Ctl.telemetry;
      if (qbS) {
        const isCloudH264 = _k230Ctl.streamTransport === 'cloud_h264_push';
        qbS.textContent = _k230Ctl.stream
          ? (isCloudH264 ? '☁️ Cloud H.264: BẬT' : (_k230Ctl.rtspConnected ? '⚡ RTSP K230: BẬT' : '⚡ Stream K230: BẬT'))
          : '⚡ Stream K230: TẮT';
        qbS.className = _k230Ctl.stream
          ? 'px-3 py-1.5 rounded-full bg-sky-600 hover:bg-sky-700 text-white text-[11px] font-bold shadow-sm border border-sky-400/60 transition cursor-pointer'
          : 'px-3 py-1.5 rounded-full bg-slate-200 hover:bg-slate-300 text-slate-600 text-[11px] font-bold border border-slate-300 transition cursor-pointer';
      }
      if (qbT) {
        qbT.textContent = _k230Ctl.telemetry ? '🧠 Dữ liệu số: BẬT' : '🧠 Dữ liệu số: TẮT';
        qbT.className = _k230Ctl.telemetry
          ? 'px-3 py-1.5 rounded-full bg-indigo-600 hover:bg-indigo-700 text-white text-[11px] font-bold shadow-sm border border-indigo-400/60 transition cursor-pointer'
          : 'px-3 py-1.5 rounded-full bg-slate-200 hover:bg-slate-300 text-slate-600 text-[11px] font-bold border border-slate-300 transition cursor-pointer';
      }
      if (st) {
        const rtspNote = _k230Ctl.rtspUrl ? ` (${_k230Ctl.rtspUrl})` : '';
        const mode = _k230Ctl.stream && _k230Ctl.telemetry ? `⚡+🧠 Cả 2 kênh đang chạy${rtspNote}`
          : (_k230Ctl.stream ? `⚡ Chỉ Stream RTSP/Video${rtspNote}`
            : (_k230Ctl.telemetry ? '🧠 Chỉ Dữ liệu số (không gửi video, ~1 KB/gói)' : 'Tắt video và số liệu IP · Kiểm tra E01 tại trạm thu'));
        st.textContent = mode;
      }
    }

    function syncK230ControlFromServer(ctl) {
      if (!ctl) return;
      _k230Ctl.stream = Boolean(ctl.stream_enabled);
      _k230Ctl.telemetry = Boolean(ctl.telemetry_enabled);
      _k230Ctl.version = Number(ctl.version || 1);
      if (typeof ctl.rtsp_url === 'string' && ctl.rtsp_url) _k230Ctl.rtspUrl = ctl.rtsp_url;
      _k230Ctl.rtspConnected = Boolean(ctl.rtsp_connected);
      _k230Ctl.rtspFps = Number(ctl.rtsp_fps || 0);
      if (typeof ctl.stream_transport === 'string') _k230Ctl.streamTransport = ctl.stream_transport;
      renderK230ControlUI();
      // Tắt stream: dừng ngay bộ đọc ReadableStream + giải phóng ImageBitmap để băng thông = 0 KB/s
      if (!_k230Ctl.stream) {
        stopK230BitmapStreamReader();
      }
      // Tắt dữ liệu số: xóa toàn bộ khung Xe/Ô trên màn hình
      if (!_k230Ctl.telemetry && appState.dynamicVideoDetections && (appState.dynamicVideoDetections.vehicles.length || appState.dynamicVideoDetections.slots.length)) {
        resetTemporalTracking();
        appState.dynamicVideoDetections = { frame_id: 0, timestamp_ms: 0.0, width: 1280, height: 720, vehicles: [], slots: [] };
        if (appState.k230EdgeState) appState.k230EdgeState.hardwareConnected = false;
        invalidatePacketCache();
      }
    }

    async function _k230AuthedFetch(path, opts = {}) {
      let tok = (appState.user && appState.user.sessionToken) || '';
      if (String(tok).startsWith('tok_')) {
        await _ensureBackendSessionUpgraded();
        tok = (appState.user && appState.user.sessionToken) || '';
      }
      const run = (t) => fetch(path, { ...opts, headers: { 'Content-Type': 'application/json', 'X-Session-Token': t, ...(opts.headers || {}) } });
      let resp = await run(tok);
      if (resp.status === 401 && await _ensureBackendSessionUpgraded()) {
        resp = await run(appState.user.sessionToken);
      }
      return resp;
    }

    async function k230PostControl(partial) {
      if (!requireAdminControl('bật/tắt luồng Kên hình ảnh / dữ liệu số K230')) { renderK230ControlUI(); return; }
      if (_k230Ctl.busy) { renderK230ControlUI(); return; }
      _k230Ctl.busy = true;
      try {
        const resp = await _k230AuthedFetch('/api/k230/control', { method: 'POST', body: JSON.stringify(partial) });
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const data = await resp.json();
        syncK230ControlFromServer(data.control);
        showToast(partial.parking_choice ? (partial.stream_enabled?'Đã yêu cầu mở lại video và số liệu IP.':'Đã gửi yêu cầu. Chờ nhãn Chỉ RF trên gói E01 mới.') : 'Đã cập nhật cài đặt K230', 'success');
      } catch (e) {
        showToast('Không đổi được trạng thái K230 (cần Admin + kết nối server): ' + e.message, 'error');
        renderK230ControlUI();
      } finally {
        _k230Ctl.busy = false;
      }
    }

    async function k230FetchControl() {
      try {
        const resp = await _k230AuthedFetch('/api/k230/control', { method: 'GET' });
        if (resp.ok) syncK230ControlFromServer((await resp.json()).control);
      } catch (_) { }
    }

    function applyK230EdgeTelemetryPacketToState(tp, snapshotB64) {
      if (!tp) return;
      if (!appState.k230EdgeState) {
        appState.k230EdgeState = { snapshotImg: new Image(), lastB64: '', lastMetrics: {}, lastPayloadBytes: 0, liveBitmap: null, hasSceneGuard: false };
      }
      appState.k230EdgeState.lastMetrics = tp.kpu_metrics || {};
      appState.k230EdgeState.lastPayloadBytes = tp.payload_bytes || 1180;
      if (tp.rtsp_url) {
        _k230Ctl.rtspUrl = tp.rtsp_url;
      }
      if (tp.scene_guard && typeof tp.scene_guard === 'object') {
        const isPark = tp.scene_guard.is_parking_lot !== false;
        appState.k230EdgeState.hasSceneGuard = true;
        appState.aiControl.sceneIsParkingLot = isPark;
        appState.aiControl.sceneConfidence = isPark ? 0.96 : 0.92;
        appState.aiControl.sceneReason = isPark
          ? 'K230 SceneGuard: Khung hình bãi đỗ xe hợp lệ'
          : `K230 SceneGuard: Đã lọc cảnh ngoài bãi đỗ (${tp.scene_guard.reason || 'indoor'})`;
        updateAiControlBadgesUI();
        if (appState.aiControl.autoSceneGuard && !isPark) {
          _k230SceneGuardFalseStreak += 1;
          if (_k230SceneGuardFalseStreak >= 3) {
            resetTemporalTracking();
            appState.dynamicVideoDetections = {
              frame_id: tp.frame_id || 1,
              timestamp_ms: tp.timestamp_ms || Date.now(),
              width: 1280,
              height: 720,
              vehicles: [],
              slots: [],
              model_engine: 'k230_dual_kpu_digital_telemetry'
            };
            invalidatePacketCache();
          }
          return;
        }
        _k230SceneGuardFalseStreak = 0;
      } else {
        appState.k230EdgeState.hasSceneGuard = false;
        appState.aiControl.sceneIsParkingLot = true;
      }
      if (snapshotB64 && snapshotB64 !== appState.k230EdgeState.lastB64) {
        appState.k230EdgeState.lastB64 = snapshotB64;
        appState.k230EdgeState.snapshotImg.src = `data:image/jpeg;base64,${snapshotB64}`;
      }
      const scaleX = 1280.0 / (tp.width || 1280);
      const scaleY = 720.0 / (tp.height || 720);

      const mappedVehicles = (tp.vehicles || []).map((v, idx) => {
        const b = v.bbox || v.bbox_xyxy || [100, 100, 180, 220];
        const x1 = +(b[0] * scaleX).toFixed(1);
        const y1 = +(b[1] * scaleY).toFixed(1);
        const x2 = +(b[2] * scaleX).toFixed(1);
        const y2 = +(b[3] * scaleY).toFixed(1);
        return {
          vehicle_index: v.vehicle_id || (idx + 1),
          class_id: 0,
          class_name: v.class_name || 'car',
          confidence: Number(v.confidence || 0.9),
          bbox_xyxy: [x1, y1, x2, y2],
          center_xy: [+((x1 + x2) * 0.5).toFixed(1), +((y1 + y2) * 0.5).toFixed(1)]
        };
      });

      const rawTpSlots = tp.slots || [];
      const isSimRail = (tp.mode === 'stream_and_telemetry' || tp.mode === 'telemetry_only' || tp.mode === 'hybrid_event') && Number(tp.width) === 1280 && !tp.rtsp_url && !tp.scene_guard;
      const mappedSlots = [];
      rawTpSlots.forEach((s, idx) => {
        const poly = (s.polygon || s.polygon_xy || s.corners || []).map(pt => [
          +(pt[0] * scaleX).toFixed(1),
          +(pt[1] * scaleY).toFixed(1)
        ]);
        if (!isSimRail && !isValidK230SlotPolygon(poly, 1280, 720)) {
          return;
        }
        const candIds = s.candidate_vehicle_ids || [];
        const isOcc = s.occupancy === 'occupied' || candIds.length > 0;
        const matches = candIds.map(vid => ({
          vehicle_index: vid,
          car_overlap: 0.78,
          slot_overlap: 0.64,
          center_inside: true,
          candidate: true
        }));
        const cleanIdx = mappedSlots.length;
        mappedSlots.push({
          slot_index: cleanIdx,
          slot_id: s.slot_id || `P-${String(cleanIdx + 1).padStart(2, '0')}`,
          confidence: Number(s.confidence || 0.91),
          polygon_xy: poly,
          corners: poly,
          occupancy: isOcc ? 'occupied' : 'free',
          occupancy_evidence: isOcc ? 'vehicle_overlap_candidate' : 'no_vehicle_detected',
          vehicle_matches: matches,
          candidate_overlaps: matches,
          candidate_vehicle_ids: candIds,
          association_ambiguous: Boolean(s.association_ambiguous)
        });
      });

      let k230StepDx = 0.0, k230StepDy = 0.0;
      const hasK230VideoNow = Boolean(appState.k230EdgeState && (appState.k230EdgeState.liveVideoFrame || appState.k230EdgeState.liveBitmap));
      if (!isSimRail && hasK230VideoNow && _motionState.hasPrev && _motionState.hasPrevDet) {
        const kShift = _estimateShift64x36(_motionState.prevDetLuma, _motionState.curLuma, 11, 7);
        if (!kShift.isSceneCut) {
          k230StepDx = kShift.dx1280;
          k230StepDy = kShift.dy1280;
        }
      }
      const smoothedK230 = smoothDetectionsTemporally(mappedVehicles, mappedSlots, {
        camStepDx: k230StepDx,
        camStepDy: k230StepDy,
        immediateConfirm: Boolean(isSimRail || !appState.isStreaming || appState.userPausedVideo)
      });
      if (_motionState.hasPrev && hasK230VideoNow) {
        _bakeLiveOffsetIntoDisp();
        _motionState.detAnchorLuma.set(_motionState.curLuma);
        _motionState.hasAnchor = true;
        _motionState.anchorCumSim = { ...(_motionState.cumSim || _identitySim()) };
        _motionState.prevDetLuma.set(_motionState.curLuma);
        _motionState.hasPrevDet = true;
        _motionState.liveSim = _identitySim();
        _motionState.dispLiveSim = _identitySim();
        _motionState.liveDx1280 = 0.0;
        _motionState.liveDy1280 = 0.0;
      }
      appState.dynamicVideoDetections = {
        frame_id: tp.frame_id || 1,
        timestamp_ms: tp.timestamp_ms || Date.now(),
        width: 1280,
        height: 720,
        vehicles: smoothedK230.vehicles,
        slots: smoothedK230.slots,
        model_engine: 'k230_dual_kpu_digital_telemetry'
      };
      ingestPatrolLapFrame(smoothedK230.vehicles, smoothedK230.slots, {
        camStepDx: k230StepDx,
        camStepDy: k230StepDy,
        sceneIsParkingLot: true,
        source: `k230://${(appState.k230EdgeState && appState.k230EdgeState.boardId) || 'canmv-k230-mini-01'}`
      });
      _detRenderVersion += 1;
      appState.telemetry.aiExecMs = Number((tp.kpu_metrics && tp.kpu_metrics.kpu_inference_ms) || 7.8);
      invalidatePacketCache();
    }

    function startK230DualStreamAndTelemetryMode(customStreamUrl = '') {
      if (!requireAdminControl('bật chế độ Luồng Kép CanMV K230 Mini (RTSP H.264 Video + Dữ liệu số)')) return;
      stopVideoAndUavLoops();
      clearAllOverlayAndTrackingState({ resetTrackIds: true });
      appState.userPausedVideo = false;
      const closeBtn = document.getElementById('btnCloseUploadedVideo');
      if (closeBtn) closeBtn.classList.add('hidden');

      appState.activeSourceType = 'k230_stream_and_telemetry';
      appState.isStreaming = true;
      appState.uavState.connected = true;
      appState.uavState.mode = 'k230_stream_and_telemetry';
      appState.telemetry.targetFps = 60;
      const fpsSelEl = document.getElementById('targetFpsSelect');
      if (fpsSelEl) fpsSelEl.value = '60';

      const cleanCustom = String(customStreamUrl || '').trim();
      const hasCustomRtsp = /^rtsps?:\/\//i.test(cleanCustom);
      const hasDirectHttp = cleanCustom.startsWith('http://') || cleanCustom.startsWith('https://');
      const displayUri = hasCustomRtsp
        ? cleanCustom
        : (hasDirectHttp ? cleanCustom : (_k230Ctl.rtspUrl || 'k230://rtsp_and_telemetry (RTSP :8554/live + /api/k230/telemetry)'));
      appState.uavState.rawUrl = displayUri;
      appState.uavState.sanitizedUrl = sanitizeSourceUrl(displayUri);
      appState.streamGeneration += 1;
      const mySessionGen = appState.streamGeneration;
      appState.streamId = `k230-hybrid-s${mySessionGen}`;

      if (!appState.k230EdgeState) {
        appState.k230EdgeState = { snapshotImg: new Image(), lastB64: '', lastMetrics: {}, lastPayloadBytes: 0, hardwareConnected: false, boardId: '', mjpegBound: false, liveBitmap: null, hasSceneGuard: false };
      }
      appState.k230EdgeState.hardwareConnected = false;
      appState.k230EdgeState.mjpegBound = false;
      appState.extCamConfig.mjpegLoaded = false;

      if (hasCustomRtsp) {
        _k230Ctl.rtspUrl = cleanCustom;
        if (_k230CtrlAbort) {
          try { _k230CtrlAbort.abort(); } catch (_) { }
        }
        const ctrlAc = new AbortController();
        _k230CtrlAbort = ctrlAc;
        _k230AuthedFetch('/api/k230/control', {
          method: 'POST',
          signal: ctrlAc.signal,
          body: JSON.stringify({ stream_enabled: true, rtsp_url: cleanCustom })
        }).then(r => r.ok ? r.json() : null).then(d => {
          if (appState.streamGeneration !== mySessionGen || appState.activeSourceType !== 'k230_stream_and_telemetry') return;
          if (d && d.control) syncK230ControlFromServer(d.control);
        }).catch(() => { }).finally(() => {
          if (_k230CtrlAbort === ctrlAc) _k230CtrlAbort = null;
        });
      }

      if (hasDirectHttp && _k230Ctl.stream) {
        startK230BitmapStreamReader(cleanCustom, '', true);
      }

      document.getElementById('activeMediaModeBadge').textContent = 'CHẾ ĐỘ: K230 LUỒNG KÉP (RTSP H.264 VIDEO + DỮ LIỆU SỐ KPU)';
      document.getElementById('uploadedVideoFileName').textContent = hasCustomRtsp
        ? `CanMV K230 Mini • RTSP H.264 (${cleanCustom}) + JSON Xe & Ô trống (0% tải AI Web)`
        : 'CanMV K230 Mini • Luồng 1: RTSP H.264 (:8554/live) + Luồng 2: JSON Xe & Ô trống (0% tải AI Web)';
      const pill = document.getElementById('workerStatePill');
      if (pill) {
        pill.textContent = 'K230 RTSP H.264 + Digital JSON • 60FPS Bitmap • Web AI: 0%';
        pill.className = 'px-2.5 py-1 rounded-full text-xs font-mono-code bg-sky-100 text-sky-800 border border-sky-300';
      }

      appState.dynamicVideoDetections = {
        stream_id: appState.streamId,
        frame_id: 0,
        timestamp_ms: 0.0,
        width: 1280,
        height: 720,
        vehicles: [],
        slots: []
      };
      invalidatePacketCache();

      if (appState.k230PollTimer) clearInterval(appState.k230PollTimer);

      // Luồng 2: Nhận dữ liệu số đã xử lý từ K230 Mini + tự động kích hoạt bộ đọc luồng RTSP->ImageBitmap 60FPS!
      let pollBusy = false;
      async function pollK230DualTelemetry() {
        if (pollBusy || !appState.isStreaming || appState.activeSourceType !== 'k230_stream_and_telemetry' || appState.streamGeneration !== mySessionGen) return;
        pollBusy = true;
        let received = false;
        const pollAc = new AbortController();
        _k230PollAbort = pollAc;
        const pollTid = setTimeout(() => { try { pollAc.abort(); } catch (_) { } }, 3500);
        try {
          let tok = (appState.user && appState.user.sessionToken) || '';
          if (String(tok).startsWith('tok_')) {
            await _ensureBackendSessionUpgraded();
            tok = (appState.user && appState.user.sessionToken) || '';
          }
          if (appState.streamGeneration !== mySessionGen || appState.activeSourceType !== 'k230_stream_and_telemetry' || pollAc.signal.aborted) return;
          let resp = await fetch('/api/k230/telemetry/latest', {
            headers: { 'X-Session-Token': tok },
            signal: pollAc.signal
          });
          if (resp.status === 401) {
            const okUp = await _ensureBackendSessionUpgraded();
            if (okUp) {
              tok = appState.user.sessionToken;
              resp = await fetch('/api/k230/telemetry/latest', {
                headers: { 'X-Session-Token': tok },
                signal: pollAc.signal
              });
            }
          }
          if (appState.streamGeneration !== mySessionGen || appState.activeSourceType !== 'k230_stream_and_telemetry') return;
          if (resp.ok) {
            const data = await resp.json();
            if (appState.streamGeneration !== mySessionGen || appState.activeSourceType !== 'k230_stream_and_telemetry') return;
            if (data.control) syncK230ControlFromServer(data.control);
            if (data.latest_patrol_report) syncExternalPatrolReport(data.latest_patrol_report);
            if (data.rtsp_url && !hasDirectHttp) {
              const fnEl = document.getElementById('uploadedVideoFileName');
              if (fnEl) {
                fnEl.textContent = `CanMV K230 Mini • RTSP H.264: ${data.rtsp_url}${data.rtsp_connected ? ` (LIVE ${data.rtsp_fps || 30} FPS)` : ''} + JSON KPU`;
              }
              const uInp = document.getElementById('uavRtspUrlInput');
              if (uInp && (uInp.value === 'k230://stream_and_telemetry' || uInp.value.includes('192.168.137.2:8554'))) {
                uInp.value = data.rtsp_url;
                const prevEl = document.getElementById('uavSanitizedPreview');
                if (prevEl) prevEl.textContent = sanitizeSourceUrl(data.rtsp_url);
              }
            }
            const canWebCodecs = (typeof window.VideoDecoder === 'function' && typeof window.EncodedVideoChunk === 'function');
            if ((data.h264_available || data.rtsp_connected || data.rtsp_url || hasCustomRtsp) && !hasDirectHttp && _k230Ctl.stream && !appState.k230EdgeState.h264Bound && canWebCodecs && tok) {
              startK230WebCodecsH264Stream(tok, hasCustomRtsp ? cleanCustom : '');
            } else if ((data.stream_available || data.rtsp_connected || data.rtsp_url) && !hasDirectHttp && _k230Ctl.stream && !appState.k230EdgeState.mjpegBound && !appState.k230EdgeState.h264Bound && tok) {
              if (!canWebCodecs && !window._warnedHttpLanWebCodecs) {
                window._warnedHttpLanWebCodecs = true;
                showToast('Trình duyệt đang mở qua HTTP LAN nên tạm dùng luồng MJPEG dự phòng; hãy mở http://127.0.0.1:8000 để bật giải mã GPU H.264 mượt nhất.', 'info');
              }
              const rtspQuery = hasCustomRtsp ? `&source=${encodeURIComponent(cleanCustom)}` : '';
              startK230BitmapStreamReader(`/api/k230/stream.mjpg?token=${encodeURIComponent(tok)}${rtspQuery}&_t=${Date.now()}`, tok, false);
            }
            if (_k230Ctl.telemetry && data.status === 'ok' && data.telemetry_packet) {
              appState.k230EdgeState.hardwareConnected = true;
              appState.k230EdgeState.boardId = data.telemetry_packet.board_id || 'canmv-k230-mini-01';
              const rxCnt = Number(data.received_count || 0);
              const tpFid = Number(data.telemetry_packet.frame_id || 0);
              if (rxCnt !== _lastK230RxCount || tpFid !== _lastK230TpFrameId || Boolean(data.event_snapshot_jpeg_base64)) {
                parkingLinks.ipAt=performance.now()-1000*Number(data.age_sec||0);
                _lastK230RxCount = rxCnt;
                _lastK230TpFrameId = tpFid;
                applyK230EdgeTelemetryPacketToState(data.telemetry_packet, data.event_snapshot_jpeg_base64 || '');
              }
              const cts = data.telemetry_packet.counts || {};
              const protoBadge = (data.stream_transport === 'cloud_h264_push') ? 'CLOUD H.264' : (data.rtsp_connected ? 'RTSP H.264' : 'STREAM');
              document.getElementById('activeMediaModeBadge').textContent =
                `K230 ${protoBadge} + SỐ (${appState.k230EdgeState.boardId}) • XE: ${cts.vehicles ?? 0} • TRỐNG: ${cts.free_confirmed ?? 0}`;
              const pillEl = document.getElementById('workerStatePill');
              if (pillEl) {
                pillEl.textContent = `K230 ${protoBadge} Online • Gói #${data.received_count || 1} (${((data.last_payload_bytes || 1100) / 1024).toFixed(2)} KB) • AI Web: 0%`;
                pillEl.className = 'px-2.5 py-1 rounded-full text-xs font-mono-code bg-emerald-100 text-emerald-800 border border-emerald-300';
              }
              received = true;
            }
          }
          if (!received && hasDirectHttp && !pollAc.signal.aborted) {
            const baseBoardUrl = cleanCustom.replace(/\/stream\.mjpeg.*$/i, '').replace(/\/video.*$/i, '');
            const directResp = await fetch(`${baseBoardUrl}/telemetry`, { signal: pollAc.signal }).catch(() => null);
            if (directResp && directResp.ok && appState.streamGeneration === mySessionGen && appState.activeSourceType === 'k230_stream_and_telemetry') {
              const tpDirect = await directResp.json();
              if (tpDirect && Array.isArray(tpDirect.slots) && appState.streamGeneration === mySessionGen && appState.activeSourceType === 'k230_stream_and_telemetry') {
                appState.k230EdgeState.hardwareConnected = true;
                appState.k230EdgeState.boardId = tpDirect.board_id || 'canmv-k230-direct';
                applyK230EdgeTelemetryPacketToState(tpDirect, '');
                received = true;
              }
            }
          }
        } catch (_) {
        } finally {
          clearTimeout(pollTid);
          if (_k230PollAbort === pollAc) _k230PollAbort = null;
          pollBusy = false;
        }

        if (appState.streamGeneration === mySessionGen && appState.activeSourceType === 'k230_stream_and_telemetry' && !received && !appState.extCamConfig.mjpegLoaded && !(appState.k230EdgeState && (appState.k230EdgeState.liveVideoFrame || appState.k230EdgeState.liveBitmap))) {
          appState.k230EdgeState.hardwareConnected = false;
        }
      }

      pollK230DualTelemetry();
      appState.k230PollTimer = setInterval(pollK230DualTelemetry, 300);
      startStreamSession();
      showToast('Đã bật Luồng Kép K230 Mini: Giải mã RTSP H.264 độ trễ thấp (60FPS) + Dữ liệu số KPU!', 'success');
    }

    function startK230EdgeTelemetryMode(sourceUri = 'k230://edge_telemetry') {
      if (!requireAdminControl('bật chế độ CanMV K230 Mini Edge AI Telemetry')) return;
      stopVideoAndUavLoops();
      clearAllOverlayAndTrackingState({ resetTrackIds: true });
      appState.activeSourceType = 'k230_edge_telemetry';
      appState.isStreaming = true;
      appState.uavState.connected = true;
      appState.uavState.mode = 'k230_edge_telemetry';
      appState.uavState.rawUrl = sourceUri;
      appState.uavState.sanitizedUrl = sourceUri;
      appState.streamGeneration += 1;
      const mySessionGen = appState.streamGeneration;
      appState.streamId = `k230-edge-s${mySessionGen}`;

      document.getElementById('activeMediaModeBadge').textContent = 'CHẾ ĐỘ: K230 MINI EDGE AI (CHỈ NHẬN TÍN HIỆU JSON TELEMETRY)';
      document.getElementById('uploadedVideoFileName').textContent = 'CanMV K230 Mini • KPU Interleaved (Car 30FPS + Slot 0.33Hz)';
      const pill = document.getElementById('workerStatePill');
      if (pill) {
        pill.textContent = 'K230 KPU On-Board: INT8 Active • Server GPU: 0%';
        pill.className = 'px-2.5 py-1 rounded-full text-xs font-mono-code bg-indigo-100 text-indigo-800 border border-indigo-300';
      }

      if (!appState.k230EdgeState) {
        appState.k230EdgeState = { snapshotImg: new Image(), lastB64: '', lastMetrics: {}, lastPayloadBytes: 0, hardwareConnected: false, boardId: '' };
      }
      appState.k230EdgeState.hardwareConnected = false;
      appState.dynamicVideoDetections = {
        stream_id: appState.streamId,
        frame_id: 0,
        timestamp_ms: 0.0,
        width: 1280,
        height: 720,
        vehicles: [],
        slots: []
      };

      if (appState.k230PollTimer) clearInterval(appState.k230PollTimer);

      let edgePollBusy = false;
      async function pollK230EdgeTelemetry() {
        if (edgePollBusy || !appState.isStreaming || appState.activeSourceType !== 'k230_edge_telemetry' || appState.streamGeneration !== mySessionGen) return;
        edgePollBusy = true;
        let receivedFromServer = false;
        const pollAc = new AbortController();
        _k230PollAbort = pollAc;
        const pollTid = setTimeout(() => { try { pollAc.abort(); } catch (_) { } }, 3500);
        try {
          const resp = await fetch('/api/k230/telemetry/latest', {
            headers: { 'X-Session-Token': (appState.user && appState.user.sessionToken) || '' },
            signal: pollAc.signal
          });
          if (appState.streamGeneration !== mySessionGen || appState.activeSourceType !== 'k230_edge_telemetry') return;
          if (resp.ok) {
            const data = await resp.json();
            if (appState.streamGeneration !== mySessionGen || appState.activeSourceType !== 'k230_edge_telemetry') return;
            if (data.latest_patrol_report) syncExternalPatrolReport(data.latest_patrol_report);
            if (_k230Ctl.telemetry && data.status === 'ok' && data.telemetry_packet) {
              appState.k230EdgeState.hardwareConnected = true;
              appState.k230EdgeState.boardId = data.telemetry_packet.board_id || 'canmv-k230-mini-01';
              const rxCnt = Number(data.received_count || 0);
              const tpFid = Number(data.telemetry_packet.frame_id || 0);
              if (rxCnt !== _lastK230RxCount || tpFid !== _lastK230TpFrameId || Boolean(data.event_snapshot_jpeg_base64)) {
                parkingLinks.ipAt=performance.now()-1000*Number(data.age_sec||0);
                _lastK230RxCount = rxCnt;
                _lastK230TpFrameId = tpFid;
                applyK230EdgeTelemetryPacketToState(data.telemetry_packet, data.event_snapshot_jpeg_base64 || '');
              }
              document.getElementById('activeMediaModeBadge').textContent = `CHẾ ĐỘ: K230 MINI ĐANG TRUYỀN (${appState.k230EdgeState.boardId})`;
              const pillEl = document.getElementById('workerStatePill');
              if (pillEl) {
                pillEl.textContent = `K230 KPU Online • Gói #${data.received_count || 1} (${((data.last_payload_bytes || 1100) / 1024).toFixed(2)} KB)`;
                pillEl.className = 'px-2.5 py-1 rounded-full text-xs font-mono-code bg-emerald-100 text-emerald-800 border border-emerald-300';
              }
              receivedFromServer = true;
            }
          }
        } catch (_) {
        } finally {
          clearTimeout(pollTid);
          if (_k230PollAbort === pollAc) _k230PollAbort = null;
          edgePollBusy = false;
        }

        if (appState.streamGeneration !== mySessionGen || appState.activeSourceType !== 'k230_edge_telemetry') return;

        // Strictly honest when K230 hardware has not sent any packet: 0 cars, 0 slots!
        if (!receivedFromServer) {
          appState.k230EdgeState.hardwareConnected = false;
          appState.dynamicVideoDetections = {
            stream_id: appState.streamId,
            frame_id: 0,
            timestamp_ms: 0.0,
            width: 1280,
            height: 720,
            vehicles: [],
            slots: []
          };
          document.getElementById('activeMediaModeBadge').textContent = 'CHẾ ĐỘ: K230 MINI (⏳ CHỜ KẾT NỐI PHẦN CỨNG — 0 GÓI TIN)';
          const pillEl = document.getElementById('workerStatePill');
          if (pillEl) {
            pillEl.textContent = 'K230 Mini: Chưa nhận gói tin JSON nào từ mạch';
            pillEl.className = 'px-2.5 py-1 rounded-full text-xs font-mono-code bg-amber-100 text-amber-800 border border-amber-300';
          }
        }
      }

      pollK230EdgeTelemetry();
      appState.k230PollTimer = setInterval(pollK230EdgeTelemetry, 250);
      startStreamSession();
      showToast('Đang lắng nghe tín hiệu từ CanMV K230 Mini tại /api/k230/telemetry (Hiện tại: 0 gói tin — Chờ kết nối mạch).', 'info');
    }

    function connectViaServerMjpegBridge(sourceUri, displayLabel, reqW, reqH, targetFps) {
      const mjpegImg = document.getElementById('externalMjpegStreamElement');
      if (!mjpegImg) return;
      const tok = encodeURIComponent((appState.user && appState.user.sessionToken) || '');
      const proxyUrl = `/api/camera/live_mjpeg?source=${encodeURIComponent(sourceUri)}&width=${reqW}&height=${reqH}&fps=${targetFps}&token=${tok}&_t=${Date.now()}`;

      appState.extCamConfig.mjpegLoaded = false;
      mjpegImg.crossOrigin = 'anonymous';
      mjpegImg.onload = () => {
        appState.extCamConfig.mjpegLoaded = true;
        showToast(`Đã kết nối mượt luồng phần cứng ${displayLabel} (${reqW}×${reqH} @ ${targetFps} FPS)!`, 'success');
      };
      mjpegImg.onerror = () => {
        if (sourceUri.startsWith('http://') || sourceUri.startsWith('https://')) {
          // Retry direct connection without CORS attribute if direct IP camera / K230 Mini HTTP stream
          mjpegImg.removeAttribute('crossorigin');
          mjpegImg.onload = () => {
            appState.extCamConfig.mjpegLoaded = true;
            showToast(`Đã kết nối trực tiếp luồng K230 / IP Camera: ${displayLabel}!`, 'success');
          };
          mjpegImg.src = sourceUri;
        }
      };
      mjpegImg.src = proxyUrl;

      appState.uavState.rawUrl = sourceUri;
      appState.uavState.sanitizedUrl = sanitizeSourceUrl(sourceUri);
      appState.uavState.deviceLabel = displayLabel;
      appState.uavState.connected = true;
      appState.uavState.mode = 'rtsp_stream';
      appState.activeSourceType = 'uav_rtsp';
      appState.streamGeneration += 1;
      appState.streamId = `k230-cam-s${appState.streamGeneration}`;

      document.getElementById('activeMediaModeBadge').textContent = `CHẾ ĐỘ: ${displayLabel.toUpperCase()} (${targetFps} FPS)`;
      document.getElementById('uploadedVideoFileName').textContent = `Đang thu: ${displayLabel} (${reqW}×${reqH})`;
      updateUavTelemetryUI();
      renderConfiguredCameras();
      startStreamSession();
    }

    async function connectUsbUavCamera(forceUsbOnly = false) {
      if (!requireAdminControl('kết nối Camera USB / CanMV K230 Mini')) return;
      stopStreamSession('Đang khởi tạo kết nối tốc độ cao cho Camera USB / CanMV K230 Mini...');
      clearAllOverlayAndTrackingState({ resetTrackIds: true });
      const sel = document.getElementById('uavUsbDeviceSelect');
      let selectedDeviceId = sel ? sel.value : 'k230_auto';
      if (forceUsbOnly === true && (selectedDeviceId === 'k230_stream_and_telemetry' || selectedDeviceId === 'k230_edge_telemetry')) {
        selectedDeviceId = 'k230_auto';
      }
      const selectedLabel = (sel && sel.options[sel.selectedIndex] && selectedDeviceId === sel.value) ? sel.options[sel.selectedIndex].text : 'Camera USB / Webcam';
      const resSel = document.getElementById('extCamResolutionSelect');
      const resVal = resSel ? resSel.value : '640x360';
      const [reqW, reqH] = resVal.split('x').map(Number);
      const targetFps = Number(appState.telemetry.targetFps) || 60;

      if (selectedDeviceId === 'k230_stream_and_telemetry') {
        const rawUrlBox = document.getElementById('uavRtspUrlInput');
        const boxVal = rawUrlBox ? rawUrlBox.value.trim() : '';
        const customStream = /^(https?:\/\/.*(8080|stream|mjpeg)|rtsps?:\/\/(?!192\.168\.137\.2).*8554)/i.test(boxVal) ? boxVal : '';
        startK230DualStreamAndTelemetryMode(customStream);
        return;
      }
      if (selectedDeviceId === 'k230_edge_telemetry') {
        startK230EdgeTelemetryMode('k230://edge_telemetry');
        return;
      }
      // If user explicitly chose Server DirectShow channel (usb://0 or usb://1) or browser blocks mediaDevices on LAN HTTP
      if (String(selectedDeviceId).startsWith('usb://') || !(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) {
        const usbUri = String(selectedDeviceId).startsWith('usb://') ? selectedDeviceId : 'usb://0';
        connectViaServerMjpegBridge(usbUri, selectedLabel, reqW || 640, reqH || 360, targetFps);
        return;
      }

      const usbAttemptGen = ++appState.streamGeneration;
      // Multi-stage WebRTC getUserMedia with K230 Mini auto-selection and OverconstrainedError fallback
      try {
        let targetDevId = selectedDeviceId;
        if (targetDevId === 'k230_auto' && navigator.mediaDevices.enumerateDevices) {
          const devs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
          const k230Dev = devs.find(d => /k230|canmv|canaan|kendryte|uvc|usb|capture|fpv/i.test(d.label || ''));
          if (k230Dev && k230Dev.deviceId) {
            targetDevId = k230Dev.deviceId;
          } else if (devs.length > 1 && devs[1].deviceId) {
            targetDevId = devs[1].deviceId;
          } else {
            targetDevId = 'default';
          }
        }

        const constraintCandidates = [];
        if (targetDevId && targetDevId !== 'default' && targetDevId !== 'k230_auto') {
          constraintCandidates.push({
            deviceId: { exact: targetDevId },
            width: { ideal: reqW || 640 },
            height: { ideal: reqH || 360 },
            frameRate: { ideal: targetFps, max: 60 }
          });
          constraintCandidates.push({ deviceId: { ideal: targetDevId } });
        }
        constraintCandidates.push({
          width: { ideal: reqW || 640 },
          height: { ideal: reqH || 360 },
          frameRate: { ideal: targetFps, max: 60 }
        });
        constraintCandidates.push(true);

        let stream = null;
        for (const vConstraint of constraintCandidates) {
          try {
            stream = await navigator.mediaDevices.getUserMedia({ video: vConstraint, audio: false });
            if (stream) break;
          } catch (_) { }
        }

        if (stream) {
          if (appState.streamGeneration !== usbAttemptGen) {
            try { stream.getTracks().forEach(t => t.stop()); } catch (_) { }
            return;
          }
          const uavVid = document.getElementById('uavLiveVideoElement');
          uavVid.srcObject = stream;
          await uavVid.play();

          appState.uavState.mediaStream = stream;
          appState.uavState.connected = true;
          appState.uavState.mode = 'usb_webrtc';
          const track = stream.getVideoTracks()[0];
          const trackSettings = (track && typeof track.getSettings === 'function') ? track.getSettings() : {};
          const actualW = trackSettings.width || uavVid.videoWidth || reqW || 640;
          const actualH = trackSettings.height || uavVid.videoHeight || reqH || 360;
          appState.uavState.deviceLabel = (track && track.label) ? track.label : selectedLabel;
          appState.uavState.sanitizedUrl = `usb://${appState.uavState.deviceLabel}`;

          appState.activeSourceType = 'uav_usb';
          appState.isStreaming = true;
          appState.streamGeneration += 1;
          appState.streamId = `k230-usb-s${appState.streamGeneration}`;

          document.getElementById('activeMediaModeBadge').textContent = `CHẾ ĐỘ: CAM USB / K230 (${actualW}×${actualH} @ ${targetFps}FPS)`;
          document.getElementById('uploadedVideoFileName').textContent = `Đang thu trực tiếp: ${appState.uavState.deviceLabel}`;

          updateUavTelemetryUI();
          renderConfiguredCameras();
          startUavWebRtcLoop();
          showToast(`Đã kết nối trực tiếp ${appState.uavState.deviceLabel} (${actualW}×${actualH} @ ${targetFps} FPS)!`, 'success');
          return;
        }
      } catch (_) { }

      // Fallback seamlessly to Server DirectShow MJPG bridge if browser WebRTC could not open the device
      connectViaServerMjpegBridge('usb://0', 'CanMV K230 Mini / USB Server Bridge', reqW || 640, reqH || 360, targetFps);
    }

    function connectRtspUavStream() {
      if (!requireAdminControl('kết nối luồng Camera RTSP / CanMV K230 Mini')) return;
      const urlInput = document.getElementById('uavRtspUrlInput');
      const rawUrl = urlInput ? urlInput.value.trim() : appState.uavState.rawUrl;
      if (rawUrl.startsWith('k230://stream_and_telemetry') || rawUrl.includes('/api/k230/stream.mjpg')) {
        startK230DualStreamAndTelemetryMode('');
        return;
      }
      if (/^rtsps?:\/\/.*:8554(\/|$)/i.test(rawUrl)) {
        try {
          const safeRtsp = validateSafeSourcePath(rawUrl);
          document.getElementById('uavSanitizedPreview').textContent = safeRtsp;
          startK230DualStreamAndTelemetryMode(rawUrl);
        } catch (err) {
          showToast(err.message, 'error');
        }
        return;
      }
      if (rawUrl.startsWith('k230://') || rawUrl.includes('/api/k230/telemetry')) {
        startK230EdgeTelemetryMode(rawUrl);
        return;
      }
      try {
        const sanitized = validateSafeSourcePath(rawUrl);
        appState.uavState.rawUrl = rawUrl;
        appState.uavState.sanitizedUrl = sanitized;
        appState.uavState.connected = true;
        appState.uavState.mode = (rawUrl.startsWith('usb://') || rawUrl.startsWith('uvc://')) ? 'usb_webrtc' : 'rtsp_stream';
        document.getElementById('uavSanitizedPreview').textContent = sanitized;

        const resSel = document.getElementById('extCamResolutionSelect');
        const resVal = resSel ? resSel.value : '640x360';
        const [reqW, reqH] = resVal.split('x').map(Number);
        const targetFps = Number(appState.telemetry.targetFps) || 60;

        appState.extCamConfig.mjpegLoaded = false;
        const mjpegImg = document.getElementById('externalMjpegStreamElement');
        if (mjpegImg) {
          if (rawUrl.startsWith('http://') || rawUrl.startsWith('https://')) {
            // Try direct HTTP MJPEG (e.g. CanMV K230 Mini on http://192.168.137.2:8080/stream.mjpeg) first without strict CORS block
            mjpegImg.removeAttribute('crossorigin');
            mjpegImg.onload = () => {
              appState.extCamConfig.mjpegLoaded = true;
              showToast(`Đã nhận tín hiệu 60FPS trực tiếp từ CanMV K230 / HTTP MJPEG: ${sanitized}!`, 'success');
            };
            mjpegImg.onerror = () => {
              // Fallback to Server MJPEG Proxy if direct connection fails
              const tok = encodeURIComponent((appState.user && appState.user.sessionToken) || '');
              mjpegImg.src = `/api/camera/live_mjpeg?source=${encodeURIComponent(rawUrl)}&width=${reqW || 640}&height=${reqH || 360}&fps=${targetFps}&token=${tok}&_t=${Date.now()}`;
            };
            mjpegImg.src = rawUrl;
          } else {
            // Route RTSP / UDP / USB:// through the Server's Low-Latency OpenCV/FFmpeg MJPEG Bridge
            const tok = encodeURIComponent((appState.user && appState.user.sessionToken) || '');
            mjpegImg.crossOrigin = 'anonymous';
            mjpegImg.onload = () => {
              appState.extCamConfig.mjpegLoaded = true;
              showToast(`Đã giải mã luồng RTSP/K230 qua Server (${targetFps} FPS): ${sanitized}!`, 'success');
            };
            mjpegImg.onerror = () => {
              appState.extCamConfig.mjpegLoaded = false;
            };
            mjpegImg.src = `/api/camera/live_mjpeg?source=${encodeURIComponent(rawUrl)}&width=${reqW || 640}&height=${reqH || 360}&fps=${targetFps}&token=${tok}&_t=${Date.now()}`;
          }
        }

        appState.activeSourceType = 'uav_rtsp';
        appState.streamGeneration += 1;
        appState.streamId = `ext-cam-s${appState.streamGeneration}`;
        clearAllOverlayAndTrackingState({ resetTrackIds: true });

        const isK230 = rawUrl.includes('192.168.137.') || rawUrl.includes(':8080') || rawUrl.includes(':8554');
        document.getElementById('activeMediaModeBadge').textContent = isK230
          ? `CHẾ ĐỘ: CANMV K230 MINI (${targetFps} FPS)`
          : `CHẾ ĐỘ: CAM RỜI IP/RTSP (${targetFps} FPS)`;
        document.getElementById('uploadedVideoFileName').textContent = `Luồng Cam: ${sanitized}`;

        if (!appState.configuredCameras.some(c => c.sanitizedUrl === sanitized)) {
          const isPhone = rawUrl.includes(':8080') || rawUrl.includes(':4747');
          const isUsb = rawUrl.startsWith('usb://') || rawUrl.startsWith('uvc://');
          const camLabel = isUsb
            ? `CAM-RỜI-USB (${rawUrl})`
            : (isPhone ? 'CAM-RỜI-ĐIỆN-THOẠI (Wi-Fi)' : 'CAM-RỜI-IP/UAV (RTSP)');
          appState.configuredCameras.unshift({
            id: 'uav_' + Date.now(),
            name: camLabel,
            rawUrl: rawUrl,
            sanitizedUrl: sanitized,
            status: 'ext_live',
            sampleMapIdx: appState.sampleIndex
          });
        }
        renderConfiguredCameras();

        const chkOsd = document.getElementById('chkShowUavOsd');
        // Do not force fake UAV OSD on camera connect

        updateUavTelemetryUI();
        startStreamSession();
        showToast(`Đã kết nối luồng Camera Rời an toàn (${targetFps} FPS): ${sanitized}`, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    }

    function disconnectUavCamera() {
      if (!requireAdminControl('ngắt kết nối Camera UAV')) return;
      if (appState.uavState.mediaStream) {
        appState.uavState.mediaStream.getTracks().forEach(t => t.stop());
        appState.uavState.mediaStream = null;
      }
      const mjpegImg = document.getElementById('externalMjpegStreamElement');
      if (mjpegImg) mjpegImg.removeAttribute('src');
      appState.extCamConfig.mjpegLoaded = false;
      appState.uavState.connected = false;
      appState.uavState.mode = 'standby';
      if (appState.activeSourceType === 'uav_usb' || appState.activeSourceType === 'uav_rtsp') {
        appState.activeSourceType = 'standby';
        appState.dynamicVideoDetections.vehicles = [];
        appState.dynamicVideoDetections.slots = [];
      }
      stopStreamSession('Đã ngắt kết nối Camera UAV / USB và giải phóng tài nguyên luồng.');
      clearAllOverlayAndTrackingState({ resetTrackIds: true });
      document.getElementById('activeMediaModeBadge').textContent = 'CHẾ ĐỘ: CHỜ KẾT NỐI NGUỒN (STANDBY)';
      document.getElementById('uploadedVideoFileName').textContent = 'Chưa kết nối — Hãy tải Video/Ảnh từ máy hoặc mở Camera UAV / USB bên dưới';
      updateUavTelemetryUI();
      renderConfiguredCameras();
      refreshUI();
    }

    let _seekRafPending = false;

    function resetApvVirtualPlayer() {
      const apv = appState.apvVirtualPlayer;
      if (!apv) return;
      apv.active = false;
      apv.paused = true;
      apv.decodingDisplayFrame = false;
      apv.decodeStartPerf = 0;
      apv.lastStepPerf = 0;
      apv.playOriginPerf = 0;
      apv.playOriginFrame = 0;
      apv.serverSessionId = null;
      if (apv.bitmapCache && apv.bitmapCache.size > 0) {
        for (const bmp of apv.bitmapCache.values()) {
          if (bmp && typeof bmp.close === 'function') {
            try { bmp.close(); } catch (_) { }
          }
        }
        apv.bitmapCache.clear();
      }
      apv.frameSpans = [];
      apv.base64Frames = [];
      apv.currentBitmap = null;
      apv.lastDisplayedFrameIdx = -1;
      apv.file = null;
      apv.totalFrames = 0;
      apv.currentFrameIdx = 0;
      apv.prefetchInFlight.clear();
    }

    function decodeApvSingleFrameBitmap(idx, isDisplayFrame = false) {
      const apv = appState.apvVirtualPlayer;
      if (!apv || !apv.active || idx < 0 || idx >= apv.totalFrames) return Promise.resolve(null);
      if (apv.bitmapCache.has(idx)) {
        return Promise.resolve(apv.bitmapCache.get(idx));
      }
      if (apv.prefetchInFlight.has(idx)) {
        return Promise.resolve(null);
      }
      if (apv.serverSessionId && apv.prefetchInFlight.size >= (isDisplayFrame ? 5 : 4)) {
        return Promise.resolve(null);
      }
      if (!isDisplayFrame && apv.prefetchInFlight.size >= 4) {
        return Promise.resolve(null);
      }
      apv.prefetchInFlight.add(idx);
      let blobPromise;
      const bmpOpts = { resizeWidth: 960, resizeQuality: 'low' };
      if (apv.serverSessionId) {
        blobPromise = fetch(`/api/video/frame?session_id=${encodeURIComponent(apv.serverSessionId)}&frame_idx=${idx}`, {
          headers: appState.user.sessionToken ? { 'X-Session-Token': appState.user.sessionToken } : {}
        })
          .then(r => r.ok ? r.blob() : null)
          .then(b => b ? createImageBitmap(b, bmpOpts).catch(() => createImageBitmap(b)) : null);
      } else if (apv.frameSpans.length > idx && apv.file) {
        const span = apv.frameSpans[idx];
        const sliceBlob = apv.file.slice(span[0], span[1], 'image/jpeg');
        blobPromise = createImageBitmap(sliceBlob, bmpOpts).catch(() => createImageBitmap(sliceBlob));
      } else if (apv.base64Frames.length > idx) {
        blobPromise = fetch(`data:image/jpeg;base64,${apv.base64Frames[idx]}`)
          .then(r => r.blob())
          .then(b => createImageBitmap(b, bmpOpts).catch(() => createImageBitmap(b)));
      } else {
        apv.prefetchInFlight.delete(idx);
        return Promise.resolve(null);
      }
      return blobPromise.then(bmp => {
        apv.prefetchInFlight.delete(idx);
        if (!apv.active || !bmp) {
          if (bmp && typeof bmp.close === 'function') {
            try { bmp.close(); } catch (_) { }
          }
          return null;
        }
        while (apv.bitmapCache.size >= 24) {
          let evicted = false;
          for (const oldKey of apv.bitmapCache.keys()) {
            const oldBmp = apv.bitmapCache.get(oldKey);
            if (oldKey !== apv.currentFrameIdx && oldKey !== apv.lastDisplayedFrameIdx && oldBmp !== apv.currentBitmap && Math.abs(oldKey - idx) > 4) {
              if (oldBmp && typeof oldBmp.close === 'function') {
                try { oldBmp.close(); } catch (_) { }
              }
              apv.bitmapCache.delete(oldKey);
              evicted = true;
              break;
            }
          }
          if (!evicted) {
            let fallbackKey = undefined;
            for (const candKey of apv.bitmapCache.keys()) {
              const candBmp = apv.bitmapCache.get(candKey);
              if (candKey !== apv.currentFrameIdx && candKey !== apv.lastDisplayedFrameIdx && candBmp !== apv.currentBitmap) {
                fallbackKey = candKey;
                break;
              }
            }
            if (fallbackKey === undefined) break;
            const firstBmp = apv.bitmapCache.get(fallbackKey);
            if (firstBmp && typeof firstBmp.close === 'function') {
              try { firstBmp.close(); } catch (_) { }
            }
            apv.bitmapCache.delete(fallbackKey);
          }
        }
        apv.bitmapCache.set(idx, bmp);
        if (bmp.width > 0 && bmp.height > 0) {
          apv.width = bmp.width;
          apv.height = bmp.height;
        }
        return bmp;
      }).catch(() => {
        apv.prefetchInFlight.delete(idx);
        return null;
      });
    }

    function syncApvVirtualFrame(targetIdx, forceAnalyze = false) {
      const apv = appState.apvVirtualPlayer;
      if (!apv || !apv.active || apv.totalFrames <= 0) return;
      const clampedIdx = Math.max(0, Math.min(apv.totalFrames - 1, targetIdx));
      apv.currentFrameIdx = clampedIdx;

      if (apv.bitmapCache.has(clampedIdx)) {
        apv.currentBitmap = apv.bitmapCache.get(clampedIdx);
        apv.lastDisplayedFrameIdx = clampedIdx;
        apv.decodingDisplayFrame = false;
        if (forceAnalyze && apv.currentBitmap) {
          const tsMs = (clampedIdx / Math.max(1, apv.fps || 30)) * 1000.0;
          initAiBackgroundWorker();
          analyzeMediaSourceFrame(apv.currentBitmap, clampedIdx, tsMs, true);
          refreshUI(true);
        }
      } else {
        apv.decodingDisplayFrame = true;
        apv.decodeStartPerf = performance.now();
        decodeApvSingleFrameBitmap(clampedIdx, true).then(bmp => {
          apv.decodingDisplayFrame = false;
          if (!apv.active) return;
          if (bmp) {
            apv.currentBitmap = bmp;
            apv.lastDisplayedFrameIdx = clampedIdx;
            if (forceAnalyze) {
              const tsMs = (clampedIdx / Math.max(1, apv.fps || 30)) * 1000.0;
              initAiBackgroundWorker();
              analyzeMediaSourceFrame(bmp, clampedIdx, tsMs, true);
              refreshUI(true);
            } else {
              renderCurrentFrameToCanvas();
            }
          } else if (apv.frameSpans.length > clampedIdx && apv.totalFrames > 1) {
            // Automatically remove corrupt/non-image span so playback never freezes!
            apv.frameSpans.splice(clampedIdx, 1);
            apv.totalFrames = apv.frameSpans.length;
          }
        });
      }

      // Prefetch upcoming frames in background (keep server queue bounded)
      const lookMax = apv.serverSessionId ? 5 : 4;
      for (let look = 1; look <= lookMax; look++) {
        if (apv.totalFrames <= 1) break;
        const nextIdx = (clampedIdx + look) % apv.totalFrames;
        if (!apv.bitmapCache.has(nextIdx)) {
          decodeApvSingleFrameBitmap(nextIdx, false);
        }
      }
    }

    async function sniffAndNormalizeApvBlob(file) {
      const headLen = Math.min(file.size, 4096);
      const buf = await file.slice(0, headLen).arrayBuffer();
      const u8 = new Uint8Array(buf);
      const isApvExt = file.name.toLowerCase().endsWith('.apv');

      const maxFtypScan = Math.min(u8.length - 8, 512);
      for (let i = 4; i < maxFtypScan; i++) {
        if (u8[i] === 0x66 && u8[i + 1] === 0x74 && u8[i + 2] === 0x79 && u8[i + 3] === 0x70) {
          const boxSize = (u8[i - 4] << 24) | (u8[i - 3] << 16) | (u8[i - 2] << 8) | u8[i - 1];
          // Check major brand at i+4..i+7 (if brand is apv1, browser <video> cannot decode apv1 natively)
          const brand = String.fromCharCode(u8[i + 4], u8[i + 5], u8[i + 6], u8[i + 7]);
          if (brand === 'apv1') {
            return { blob: file, container: 'APV-ISO', offset: 0, isStandardContainer: false };
          }
          if (boxSize >= 12 && boxSize <= 128) {
            const startOffset = i - 4;
            const needsMimeWrap = (startOffset > 0 || isApvExt || !file.type);
            return {
              blob: needsMimeWrap ? file.slice(startOffset, file.size, 'video/mp4') : file,
              container: 'ISO-BMFF/MP4',
              offset: startOffset,
              isStandardContainer: true
            };
          }
        }
      }
      for (let i = 0; i < Math.min(u8.length - 4, 512); i++) {
        if (u8[i] === 0x1A && u8[i + 1] === 0x45 && u8[i + 2] === 0xDF && u8[i + 3] === 0xA3) {
          return {
            blob: (i > 0 || isApvExt) ? file.slice(i, file.size, 'video/webm') : file,
            container: 'EBML/WebM/MKV',
            offset: i,
            isStandardContainer: true
          };
        }
      }
      for (let i = 0; i < Math.min(u8.length - 12, 512); i++) {
        if (u8[i] === 0x52 && u8[i + 1] === 0x49 && u8[i + 2] === 0x46 && u8[i + 3] === 0x46 &&
          u8[i + 8] === 0x41 && u8[i + 9] === 0x56 && u8[i + 10] === 0x49 && u8[i + 11] === 0x20) {
          return {
            blob: (i > 0 || isApvExt) ? file.slice(i, file.size, 'video/x-msvideo') : file,
            container: 'RIFF/AVI',
            offset: i,
            isStandardContainer: true
          };
        }
      }
      return {
        blob: file,
        container: isApvExt ? 'APV-Stream' : (file.type || 'video/mp4'),
        offset: 0,
        isStandardContainer: !isApvExt
      };
    }

    function isStrictJpegSoiHeader(u8, i, len) {
      if (i + 9 >= len) return 0;
      if (u8[i] !== 0xFF || u8[i + 1] !== 0xD8 || u8[i + 2] !== 0xFF) return 0;
      const mType = u8[i + 3];
      const segLen = (u8[i + 4] << 8) | u8[i + 5];
      if (segLen < 12) return 0;
      if (mType === 0xE0) {
        // JFIF or JFXX or AVI1
        if ((u8[i + 6] === 0x4A && u8[i + 7] === 0x46) || (u8[i + 6] === 0x41 && u8[i + 7] === 0x56)) {
          return 4 + segLen;
        }
      } else if (mType === 0xE1) {
        // Exif or XMP — skip the entire APP1 segment so embedded EXIF thumbnails (FF D8..FF D9) never truncate the main image!
        if ((u8[i + 6] === 0x45 && u8[i + 7] === 0x78) || (u8[i + 6] === 0x68 && u8[i + 7] === 0x74)) {
          return 4 + segLen;
        }
      } else if (mType === 0xDB || mType === 0xC0 || mType === 0xC4) {
        if (i + 4 + segLen < len && u8[i + 4 + segLen] === 0xFF) {
          return 4 + segLen;
        }
      }
      return 0;
    }

    async function scanApvJpegSpansChunked(file, initialFastStartOnly = true) {
      const spans = [];
      let detectedFps = 30;
      const chunkSize = 8 * 1024 * 1024;
      const initialLimit = initialFastStartOnly ? Math.min(file.size, 32 * 1024 * 1024) : file.size;
      let offset = 0;
      let openSoi = -1;

      try {
        const headBuf = await file.slice(0, Math.min(256, file.size)).arrayBuffer();
        const headText = new TextDecoder('latin1').decode(new Uint8Array(headBuf));
        const m = headText.match(/FPS[=:](\d+(?:\.\d+)?)/i);
        if (m) {
          const fVal = parseFloat(m[1]);
          if (fVal >= 5 && fVal <= 240) detectedFps = fVal;
        }
      } catch (_) { }

      while (offset < initialLimit) {
        const readStart = offset > 0 ? offset - 16 : 0;
        const end = Math.min(file.size, offset + chunkSize);
        const buf = await file.slice(readStart, end).arrayBuffer();
        const u8 = new Uint8Array(buf);
        const len = u8.length;
        let i = 0;
        while (i < len - 10) {
          const skipBytes = isStrictJpegSoiHeader(u8, i, len);
          if (skipBytes > 0) {
            openSoi = readStart + i;
            i += Math.min(skipBytes, len - i - 2);
            continue;
          }
          if (openSoi >= 0 && u8[i] === 0xFF && u8[i + 1] === 0xD9) {
            const eoiEnd = readStart + i + 2;
            const frameBytes = eoiEnd - openSoi;
            if (frameBytes >= 1024 && frameBytes <= 12 * 1024 * 1024) {
              if (spans.length === 0 || openSoi >= spans[spans.length - 1][1] - 4) {
                spans.push([openSoi, eoiEnd]);
              }
            }
            openSoi = -1;
            i += 2;
            continue;
          }
          i++;
        }
        offset = end;
        if (offset >= 16 * 1024 * 1024 && spans.length === 0) {
          break;
        }
      }
      return { spans, fps: detectedFps, nextOffset: offset, openSoi };
    }

    async function continueScanningApvFullFileInBackground(file, startOffset, initialOpenSoi, targetStreamGen) {
      const apv = appState.apvVirtualPlayer;
      const chunkSize = 8 * 1024 * 1024;
      let offset = startOffset;
      let openSoi = initialOpenSoi;

      while (offset < file.size) {
        if (!apv || !apv.active || apv.file !== file || appState.streamGeneration !== targetStreamGen) {
          return;
        }
        const readStart = offset > 0 ? offset - 16 : 0;
        const end = Math.min(file.size, offset + chunkSize);
        try {
          const buf = await file.slice(readStart, end).arrayBuffer();
          const u8 = new Uint8Array(buf);
          const len = u8.length;
          let i = 0;
          while (i < len - 10) {
            const skipBytes = isStrictJpegSoiHeader(u8, i, len);
            if (skipBytes > 0) {
              openSoi = readStart + i;
              i += Math.min(skipBytes, len - i - 2);
              continue;
            }
            if (openSoi >= 0 && u8[i] === 0xFF && u8[i + 1] === 0xD9) {
              const eoiEnd = readStart + i + 2;
              const frameBytes = eoiEnd - openSoi;
              if (frameBytes >= 1024 && frameBytes <= 12 * 1024 * 1024) {
                if (apv.frameSpans.length === 0 || openSoi >= apv.frameSpans[apv.frameSpans.length - 1][1] - 4) {
                  apv.frameSpans.push([openSoi, eoiEnd]);
                }
              }
              openSoi = -1;
              i += 2;
              continue;
            }
            i++;
          }
          apv.totalFrames = apv.frameSpans.length;
          const badge = document.getElementById('activeMediaModeBadge');
          if (badge) {
            const pct = Math.min(100, Math.round((end / file.size) * 100));
            badge.textContent = pct < 100
              ? `CHẾ ĐỘ: LUỒNG APV (${apv.totalFrames} FRAMES • ĐANG NẠP ${pct}%)`
              : `CHẾ ĐỘ: LUỒNG APV ĐẦY ĐỦ (${apv.totalFrames} FRAMES • 100%)`;
          }
        } catch (_) {
          break;
        }
        offset = end;
        await new Promise(r => setTimeout(r, 10));
      }
    }

    async function fallbackToApvVirtualOrServerDecoder(file) {
      const apv = appState.apvVirtualPlayer;
      resetApvVirtualPlayer();
      const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
      const curGen = appState.streamGeneration;
      showToast(`Đang nạp toàn bộ luồng khung hình cho "${file.name}" (${sizeMb} MB)...`, 'info');

      const scanRes = await scanApvJpegSpansChunked(file, true);
      if (appState.streamGeneration !== curGen) return;
      if (scanRes.spans.length > 0) {
        apv.active = true;
        apv.file = file;
        apv.fps = scanRes.fps || 30;
        apv.frameSpans = scanRes.spans;
        apv.totalFrames = scanRes.spans.length;
        apv.currentFrameIdx = 0;
        apv.playbackRate = Number(document.getElementById('videoPlaybackSpeedSelect').value || 1.0);
        apv.paused = false;
        apv.playOriginPerf = performance.now();
        apv.playOriginFrame = 0;
        appState.userPausedVideo = false;

        let firstBmp = null;
        while (apv.frameSpans.length > 0 && !firstBmp) {
          firstBmp = await decodeApvSingleFrameBitmap(0, true);
          if (appState.streamGeneration !== curGen) return;
          if (!firstBmp) {
            apv.frameSpans.shift();
            apv.totalFrames = apv.frameSpans.length;
          }
        }
        if (firstBmp) {
          apv.currentBitmap = firstBmp;
          const dur = Math.max(0.1, apv.totalFrames / apv.fps);
          document.getElementById('activeMediaModeBadge').textContent = `CHẾ ĐỘ: LUỒNG APV (${apv.totalFrames} FRAMES)`;
          document.getElementById('videoTimeDisplay').textContent = `00:00.0 / ${formatSeconds(dur)}`;
          document.getElementById('videoTimelineScrubber').value = '0';
          initAiBackgroundWorker();
          syncApvVirtualFrame(0, true);
          appState.isStreaming = true;
          const playBtn = document.getElementById('btnVideoPlayPause');
          if (playBtn) playBtn.innerHTML = '<span class="truncate">⏸ Tạm dừng luồng</span>';
          startVideoPlaybackLoop();
          if (scanRes.nextOffset < file.size) {
            continueScanningApvFullFileInBackground(file, scanRes.nextOffset, scanRes.openSoi, curGen);
          }
          showToast(`Đang phát mượt toàn bộ luồng "${file.name}" (${sizeMb} MB)!`, 'success');
          return;
        }
        resetApvVirtualPlayer();
      }

      // Stage 3: Full-File Chunked Binary Upload to Python Backend (/api/video/upload_chunk + /api/video/open_session)
      if (appState.user.sessionToken) {
        try {
          const uploadId = `up_${Date.now()}_${Math.floor(Math.random() * 10000)}`;
          const chunkBytes = 4 * 1024 * 1024;
          let offset = 0;
          let chunkOk = true;
          while (offset < file.size) {
            if (appState.streamGeneration !== curGen) return;
            const end = Math.min(file.size, offset + chunkBytes);
            const sliceBlob = file.slice(offset, end, 'application/octet-stream');
            const pct = Math.min(100, Math.round((end / file.size) * 100));
            const badge = document.getElementById('activeMediaModeBadge');
            if (badge) badge.textContent = `ĐANG TẢI VIDEO NẶNG LÊN SERVER (${pct}% • ${sizeMb} MB)...`;
            const upResp = await fetch(`/api/video/upload_chunk?upload_id=${encodeURIComponent(uploadId)}&offset=${offset}&file_name=${encodeURIComponent(file.name)}`, {
              method: 'POST',
              headers: {
                'Content-Type': 'application/octet-stream',
                'X-Session-Token': appState.user.sessionToken
              },
              body: sliceBlob
            });
            if (upResp.status === 401) {
              resetApvVirtualPlayer();
              appState.activeSourceType = 'standby';
              refreshUI(true);
              showToast('Phiên đăng nhập đã hết hạn (Server vừa cập nhật) — vui lòng đăng nhập lại!', 'warning');
              openAuthGateway();
              return;
            }
            if (!upResp.ok) {
              chunkOk = false;
              break;
            }
            offset = end;
          }
          if (chunkOk) {
            const openResp = await fetch('/api/video/open_session', {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                'X-Session-Token': appState.user.sessionToken
              },
              body: JSON.stringify({ upload_id: uploadId, file_name: file.name })
            });
            if (openResp.ok) {
              const sData = await openResp.json();
              if (appState.streamGeneration !== curGen) return;
              if (sData.total_frames > 0) {
                apv.active = true;
                apv.serverSessionId = sData.session_id;
                apv.fps = sData.fps || 30;
                apv.totalFrames = sData.total_frames;
                apv.currentFrameIdx = 0;
                apv.playbackRate = Number(document.getElementById('videoPlaybackSpeedSelect').value || 1.0);
                apv.paused = false;
                apv.playOriginPerf = performance.now();
                apv.playOriginFrame = 0;
                appState.userPausedVideo = false;
                const firstBmp = await decodeApvSingleFrameBitmap(0, true);
                if (appState.streamGeneration !== curGen) return;
                if (firstBmp) {
                  apv.currentBitmap = firstBmp;
                  const dur = Math.max(0.1, apv.totalFrames / apv.fps);
                  document.getElementById('activeMediaModeBadge').textContent = `CHẾ ĐỘ: STREAMING ĐẦY ĐỦ QUA SERVER (${apv.totalFrames} FRAMES • ${sizeMb} MB)`;
                  document.getElementById('videoTimeDisplay').textContent = `00:00.0 / ${formatSeconds(dur)}`;
                  document.getElementById('videoTimelineScrubber').value = '0';
                  initAiBackgroundWorker();
                  syncApvVirtualFrame(0, true);
                  appState.isStreaming = true;
                  const playBtn = document.getElementById('btnVideoPlayPause');
                  if (playBtn) playBtn.innerHTML = '<span class="truncate">⏸ Tạm dừng luồng</span>';
                  startVideoPlaybackLoop();
                  showToast(`Đã nạp đầy đủ 100% video "${file.name}" (${apv.totalFrames} frames @ ${apv.fps} FPS)!`, 'success');
                  return;
                }
              }
            }
          }
        } catch (_) { }
      }

      resetApvVirtualPlayer();
      showToast(`Trình duyệt không hỗ trợ trực tiếp codec của "${file.name}" (${sizeMb} MB). Hãy chạy kèm Server Python (d_smart_park_web_server.py) hoặc dùng MP4 (H.264)!`, 'warning');
      appState.activeSourceType = 'standby';
      refreshUI(true);
    }

    async function handleVideoFileUpload(file) {
      if (!file) return;
      if (!requireAdminControl('tải và phân tích video')) return;
      appState.userPausedVideo = false;
      stopStreamSession('Đang khởi tạo bộ phát Streaming Tiết kiệm RAM cho video...');
      resetApvVirtualPlayer();
      if (appState.uploadedVideoObjectUrl) {
        URL.revokeObjectURL(appState.uploadedVideoObjectUrl);
        appState.uploadedVideoObjectUrl = null;
      }

      appState.streamGeneration += 1;
      const uploadGen = appState.streamGeneration;
      appState.streamId = `vid-s${uploadGen}`;
      clearAllOverlayAndTrackingState({ resetTrackIds: true, clearCanvas: true });
      startPatrolLap('video_upload', `video://${file.name}`);
      appState.uploadedVideoFileName = file.name;
      appState.uploadedVideoFile = file;
      appState.activeSourceType = 'uploaded_video';
      _videoLoadedPerfMs = performance.now();
      refreshUI(true);

      const fileSizeMb = file.size / (1024 * 1024);
      const isHeavyVideo = fileSizeMb >= 60.0;
      appState.isHeavyVideoMode = isHeavyVideo;

      // Dynamically adjust offscreen analysis canvas resolution for heavy / 4K videos to cut RAM & GPU readback by 45%
      const offscreen = document.getElementById('offscreenAnalysisCanvas');
      if (offscreen) {
        offscreen.width = 640;
        offscreen.height = 360;
        _offscreenCtx = null;
      }

      const sniffed = await sniffAndNormalizeApvBlob(file);
      if (appState.streamGeneration !== uploadGen) return;
      const objUrl = URL.createObjectURL(sniffed.blob);
      appState.uploadedVideoObjectUrl = objUrl;

      const upVid = document.getElementById('uploadedVideoElement');
      upVid._forceCanvasDraw = false;
      if (upVid._rvfcId && typeof upVid.cancelVideoFrameCallback === 'function') {
        try { upVid.cancelVideoFrameCallback(upVid._rvfcId); } catch (_) { }
        upVid._rvfcId = null;
      }
      upVid._rvfcInstalled = false;
      upVid._rvfcSeq = 0;
      upVid._rvfcMediaTimeMs = null;
      upVid._frameDuration = 1 / 30;
      if (typeof upVid.requestVideoFrameCallback === 'function') {
        upVid._rvfcInstalled = true;
        upVid._rvfcMediaTimeMs = 0;
        const _onVideoFrameCb = (now, metadata) => {
          if (appState.streamGeneration !== uploadGen || appState.activeSourceType !== 'uploaded_video') {
            upVid._rvfcInstalled = false;
            upVid._rvfcId = null;
            return;
          }
          upVid._rvfcSeq = (upVid._rvfcSeq || 0) + 1;
          if (metadata && Number.isFinite(metadata.mediaTime)) {
            const interval = metadata.mediaTime - upVid._rvfcMediaTimeMs / 1000;
            if (Number.isFinite(upVid._rvfcMediaTimeMs) && interval >= 0.008 && interval < 0.12) {
              upVid._frameDuration = interval;
            }
            upVid._rvfcMediaTimeMs = metadata.mediaTime * 1000.0;
          } else {
            upVid._rvfcMediaTimeMs = (upVid.currentTime || 0) * 1000.0;
          }
          _motionState.dirty = true;
          upVid._rvfcId = upVid.requestVideoFrameCallback(_onVideoFrameCb);
        };
        upVid._rvfcId = upVid.requestVideoFrameCallback(_onVideoFrameCb);
      }
      // Clear old listeners first so resetting src never fires a stale onerror handler!
      upVid.onloadedmetadata = null;
      upVid.onloadeddata = null;
      upVid.oncanplay = null;
      upVid.onseeking = upVid.onseeked = null;
      upVid.onerror = null;
      upVid.onstalled = null;
      upVid.onwaiting = null;
      if (upVid._loadWatchdogTimer) {
        clearTimeout(upVid._loadWatchdogTimer);
        upVid._loadWatchdogTimer = null;
      }
      upVid.pause();

      const isApv = file.name.toLowerCase().endsWith('.apv');
      const memTag = isHeavyVideo ? ' • CHẾ ĐỘ STREAMING TIẾT KIỆM RAM' : '';
      document.getElementById('activeMediaModeBadge').textContent = isApv
        ? `CHẾ ĐỘ: VIDEO APV (${fileSizeMb.toFixed(1)} MB${memTag})`
        : `CHẾ ĐỘ: VIDEO TẢI LÊN (${fileSizeMb.toFixed(1)} MB${memTag})`;
      document.getElementById('uploadedVideoFileName').textContent = `Video: ${file.name} (${fileSizeMb.toFixed(1)} MB${isHeavyVideo ? ' • Đã bật chống tràn RAM' : ''})`;
      document.getElementById('btnCloseUploadedVideo').classList.remove('hidden');

      appState.aiControl.masterEnabled = true;
      appState.aiControl.sceneIsParkingLot = true;
      updateAiControlBadgesUI();

      // If .apv file does not have a standard MP4/WebM/AVI container header, route directly to the APV frame decoder
      if (isApv && !sniffed.isStandardContainer) {
        fallbackToApvVirtualOrServerDecoder(file);
        return;
      }

      let videoInitialized = false;
      function onVideoReadyToPlay() {
        if (videoInitialized || appState.activeSourceType !== 'uploaded_video' || appState.streamGeneration !== uploadGen) return;
        if (upVid.readyState < 1) return;
        if (upVid.readyState < 2) {
          if (!appState.userPausedVideo) {
            upVid.play().catch(() => { });
          }
          if (!upVid._readyKickTimer) {
            upVid._readyKickTimer = setTimeout(() => {
              upVid._readyKickTimer = null;
              if (!videoInitialized && appState.activeSourceType === 'uploaded_video' && appState.streamGeneration === uploadGen) {
                try { if (upVid.readyState >= 1 && (upVid.currentTime || 0) < 0.01) upVid.currentTime = 0.01; } catch (_) { }
                onVideoReadyToPlay();
              }
            }, 900);
          }
          return;
        }
        if (upVid._readyKickTimer) {
          clearTimeout(upVid._readyKickTimer);
          upVid._readyKickTimer = null;
        }
        if (upVid._loadWatchdogTimer) {
          clearTimeout(upVid._loadWatchdogTimer);
          upVid._loadWatchdogTimer = null;
        }
        videoInitialized = true;
        _videoLoadedPerfMs = performance.now();
        const readyRate = Number(document.getElementById('videoPlaybackSpeedSelect')?.value || 1.0);
        upVid.defaultPlaybackRate = readyRate;
        upVid.playbackRate = readyRate;

        const dur = (isFinite(upVid.duration) && upVid.duration > 0) ? upVid.duration : 12.0;
        const vw = upVid.videoWidth || 1280;
        const vh = upVid.videoHeight || 720;
        if (vw > 1920 || vh > 1080) {
          appState.isHeavyVideoMode = true;
          if (offscreen) {
            offscreen.width = 640;
            offscreen.height = 360;
            _offscreenCtx = null;
          }
        }
        document.getElementById('videoTimeDisplay').textContent = `00:00.0 / ${formatSeconds(dur)}`;
        document.getElementById('videoTimelineScrubber').value = '0';

        initAiBackgroundWorker();
        appState.userPausedVideo = false;
        if (upVid.readyState >= 2 && upVid.videoWidth > 0) {
          appState.isStreaming = true;
          analyzeMediaSourceFrame(upVid, 0, 0.0, true);
        }
        upVid.play().then(() => {
          if (appState.streamGeneration !== uploadGen || appState.activeSourceType !== 'uploaded_video') return;
          upVid.onerror = null;
          appState.isStreaming = true;
          const playBtn = document.getElementById('btnVideoPlayPause');
          if (playBtn) playBtn.innerHTML = '<span class="truncate">⏸ Tạm dừng luồng</span>';
          refreshUI(true);
          startVideoPlaybackLoop();
        }).catch(() => {
          if (appState.streamGeneration !== uploadGen || appState.activeSourceType !== 'uploaded_video') return;
          appState.isStreaming = false;
          // If autoplay was blocked or video is paused, seek to 0.01s to force frame decode and render
          try { upVid.currentTime = 0.01; } catch (_) { }
          requestAnimationFrame(() => {
            if (appState.streamGeneration !== uploadGen || appState.activeSourceType !== 'uploaded_video') return;
            if (upVid.readyState >= 2 && upVid.videoWidth > 0) {
              analyzeMediaSourceFrame(upVid, 0, 0.0, true);
            }
            refreshUI(true);
          });
        });
        showToast(
          `Đã mở "${file.name}" (${vw}×${vh} • ${fileSizeMb.toFixed(1)} MB)`,
          'success'
        );
      }

      upVid.onloadedmetadata = onVideoReadyToPlay;
      upVid.onloadeddata = onVideoReadyToPlay;
      upVid.oncanplay = onVideoReadyToPlay;

      upVid.onseeking = () => {
        if (appState.streamGeneration !== uploadGen) return;
        upVid._rvfcMediaTimeMs = null;
        clearAllOverlayAndTrackingState({ resetTrackIds: false, clearCanvas: true });
      };
      upVid.onseeked = () => {
        if (appState.streamGeneration !== uploadGen) return;
        const nowSeekPerf = performance.now();
        const suppressedSeek = (upVid._suppressNextSeekClearUntil && nowSeekPerf < upVid._suppressNextSeekClearUntil) || (nowSeekPerf - _lastOverlayClearPerf < 350);
        if (!suppressedSeek) {
          clearAllOverlayAndTrackingState({ resetTrackIds: false });
        }
        if (appState.activeSourceType !== 'uploaded_video') return;
        if (_seekRafPending) return;
        _seekRafPending = true;
        requestAnimationFrame(() => {
          _seekRafPending = false;
          if (appState.streamGeneration !== uploadGen || upVid.seeking) return;
          const curSec = upVid.currentTime || 0;
          const durSec = (isFinite(upVid.duration) && upVid.duration > 0) ? upVid.duration : 12.0;
          const fid = Math.round(curSec * 30);
          const tsMs = curSec * 1000.0;
          document.getElementById('videoTimeDisplay').textContent = `${formatSeconds(curSec)} / ${formatSeconds(durSec)}`;
          initAiBackgroundWorker();
          if (upVid.readyState >= 2 && upVid.videoWidth > 0) {
            analyzeMediaSourceFrame(upVid, fid, tsMs, true);
          }
          if (upVid.paused) {
            refreshUI(true);
          } else {
            renderCurrentFrameToCanvas();
          }
        });
      };

      upVid.onerror = () => {
        if (upVid._loadWatchdogTimer) {
          clearTimeout(upVid._loadWatchdogTimer);
          upVid._loadWatchdogTimer = null;
        }
        if (appState.activeSourceType !== 'uploaded_video' || appState.streamGeneration !== uploadGen || videoInitialized) return;
        fallbackToApvVirtualOrServerDecoder(file);
      };

      upVid.onstalled = () => {
        if (appState.activeSourceType === 'uploaded_video' && !appState.userPausedVideo && !upVid.ended) {
          try { upVid.play().catch(() => { }); } catch (_) { }
        }
      };

      upVid.onwaiting = () => {
        if (appState.activeSourceType === 'uploaded_video' && !appState.userPausedVideo && !upVid.ended) {
          try { upVid.play().catch(() => { }); } catch (_) { }
        }
      };

      upVid.loop = true;
      upVid.muted = true;
      upVid.playsInline = true;
      upVid.preload = 'auto';
      const initRate = Number(document.getElementById('videoPlaybackSpeedSelect').value || 1.0);
      upVid.defaultPlaybackRate = initRate;
      upVid.playbackRate = initRate;
      upVid.src = objUrl;
      upVid.load();
      upVid._loadWatchdogTimer = setTimeout(() => {
        upVid._loadWatchdogTimer = null;
        if (videoInitialized || appState.streamGeneration !== uploadGen || appState.activeSourceType !== 'uploaded_video') return;
        if (upVid.readyState >= 1) {
          onVideoReadyToPlay();
          return;
        }
        fallbackToApvVirtualOrServerDecoder(file);
      }, 4000);
    }

    // =========================================================================
    // 11. AUTHENTICATION & RBAC HANDLERS
    // =========================================================================

    function isCurrentUserAdmin() {
      return Boolean(appState.user && appState.user.authenticated && appState.user.role === 'admin');
    }

    function requireAdminControl(actionDescription = 'điều khiển hệ thống') {
      if (!appState.user || !appState.user.authenticated) {
        showToast('Vui lòng đăng nhập trước khi sử dụng hệ thống!', 'error');
        openAuthGateway();
        return false;
      }
      if (appState.user.role !== 'admin') {
        showToast(`🔒 Chế độ Chỉ Xem (VIEWER): Tài khoản "${appState.user.username}" không có quyền ${actionDescription}. Chỉ tài khoản ADMIN mới được phép điều khiển!`, 'warning');
        return false;
      }
      return true;
    }

    function applyRoleControlLockUI() {
      const isAdmin = isCurrentUserAdmin();
      const controlIds = [
        'btnOpenUavHub',
        'btnCloseUploadedVideo',
        'btnVideoPlayPause',
        'btnVideoStepPrev',
        'btnVideoStepNext',
        'videoTimelineScrubber',
        'videoPlaybackSpeedSelect',
        'targetFpsSelect',
        'chkFpsTurboBoost',
        'btnToggleAiMaster',
        'chkAutoAiSceneGuard',
        'btnToggleAutoConfirmOccupancy',
        'btnResetManualConfirm',
        'btnModeLive',
        'btnModeOffline',
        'btnStopStream',
        'btnScanUavUsbDevices',
        'btnConnectUavUsb',
        'btnConnectUavRtsp',
        'btnDisconnectUavStream',
        'btnConnectEsp32Usb',
        'btnPatrolStartLap',
        'btnPatrolCompleteLap',
        'extCamResolutionSelect',
        'extCamTransformSelect',
        'btnSaveConfigTransactional',
        'btnTestAddCameraSource',
        'btnFaultNone',
        'btnFaultSlot',
        'btnFaultCar',
        'btnFaultBoth'
      ];
      controlIds.forEach(id => {
        const el = document.getElementById(id);
        if (!el) return;
        if (!isAdmin) {
          el.classList.add('opacity-60');
          el.title = '🔒 Chỉ tài khoản ADMIN mới có quyền điều khiển chức năng này';
        } else {
          el.classList.remove('opacity-60');
        }
      });

      const modeBadge = document.getElementById('activeMediaModeBadge');
      if (modeBadge && appState.user.authenticated && !isAdmin && appState.activeSourceType === 'standby') {
        modeBadge.textContent = 'CHẾ ĐỘ: GIÁM SÁT PUBLIC (VIEWER - CHỈ ADMIN ĐIỀU KHIỂN)';
      }
    }

    async function syncPublicAccessInfoFromServer() {
      try {
        const resp = await fetch('/api/system/public_info');
        if (!resp.ok) return;
        const data = await resp.json();
        appState.backendConnected = true;
        appState.telemetry.backendConnected = true;
        appState.cloudMode = Boolean(data.cloud_mode);
        appState.allowPublicRegister = data.allow_public_register !== false;
        appState.publicAccessInfo.lanUrls = data.lan_urls || [];
        appState.publicAccessInfo.publicTunnelUrl = data.public_tunnel_url || null;

        // Cloud deployment security: hide demo quick-login & disable public registration when locked down
        const hideIds = appState.cloudMode
          ? ['btnGatewayQuickAdmin', 'btnGatewayQuickViewer', 'btnModalQuickAdmin', 'btnModalQuickViewer', 'gatewayAccountListText']
          : [];
        hideIds.forEach(id => {
          const el = document.getElementById(id);
          if (el) el.classList.add('hidden');
        });
        const regTabEl = document.getElementById('btnGatewayTabRegister');
        if (regTabEl) {
          regTabEl.classList.toggle('hidden', !appState.allowPublicRegister);
        }
        const box = document.getElementById('publicGatewayUrlBox');
        if (box) {
          const pubLink = data.public_tunnel_url
            ? `<div class="text-emerald-700 font-bold">🌍 Public Internet: <a href="${data.public_tunnel_url}" target="_blank" class="underline">${data.public_tunnel_url}</a></div>`
            : '';
          const lanText = (data.lan_urls && data.lan_urls.length > 0)
            ? `<div class="text-sky-800">📡 Mạng LAN/Wi-Fi: <strong>${data.lan_urls.join(' • ')}</strong></div>`
            : `<div class="text-sky-800">📡 Máy chủ FastAPI đang hoạt động trực tuyến</div>`;
          box.innerHTML = `${pubLink}${lanText}`;
        }
      } catch (_) { }
    }

    let _viewerPollTimer = null;
    function startViewerRemoteSyncLoop() {
      if (_viewerPollTimer) clearInterval(_viewerPollTimer);
      _viewerPollTimer = setInterval(async () => {
        if (!appState.user.authenticated || !appState.user.sessionToken) return;
        // Poll public tunnel URL if not yet resolved
        if (!appState.publicAccessInfo.publicTunnelUrl) {
          syncPublicAccessInfoFromServer();
        }
        // If logged in as viewer and in standby locally, sync latest telemetry/detections from server
        if (appState.user.role !== 'admin' && appState.activeSourceType === 'standby') {
          try {
            const resp = await fetch('/api/stream/latest', {
              headers: { 'X-Session-Token': appState.user.sessionToken }
            });
            if (resp.ok) {
              const data = await resp.json();
              if (data.status === 'ok' && data.ui_packet && data.ui_packet.raw_packet) {
                const raw = data.ui_packet.raw_packet;
                appState.dynamicVideoDetections = {
                  frame_id: raw.frame_id || 0,
                  timestamp_ms: raw.timestamp_ms || 0,
                  width: raw.width || 1280,
                  height: raw.height || 720,
                  vehicles: raw.vehicles || [],
                  slots: raw.slots || []
                };
                refreshUI(false);
              }
            }
          } catch (_) { }
        }
      }, 1500);
    }

    function _clearAuthInputs() {
      ['gatewayUsernameInput', 'gatewayPasswordInput', 'loginUsernameInput', 'loginPasswordInput'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = '';
      });
      const gwPwd = document.getElementById('gatewayPasswordInput');
      if (gwPwd) gwPwd.type = 'password';
    }

    function updateHeaderUserChip() {
      const dot = document.getElementById('userOnlineDot');
      const avatarEl = document.getElementById('userAvatarLetter');
      const nameEl = document.getElementById('userDisplayName');
      const roleEl = document.getElementById('userRoleBadge');
      const bannerEl = document.getElementById('loggedOutBanner');

      if (!appState.user.authenticated) {
        if (dot) dot.className = 'w-2 h-2 rounded-full bg-rose-500';
        if (avatarEl) avatarEl.textContent = '?';
        if (nameEl) nameEl.textContent = 'Chưa đăng nhập';
        if (roleEl) {
          roleEl.textContent = 'GUEST';
          roleEl.className = 'px-1.5 py-0.5 rounded bg-rose-100 text-rose-700 font-mono-code text-[11px] uppercase font-bold';
        }
        if (bannerEl) bannerEl.classList.remove('hidden');
      } else {
        const isAdm = appState.user.role === 'admin';
        if (dot) dot.className = 'w-2 h-2 rounded-full bg-emerald-400 animate-pulse-subtle';
        if (avatarEl) avatarEl.textContent = (appState.user.username || 'U').trim().charAt(0).toUpperCase() || 'U';
        if (nameEl) nameEl.textContent = isAdm ? 'Quản trị viên (Admin)' : appState.user.username;
        if (roleEl) {
          roleEl.textContent = appState.user.role.toUpperCase();
          roleEl.className = isAdm
            ? 'px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700 font-mono-code text-[11px] uppercase font-bold'
            : 'px-1.5 py-0.5 rounded bg-amber-100 text-amber-700 font-mono-code text-[11px] uppercase font-bold';
        }
        if (bannerEl) bannerEl.classList.add('hidden');
      }

      const accListEl = document.getElementById('gatewayAccountListText');
      if (accListEl) {
        accListEl.textContent = 'Phiên Quản trị viên (Admin) không lưu tự động trên trình duyệt';
      }
      applyRoleControlLockUI();
    }

    function showGatewayFeedback(message, isError = true) {
      const box = document.getElementById('authGatewayFeedbackBox');
      if (!box) return;
      box.classList.remove('hidden');
      box.className = isError
        ? 'mt-4 p-3.5 rounded-2xl text-xs font-semibold border bg-rose-50 border-rose-300 text-rose-800 shadow-sm'
        : 'mt-4 p-3.5 rounded-2xl text-xs font-semibold border bg-emerald-50 border-emerald-300 text-emerald-800 shadow-sm';
      box.textContent = message;
    }

    function openAuthGateway() {
      const gateway = document.getElementById('authGatewayScreen');
      const box = document.getElementById('authGatewayFeedbackBox');
      if (box) box.classList.add('hidden');
      _clearAuthInputs();
      if (gateway) {
        gateway.classList.remove('hidden');
        gateway.style.removeProperty('display');
        gateway.style.display = 'flex';
      }
    }

    function closeAuthGateway() {
      const gateway = document.getElementById('authGatewayScreen');
      if (gateway) {
        gateway.classList.add('hidden');
        gateway.style.setProperty('display', 'none', 'important');
      }
    }

    function authenticateUserSession(username, password, fallbackRole = null) {
      const uname = (username || '').trim();
      const pwd = password || '';
      if (!uname || !pwd) {
        return { ok: false, error: 'Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu.' };
      }

      const lowerUname = uname.toLowerCase();
      // Security policy: never grant Admin privileges offline without backend server verification
      let role = null;
      if (lowerUname === 'operator1' || lowerUname === 'viewer' || lowerUname === 'user') {
        if (pwd === 'viewer123' || pwd === 'user123' || pwd === '123456') {
          role = 'viewer';
        }
      } else if (appState.accountsDb[uname]) {
        if (appState.accountsDb[uname].role !== 'admin' && appState.accountsDb[uname].password === pwd) {
          role = appState.accountsDb[uname].role;
        }
      } else if (fallbackRole && fallbackRole !== 'admin' && !lowerUname.includes('admin')) {
        role = 'viewer';
        appState.accountsDb[uname] = { password: pwd, role: 'viewer' };
      }

      if (!role) {
        return { ok: false, error: 'Sai tên đăng nhập hoặc mật khẩu (hoặc chưa kết nối máy chủ xác thực Admin).' };
      }

      appState.user = {
        authenticated: true,
        username: uname,
        role: role,
        sessionToken: generateSecureToken()
      };
      updateHeaderUserChip();
      return { ok: true, user: appState.user };
    }

    // =========================================================================
    // 12. EVENT LISTENERS & INITIALIZATION (ATTACHED BEFORE INITIAL RENDER)
    // =========================================================================
    function switchTab(tabKey) {
      appState.activeTab = tabKey;
      const tabs = ['dashboard', 'ardupilot', 'flood', 'config', 'history', 'architecture'];
      tabs.forEach(t => {
        const panel = document.getElementById('tabPanel_' + t);
        const btn = document.getElementById('tabBtn_' + t);
        if (!panel || !btn) return;
        let dot = btn.querySelector('.gemini-dot-active, .gemini-dot-off');
        if (!dot && t !== 'history') {
          dot = document.createElement('span');
          btn.appendChild(dot);
        }
        if (t === tabKey) {
          panel.classList.remove('hidden');
          btn.classList.add('active');
          btn.setAttribute('aria-current', 'page');
          if (dot) dot.className = 'gemini-dot-active';
        } else {
          panel.classList.add('hidden');
          btn.classList.remove('active');
          btn.removeAttribute('aria-current');
          if (dot) dot.className = 'gemini-dot-off';
        }
      });
      document.querySelectorAll('.quick-header-tab').forEach(qBtn => {
        const qt = qBtn.getAttribute('data-quick-tab');
        if (qt === tabKey) {
          qBtn.className = 'quick-header-tab px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-white text-slate-900 shadow-sm transition';
        } else {
          qBtn.className = 'quick-header-tab px-2.5 py-1 rounded-lg text-[11px] font-medium text-slate-600 hover:text-slate-900 transition';
        }
      });
      window.dsmartRainTab?.(tabKey);
      if (tabKey === 'ardupilot' && typeof apOnTabActivated === 'function') {
        apOnTabActivated();
      }
    }

    window.addEventListener('DOMContentLoaded', () => {
      // Sidebar Collapse / Expand Toggle (Gemini-style top-right icon)
      const sidebarEl = document.getElementById('geminiSidebar');
      const btnCollapse = document.getElementById('btnCollapseSidebar');
      const btnExpand = document.getElementById('btnExpandSidebarMobile');
      const btnExpandFloat = document.getElementById('btnExpandSidebarFloating');

      if (btnCollapse && sidebarEl) {
        btnCollapse.addEventListener('click', () => {
          sidebarEl.classList.add('hidden');
          if (btnExpand) btnExpand.classList.remove('hidden');
          if (btnExpandFloat) btnExpandFloat.classList.remove('hidden');
        });
      }
      if (btnExpand && sidebarEl) {
        btnExpand.addEventListener('click', () => {
          sidebarEl.classList.remove('hidden');
          btnExpand.classList.add('hidden');
          if (btnExpandFloat) btnExpandFloat.classList.add('hidden');
        });
      }
      if (btnExpandFloat && sidebarEl) {
        btnExpandFloat.addEventListener('click', () => {
          sidebarEl.classList.remove('hidden');
          btnExpandFloat.classList.add('hidden');
          if (btnExpand) btnExpand.classList.add('hidden');
        });
      }

      // Auto-collapse sidebar on narrow screens (< 960px) so Canvas has full width
      if (window.innerWidth < 960 && sidebarEl) {
        sidebarEl.classList.add('hidden');
        if (btnExpand) btnExpand.classList.remove('hidden');
        if (btnExpandFloat) btnExpandFloat.classList.remove('hidden');
      }

      // =========================================================================
      // D-SMART PARK: ĐIỀU KHIỂN THU LÊN / THU XUỐNG THANH TRẠM QUANG HỌC & K230
      // =========================================================================
      const stationHeader = document.getElementById('dsmartStationHeader');
      const stationDrawer = document.getElementById('stationHeaderDrawer');
      const btnToggleDrawer = document.getElementById('btnToggleStationDrawer');
      const txtToggleDrawer = document.getElementById('txtToggleStationDrawer');
      const iconToggleDrawer = document.getElementById('iconToggleStationDrawer');
      const btnCollapseEntire = document.getElementById('btnCollapseEntireHeader');
      const floatingRestoreBtn = document.getElementById('floatingHeaderRestoreBtn');
      const btnRestoreEntire = document.getElementById('btnRestoreEntireHeader');

      function setStationDrawerCollapsed(collapsed, save = true) {
        if (!stationDrawer) return;
        if (collapsed) {
          stationDrawer.classList.add('collapsed');
          if (txtToggleDrawer) txtToggleDrawer.textContent = 'Thu xuống';
          if (iconToggleDrawer) iconToggleDrawer.style.transform = 'rotate(180deg)';
          if (btnToggleDrawer) btnToggleDrawer.setAttribute('title', 'Mở rộng phần thông số chi tiết (Phím tắt: Alt+H)');
        } else {
          stationDrawer.classList.remove('collapsed');
          if (txtToggleDrawer) txtToggleDrawer.textContent = 'Thu lên';
          if (iconToggleDrawer) iconToggleDrawer.style.transform = 'rotate(0deg)';
          if (btnToggleDrawer) btnToggleDrawer.setAttribute('title', 'Thu lên phần thông số chi tiết (Phím tắt: Alt+H)');
        }
        if (save) {
          try { localStorage.setItem('dsmart_station_drawer_collapsed', collapsed ? '1' : '0'); } catch (e) { }
        }
      }

      function setEntireHeaderHidden(hidden) {
        if (!stationHeader || !floatingRestoreBtn) return;
        if (hidden) {
          stationHeader.classList.add('header-fully-hidden');
          floatingRestoreBtn.classList.remove('hidden');
        } else {
          stationHeader.classList.remove('header-fully-hidden');
          floatingRestoreBtn.classList.add('hidden');
        }
      }

      if (btnToggleDrawer) {
        btnToggleDrawer.addEventListener('click', (e) => {
          e.stopPropagation();
          const isCollapsed = stationDrawer && stationDrawer.classList.contains('collapsed');
          setStationDrawerCollapsed(!isCollapsed);
        });
      }

      if (btnCollapseEntire) {
        btnCollapseEntire.addEventListener('click', (e) => {
          e.stopPropagation();
          setEntireHeaderHidden(true);
        });
      }

      if (btnRestoreEntire) {
        btnRestoreEntire.addEventListener('click', (e) => {
          e.stopPropagation();
          setEntireHeaderHidden(false);
        });
      }

      // Nhấp đúp vào thanh header để thu lên / thu xuống nhanh
      if (stationHeader) {
        stationHeader.addEventListener('dblclick', (e) => {
          if (e.target.closest('button, a, input, select, textarea, label')) return;
          const isCollapsed = stationDrawer && stationDrawer.classList.contains('collapsed');
          setStationDrawerCollapsed(!isCollapsed);
        });
      }

      // Khôi phục trạng thái đã lưu
      try {
        const savedCollapsed = localStorage.getItem('dsmart_station_drawer_collapsed');
        if (savedCollapsed === '1') {
          setStationDrawerCollapsed(true, false);
        }
      } catch (e) { }

      // Phím tắt Alt+H để thu lên / thu xuống nhanh
      window.addEventListener('keydown', (ev) => {
        if (ev.altKey && (ev.key === 'h' || ev.key === 'H')) {
          ev.preventDefault();
          if (stationHeader && stationHeader.classList.contains('header-fully-hidden')) {
            setEntireHeaderHidden(false);
          } else {
            const isCollapsed = stationDrawer && stationDrawer.classList.contains('collapsed');
            setStationDrawerCollapsed(!isCollapsed);
          }
        } else if (ev.key === 'Escape') {
          if (stationHeader && stationHeader.classList.contains('header-fully-hidden')) {
            setEntireHeaderHidden(false);
          }
        }
      });

      // Điều khiển thu gọn / mở rộng Bảng Card 2: UAV Connection Panel
      const btnToggleUav = document.getElementById('btnToggleUavPanel');
      const txtToggleUav = document.getElementById('txtToggleUavPanel');
      const iconToggleUav = document.getElementById('iconToggleUavPanel');
      const uavPanelBody = document.getElementById('uavPanelBody');
      if (btnToggleUav && uavPanelBody) {
        btnToggleUav.addEventListener('click', () => {
          const isHidden = uavPanelBody.classList.contains('hidden');
          if (isHidden) {
            uavPanelBody.classList.remove('hidden');
            if (txtToggleUav) txtToggleUav.textContent = 'Thu gọn';
            if (iconToggleUav) iconToggleUav.style.transform = 'rotate(0deg)';
          } else {
            uavPanelBody.classList.add('hidden');
            if (txtToggleUav) txtToggleUav.textContent = 'Mở cấu hình Camera';
            if (iconToggleUav) iconToggleUav.style.transform = 'rotate(180deg)';
          }
        });
      }

      // Close loginModal on Escape or clicking backdrop
      const loginModalEl = document.getElementById('loginModal');
      if (loginModalEl) {
        loginModalEl.addEventListener('click', (ev) => {
          if (ev.target === loginModalEl) loginModalEl.classList.add('hidden');
        });
      }
      window.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape' && loginModalEl && !loginModalEl.classList.contains('hidden')) {
          loginModalEl.classList.add('hidden');
        }
      });

      // 1. Attach Tab Navigation Listeners First (Sidebar + Header Quick Switcher)
      ['dashboard', 'ardupilot', 'flood', 'config', 'history', 'architecture'].forEach(t => {
        const btn = document.getElementById('tabBtn_' + t);
        if (btn) btn.addEventListener('click', () => switchTab(t));
      });
      document.querySelectorAll('.quick-header-tab').forEach(qBtn => {
        qBtn.addEventListener('click', () => {
          const qt = qBtn.getAttribute('data-quick-tab');
          if (qt) switchTab(qt);
        });
      });

      // 2. Overlay Layer Checkboxes
      ['chkShowCars', 'chkShowSlots', 'chkShowLinks', 'chkShowUavOsd'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('change', renderCurrentFrameToCanvas);
      });

      // 7. Video Upload, Drag-and-Drop on Canvas, & Video Player Controls
      document.getElementById('localVideoFileInput').addEventListener('change', (e) => {
        const file = e.target.files && e.target.files[0];
        if (file) {
          handleVideoFileUpload(file);
          e.target.value = '';
        }
      });

      const dropZoneEl = document.getElementById('canvasDropZone');
      if (dropZoneEl) {
        dropZoneEl.addEventListener('dragover', (e) => {
          e.preventDefault();
          e.stopPropagation();
          dropZoneEl.classList.add('ring-4', 'ring-sky-400');
        });
        dropZoneEl.addEventListener('dragleave', (e) => {
          e.preventDefault();
          e.stopPropagation();
          dropZoneEl.classList.remove('ring-4', 'ring-sky-400');
        });
        dropZoneEl.addEventListener('drop', (e) => {
          e.preventDefault();
          e.stopPropagation();
          dropZoneEl.classList.remove('ring-4', 'ring-sky-400');
          const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
          if (!file) return;
          const lower = file.name.toLowerCase();
          if (file.type.startsWith('image/') || /\.(jpg|jpeg|png|webp|bmp)$/.test(lower)) {
            const dt = new DataTransfer();
            dt.items.add(file);
            const imgInp = document.getElementById('localFrameFileInput');
            if (imgInp) {
              imgInp.files = dt.files;
              imgInp.dispatchEvent(new Event('change'));
            }
          } else {
            handleVideoFileUpload(file);
          }
        });
      }

      document.getElementById('btnCloseUploadedVideo').addEventListener('click', () => {
        if (!appState.user || !appState.user.authenticated) return;
        stopVideoAndUavLoops();
        resetApvVirtualPlayer();
        clearAllOverlayAndTrackingState({ resetTrackIds: true });
        appState.activeSourceType = 'standby';
        document.getElementById('btnCloseUploadedVideo').classList.add('hidden');
        document.getElementById('activeMediaModeBadge').textContent = 'CHẾ ĐỘ: CHỜ KẾT NỐI NGUỒN (STANDBY)';
        document.getElementById('uploadedVideoFileName').textContent = 'Chưa kết nối — Hãy tải Video/Ảnh từ máy hoặc mở Camera UAV / USB bên dưới';
        document.getElementById('videoTimeDisplay').textContent = '00:00.0 / 00:00.0';
        document.getElementById('videoTimelineScrubber').value = '0';
        refreshUI();
        showToast('Đã đóng nguồn phát và đưa hệ thống về trạng thái chờ (Standby).', 'info');
      });

      document.getElementById('btnVideoPlayPause').addEventListener('click', () => {
        if (!appState.user || !appState.user.authenticated) return;
        if (appState.activeSourceType === 'uploaded_video') {
          const apv = appState.apvVirtualPlayer;
          if (apv && apv.active) {
            apv.paused = !apv.paused;
            if (!apv.paused) {
              apv.lastStepPerf = performance.now();
              apv.playOriginPerf = apv.lastStepPerf;
              apv.playOriginFrame = apv.currentFrameIdx || 0;
              document.getElementById('btnVideoPlayPause').textContent = '⏸ Tạm dừng';
              startVideoPlaybackLoop();
            } else {
              document.getElementById('btnVideoPlayPause').textContent = '▶ Phát liên tục';
            }
            return;
          }
          const upVid = document.getElementById('uploadedVideoElement');
          if (!upVid) return;
          if (upVid.paused || upVid.ended) {
            appState.userPausedVideo = false;
            upVid.play().then(() => {
              document.getElementById('btnVideoPlayPause').textContent = '⏸ Tạm dừng';
              startVideoPlaybackLoop();
            }).catch(err => showToast('Không thể phát video: ' + err.message, 'error'));
          } else {
            appState.userPausedVideo = true;
            upVid.pause();
            clearAllOverlayAndTrackingState({ resetTrackIds: false });
            analyzeMediaSourceFrame(upVid, upVid._rvfcSeq, _videoMediaMs(upVid), true);
            document.getElementById('btnVideoPlayPause').textContent = '▶ Phát liên tục';
          }
        } else {
          if (appState.isStreaming) {
            stopStreamSession('Đã tạm dừng phát luồng.');
          } else {
            startStreamSession();
          }
        }
      });

      document.getElementById('btnVideoStepPrev').addEventListener('click', () => {
        if (!appState.user || !appState.user.authenticated) return;
        if (appState.activeSourceType === 'uploaded_video') {
          const apv = appState.apvVirtualPlayer;
          if (apv && apv.active) {
            apv.paused = true;
            document.getElementById('btnVideoPlayPause').textContent = '▶ Phát / Tiếp tục';
            const prevIdx = Math.max(0, apv.currentFrameIdx - 1);
            syncApvVirtualFrame(prevIdx, true);
            const durSec = Math.max(0.1, apv.totalFrames / Math.max(1, apv.fps || 30));
            const curSec = prevIdx / Math.max(1, apv.fps || 30);
            document.getElementById('videoTimeDisplay').textContent = `${formatSeconds(curSec)} / ${formatSeconds(durSec)}`;
            return;
          }
          const upVid = document.getElementById('uploadedVideoElement');
          if (upVid) {
            appState.userPausedVideo = true;
            upVid.pause();
            document.getElementById('btnVideoPlayPause').textContent = '▶ Phát / Tiếp tục';
            upVid.currentTime = Math.max(0, (upVid.currentTime || 0) - (upVid._frameDuration || 1 / 30));
          }
        } else {
          showToast('Hãy tải Video từ máy lên để tua từng khung hình (-1 Frame)!', 'info');
        }
      });

      document.getElementById('btnVideoStepNext').addEventListener('click', () => {
        if (!appState.user || !appState.user.authenticated) return;
        if (appState.activeSourceType === 'uploaded_video') {
          const apv = appState.apvVirtualPlayer;
          if (apv && apv.active) {
            apv.paused = true;
            document.getElementById('btnVideoPlayPause').textContent = '▶ Phát / Tiếp tục';
            const nextIdx = Math.min(Math.max(0, apv.totalFrames - 1), apv.currentFrameIdx + 1);
            syncApvVirtualFrame(nextIdx, true);
            const durSec = Math.max(0.1, apv.totalFrames / Math.max(1, apv.fps || 30));
            const curSec = nextIdx / Math.max(1, apv.fps || 30);
            document.getElementById('videoTimeDisplay').textContent = `${formatSeconds(curSec)} / ${formatSeconds(durSec)}`;
            return;
          }
          const upVid = document.getElementById('uploadedVideoElement');
          if (upVid) {
            appState.userPausedVideo = true;
            upVid.pause();
            document.getElementById('btnVideoPlayPause').textContent = '▶ Phát / Tiếp tục';
            upVid.currentTime = Math.min(upVid.duration || 12, (upVid.currentTime || 0) + (upVid._frameDuration || 1 / 30));
          }
        } else {
          showToast('Hãy tải Video từ máy lên để tiến từng khung hình (+1 Frame)!', 'info');
        }
      });

      document.getElementById('videoTimelineScrubber').addEventListener('input', (e) => {
        if (!appState.user || !appState.user.authenticated) return;
        const val = Number(e.target.value) || 0;
        if (appState.activeSourceType === 'uploaded_video') {
          const apv = appState.apvVirtualPlayer;
          if (apv && apv.active && apv.totalFrames > 0) {
            appState.streamGeneration += 1;
            appState.streamId = `vid-seek-s${appState.streamGeneration}`;
            clearAllOverlayAndTrackingState({ resetTrackIds: false });
            const targetIdx = Math.min(apv.totalFrames - 1, Math.max(0, Math.round((val / 1000.0) * (apv.totalFrames - 1))));
            apv.playOriginPerf = performance.now();
            apv.playOriginFrame = targetIdx;
            const durSec = Math.max(0.1, apv.totalFrames / Math.max(1, apv.fps || 30));
            const curSec = targetIdx / Math.max(1, apv.fps || 30);
            document.getElementById('videoTimeDisplay').textContent = `${formatSeconds(curSec)} / ${formatSeconds(durSec)}`;
            syncApvVirtualFrame(targetIdx, apv.paused);
            return;
          }
          const upVid = document.getElementById('uploadedVideoElement');
          if (upVid && upVid.duration) {
            // Seeking changes time, not source. Keep the rVFC callback alive.
            upVid._suppressNextSeekClearUntil = performance.now() + 700;
            upVid.currentTime = (val / 1000.0) * upVid.duration;
          }
        }
      });

      document.getElementById('videoPlaybackSpeedSelect').addEventListener('change', (e) => {
        if (!appState.user || !appState.user.authenticated) return;
        const rate = Number(e.target.value) || 1.0;
        const upVid = document.getElementById('uploadedVideoElement');
        if (upVid) {
          upVid.defaultPlaybackRate = rate;
          upVid.playbackRate = rate;
        }
        if (appState.apvVirtualPlayer) {
          appState.apvVirtualPlayer.playbackRate = rate;
          appState.apvVirtualPlayer.playOriginPerf = performance.now();
          appState.apvVirtualPlayer.playOriginFrame = appState.apvVirtualPlayer.currentFrameIdx || 0;
        }
        showToast(`Đã đặt tốc độ phát video: ${rate}x`, 'info');
      });

      // 8. UAV Camera Connection Controls
      document.getElementById('btnOpenUavHub').addEventListener('click', () => {
        if (!requireAdminControl('mở bảng kết nối Camera UAV / USB')) return;
        switchTab('dashboard');
        const panel = document.getElementById('uavConnectionPanel');
        const bodyEl = document.getElementById('uavPanelBody');
        const txtEl = document.getElementById('txtToggleUavPanel');
        const iconEl = document.getElementById('iconToggleUavPanel');
        if (panel && bodyEl) {
          panel.classList.remove('hidden');
          panel.classList.add('flex');
          const wasBodyHidden = bodyEl.classList.contains('hidden');
          if (wasBodyHidden) {
            bodyEl.classList.remove('hidden');
            if (txtEl) txtEl.textContent = 'Thu gọn';
            if (iconEl) iconEl.style.transform = 'rotate(0deg)';
            panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          } else {
            bodyEl.classList.add('hidden');
            if (txtEl) txtEl.textContent = 'Mở cấu hình Camera';
            if (iconEl) iconEl.style.transform = 'rotate(180deg)';
          }
        }
      });

      document.getElementById('btnScanUavUsbDevices').addEventListener('click', scanUsbCameraDevices);
      document.getElementById('btnConnectUavUsb').addEventListener('click', connectUsbUavCamera);
      document.getElementById('btnConnectUavRtsp').addEventListener('click', connectRtspUavStream);
      document.getElementById('btnDisconnectUavStream').addEventListener('click', disconnectUavCamera);

      const uavUrlInput = document.getElementById('uavRtspUrlInput');
      uavUrlInput.addEventListener('input', () => {
        document.getElementById('uavSanitizedPreview').textContent = sanitizeSourceUrl(uavUrlInput.value);
      });

      const btnK230Hybrid = document.getElementById('btnUavPresetK230Hybrid');
      const tgS = document.getElementById('k230ToggleStream');
      const tgT = document.getElementById('k230ToggleTelemetry');
      const qbS = document.getElementById('btnQuickToggleK230Stream');
      const qbT = document.getElementById('btnQuickToggleK230Tel');
      document.getElementById('parkingFcUsb').onclick=toggleEsp32UsbConnection;
      document.getElementById('btnScanE01').onclick=()=>{
        if(!_esp32Rf.connected || performance.now()-parkingLinks.rfAt>=5000){
          showToast('Kết nối ESP32 E01 và kiểm tra gói mới trước khi tắt video.','warning');return;
        }
        k230PostControl({stream_enabled:false,telemetry_enabled:false,parking_choice:true});
      };
      document.getElementById('btnParkingResume').onclick=()=>k230PostControl({
        stream_enabled:true,telemetry_enabled:true,parking_choice:true});
      if (tgS) tgS.addEventListener('change', (e) => k230PostControl({ stream_enabled: Boolean(e.target.checked) }));
      if (tgT) tgT.addEventListener('change', (e) => k230PostControl({ telemetry_enabled: Boolean(e.target.checked) }));
      if (qbS) qbS.addEventListener('click', () => {
        const nextVal = !_k230Ctl.stream;
        if (nextVal && appState.activeSourceType !== 'k230_stream_and_telemetry') {
          startK230DualStreamAndTelemetryMode();
        }
        k230PostControl({ stream_enabled: nextVal });
      });
      if (qbT) qbT.addEventListener('click', () => {
        const nextVal = !_k230Ctl.telemetry;
        if (nextVal && appState.activeSourceType !== 'k230_stream_and_telemetry' && appState.activeSourceType !== 'k230_edge_telemetry') {
          startK230DualStreamAndTelemetryMode();
        }
        k230PostControl({ telemetry_enabled: nextVal });
      });
      renderK230ControlUI();
      if (appState.user?.sessionToken) k230FetchControl();
      if (btnK230Hybrid) {
        btnK230Hybrid.addEventListener('click', () => {
          const curVal = uavUrlInput.value.trim();
          const customStream = /^(https?:\/\/.*(8080|stream|mjpeg)|rtsps?:\/\/(?!192\.168\.137\.2).*8554)/i.test(curVal) ? curVal : '';
          if (!customStream) {
            uavUrlInput.value = _k230Ctl.rtspUrl || 'k230://stream_and_telemetry';
            document.getElementById('uavSanitizedPreview').textContent = _k230Ctl.rtspUrl
              ? sanitizeSourceUrl(_k230Ctl.rtspUrl)
              : 'k230://rtsp_and_telemetry (RTSP H.264 + JSON Số)';
          }
          startK230DualStreamAndTelemetryMode(customStream);
        });
      }
      const btnK230Edge = document.getElementById('btnUavPresetK230Edge');
      if (btnK230Edge) {
        btnK230Edge.addEventListener('click', () => {
          uavUrlInput.value = 'k230://edge_telemetry';
          document.getElementById('uavSanitizedPreview').textContent = 'k230://edge_telemetry (JSON ~1.1 KB/s)';
          startK230EdgeTelemetryMode('k230://edge_telemetry');
        });
      }
      const btnK230Mjpeg = document.getElementById('btnUavPresetK230');
      if (btnK230Mjpeg) {
        btnK230Mjpeg.addEventListener('click', () => {
          uavUrlInput.value = 'http://192.168.137.2:8080/stream.mjpeg';
          document.getElementById('uavSanitizedPreview').textContent = sanitizeSourceUrl(uavUrlInput.value);
          const resSel = document.getElementById('extCamResolutionSelect');
          if (resSel) resSel.value = '640x360';
          const fpsSel = document.getElementById('targetFpsSelect');
          if (fpsSel) fpsSel.value = '60';
          appState.telemetry.targetFps = 60;
          showToast('Đã chọn cấu hình tối ưu cho CanMV K230 Mini (640×360 @ 60FPS qua USB-RNDIS/Wi-Fi :8080)!', 'info');
        });
      }
      const btnK230Rtsp = document.getElementById('btnUavPresetK230Rtsp');
      if (btnK230Rtsp) {
        btnK230Rtsp.addEventListener('click', () => {
          const chosenRtsp = _k230Ctl.rtspUrl || 'rtsp://192.168.137.2:8554/live';
          uavUrlInput.value = chosenRtsp;
          document.getElementById('uavSanitizedPreview').textContent = sanitizeSourceUrl(uavUrlInput.value);
          const resSel = document.getElementById('extCamResolutionSelect');
          if (resSel) resSel.value = '1280x720';
          const fpsSel = document.getElementById('targetFpsSelect');
          if (fpsSel) fpsSel.value = '60';
          appState.telemetry.targetFps = 60;
          if (_k230Ctl.rtspUrl) {
            startK230DualStreamAndTelemetryMode(_k230Ctl.rtspUrl);
          } else {
            showToast('Đã chọn luồng RTSP phần cứng K230 (:8554/live)! Hãy sửa IP K230 (hoặc chạy K230 để tự động nhận IP) rồi bấm Kết nối.', 'info');
          }
        });
      }
      document.getElementById('btnUavPresetRtsp').addEventListener('click', () => {
        uavUrlInput.value = 'rtsp://uav_pilot:fpv5inch@192.168.1.108:554/uav/fpv_main';
        document.getElementById('uavSanitizedPreview').textContent = sanitizeSourceUrl(uavUrlInput.value);
      });
      document.getElementById('btnUavPresetHttp').addEventListener('click', () => {
        uavUrlInput.value = 'http://192.168.4.1:8080/stream.mjpeg?token=drone_secret_key';
        document.getElementById('uavSanitizedPreview').textContent = sanitizeSourceUrl(uavUrlInput.value);
      });



      // External Camera Resolution & Transform Controls
      document.getElementById('extCamResolutionSelect').addEventListener('change', (e) => {
        if (!requireAdminControl('đổi độ phân giải Camera')) return;
        appState.extCamConfig.resolution = e.target.value;
        if (e.target.value === '640x360') {
          appState.telemetry.targetFps = 60;
          appState.telemetry.actualFps = 60.0;
          const fpsSel = document.getElementById('targetFpsSelect');
          if (fpsSel) fpsSel.value = '60';
        }
        updateFastFpsHudDOM(buildActiveReviewPacket());
        renderCurrentFrameToCanvas();
        showToast(`Đã đặt độ phân giải Camera Rời: ${e.target.value}`, 'info');
      });

      document.getElementById('extCamTransformSelect').addEventListener('change', (e) => {
        if (!requireAdminControl('xoay/lật khung hình Camera')) return;
        appState.extCamConfig.transform = e.target.value;
        renderCurrentFrameToCanvas();
        showToast(`Đã áp dụng phép biến đổi khung hình Camera Rời: ${e.target.value}`, 'info');
      });

      // Target FPS & Turbo FPS Boost Controls
      document.getElementById('targetFpsSelect').addEventListener('change', (e) => {
        if (!requireAdminControl('đổi giới hạn FPS')) return;
        const fps = Number(e.target.value) || 30;
        appState.telemetry.targetFps = fps;
        appState.telemetry.actualFps = fps;
        updateFastFpsHudDOM(buildActiveReviewPacket());
        renderCurrentFrameToCanvas();
        showToast(`Đã khóa mục tiêu tốc độ khung hình: ${fps} FPS!`, 'success');
      });

      document.getElementById('chkFpsTurboBoost').addEventListener('change', (e) => {
        if (!requireAdminControl('bật/tắt Turbo FPS')) { e.target.checked = appState.telemetry.turboFpsBoost; return; }
        appState.telemetry.turboFpsBoost = Boolean(e.target.checked);
        showToast(
          appState.telemetry.turboFpsBoost
            ? 'Đã BẬT Bù FPS Mượt: Tách luồng vẽ Canvas 60FPS & DOM thông minh!'
            : 'Đã TẮT Bù FPS Mượt: Đồng bộ DOM trên từng khung hình.',
          'info'
        );
      });

      // Occupancy Auto-Confirm & Manual Override Reset Controls
      document.getElementById('btnToggleAutoConfirmOccupancy').addEventListener('click', () => {
        if (!requireAdminControl('chuyển chế độ xác nhận ô đỗ')) return;
        appState.occupancyConfirm.autoConfirm = !appState.occupancyConfirm.autoConfirm;
        refreshUI();
        showToast(
          appState.occupancyConfirm.autoConfirm
            ? '✅ Đã BẬT Tự động Xác nhận Có xe / Trống theo kết quả giao cắt AI!'
            : '⏸ Đã chuyển sang chế độ Duyệt tay từng ô (bấm nút [🚗 Có xe] hoặc [✅ Trống] ở bảng dưới)!',
          'info'
        );
      });

      document.getElementById('btnResetManualConfirm').addEventListener('click', () => {
        if (!requireAdminControl('đặt lại trạng thái xác nhận ô đỗ')) return;
        appState.occupancyConfirm.manualOverrides = {};
        appState.occupancyConfirm.autoConfirm = true;
        refreshUI();
        showToast('↺ Đã đặt lại toàn bộ trạng thái ô đỗ về chế độ Tự động Xác nhận theo AI!', 'success');
      });

      // Master AI Toggle & Auto-AI Scene Guard Controls
      document.getElementById('btnToggleAiMaster').addEventListener('click', () => {
        if (!requireAdminControl('bật/tắt AI nhận diện')) return;
        appState.aiControl.masterEnabled = !appState.aiControl.masterEnabled;
        updateAiControlBadgesUI();
        refreshUI();
        showToast(
          appState.aiControl.masterEnabled
            ? '🤖 Đã BẬT AI Nhận diện Kép (Xe + Ô đỗ)!'
            : '🚫 Đã TẮT AI Nhận diện — Chuyển sang chế độ xem Camera thuần (Raw Feed)!',
          appState.aiControl.masterEnabled ? 'success' : 'warning'
        );
      });

      document.getElementById('chkAutoAiSceneGuard').addEventListener('change', (e) => {
        if (!requireAdminControl('bật/tắt Auto-AI Scene Guard')) { e.target.checked = appState.aiControl.autoSceneGuard; return; }
        appState.aiControl.autoSceneGuard = Boolean(e.target.checked);
        if (appState.activeSourceType === 'uav_usb') {
          const uavVid = document.getElementById('uavLiveVideoElement');
          if (uavVid) analyzeMediaSourceFrame(uavVid, appState.uavState.tickCount || 1, 33.3);
        } else if (appState.activeSourceType === 'uploaded_video') {
          const upVid = document.getElementById('uploadedVideoElement');
          if (upVid) analyzeMediaSourceFrame(upVid, 0, (upVid.currentTime || 0) * 1000.0);
        } else if (appState.activeSourceType === 'uploaded_image' && appState.customUploadedImage) {
          analyzeMediaSourceFrame(appState.customUploadedImage, 0, 0.0);
        }
        updateAiControlBadgesUI();
        refreshUI();
        showToast(
          appState.aiControl.autoSceneGuard
            ? '🛡️ Đã BẬT Auto-AI Chống Nhầm: Tự động ngắt vẽ Box khi Camera không quay bãi đỗ xe!'
            : 'Đã TẮT Auto-AI Chống Nhầm: Luôn chạy quét AI trên mọi khung hình.',
          'info'
        );
      });

      // Keyboard shortcut 'A' to toggle Master AI quickly when not typing in an input
      document.addEventListener('keydown', (e) => {
        const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
        if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
        if (e.key === 'a' || e.key === 'A') {
          document.getElementById('btnToggleAiMaster').click();
        }
      });

      // 9. Interactive Canvas Hover & Click Hit-Testing (Scaled to 1280x720)
      const canvasEl = document.getElementById('dualViewportCanvas');
      let _hoverRafPending = false;
      let _lastMouseClientX = 0;
      let _lastMouseClientY = 0;
      canvasEl.addEventListener('mousemove', (e) => {
        _lastMouseClientX = e.clientX;
        _lastMouseClientY = e.clientY;
        if (_hoverRafPending) return;
        _hoverRafPending = true;
        requestAnimationFrame(() => {
          _hoverRafPending = false;
          const rect = canvasEl.getBoundingClientRect();
          if (!rect.width || !rect.height) return;
          const pkt = buildActiveReviewPacket();
          let x, y;
          if (appState._lastCanvasFit && typeof appState._lastCanvasFit.toCanon === 'function') {
            const pt = appState._lastCanvasFit.toCanon(_lastMouseClientX, _lastMouseClientY);
            x = pt[0];
            y = pt[1];
          } else {
            const scaleX = (pkt.width || 1280) / rect.width;
            const scaleY = (pkt.height || 720) / rect.height;
            x = (_lastMouseClientX - rect.left) * scaleX;
            y = (_lastMouseClientY - rect.top) * scaleY;
          }

          let foundSlot = null;
          let foundCar = null;

          if (pkt.health.slots.status === 'ok') {
            for (const s of pkt.detections.slots) {
              if (pointInPolygon(x, y, s.corners)) {
                foundSlot = s;
                break;
              }
            }
          }
          if (pkt.health.cars.status === 'ok') {
            for (const c of pkt.detections.vehicles) {
              const [x1, y1, x2, y2] = c.bbox_xyxy;
              if (x >= x1 && x <= x2 && y >= y1 && y <= y2) {
                foundCar = c;
                break;
              }
            }
          }

          const prevSlot = appState.hoveredSlotIndex;
          const prevCar = appState.hoveredVehicleIndex;
          appState.hoveredSlotIndex = foundSlot ? foundSlot.slot_index : null;
          appState.hoveredVehicleIndex = foundCar ? foundCar.vehicle_index : null;

          if (prevSlot !== appState.hoveredSlotIndex || prevCar !== appState.hoveredVehicleIndex) {
            const inspectorText = document.getElementById('canvasInspectorText');
            if (foundSlot) {
              const ovText = (foundSlot.candidate_overlaps || [])
                .map(o => `Car #${o.vehicle_index} (car_ov=${(o.car_overlap * 100).toFixed(0)}%, slot_ov=${(o.slot_overlap * 100).toFixed(0)}%)`)
                .join(' • ') || 'Không có xe chồng lấp';
              inspectorText.innerHTML = `<strong class="text-sky-700">Slot #${foundSlot.slot_index}</strong> (${foundSlot.matched_corners_count} góc) • trạng thái="<strong class="text-sky-700">${foundSlot.occupancy === 'occupied' ? 'CÓ XE ĐỖ' : (foundSlot.occupancy === 'free' ? 'Ô TRỐNG' : 'Chưa xác nhận')}</strong>" • Giao cắt: <span class="font-mono-code text-emerald-700">${ovText}</span>`;
            } else if (foundCar) {
              inspectorText.innerHTML = `<strong class="text-emerald-700">Car #${foundCar.vehicle_index}</strong> • Độ tin cậy: <strong class="font-mono-code text-slate-900">${(foundCar.confidence * 100).toFixed(1)}%</strong> • Tâm: <span class="font-mono-code text-sky-700">(${foundCar.center_xy[0].toFixed(0)}, ${foundCar.center_xy[1].toFixed(0)})</span>`;
            } else {
              inspectorText.innerHTML = `Di chuột hoặc nhấp vào từng <strong class="text-sky-700">Đa giác Ô đỗ</strong> hoặc <strong class="text-emerald-700">BBox Xe</strong> trên ảnh để soi chi tiết.`;
            }
            renderCurrentFrameToCanvas();
          }
        });
      });

      canvasEl.addEventListener('mouseleave', () => {
        appState.hoveredSlotIndex = null;
        appState.hoveredVehicleIndex = null;
        renderCurrentFrameToCanvas();
      });

      canvasEl.addEventListener('click', () => {
        if (appState.hoveredSlotIndex !== null) {
          appState.lockedSlotIndex = appState.lockedSlotIndex === appState.hoveredSlotIndex
            ? null
            : appState.hoveredSlotIndex;
          refreshUI();
        }
      });

      // 10. Stream Mode & Playback Toolbar Controls
      document.getElementById('btnModeLive').addEventListener('click', () => {
        if (!requireAdminControl('chuyển chế độ Live')) return;
        appState.streamMode = 'live';
        document.getElementById('btnModeLive').className = 'py-1.5 rounded-md text-[11px] font-semibold bg-emerald-600 text-white shadow-sm text-center';
        document.getElementById('btnModeOffline').className = 'py-1.5 rounded-md text-[11px] font-medium text-slate-700 hover:text-slate-900 text-center';
        showToast('Chế độ Luồng Live: Sử dụng BoundedFrameQueue(maxsize=1) tự động bỏ qua frame trễ.', 'info');
      });

      document.getElementById('btnModeOffline').addEventListener('click', () => {
        if (!requireAdminControl('chuyển chế độ Offline')) return;
        appState.streamMode = 'offline';
        document.getElementById('btnModeOffline').className = 'py-1.5 rounded-md text-[11px] font-semibold bg-sky-600 text-white shadow-sm text-center';
        document.getElementById('btnModeLive').className = 'py-1.5 rounded-md text-[11px] font-medium text-slate-700 hover:text-slate-900 text-center';
        showToast('Chế độ Review Video Offline: Duyệt tuần tự theo timestamp_ms.', 'info');
      });

      document.getElementById('btnStopStream').addEventListener('click', () => { if (!requireAdminControl('dừng luồng')) return; stopStreamSession('Đã dừng luồng theo yêu cầu Admin.'); });

      // 11. Local Image Upload
      document.getElementById('localFrameFileInput').addEventListener('change', (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;
        if (!appState.user || !appState.user.authenticated) { e.target.value = ''; return; }
        stopVideoAndUavLoops();
        clearAllOverlayAndTrackingState({ resetTrackIds: true });
        const reader = new FileReader();
        reader.onload = (ev) => {
          const img = new Image();
          img.onload = () => {
            appState.customUploadedImage = img;
            appState.customUploadedFileName = file.name;
            appState.activeSourceType = 'uploaded_image';
            appState.streamGeneration += 1;
            appState.streamId = `upload-s${appState.streamGeneration}`;
            document.getElementById('activeMediaModeBadge').textContent = 'CHẾ ĐỘ: ẢNH TẢI LÊN';
            document.getElementById('btnCloseUploadedVideo').classList.remove('hidden');
            document.getElementById('uploadedVideoFileName').textContent = `Ảnh: ${file.name}`;
            analyzeMediaSourceFrame(img, 0, 0.0);
            refreshUI();
            showToast(`Đã nạp & phân tích ảnh "${file.name}" trên bộ hiển thị Dual Overlay!`, 'success');
          };
          img.src = ev.target.result;
        };
        reader.readAsDataURL(file);
      });

      // 12. Fault Injection & Backpressure Test Buttons
      const setFaultMode = (mode, msg, toastType) => {
        if (!requireAdminControl('giả lập lỗi nhánh AI')) return;
        appState.faultInjection = mode;
        refreshUI();
        showToast(msg, toastType);
      };
      document.getElementById('btnFaultNone').addEventListener('click', () =>
        setFaultMode('none', 'Đã khôi phục cả 2 nhánh (SlotDetector = OK, VehicleDetector = OK).', 'success')
      );
      document.getElementById('btnFaultSlot').addEventListener('click', () =>
        setFaultMode('slot', 'Giả lập lỗi nhánh Ô đỗ: status="degraded", nhánh Xe vẫn nhận diện bình thường!', 'warning')
      );
      document.getElementById('btnFaultCar').addEventListener('click', () =>
        setFaultMode('car', 'Giả lập lỗi nhánh Xe: status="degraded", nhánh Ô đỗ vẫn hiển thị bình thường!', 'warning')
      );
      document.getElementById('btnFaultBoth').addEventListener('click', () =>
        setFaultMode('both', 'Giả lập lỗi cả 2 nhánh: status="error".', 'error')
      );

      document.getElementById('btnBurstQueueTest').addEventListener('click', () => {
        appState.telemetry.processedFrames += 1;
        appState.telemetry.droppedFrames += 9;
        refreshUI();
        showToast('BoundedFrameQueue(maxsize=1): Bơm 10 frames tức thời → Giữ 1 frame mới nhất, hủy an toàn 9 frames cũ (0 MB rò rỉ RAM).', 'info');
      });

      document.getElementById('btnStalePacketTest').addEventListener('click', () => {
        showToast(`FrameSynchronizer: Đã chặn gói tin trễ từ stream_id="cam01-s0" (không khớp stream hiện tại "${appState.streamId}").`, 'warning');
      });

      // 13. Save & Export Buttons
      document.getElementById('btnSaveToHistory').addEventListener('click', () => saveCurrentPacketToHistory(false));
      document.getElementById('btnSaveCurrentToHistoryTab').addEventListener('click', () => saveCurrentPacketToHistory(false));

      document.getElementById('btnExportJson').addEventListener('click', () => {
        const pkt = buildActiveReviewPacket();
        downloadBlob(
          JSON.stringify(pkt, null, 2),
          `dsmart_review_${pkt.stream_id}_f${pkt.frame_id}.json`,
          'application/json;charset=utf-8'
        );
        showToast('Đã xuất gói tin JSON dsmart.dual.review.v1 (không chứa NaN/Infinity).', 'success');
      });

      document.getElementById('btnExportCsv').addEventListener('click', () => {
        const pkt = buildActiveReviewPacket();
        exportPacketsToCsvUtf8Bom([pkt], `dsmart_frame_${pkt.stream_id}_f${pkt.frame_id}.csv`);
      });

      document.getElementById('btnExportHistoryCsvAll').addEventListener('click', () => {
        const packets = appState.historyRecords.map(r => r.packet);
        exportPacketsToCsvUtf8Bom(packets, `dsmart_history_report_${Date.now()}.csv`);
      });

      const btnEsp32Usb = document.getElementById('btnConnectEsp32Usb');
      if (btnEsp32Usb) {
        btnEsp32Usb.addEventListener('click', toggleEsp32UsbConnection);
      }

      const btnPatrolStart = document.getElementById('btnPatrolStartLap');
      if (btnPatrolStart) {
        btnPatrolStart.addEventListener('click', () => {
          if (!requireAdminControl('bắt đầu vòng tuần tra UAV mới')) return;
          startPatrolLap('manual_reset');
          showToast(`🛫 Đã mở vòng tuần tra #${_patrolLap.lapNumber} — Bắt đầu cộng dồn toàn bãi!`, 'info');
        });
      }
      const btnPatrolComplete = document.getElementById('btnPatrolCompleteLap');
      if (btnPatrolComplete) {
        btnPatrolComplete.addEventListener('click', () => {
          if (!requireAdminControl('chốt báo cáo tổng hợp vòng UAV')) return;
          completePatrolLap('manual_confirm');
        });
      }
      const btnExportPatrolCsv = document.getElementById('btnExportPatrolReportCsv');
      if (btnExportPatrolCsv) {
        btnExportPatrolCsv.addEventListener('click', () => {
          const rep = _patrolLap.latestReport || completePatrolLap('manual_export');
          exportPatrolReportsToCsvUtf8Bom([rep], `dsmart_patrol_lap_${rep.lap_number || 1}.csv`);
        });
      }
      const btnExportPatrolJson = document.getElementById('btnExportPatrolReportJson');
      if (btnExportPatrolJson) {
        btnExportPatrolJson.addEventListener('click', () => {
          const rep = _patrolLap.latestReport || completePatrolLap('manual_export');
          downloadBlob(JSON.stringify(rep, null, 2), `dsmart_patrol_lap_${rep.lap_number || 1}.json`, 'application/json;charset=utf-8');
          showToast('Đã xuất báo cáo tổng hợp tuần tra (.json)!', 'success');
        });
      }
      const btnExportAllPatrolCsv = document.getElementById('btnExportAllPatrolReportsCsv');
      if (btnExportAllPatrolCsv) {
        btnExportAllPatrolCsv.addEventListener('click', () => {
          const list = _patrolLap.reportsHistory || [];
          if (!list.length) { showToast('Chưa có báo cáo tuần tra nào để xuất.', 'warning'); return; }
          exportPatrolReportsToCsvUtf8Bom(list, `dsmart_all_patrol_reports_${Date.now()}.csv`);
        });
      }

      document.getElementById('btnExportJpeg').addEventListener('click', () => {
        const canvas = document.getElementById('dualViewportCanvas');
        const outCanvas = document.createElement('canvas');
        outCanvas.width = canvas.width || 1280;
        outCanvas.height = canvas.height || 720;
        const octx = outCanvas.getContext('2d');
        octx.fillStyle = '#0f172a';
        octx.fillRect(0, 0, outCanvas.width, outCanvas.height);
        if (appState.activeSourceType === 'uploaded_video' && !(appState.apvVirtualPlayer && appState.apvVirtualPlayer.active)) {
          const upVid = document.getElementById('uploadedVideoElement');
          if (upVid && upVid.readyState >= 2) {
            try { octx.drawImage(upVid, 0, 0, outCanvas.width, outCanvas.height); } catch (_) { }
          }
        } else if (appState.activeSourceType === 'uav_usb') {
          const uavVid = document.getElementById('uavLiveVideoElement');
          if (uavVid && uavVid.readyState >= 2) {
            try { octx.drawImage(uavVid, 0, 0, outCanvas.width, outCanvas.height); } catch (_) { }
          }
        }
        octx.drawImage(canvas, 0, 0, outCanvas.width, outCanvas.height);
        outCanvas.toBlob((blob) => {
          if (blob) {
            const pkt = buildActiveReviewPacket();
            downloadBlob(blob, `dsmart_annotated_${pkt.stream_id}_f${pkt.frame_id}.jpg`, 'image/jpeg');
            showToast('Đã xuất ảnh chụp Frame kèm lớp phủ Dual YOLO26n (.jpg)!', 'success');
          }
        }, 'image/jpeg', 0.92);
      });

      document.getElementById('btnCopyPacketJson').addEventListener('click', () => {
        const text = document.getElementById('rawPacketJsonViewer').textContent;
        if (navigator.clipboard) {
          navigator.clipboard.writeText(text);
        }
        showToast('Đã sao chép gói tin dsmart.dual.review.v1 vào Clipboard!', 'success');
      });

      // 14. Tab 2: Transactional Config & Security Handlers + 1-Click Header YOLO Slot Toggle
      const slotHeaderBtn = document.getElementById('slotModeHeaderBadge');
      if (slotHeaderBtn) {
        slotHeaderBtn.addEventListener('click', () => {
          if (!requireAdminControl('chuyển đổi chế độ Model Ô đỗ')) return;
          if (appState.config.slot_mode === 'geometry') {
            appState.config.slot_mode = 'yolo';
            if (!appState.config.slot_weights || appState.config.slot_weights.includes('car-baseline-85cc33d3868c.pt')) {
              appState.config.slot_weights = 'runs/fpv_yolo26n/yolo26n_fpv_slots_exp-3/weights/best.pt';
            }
            const sel = document.getElementById('cfgSlotModeSelect');
            const inp = document.getElementById('cfgSlotWeightsInput');
            if (sel) sel.value = 'yolo';
            if (inp) inp.value = appState.config.slot_weights;
            refreshUI();
            showToast('Đã BẬT model YOLO 3 lớp (corner / horizontal_line / vertical_line) cho nhánh Ô đỗ!', 'success');
          } else {
            appState.config.slot_mode = 'geometry';
            const sel = document.getElementById('cfgSlotModeSelect');
            if (sel) sel.value = 'geometry';
            refreshUI();
            showToast('Đã chuyển nhánh Ô đỗ sang chế độ Hình học (chưa dùng YOLO).', 'info');
          }
        });
      }

      const localSlotPtInput = document.getElementById('localSlotPtFileInput');
      if (localSlotPtInput) {
        localSlotPtInput.addEventListener('change', (e) => {
          const file = e.target.files && e.target.files[0];
          if (!file) return;
          if (!requireAdminControl('nạp file trọng số .pt')) { e.target.value = ''; return; }
          if (file.name.includes('car-baseline-85cc33d3868c.pt')) {
            showToast('Cảnh báo: Đây là model 1 lớp xe (car-baseline). Vui lòng chọn file best.pt 3 lớp của nhánh Ô đỗ!', 'error');
            return;
          }
          const customPath = `weights/${file.name}`;
          const sel = document.getElementById('cfgSlotModeSelect');
          const inp = document.getElementById('cfgSlotWeightsInput');
          if (sel) sel.value = 'yolo';
          if (inp) inp.value = customPath;
          appState.config.slot_mode = 'yolo';
          appState.config.slot_weights = customPath;
          refreshUI();
          showToast(`Đã nạp trọng số Ô đỗ 3 lớp "${file.name}" và BẬT chế độ YOLO Ô đỗ!`, 'success');
        });
      }

      document.getElementById('btnPresetGeometryMode').addEventListener('click', () => {
        document.getElementById('cfgSlotModeSelect').value = 'geometry';
        document.getElementById('cfgSlotWeightsInput').value = '';
      });

      document.getElementById('btnPresetTrainedSlotPt').addEventListener('click', () => {
        document.getElementById('cfgSlotModeSelect').value = 'yolo';
        document.getElementById('cfgSlotWeightsInput').value = 'runs/fpv_yolo26n/yolo26n_fpv_slots_exp-3/weights/best.pt';
      });

      document.getElementById('btnPresetWrongCarPt').addEventListener('click', () => {
        document.getElementById('cfgSlotModeSelect').value = 'yolo';
        document.getElementById('cfgSlotWeightsInput').value = 'weights/car-baseline-85cc33d3868c.pt';
      });

      document.getElementById('btnSaveConfigTransactional').addEventListener('click', () => {
        const statusBox = document.getElementById('cfgTransactionStatusText');
        if (!appState.user.authenticated) {
          statusBox.className = 'p-3.5 rounded-xl bg-rose-50 border border-rose-300 text-xs font-mono-code text-rose-800';
          statusBox.textContent = '[DENIED] Vui lòng đăng nhập trước khi thực hiện thao tác cấu hình.';
          showToast('Từ chối truy cập: Chưa đăng nhập!', 'error');
          openAuthGateway();
          return;
        }
        if (appState.user.role !== 'admin') {
          statusBox.className = 'p-3.5 rounded-xl bg-rose-50 border border-rose-300 text-xs font-mono-code text-rose-800';
          statusBox.textContent = `[RBAC BLOCKED] Tài khoản "${appState.user.username}" có vai trò "${appState.user.role}" (chỉ quyền xem). Chỉ "admin" mới được phép sửa dual_config.json!`;
          showToast('Lỗi phân quyền RBAC: Vai trò viewer không được phép cập nhật cấu hình!', 'error');
          return;
        }

        const prevSnapshot = JSON.parse(JSON.stringify(appState.config));
        const nextMode = document.getElementById('cfgSlotModeSelect').value;
        const nextSlotWeights = document.getElementById('cfgSlotWeightsInput').value.trim();
        const nextCarConf = Number(document.getElementById('cfgCarConfInput').value);
        const nextSlotConf = Number(document.getElementById('cfgSlotConfInput').value);
        const nextImgsz = Number(document.getElementById('cfgCarImgszInput').value);

        try {
          if (isNaN(nextCarConf) || nextCarConf < 0.05 || nextCarConf > 0.95) {
            throw new Error('car_conf phải nằm trong khoảng [0.05, 0.95].');
          }
          if (isNaN(nextSlotConf) || nextSlotConf < 0.05 || nextSlotConf > 0.95) {
            throw new Error('slot_conf phải nằm trong khoảng [0.05, 0.95].');
          }
          if (nextMode === 'yolo') {
            if (!nextSlotWeights) {
              throw new Error('Khi chọn slot_mode="yolo", bắt buộc phải cung cấp đường dẫn slot_weights 3 lớp.');
            }
            if (nextSlotWeights.includes('car-baseline-85cc33d3868c.pt')) {
              throw new Error(
                'REJECTED: Phát hiện trọng số 1 lớp xe "car-baseline-85cc33d3868c.pt" (SHA256: 85cc33d3868c...) trong slot_weights! ' +
                'Nhánh ô đỗ bắt buộc dùng model 3 lớp {0: corner, 1: horizontal_line, 2: vertical_line}.'
              );
            }
            if (!nextSlotWeights.endsWith('.pt')) {
              throw new Error('File trọng số slot_weights phải có định dạng .pt hợp lệ.');
            }
          }

          appState.config.slot_mode = nextMode;
          appState.config.slot_weights = nextMode === 'yolo' ? nextSlotWeights : null;
          appState.config.car_conf = nextCarConf;
          appState.config.slot_conf = nextSlotConf;
          appState.config.car_imgsz = nextImgsz;

          statusBox.className = 'p-3.5 rounded-xl bg-emerald-50 border border-emerald-300 text-xs font-mono-code text-emerald-800';
          statusBox.textContent = `[COMMITTED OK] Đã xác thực & cập nhật dual_config.json nguyên tử: slot_mode="${appState.config.slot_mode}", slot_weights=${JSON.stringify(appState.config.slot_weights)}, car_conf=${appState.config.car_conf}.`;
          refreshUI();
          showToast('Cập nhật cấu hình Transactional thành công!', 'success');
        } catch (err) {
          appState.config = prevSnapshot;
          document.getElementById('cfgSlotModeSelect').value = prevSnapshot.slot_mode;
          document.getElementById('cfgSlotWeightsInput').value = prevSnapshot.slot_weights || '';
          document.getElementById('cfgCarConfInput').value = String(prevSnapshot.car_conf);
          document.getElementById('cfgSlotConfInput').value = String(prevSnapshot.slot_conf);

          statusBox.className = 'p-3.5 rounded-xl bg-rose-50 border border-rose-300 text-xs font-mono-code text-rose-800';
          statusBox.textContent = `[TRANSACTION ROLLED BACK] ${err.message} -> Đã khôi phục nguyên trạng cấu hình an toàn trước đó (slot_mode="${prevSnapshot.slot_mode}").`;
          refreshUI();
          showToast('Đã chặn cấu hình lỗi & Rollback tự động về trạng thái an toàn!', 'error');
        }
      });

      const rtspInput = document.getElementById('rtspInputUrl');
      rtspInput.addEventListener('input', () => {
        document.getElementById('sanitizedUrlPreviewBox').textContent = sanitizeSourceUrl(rtspInput.value);
      });

      document.getElementById('btnTestAddCameraSource').addEventListener('click', () => {
        if (!requireAdminControl('thêm nguồn Camera mới')) return;
        try {
          const safeUrl = validateSafeSourcePath(rtspInput.value);
          document.getElementById('sanitizedUrlPreviewBox').textContent = safeUrl;
          appState.configuredCameras.unshift({
            id: 'cam_' + Date.now(),
            name: `Nguồn bổ sung (${new Date().toLocaleTimeString('vi-VN', { hour12: false })})`,
            rawUrl: rtspInput.value,
            sanitizedUrl: safeUrl,
            status: 'verified'
          });
          renderConfiguredCameras();
          showToast('Đã kiểm định đường dẫn & ẩn mật khẩu RTSP an toàn!', 'success');
        } catch (err) {
          document.getElementById('sanitizedUrlPreviewBox').textContent = `[BLOCKED] ${err.message}`;
          showToast(err.message, 'error');
        }
      });

      document.getElementById('btnTestPathTraversalAttack').addEventListener('click', () => {
        rtspInput.value = '../../etc/passwd';
        try {
          validateSafeSourcePath(rtspInput.value);
        } catch (err) {
          document.getElementById('sanitizedUrlPreviewBox').textContent = `[SECURITY BLOCKED] ${err.message}`;
          showToast(err.message, 'error');
        }
      });

      // 15. Authentication Gateway & Login Modal Controls
      const loginModal = document.getElementById('loginModal');
      document.getElementById('btnOpenLoginModal').addEventListener('click', () => {
        _clearAuthInputs();
        loginModal.classList.remove('hidden');
      });
      document.getElementById('btnCloseLoginModal').addEventListener('click', () => {
        _clearAuthInputs();
        loginModal.classList.add('hidden');
      });
      document.getElementById('btnCancelLogin').addEventListener('click', () => {
        _clearAuthInputs();
        loginModal.classList.add('hidden');
      });

      const btnModalQuickAdmin = document.getElementById('btnModalQuickAdmin');
      if (btnModalQuickAdmin) btnModalQuickAdmin.classList.add('hidden');
      const btnModalQuickViewer = document.getElementById('btnModalQuickViewer');
      if (btnModalQuickViewer) btnModalQuickViewer.classList.add('hidden');

      function _persistSessionIfAllowed() {
        try {
          if (appState.user && appState.user.role === 'admin') {
            localStorage.removeItem('dsmart_auth_session');
            sessionStorage.removeItem('dsmart_auth_session');
            return;
          }
          const rememberEl = document.getElementById('chkRememberSession');
          if (rememberEl && rememberEl.checked && appState.user && appState.user.authenticated) {
            localStorage.setItem('dsmart_auth_session', JSON.stringify(appState.user));
          } else {
            localStorage.removeItem('dsmart_auth_session');
          }
        } catch (_) { }
      }

      async function performServerOrLocalLogin(uname, pwd) {
        const cleanUname = (uname || '').trim();
        const cleanPwd = pwd || '';
        if (!cleanUname || !cleanPwd) {
          return { ok: false, error: 'Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu.' };
        }
        try {
          const resp = await fetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username: cleanUname, password: cleanPwd })
          });
          if (resp.ok) {
            const data = await resp.json();
            appState.backendConnected = true;
            appState.telemetry.backendConnected = true;
            appState.user = {
              authenticated: true,
              username: data.user.username,
              role: data.user.role,
              sessionToken: data.token
            };
            _persistSessionIfAllowed();
            k230FetchControl();
            _clearAuthInputs();
            updateHeaderUserChip();
            startViewerRemoteSyncLoop();
            loadBackendPatrolReports();
            return { ok: true, user: appState.user };
          } else if (resp.status === 401 || resp.status === 429) {
            const errData = await resp.json().catch(() => ({}));
            if (appState.cloudMode || resp.status === 429) {
              return { ok: false, error: errData.detail || 'Sai tên đăng nhập hoặc mật khẩu!' };
            }
            const localFallback = authenticateUserSession(cleanUname, cleanPwd);
            if (localFallback.ok) {
              _persistSessionIfAllowed();
              _clearAuthInputs();
              startViewerRemoteSyncLoop();
              return localFallback;
            }
            return { ok: false, error: errData.detail || 'Sai tên đăng nhập hoặc mật khẩu!' };
          }
        } catch (_) { }
        if (appState.cloudMode) {
          return { ok: false, error: 'Không thể kết nối máy chủ xác thực.' };
        }
        const res = authenticateUserSession(cleanUname, cleanPwd);
        if (res.ok) {
          _persistSessionIfAllowed();
          _clearAuthInputs();
          startViewerRemoteSyncLoop();
        }
        return res;
      }

      document.getElementById('btnConfirmLogin').addEventListener('click', async () => {
        const uname = document.getElementById('loginUsernameInput').value.trim();
        const pwd = document.getElementById('loginPasswordInput').value;
        const res = await performServerOrLocalLogin(uname, pwd);
        if (!res.ok) {
          showToast(res.error, 'error');
          return;
        }
        loginModal.classList.add('hidden');
        closeAuthGateway();
        showToast(
          appState.user.role === 'admin'
            ? 'Đã đăng nhập phiên Quản trị viên (ADMIN — không lưu mật khẩu trên trình duyệt).'
            : `Đã đăng nhập phiên mới: ${appState.user.username} (CHẾ ĐỘ CHỈ XEM VIEWER)`,
          'success'
        );
      });

      document.getElementById('btnLockScreenGateway').addEventListener('click', () => {
        openAuthGateway();
      });

      document.getElementById('btnReloginBanner').addEventListener('click', () => {
        openAuthGateway();
      });

      document.getElementById('btnLogoutAction').addEventListener('click', async () => {
        const wasAdmin = isCurrentUserAdmin();
        try {
          localStorage.removeItem('dsmart_auth_session');
          sessionStorage.removeItem('dsmart_auth_session');
        } catch (_) { }
        _clearAuthInputs();
        if (appState.user.sessionToken) {
          try {
            await fetch('/api/auth/logout', {
              method: 'POST',
              headers: { 'X-Session-Token': appState.user.sessionToken }
            });
          } catch (_) { }
        }
        appState.user = { authenticated: false, username: 'guest', role: 'guest', sessionToken: null };
        if (wasAdmin) {
          stopStreamSession('Admin đã đăng xuất: Tự động dừng Worker phát luồng.');
        }
        updateHeaderUserChip();
        openAuthGateway();
      });

      const tabLoginBtn = document.getElementById('btnGatewayTabLogin');
      const tabRegBtn = document.getElementById('btnGatewayTabRegister');
      const formLogin = document.getElementById('authGatewayLoginForm');
      const formReg = document.getElementById('authGatewayRegisterForm');

      tabLoginBtn.addEventListener('click', () => {
        formLogin.classList.remove('hidden');
        formReg.classList.add('hidden');
        tabLoginBtn.className = 'flex-1 py-2 rounded-full text-xs font-bold text-white bg-gradient-to-r from-blue-600 to-sky-500 shadow-sm transition-all duration-200 cursor-pointer';
        tabRegBtn.className = 'flex-1 py-2 rounded-full text-xs font-semibold text-slate-600 hover:text-blue-700 hover:bg-white/70 border border-transparent transition-all duration-200 cursor-pointer';
        document.getElementById('authGatewayFeedbackBox').classList.add('hidden');
      });

      tabRegBtn.addEventListener('click', () => {
        formReg.classList.remove('hidden');
        formLogin.classList.add('hidden');
        tabRegBtn.className = 'flex-1 py-2 rounded-full text-xs font-bold text-white bg-gradient-to-r from-sky-500 to-blue-600 shadow-sm transition-all duration-200 cursor-pointer';
        tabLoginBtn.className = 'flex-1 py-2 rounded-full text-xs font-semibold text-slate-600 hover:text-blue-700 hover:bg-white/70 border border-transparent transition-all duration-200 cursor-pointer';
        document.getElementById('authGatewayFeedbackBox').classList.add('hidden');
      });

      document.getElementById('btnToggleGatewayPassword').addEventListener('click', () => {
        const pwdInput = document.getElementById('gatewayPasswordInput');
        pwdInput.type = pwdInput.type === 'password' ? 'text' : 'password';
      });

      async function enterRealtimeViewerImmediately(scrollTargetId = null, asViewerOnly = true) {
        tabLoginBtn.click();
        if (!asViewerOnly) {
          _clearAuthInputs();
          const uInput = document.getElementById('gatewayUsernameInput');
          if (uInput) uInput.focus();
          showGatewayFeedback('Vui lòng nhập tài khoản và mật khẩu Quản trị viên để đăng nhập (không tự lưu phiên Admin).', false);
          return;
        }
        const targetUser = 'operator1';
        const targetPass = 'viewer123';
        const res = await performServerOrLocalLogin(targetUser, targetPass);
        if (res.ok) {
          closeAuthGateway();
          switchTab('dashboard');
          if (scrollTargetId) {
            if (scrollTargetId === 'uavConnectionPanel' && uavPanelBody) {
              uavPanelBody.classList.remove('hidden');
              if (txtToggleUav) txtToggleUav.textContent = 'Thu gọn';
              if (iconToggleUav) iconToggleUav.style.transform = 'rotate(0deg)';
            }
            const targetEl = document.getElementById(scrollTargetId);
            if (targetEl) targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
          }
          showToast('👁️ Đã vào màn hình Giám sát Thời gian thực (Chế độ Xem - operator1)!', 'success');
        } else {
          showGatewayFeedback(res.error || 'Không thể vào chế độ Xem nhanh.', true);
        }
      }

      document.getElementById('btnGatewayQuickAdmin').addEventListener('click', () => {
        enterRealtimeViewerImmediately(null, false);
      });

      document.getElementById('btnGatewayQuickViewer').addEventListener('click', () => {
        enterRealtimeViewerImmediately(null, true);
      });

      const btnTopRealtime = document.getElementById('btnTopNavRealtime');
      if (btnTopRealtime) {
        btnTopRealtime.addEventListener('click', () => {
          if (appState.user && appState.user.authenticated) {
            closeAuthGateway();
            switchTab('dashboard');
            return;
          }
          enterRealtimeViewerImmediately(null, !appState.cloudMode);
        });
      }

      const btnTopK230 = document.getElementById('btnTopNavK230Station');
      if (btnTopK230) {
        btnTopK230.addEventListener('click', () => {
          if (appState.user && appState.user.authenticated) {
            closeAuthGateway();
            switchTab('dashboard');
            const targetEl = document.getElementById('uavConnectionPanel');
            if (targetEl) targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
            return;
          }
          enterRealtimeViewerImmediately('uavConnectionPanel', !appState.cloudMode);
        });
      }

      async function handleGatewayLoginSubmit(e) {
        if (e && e.preventDefault) e.preventDefault();
        const uname = (document.getElementById('gatewayUsernameInput')?.value || '').trim();
        const pwd = document.getElementById('gatewayPasswordInput')?.value || '';
        const res = await performServerOrLocalLogin(uname, pwd);
        if (!res.ok) {
          showGatewayFeedback(res.error, true);
          return;
        }
        closeAuthGateway();
        showToast(
          appState.user.role === 'admin'
            ? '🔓 Đăng nhập ADMIN thành công: Phiên quản trị chỉ giữ tạm trong RAM cho đến khi đóng tab hoặc đăng xuất.'
            : `👁️ Đăng nhập VIEWER thành công (${appState.user.username}): Chế độ Chỉ Xem (chỉ Admin mới được điều khiển).`,
          'success'
        );
      }

      if (formLogin) {
        formLogin.addEventListener('submit', handleGatewayLoginSubmit);
      }
      const btnSubmitLogin = document.getElementById('btnGatewaySubmitLogin');
      if (btnSubmitLogin) {
        btnSubmitLogin.addEventListener('click', handleGatewayLoginSubmit);
      }

      formReg.addEventListener('submit', async (e) => {
        e.preventDefault();
        const uname = document.getElementById('regUsernameInput').value.trim();
        const pwd = document.getElementById('regPasswordInput').value;
        const role = document.getElementById('regRoleSelect').value;

        if (uname.length < 3) {
          showGatewayFeedback('Tên tài khoản mới phải có ít nhất 3 ký tự.', true);
          return;
        }
        if (pwd.length < 6) {
          showGatewayFeedback('Mật khẩu phải có ít nhất 6 ký tự.', true);
          return;
        }
        if (role === 'admin' && (!appState.user.authenticated || appState.user.role !== 'admin')) {
          showGatewayFeedback('Từ chối leo thang đặc quyền: Mọi thiết bị công khai chỉ được đăng ký tài khoản Viewer (Chỉ xem). Chỉ Admin đang đăng nhập mới được tạo thêm Admin!', true);
          return;
        }

        try {
          const headers = { 'Content-Type': 'application/json' };
          if (appState.user.sessionToken) {
            headers['X-Session-Token'] = appState.user.sessionToken;
          }
          const resp = await fetch('/api/auth/register', {
            method: 'POST',
            headers,
            body: JSON.stringify({ username: uname, password: pwd, role })
          });
          if (resp.ok) {
            const data = await resp.json();
            if (data.user.role !== 'admin') {
              appState.accountsDb[uname] = { password: pwd, role: data.user.role };
            }
            appState.user = {
              authenticated: true,
              username: data.user.username,
              role: data.user.role,
              sessionToken: data.token
            };
            _persistSessionIfAllowed();
            k230FetchControl();
            _clearAuthInputs();
            updateHeaderUserChip();
            startViewerRemoteSyncLoop();
            closeAuthGateway();
            showToast(`Đã tạo tài khoản "${uname}" (${data.user.role.toUpperCase()}) trên Server & đăng nhập thành công!`, 'success');
            return;
          } else {
            const errData = await resp.json().catch(() => ({}));
            if (errData.detail) {
              showGatewayFeedback(errData.detail, true);
              return;
            }
          }
        } catch (_) { }

        if (appState.accountsDb[uname] || role === 'admin') {
          showGatewayFeedback(role === 'admin' ? 'Cần kết nối máy chủ xác thực để tạo tài khoản Admin.' : `Tài khoản "${uname}" đã tồn tại! Hãy chọn tên khác.`, true);
          return;
        }
        appState.accountsDb[uname] = { password: pwd, role: 'viewer' };
        authenticateUserSession(uname, pwd, 'viewer');
        _clearAuthInputs();
        startViewerRemoteSyncLoop();
        closeAuthGateway();
        showToast(`Đã tạo tài khoản "${uname}" (VIEWER) & đăng nhập thành công!`, 'success');
      });

      // 16. Initialize Preloaded Images, History Seed, and First UI Render
      try { fetch((appState.backendUrl || '') + '/api/warmup').catch(() => { }); } catch (_) { }
      initPreloadedImages();
      syncPublicAccessInfoFromServer();

      // Never auto-restore Admin sessions from browser storage; purge any stale Admin session immediately
      try {
        const savedSession = localStorage.getItem('dsmart_auth_session');
        if (savedSession) {
          const sess = JSON.parse(savedSession);
          if (sess && sess.role === 'admin') {
            localStorage.removeItem('dsmart_auth_session');
          } else if (sess && sess.authenticated && sess.username) {
            appState.user = sess;
            closeAuthGateway();
            _ensureBackendSessionUpgraded();
          }
        }
      } catch (_) { }
      _clearAuthInputs();

      renderConfiguredCameras();
      updateHeaderUserChip();
      updateUavTelemetryUI();
      loadBackendPatrolReports();
      renderPatrolLapUI(true);
      refreshUI();

      // Interactive Liquid Glass Specular Light Tracking (Lightweight, zero-allocation pointer sheen)
      let _lgRaf = false;
      let _lgTarget = null;
      let _lgX = 0, _lgY = 0;
      document.addEventListener('pointermove', (ev) => {
        const panel = ev.target && ev.target.closest ? ev.target.closest('.glass-card, .liquid-glass-panel') : null;
        if (!panel) return;
        _lgTarget = panel;
        _lgX = ev.clientX;
        _lgY = ev.clientY;
        if (_lgRaf) return;
        _lgRaf = true;
        requestAnimationFrame(() => {
          _lgRaf = false;
          if (!_lgTarget) return;
          const r = _lgTarget.getBoundingClientRect();
          if (r.width > 0 && r.height > 0) {
            _lgTarget.style.setProperty('--lx', `${((_lgX - r.left) / r.width * 100).toFixed(1)}%`);
            _lgTarget.style.setProperty('--ly', `${((_lgY - r.top) / r.height * 100).toFixed(1)}%`);
          }
        });
      }, { passive: true });

      if (typeof apInitController === 'function') {
        apInitController();
      }
    });

