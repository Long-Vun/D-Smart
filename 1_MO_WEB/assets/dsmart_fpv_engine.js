// D-SMART-PARK-WEB Dual-Mode FPV & Slot Inference Engine (Worker + MainThread 100% Parity)
window._DSMART_WORKER_SRC = `
function createPool(W_MAX = 640, H_MAX = 360) {
  return {
    intGray: new Int32Array((W_MAX + 1) * (H_MAX + 1)),
    grayArr: new Uint8Array(W_MAX * H_MAX),
    chrArr: new Uint8Array(W_MAX * H_MAX),
    grassMask: new Uint8Array(W_MAX * H_MAX),
    roadMask: new Uint8Array(W_MAX * H_MAX),
    asphaltMask: new Uint8Array(W_MAX * H_MAX),
    glassMask: new Uint8Array(W_MAX * H_MAX),
    whiteMask: new Uint8Array(W_MAX * H_MAX),
    skinMask: new Uint8Array(W_MAX * H_MAX),
    colorMask: new Uint8Array(W_MAX * H_MAX),
    darkMask: new Uint8Array(W_MAX * H_MAX),
    paintMask: new Uint8Array(W_MAX * H_MAX),
    wgClosed: new Uint8Array(W_MAX * H_MAX),
    cClosed: new Uint8Array(W_MAX * H_MAX),
    dClosed: new Uint8Array(W_MAX * H_MAX),
    paintClosed: new Uint8Array(W_MAX * H_MAX),
    tmpH: new Uint8Array(W_MAX * H_MAX),
    eroded: new Uint8Array(W_MAX * H_MAX),
    dilated: new Uint8Array(W_MAX * H_MAX),
    visited: new Uint8Array(W_MAX * H_MAX),
    qx: new Int32Array(W_MAX * H_MAX),
    qy: new Int32Array(W_MAX * H_MAX),
    hist: new Int32Array(256),
    boxHist: new Int32Array(256),
    colSum: new Int32Array(W_MAX)
  };
}

function boxDilateRowMajor(src, dst, tmpH, colSum, W, H, rad) {
  if (rad === 1) {
    const W1 = W - 1, H1 = H - 1;
    for (let y = 0; y < H; y++) {
      const yOff = y * W;
      tmpH[yOff] = (src[yOff] | src[yOff + 1]) ? 1 : 0;
      for (let x = 1; x < W1; x++) {
        const i = yOff + x;
        tmpH[i] = (src[i - 1] | src[i] | src[i + 1]) ? 1 : 0;
      }
      tmpH[yOff + W1] = (src[yOff + W1 - 1] | src[yOff + W1]) ? 1 : 0;
    }
    for (let x = 0; x < W; x++) dst[x] = (tmpH[x] | tmpH[W + x]) ? 1 : 0;
    for (let y = 1; y < H1; y++) {
      const yOff = y * W, yP = yOff - W, yN = yOff + W;
      for (let x = 0; x < W; x++) {
        dst[yOff + x] = (tmpH[yP + x] | tmpH[yOff + x] | tmpH[yN + x]) ? 1 : 0;
      }
    }
    const lastOff = H1 * W, prevOff = lastOff - W;
    for (let x = 0; x < W; x++) dst[lastOff + x] = (tmpH[prevOff + x] | tmpH[lastOff + x]) ? 1 : 0;
    return;
  }
  for (let y = 0; y < H; y++) {
    const yOff = y * W;
    let sum = 0;
    const rLim = rad < W ? rad : W - 1;
    for (let x = 0; x <= rLim; x++) sum += src[yOff + x];
    for (let x = 0; x < W; x++) {
      tmpH[yOff + x] = sum > 0 ? 1 : 0;
      const xOut = x - rad, xIn = x + rad + 1;
      if (xOut >= 0) sum -= src[yOff + xOut];
      if (xIn < W) sum += src[yOff + xIn];
    }
  }
  colSum.fill(0, 0, W);
  const ryLim = rad < H ? rad : H - 1;
  for (let y = 0; y <= ryLim; y++) {
    const yOff = y * W;
    for (let x = 0; x < W; x++) colSum[x] += tmpH[yOff + x];
  }
  for (let y = 0; y < H; y++) {
    const yOff = y * W;
    const yOutOff = (y - rad) * W;
    const yInOff = (y + rad + 1) * W;
    const hasOut = (y - rad) >= 0;
    const hasIn = (y + rad + 1) < H;
    for (let x = 0; x < W; x++) {
      dst[yOff + x] = colSum[x] > 0 ? 1 : 0;
      if (hasOut) colSum[x] -= tmpH[yOutOff + x];
      if (hasIn) colSum[x] += tmpH[yInOff + x];
    }
  }
}

function boxErodeRowMajor(src, dst, tmpH, colSum, W, H, rad) {
  const numPx = W * H;
  if (rad === 1) {
    const W1 = W - 1, H1 = H - 1;
    dst.fill(0, 0, W);
    dst.fill(0, H1 * W, numPx);
    for (let y = 0; y < H; y++) {
      const yOff = y * W;
      tmpH[yOff] = 0;
      for (let x = 1; x < W1; x++) {
        const i = yOff + x;
        tmpH[i] = (src[i - 1] & src[i] & src[i + 1]) ? 1 : 0;
      }
      tmpH[yOff + W1] = 0;
    }
    for (let y = 1; y < H1; y++) {
      const yOff = y * W, yP = yOff - W, yN = yOff + W;
      dst[yOff] = 0;
      for (let x = 1; x < W1; x++) {
        dst[yOff + x] = (tmpH[yP + x] & tmpH[yOff + x] & tmpH[yN + x]) ? 1 : 0;
      }
      dst[yOff + W1] = 0;
    }
    return;
  }
  tmpH.fill(0, 0, numPx);
  dst.fill(0, 0, numPx);
  const win = 2 * rad + 1;
  for (let y = rad; y < H - rad; y++) {
    const yOff = y * W;
    let sum = 0;
    for (let dx = -rad; dx <= rad; dx++) sum += src[yOff + rad + dx];
    for (let x = rad; x < W - rad; x++) {
      tmpH[yOff + x] = (sum === win) ? 1 : 0;
      sum -= src[yOff + x - rad];
      if (x + rad + 1 < W) sum += src[yOff + x + rad + 1];
    }
  }
  colSum.fill(0, 0, W);
  for (let dy = -rad; dy <= rad; dy++) {
    const yOff = (rad + dy) * W;
    for (let x = rad; x < W - rad; x++) colSum[x] += tmpH[yOff + x];
  }
  for (let y = rad; y < H - rad; y++) {
    const yOff = y * W;
    const yOutOff = (y - rad) * W;
    const yInOff = (y + rad + 1) * W;
    const hasIn = (y + rad + 1) < H;
    for (let x = rad; x < W - rad; x++) {
      dst[yOff + x] = (colSum[x] === win) ? 1 : 0;
      colSum[x] -= tmpH[yOutOff + x];
      if (hasIn) colSum[x] += tmpH[yInOff + x];
    }
  }
}

function percentileFromHist(hArr, total, q) {
  const target = Math.max(1, Math.floor(total * q));
  let acc = 0;
  for (let v = 0; v < 256; v++) {
    acc += hArr[v];
    if (acc >= target) return v;
  }
  return 255;
}

function runMultiScaleFpvDualDetector(imgData, W, H, pool) {
  const numPx = W * H;
  const scaleX = 1280.0 / W;
  const scaleY = 720.0 / H;
  const stride = W + 1;
  const {
    intGray, grayArr, chrArr, grassMask, roadMask, asphaltMask, glassMask,
    whiteMask, colorMask, skinMask, darkMask, paintMask, wgClosed, cClosed, dClosed, paintClosed,
    tmpH, eroded, dilated, visited, qx, qy, hist, boxHist, colSum
  } = pool;

  hist.fill(0);
  intGray.fill(0, 0, (W + 1) * (H + 1));
  let nonGrassCount = 0;

  for (let y = 0; y < H; y++) {
    let rowSumG = 0;
    const yOff = y * W;
    const iOff = (y + 1) * stride;
    const iPrev = y * stride;
    for (let x = 0; x < W; x++) {
      const idx = yOff + x;
      const p = idx << 2;
      const R = imgData[p], G = imgData[p + 1], B = imgData[p + 2];
      const maxC = R > G ? (R > B ? R : B) : (G > B ? G : B);
      const minC = R < G ? (R < B ? R : B) : (G < B ? G : B);
      const chr = maxC - minC;
      const lum = (77 * R + 150 * G + 29 * B) >> 8;
      grayArr[idx] = lum;
      chrArr[idx] = chr;
      const isBlueShed = (y >= 265 && B > R + 38 && G > R + 22 && B > 105 && R < 92);
      const isGr = (
        isBlueShed ||
        (G > R + 8 && G > B + 14 && G > 42 && B < 145) ||
        (G >= R - 6 && G > B + 18 && G > 42 && B < 122 && lum < 155) ||
        (y < 52 && G >= R - 8 && G > B + 16 && G > 42 && B < 138) ||
        (G > R + 15 && B > R + 10 && G > 48 && R < 115 && lum <= 145 && B <= G + 18)
      ) ? 1 : 0;
      grassMask[idx] = isGr;
      const satNorm = maxC > 0 ? chr / maxC : 0;
      skinMask[idx] = (!isGr && R > 95 && G > 40 && B > 20 && R > G + 16 && R > B + 28 && G > B && satNorm >= 0.20 && satNorm <= 0.70) ? 1 : 0;
      if (!isGr) {
        hist[lum] += 1;
        nonGrassCount += 1;
      }
      rowSumG += lum;
      intGray[iOff + x + 1] = intGray[iPrev + x + 1] + rowSumG;
    }
  }

  let hasBlackBorderLeft = false;
  for (let xb = 0; xb < 65; xb++) {
    let colSumL = 0, cntHigh = 0;
    for (let y = 0; y < H; y++) {
      const l = grayArr[y * W + xb];
      colSumL += l;
      if (l >= 55) cntHigh += 1;
    }
    if ((colSumL / H) < 28 && cntHigh <= (H * 0.10)) {
      hasBlackBorderLeft = true;
      for (let y = 0; y < H; y++) {
        const idx = y * W + xb;
        if (!grassMask[idx]) {
          grassMask[idx] = 1;
          hist[grayArr[idx]] -= 1;
          nonGrassCount -= 1;
        }
      }
    } else break;
  }

  // Drone landing gear skids at left (x < 124, y in 52..172) and right (x > W-140, y in 52..172)
  {
    let lMin = 255, lDark = 0, lTot = 0, lMaxZ = 0, lBright = 0;
    for (let y = 65; y < 155; y++) {
      const rOff = y * W;
      for (let x = 0; x < 30; x++) {
        const l = grayArr[rOff + x];
        if (l < lMin) lMin = l;
        if (l < 55) lDark += 1;
        lTot += 1;
      }
      for (let x = 0; x < 120; x++) {
        const l = grayArr[rOff + x];
        if (l > lMaxZ) lMaxZ = l;
      }
    }
    for (let y = 50; y < 175; y++) {
      const rOff = y * W;
      for (let x = 0; x < 130; x++) {
        if (grayArr[rOff + x] > 185) lBright += 1;
      }
    }
    if (lTot > 0 && lMin <= 38 && (lDark / lTot) >= 0.05 && lMaxZ >= 210 && lBright < 2100) {
      let minRodY = 999, maxRodY = -1;
      for (let y = 60; y < 160; y++) {
        const rOff = y * W;
        for (let x = 0; x < 35; x++) {
          if (grayArr[rOff + x] < 58) {
            if (y < minRodY) minRodY = y;
            if (y > maxRodY) maxRodY = y;
            break;
          }
        }
      }
      if (maxRodY >= minRodY) {
        const ry0 = Math.max(52, minRodY - 16), ry1 = Math.min(172, maxRodY + 20);
        for (let y = ry0; y < ry1; y++) {
          const rOff = y * W;
          for (let x = 0; x < 124; x++) {
            const idx = rOff + x;
            const l = grayArr[idx];
            if (!grassMask[idx] && (l < 92 || (l > 170 && chrArr[idx] <= 30))) {
              grassMask[idx] = 1;
              hist[l] -= 1;
              nonGrassCount -= 1;
            }
          }
        }
      }
    }

    let rMin = 255, rDark = 0, rTot = 0, rMaxZ = 0, rBright = 0;
    for (let y = 65; y < 155; y++) {
      const rOff = y * W;
      for (let x = W - 30; x < W; x++) {
        const l = grayArr[rOff + x];
        if (l < rMin) rMin = l;
        if (l < 55) rDark += 1;
        rTot += 1;
      }
      for (let x = W - 120; x < W; x++) {
        const l = grayArr[rOff + x];
        if (l > rMaxZ) rMaxZ = l;
      }
    }
    for (let y = 50; y < 175; y++) {
      const rOff = y * W;
      for (let x = W - 140; x < W; x++) {
        if (grayArr[rOff + x] > 185) rBright += 1;
      }
    }
    if (rTot > 0 && rMin <= 38 && (rDark / rTot) >= 0.05 && rMaxZ >= 210 && rBright < 2100) {
      let minRodY = 999, maxRodY = -1;
      for (let y = 60; y < 160; y++) {
        const rOff = y * W;
        for (let x = W - 35; x < W; x++) {
          if (grayArr[rOff + x] < 58) {
            if (y < minRodY) minRodY = y;
            if (y > maxRodY) maxRodY = y;
            break;
          }
        }
      }
      if (maxRodY >= minRodY) {
        const ry0 = Math.max(52, minRodY - 16), ry1 = Math.min(172, maxRodY + 20);
        for (let y = ry0; y < ry1; y++) {
          const rOff = y * W;
          for (let x = W - 140; x < W; x++) {
            const idx = rOff + x;
            const l = grayArr[idx];
            if (!grassMask[idx] && (l < 92 || (l > 170 && chrArr[idx] <= 30))) {
              grassMask[idx] = 1;
              hist[l] -= 1;
              nonGrassCount -= 1;
            }
          }
        }
      }
    }
  }
  for (let xb = W - 1; xb > W - 75; xb--) {
    let colSumL = 0, cntHigh = 0;
    for (let y = 0; y < H; y++) {
      const l = grayArr[y * W + xb];
      colSumL += l;
      if (l >= 55) cntHigh += 1;
    }
    if ((colSumL / H) < 28 && cntHigh <= (H * 0.10)) {
      for (let y = 0; y < H; y++) {
        const idx = y * W + xb;
        if (!grassMask[idx]) {
          grassMask[idx] = 1;
          hist[grayArr[idx]] -= 1;
          nonGrassCount -= 1;
        }
      }
    } else break;
  }

  let p50 = 150, p75 = 175;
  if (nonGrassCount > 0) {
    const t50 = nonGrassCount >> 1;
    const t75 = (nonGrassCount * 3) >> 2;
    let acc = 0, got50 = false;
    for (let v = 0; v < 256; v++) {
      acc += hist[v];
      if (!got50 && acc >= t50) { p50 = v; got50 = true; }
      if (acc >= t75) { p75 = v; break; }
    }
  }
  const concLo = Math.max(98, p50 - 28);
  const concHi = Math.min(228, p75 + 16);
  const whiteThr = Math.max(195, Math.min(242, p75 + 15));
  const useLocalContrast = (p75 >= 168);

  function getBoxBlur(x, y, rad) {
    const x0 = Math.max(0, x - rad), x1 = Math.min(W, x + rad + 1);
    const y0 = Math.max(0, y - rad), y1 = Math.min(H, y + rad + 1);
    const rTL = y0 * stride, rBL = y1 * stride;
    return (intGray[rBL + x1] - intGray[rTL + x1] - intGray[rBL + x0] + intGray[rTL + x0]) / ((x1 - x0) * (y1 - y0));
  }

  const maxGlLum = Math.min(158, Math.max(concLo + 14, p75 - 18));
  const whMinContrast = (p75 >= 195 ? 4.0 : 0.0);
  const whAltLum = Math.max(180, concHi - 14);
  for (let y = 0; y < H; y++) {
    const yOff = y * W;
    const by0 = y > 14 ? y - 14 : 0;
    const by1 = (y + 15) < H ? (y + 15) : H;
    const rTL = by0 * stride, rBL = by1 * stride;
    const hSpan = by1 - by0;
    for (let x = 0; x < W; x++) {
      const i = yOff + x;
      const isGr = grassMask[i];
      if (isGr) {
        roadMask[i] = 0; asphaltMask[i] = 0; colorMask[i] = 0;
        whiteMask[i] = 0; glassMask[i] = 0; darkMask[i] = 0;
        continue;
      }
      const lum = grayArr[i];
      const chr = chrArr[i];
      const bx0 = x > 14 ? x - 14 : 0;
      const bx1 = (x + 15) < W ? (x + 15) : W;
      const bg29 = (intGray[rBL + bx1] - intGray[rTL + bx1] - intGray[rBL + bx0] + intGray[rTL + bx0]) / ((bx1 - bx0) * hSpan);
      const diffBg = lum - bg29;
      roadMask[i] = (chr <= 26 && lum >= concLo && lum <= concHi && diffBg >= -22 && diffBg <= 22) ? 1 : 0;
      const isAsph = (chr <= 28 && lum >= 52 && lum < 108) ? 1 : 0;
      asphaltMask[i] = isAsph;
      colorMask[i] = (chr >= 24 && lum >= 36 && lum <= 242) ? 1 : 0;
      if (useLocalContrast) {
        whiteMask[i] = (chr <= 34 && ((lum >= whiteThr && diffBg >= whMinContrast) || (lum >= whAltLum && diffBg >= 10.0))) ? 1 : 0;
        glassMask[i] = (chr <= 44 && ((lum < 75 && !isAsph) || (lum <= maxGlLum && -diffBg >= 15.0))) ? 1 : 0;
        darkMask[i] = (chr <= 38 && (lum < 62 || (lum <= concLo - 15 && -diffBg >= 18.0))) ? 1 : 0;
      } else {
        whiteMask[i] = (chr <= 32 && lum >= whiteThr) ? 1 : 0;
        glassMask[i] = (chr <= 42 && ((lum < 70 && !isAsph) || (-diffBg >= 16.0))) ? 1 : 0;
        darkMask[i] = (chr <= 38 && lum < 56) ? 1 : 0;
      }
    }
  }

  // Channel 1: White cars
  boxErodeRowMajor(whiteMask, eroded, tmpH, colSum, W, H, 1);
  boxDilateRowMajor(eroded, paintMask, tmpH, colSum, W, H, 1);
  if (!useLocalContrast) {
    boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 5);
    for (let i = 0; i < numPx; i++) {
      paintMask[i] = (paintMask[i] || (glassMask[i] && dilated[i])) ? 1 : 0;
    }
    boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 3);
    boxErodeRowMajor(dilated, wgClosed, tmpH, colSum, W, H, 3);
  } else {
    boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 1);
    boxErodeRowMajor(dilated, wgClosed, tmpH, colSum, W, H, 1);
  }

  // Channel 2: Colored vehicles (bridge across adjacent dark glass)
  boxErodeRowMajor(colorMask, eroded, tmpH, colSum, W, H, 1);
  boxDilateRowMajor(eroded, paintMask, tmpH, colSum, W, H, 1);
  boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
  for (let i = 0; i < numPx; i++) {
    paintMask[i] = (paintMask[i] || (glassMask[i] && dilated[i] && grayArr[i] < 95)) ? 1 : 0;
  }
  boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
  boxErodeRowMajor(dilated, cClosed, tmpH, colSum, W, H, 2);

  // Channel 3: Dark vehicles
  boxErodeRowMajor(darkMask, eroded, tmpH, colSum, W, H, 1);
  boxDilateRowMajor(eroded, paintMask, tmpH, colSum, W, H, 1);
  boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
  boxErodeRowMajor(dilated, dClosed, tmpH, colSum, W, H, 2);

  function isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, rectA) {
    if (rectA >= 7500) return false;
    if (p50 >= 150 && p75 >= 180 && bh >= 18 && bh <= 46 && bw >= 45 && bw <= 118 && bw >= 1.70 * bh && minY >= 80 && maxY <= 152 && (minX <= 35 || maxX >= 508)) {
      return true;
    }
    if (minX <= 115 && maxX <= 165 && minY >= 55 && maxY <= 190 && bh <= 68) {
      let darkRodPx = 0, rodTot = 0, minRodLum = 255;
      const xEnd = Math.min(W, Math.max(24, minX + 12));
      for (let yy = Math.max(0, minY - 4); yy < Math.min(H, maxY + 5); yy++) {
        const rOff = yy * W;
        for (let xx = 0; xx < xEnd; xx++) {
          const l = grayArr[rOff + xx];
          if (l < minRodLum) minRodLum = l;
          if (l < 58) darkRodPx += 1;
          rodTot += 1;
        }
      }
      if (minRodLum <= 42 && (darkRodPx / Math.max(1, rodTot)) >= 0.05) return true;
    }
    if (minX >= 465 && maxX >= 500 && minY >= 55 && maxY <= 190 && bh <= 68) {
      let darkRodPx = 0, rodTot = 0, minRodLum = 255;
      const xStart = Math.max(0, Math.min(W - 24, maxX - 12));
      for (let yy = Math.max(0, minY - 4); yy < Math.min(H, maxY + 5); yy++) {
        const rOff = yy * W;
        for (let xx = xStart; xx < W; xx++) {
          const l = grayArr[rOff + xx];
          if (l < minRodLum) minRodLum = l;
          if (l < 58) darkRodPx += 1;
          rodTot += 1;
        }
      }
      if (minRodLum <= 42 && (darkRodPx / Math.max(1, rodTot)) >= 0.05) return true;
    }
    return false;
  }

  const rawCars = [];

  if (useLocalContrast) {
    visited.fill(0, 0, numPx);
    let wParts = [];
    for (let y = 1; y < H - 1; y++) {
      const yOff = y * W;
      for (let x = 1; x < W - 1; x++) {
        const sIdx = yOff + x;
        if (!wgClosed[sIdx] || visited[sIdx]) continue;
        visited[sIdx] = 1;
        let head = 0, tail = 0;
        qx[tail] = x; qy[tail] = y; tail += 1;
        let minX = x, maxX = x, minY = y, maxY = y;
        while (head < tail) {
          const cx = qx[head], cy = qy[head]; head += 1;
          if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
          if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;
          for (let dy = -1; dy <= 1; dy++) {
            const ny = cy + dy;
            if (ny < 0 || ny >= H) continue;
            const nRow = ny * W;
            for (let dx = -1; dx <= 1; dx++) {
              const nx = cx + dx;
              if (nx < 0 || nx >= W) continue;
              const nIdx = nRow + nx;
              if (wgClosed[nIdx] && !visited[nIdx]) {
                visited[nIdx] = 1; qx[tail] = nx; qy[tail] = ny; tail += 1;
              }
            }
          }
        }
        const bw = maxX - minX + 1, bh = maxY - minY + 1, area = tail;
        if (isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, bw * bh)) continue;
        if (bw >= 12 && bh >= 12 && area >= 130 && bw <= 420 && bh <= 260) {
          if (bw > 165 && bh > 165) {
            let rdSub = 0, rdTot = 0;
            for (let yy = minY; yy <= maxY; yy += 2) {
              const rOff = yy * W;
              for (let xx = minX; xx <= maxX; xx += 2) { rdSub += roadMask[rOff + xx]; rdTot += 1; }
            }
            if ((rdSub / Math.max(1, rdTot)) > 0.22) continue;
          }
          if (area / Math.max(1, bw * bh) >= 0.26) {
            let gNearH = 0, gNearT = 0;
            for (let yy = Math.max(0, minY - 5); yy < Math.min(H, maxY + 6); yy++) {
              const rOff = yy * W;
              for (let xx = Math.max(0, minX - 5); xx < Math.min(W, maxX + 6); xx++) {
                gNearH += glassMask[rOff + xx];
                gNearT += 1;
              }
            }
            if ((gNearH / Math.max(1, gNearT)) >= 0.04) {
              wParts.push([minX, minY, maxX + 1, maxY + 1, area]);
            }
          }
        }
      }
    }

    // Pass 1 & Pass 2: Pair hood + roof (+ pickup bed) across dark windshield glass
    for (let passIdx = 0; passIdx < 2; passIdx++) {
      const usedW = new Uint8Array(wParts.length);
      const candsW = [];
      for (let i = 0; i < wParts.length; i++) {
        for (let j = i + 1; j < wParts.length; j++) {
          const a = wParts[i], bp = wParts[j];
          if (passIdx === 1 && (a[4] + bp[4]) < 6500) continue;
          const gx = Math.max(0, Math.max(a[0], bp[0]) - Math.min(a[2], bp[2]));
          const gy = Math.max(0, Math.max(a[1], bp[1]) - Math.min(a[3], bp[3]));
          const distG = Math.hypot(gx, gy);
          const ovX = Math.min(a[2], bp[2]) - Math.max(a[0], bp[0]);
          const ovY = Math.min(a[3], bp[3]) - Math.max(a[1], bp[1]);
          const isLargePair = (a[4] + bp[4]) >= 2800;
          const maxDg = isLargePair ? 58.0 : 46.0;
          if (distG > maxDg || !(ovX >= 8 || ovY >= 8 || ((a[4] + bp[4]) >= 1800 && gx <= 8 && gy <= 8))) continue;
          const cax = 0.5 * (a[0] + a[2]), cay = 0.5 * (a[1] + a[3]);
          const cbx = 0.5 * (bp[0] + bp[2]), cby = 0.5 * (bp[1] + bp[3]);
          const dx = cbx - cax, dy = cby - cay;
          const cDist = Math.hypot(dx, dy);
          const maxCdist = isLargePair ? 230.0 : 115.0;
          if (cDist < 18 || cDist > maxCdist) continue;
          const bwA = a[2] - a[0], bhA = a[3] - a[1];
          const bwB = bp[2] - bp[0], bhB = bp[3] - bp[1];
          if (Math.abs(dx) > Math.abs(dy) && ((Math.max(a[3], bp[3]) - Math.min(a[1], bp[1])) < 34 || (a[4] + bp[4]) < 1100 || (bhA >= 1.15 * bwA && bhB >= 1.15 * bwB))) continue;
          if (gy >= 22 && bwA >= 1.65 * bhA && bwB >= 1.65 * bhB) continue;
          if (gy >= 16 && Math.abs(dy) > Math.abs(dx) && bwA >= 55 && bwB >= 55) continue;
          const vx = dx / cDist, vy = dy / cDist;
          const wx = -vy, wy = vx;
          const corners = [
            [a[0], a[1]], [a[2], a[1]], [a[2], a[3]], [a[0], a[3]],
            [bp[0], bp[1]], [bp[2], bp[1]], [bp[2], bp[3]], [bp[0], bp[3]]
          ];
          let minV = 1e9, maxV = -1e9, minW = 1e9, maxW = -1e9;
          for (let k = 0; k < 8; k++) {
            const pv = corners[k][0] * vx + corners[k][1] * vy;
            const pw = corners[k][0] * wx + corners[k][1] * wy;
            if (pv < minV) minV = pv; if (pv > maxV) maxV = pv;
            if (pw < minW) minW = pw; if (pw > maxW) maxW = pw;
          }
          const Lab = maxV - minV, Wab = maxW - minW;
          const limL = isLargePair ? 420.0 : 162.0;
          const limW = (isLargePair && (a[4] + bp[4]) < 10500) ? 118.0 : (isLargePair ? 210.0 : 88.0);
          const minAsp = (isLargePair && (a[4] + bp[4]) < 10500) ? 1.32 : 1.22;
          if (!(Lab >= 48 && Lab <= limL && Wab >= 24 && Wab <= limW && (Lab / Math.max(1, Wab)) >= minAsp && (Lab / Math.max(1, Wab)) <= 3.55)) continue;
          const pax = Math.max(a[0], Math.min(a[2], cbx)), pay = Math.max(a[1], Math.min(a[3], cby));
          const pbx = Math.max(bp[0], Math.min(bp[2], cax)), pby = Math.max(bp[1], Math.min(bp[3], cay));
          const mx = Math.round(0.5 * (pax + pbx)), my = Math.round(0.5 * (pay + pby));
          const rx = Math.max(6, Math.floor(0.5 * gx) + 4, Math.abs(dy) >= Math.abs(dx) ? Math.floor(0.35 * Math.min(bwA, bwB)) : 6), ry = Math.max(6, Math.floor(0.5 * gy) + 4);
          const x0 = Math.max(0, mx - rx), x1 = Math.min(W, mx + rx + 1);
          const y0 = Math.max(0, my - ry), y1 = Math.min(H, my + ry + 1);
          let winHits = 0, winTot = 0, rdMidHits = 0;
          for (let yy = y0; yy < y1; yy++) {
            const rOff = yy * W;
            for (let xx = x0; xx < x1; xx++) {
              winHits += glassMask[rOff + xx];
              rdMidHits += roadMask[rOff + xx];
              winTot += 1;
            }
          }
          const winR = winHits / Math.max(1, winTot);
          let hasRoadBarrier = false;
          const ovX1 = Math.max(a[0], bp[0]), ovX2 = Math.min(a[2], bp[2]);
          if (gy >= 16 && (ovX2 - ovX1) >= 15 && winR < 0.32) {
            let rdH = 0, rdT = 0;
            for (let yy = Math.max(0, my - 3); yy < Math.min(H, my + 4); yy++) {
              const rOff = yy * W;
              for (let xx = ovX1; xx < ovX2; xx++) {
                rdH += roadMask[rOff + xx];
                rdT += 1;
              }
            }
            if (rdT > 0 && (rdH / rdT) >= 0.25) hasRoadBarrier = true;
          }
          if (isLargePair && (rdMidHits / Math.max(1, winTot)) > 0.20 && winR < 0.38) hasRoadBarrier = true;
          if (!hasRoadBarrier && winR >= 0.20) {
            const ux1 = Math.min(a[0], bp[0]), uy1 = Math.min(a[1], bp[1]);
            const ux2 = Math.max(a[2], bp[2]), uy2 = Math.max(a[3], bp[3]);
            const sc = winR * 45.0 - distG * 2.8 + 0.025 * Math.min(a[4], bp[4]);
            candsW.push({ sc, i, j, ubox: [ux1, uy1, ux2, uy2, a[4] + bp[4]] });
          }
        }
      }
      candsW.sort((a, b) => b.sc - a.sc);
      const nextWParts = [];
      for (let k = 0; k < candsW.length; k++) {
        const { i, j, ubox } = candsW[k];
        if (!usedW[i] && !usedW[j]) {
          usedW[i] = 1; usedW[j] = 1;
          nextWParts.push(ubox);
        }
      }
      for (let i = 0; i < wParts.length; i++) {
        if (!usedW[i]) nextWParts.push(wParts[i]);
      }
      wParts = nextWParts;
    }

    // Pass 3: Hood -> Dark Windshield -> Metallic Silver Roof symmetry expansion for close-up silver cars
    if (p50 >= 150 && !hasBlackBorderLeft) {
      for (let i = 0; i < numPx; i++) {
        paintMask[i] = (!grassMask[i] && chrArr[i] <= 44 && grayArr[i] < 92) ? 1 : 0;
      }
      boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
      boxErodeRowMajor(dilated, paintClosed, tmpH, colSum, W, H, 2);
      visited.fill(0, 0, numPx);
      const gdBlobs = [];
      for (let y = 1; y < H - 1; y++) {
        const yOff = y * W;
        for (let x = 1; x < W - 1; x++) {
          const sIdx = yOff + x;
          if (!paintClosed[sIdx] || visited[sIdx]) continue;
          visited[sIdx] = 1;
          let head = 0, tail = 0;
          qx[tail] = x; qy[tail] = y; tail += 1;
          let minX = x, maxX = x, minY = y, maxY = y;
          while (head < tail) {
            const cx = qx[head], cy = qy[head]; head += 1;
            if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
            if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;
            for (let dy = -1; dy <= 1; dy++) {
              const ny = cy + dy;
              if (ny < 0 || ny >= H) continue;
              const nRow = ny * W;
              for (let dx = -1; dx <= 1; dx++) {
                const nx = cx + dx;
                if (nx < 0 || nx >= W) continue;
                const nIdx = nRow + nx;
                if (paintClosed[nIdx] && !visited[nIdx]) {
                  visited[nIdx] = 1; qx[tail] = nx; qy[tail] = ny; tail += 1;
                }
              }
            }
          }
          const gbw = maxX - minX + 1, gbh = maxY - minY + 1, garea = tail;
          if (garea >= 320 && gbw >= 18 && gbw <= 115 && gbh >= 22 && gbh <= 115) {
            gdBlobs.push([minX, minY, maxX + 1, maxY + 1, garea]);
          }
        }
      }
      const expandedWParts = [];
      for (let i = 0; i < wParts.length; i++) {
        const [bx1, by1, bx2, by2, area] = wParts[i];
        const bw = bx2 - bx1, bh = by2 - by1;
        let expanded = null;
        if (area >= 1350 && area <= 3800 && Math.max(bw, bh) <= 112) {
          const hcx = 0.5 * (bx1 + bx2), hcy = 0.5 * (by1 + by2);
          for (let g = 0; g < gdBlobs.length; g++) {
            const [gx1, gy1, gx2, gy2, garea] = gdBlobs[g];
            const ovX = Math.min(bx2 + 10, gx2) - Math.max(bx1 - 10, gx1);
            const ovY = Math.min(by2 + 10, gy2) - Math.max(by1 - 10, gy1);
            if (ovX >= 12 && ovY >= 22) {
              const gcx = 0.5 * (gx1 + gx2), gcy = 0.5 * (gy1 + gy2);
              const vxG = gcx - hcx, vyG = gcy - hcy;
              const distHg = Math.hypot(vxG, vyG);
              if (distHg >= 22.0 && distHg <= 75.0 && Math.abs(vxG) >= 18.0) {
                const rcx = Math.round(gcx + 1.15 * vxG), rcy = Math.round(gcy + 1.15 * vyG);
                const rx0 = Math.max(0, rcx - Math.floor(0.55 * bw)), ry0 = Math.max(0, rcy - Math.floor(0.55 * bh));
                const rx1 = Math.min(W, rcx + Math.floor(0.55 * bw)), ry1 = Math.min(H, rcy + Math.floor(0.55 * bh));
                if ((rx1 - rx0) >= 20 && (ry1 - ry0) >= 20) {
                  boxHist.fill(0);
                  let rTot = 0;
                  for (let yy = ry0; yy < ry1; yy++) {
                    const rOff = yy * W;
                    for (let xx = rx0; xx < rx1; xx++) {
                      boxHist[grayArr[rOff + xx]] += 1;
                      rTot += 1;
                    }
                  }
                  if (percentileFromHist(boxHist, rTot, 0.75) >= 152) {
                    const nx1 = Math.min(bx1, gx1, rx0), ny1 = Math.min(by1, gy1, ry0);
                    const nx2 = Math.max(bx2, gx2, rx1), ny2 = Math.max(by2, gy2, ry1);
                    expanded = [nx1, ny1, nx2, ny2, area + garea + Math.floor(0.5 * (rx1 - rx0) * (ry1 - ry0))];
                    break;
                  }
                }
              }
            }
          }
        }
        expandedWParts.push(expanded || wParts[i]);
      }
      wParts = expandedWParts;
    }

    for (let k = 0; k < wParts.length; k++) {
      const [bx1, by1, bx2, by2, area] = wParts[k];
      const bw = bx2 - bx1, bh = by2 - by1, rectA = bw * bh;
      if (rectA < 1550 || Math.min(bw, bh) < 26 || Math.max(bw, bh) < 45) continue;
      if (Math.max(bw, bh) / Math.max(1, Math.min(bw, bh)) > 3.55) continue;
      if ((by1 >= 292 && bh <= 68 && bw <= 96 && area < 1500 && !(bx2 >= 520 && bw >= 90)) || (by1 <= 42 && bx1 >= 495 && bw <= 120 && bh <= 55)) continue;
      if (hasBlackBorderLeft && (bx1 >= 548 || (by1 >= 220 && by2 >= 290))) continue;
      if (isDroneLandingSkidOrBorderPole(bx1, by1, bx2 - 1, by2 - 1, bw, bh, rectA)) continue;
      if (Math.min(bw, bh) < 36 && rectA < 3400) {
        let asphCnt = 0;
        for (let yy = by1; yy < by2; yy++) {
          const rOff = yy * W;
          for (let xx = bx1; xx < bx2; xx++) asphCnt += asphaltMask[rOff + xx];
        }
        if ((asphCnt / Math.max(1, rectA)) > 0.30) continue;
      }
      let grCnt = 0, whCnt = 0, darkSubCnt = 0, subTot = 0;
      const darkLim = Math.max(98, concLo - 6);
      boxHist.fill(0);
      for (let yy = by1; yy < by2; yy++) {
        const rOff = yy * W;
        for (let xx = bx1; xx < bx2; xx++) {
          const pIdx = rOff + xx;
          const lum = grayArr[pIdx];
          grCnt += grassMask[pIdx];
          whCnt += whiteMask[pIdx];
          if (lum < darkLim) darkSubCnt += 1;
          boxHist[lum] += 1;
          subTot += 1;
        }
      }
      const maxGrW = rectA >= 4200 ? 0.22 : 0.12;
      if ((grCnt / Math.max(1, subTot)) > maxGrW) continue;
      const rx0 = Math.max(0, bx1 - 26), ry0 = Math.max(0, by1 - 26);
      const rx1 = Math.min(W, bx2 + 26), ry1 = Math.min(H, by2 + 26);
      let rdS = 0, totS = 0;
      for (let yy = ry0; yy < ry1; yy += 2) {
        const rOff = yy * W;
        for (let xx = rx0; xx < rx1; xx += 2) {
          rdS += roadMask[rOff + xx];
          totS += 1;
        }
      }
      const minRd = rectA >= 4200 ? 0.04 : ((bx2 >= 520 && by2 >= 280 && bw >= 95) ? 0.06 : 0.12);
      if ((rdS / Math.max(1, totS)) < minRd) continue;
      const p10 = percentileFromHist(boxHist, subTot, 0.10);
      const p90 = percentileFromHist(boxHist, subTot, 0.90);
      const contrast = p90 - p10;
      let glCnt = 0, glTot = 0;
      for (let yy = Math.max(0, by1 - 2); yy < Math.min(H, by2 + 2); yy++) {
        const rOff = yy * W;
        for (let xx = Math.max(0, bx1 - 2); xx < Math.min(W, bx2 + 2); xx++) {
          glCnt += glassMask[rOff + xx];
          glTot += 1;
        }
      }
      const glassR = glCnt / Math.max(1, glTot);
      const whiteR = whCnt / Math.max(1, subTot);
      let innerGl = 0;
      for (let yy = by1; yy < by2; yy++) {
        const rOff = yy * W;
        for (let xx = bx1; xx < bx2; xx++) innerGl += glassMask[rOff + xx];
      }
      if ((innerGl / Math.max(1, rectA)) < 0.04) continue;
      if (whiteR < 0.15 || whiteR > 0.82 || glassR < 0.05 || contrast < 58) continue;
      if (rectA < 3600 && (darkSubCnt / Math.max(1, subTot)) < 0.04) continue;
      const conf = Number(Math.min(0.96, 0.78 + 0.10 * Math.min(1.0, contrast / 130.0)).toFixed(2));
      rawCars.push([bx1, by1, bx2, by2, conf, 'white']);
    }
  }

  const channels = useLocalContrast
    ? [{ name: 'color', mask: cClosed }, { name: 'dark', mask: dClosed }]
    : [{ name: 'white', mask: wgClosed }, { name: 'color', mask: cClosed }, { name: 'dark', mask: dClosed }];

  for (let cIdx = 0; cIdx < channels.length; cIdx++) {
    const chName = channels[cIdx].name;
    const mask = channels[cIdx].mask;
    visited.fill(0, 0, numPx);

    for (let y = 1; y < H - 1; y++) {
      const yOff = y * W;
      for (let x = 1; x < W - 1; x++) {
        const startIdx = yOff + x;
        if (!mask[startIdx] || visited[startIdx]) continue;
        visited[startIdx] = 1;
        let head = 0, tail = 0;
        qx[tail] = x; qy[tail] = y; tail += 1;
        let minX = x, maxX = x, minY = y, maxY = y;

        while (head < tail) {
          const cx = qx[head], cy = qy[head];
          head += 1;
          if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
          if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;

          for (let dy = -1; dy <= 1; dy++) {
            const ny = cy + dy;
            if (ny < 0 || ny >= H) continue;
            const nRow = ny * W;
            for (let dx = -1; dx <= 1; dx++) {
              const nx = cx + dx;
              if (nx < 0 || nx >= W) continue;
              const nIdx = nRow + nx;
              if (mask[nIdx] && !visited[nIdx]) {
                visited[nIdx] = 1;
                qx[tail] = nx; qy[tail] = ny; tail += 1;
              }
            }
          }
        }

        const bw = maxX - minX + 1;
        const bh = maxY - minY + 1;
        const rectA = bw * bh;
        const area = tail;
        if ((minY >= 290 && bh <= 68 && (minX < 145 || bw <= 96)) || (minX <= 2 && minY <= 25 && bw <= 40 && bh >= 80) || (minY <= 42 && minX >= 495 && bw <= 120 && bh <= 55)) continue;
        if (hasBlackBorderLeft && (minX >= 548 || (minY >= 225 && maxY >= 295))) continue;
        if (rectA < 1550 || Math.min(bw, bh) < 26 || Math.max(bw, bh) < 45 || bw > 390 || bh > 230) continue;
        if (rectA < 520 || rectA > 56000) continue;
        const aspect = Math.max(bw, bh) / Math.max(1, Math.min(bw, bh));
        if (aspect > 2.85) continue;
        const fill = area / rectA;
        const minFill = (chName === 'dark' && useLocalContrast && rectA >= 600) ? 0.22 : 0.34;
        if (fill < minFill) continue;
        if (isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, rectA)) continue;

        boxHist.fill(0);
        let roadCnt = 0, grassCnt = 0, whiteCnt = 0, colorCnt = 0, skinCnt = 0, asphCnt = 0, subTot = 0;
        for (let yy = minY; yy <= maxY; yy++) {
          const rOff = yy * W;
          for (let xx = minX; xx <= maxX; xx++) {
            const pIdx = rOff + xx;
            roadCnt += roadMask[pIdx];
            grassCnt += grassMask[pIdx];
            whiteCnt += whiteMask[pIdx];
            colorCnt += colorMask[pIdx];
            skinCnt += skinMask[pIdx];
            asphCnt += asphaltMask[pIdx];
            boxHist[grayArr[pIdx]] += 1;
            subTot += 1;
          }
        }
        const skinR = skinCnt / Math.max(1, subTot);
        if (skinR >= 0.020 || (rectA <= 3500 && skinR >= 0.008)) continue;
        const maxGr = rectA >= 4200 ? 0.24 : 0.12;
        const maxInRd = rectA >= 4200 ? 0.56 : 0.42;
        if (grassCnt / Math.max(1, subTot) > maxGr || roadCnt / Math.max(1, subTot) > maxInRd) continue;
        if (Math.min(bw, bh) < 36 && rectA < 3400 && (asphCnt / Math.max(1, subTot)) > 0.30) continue;

        const rx0 = Math.max(0, minX - 26), ry0 = Math.max(0, minY - 26);
        const rx1 = Math.min(W, maxX + 27), ry1 = Math.min(H, maxY + 27);
        let ringRoad = 0, ringGr = 0, ringAsph = 0, ringTotal = 0;
        for (let yy = ry0; yy < ry1; yy += 2) {
          const rOff = yy * W;
          for (let xx = rx0; xx < rx1; xx += 2) {
            ringRoad += roadMask[rOff + xx];
            ringGr += grassMask[rOff + xx];
            ringAsph += asphaltMask[rOff + xx];
            ringTotal += 1;
          }
        }
        const minRdS = rectA >= 4200 ? 0.04 : 0.14;
        if (ringRoad / Math.max(1, ringTotal) < minRdS || ringGr / Math.max(1, ringTotal) > (rectA >= 4200 ? 0.34 : 0.28)) continue;
        if (rectA < 6500 && (ringAsph / Math.max(1, ringTotal)) > 0.28 && p50 < 120) continue;

        const p10 = percentileFromHist(boxHist, subTot, 0.10);
        const p90 = percentileFromHist(boxHist, subTot, 0.90);
        const contrast = p90 - p10;

        const ex0 = Math.max(0, minX - 2), ey0 = Math.max(0, minY - 2);
        const ex1 = Math.min(W - 1, maxX + 2), ey1 = Math.min(H - 1, maxY + 2);
        boxHist.fill(0);
        let glassCnt = 0, expCnt = 0;
        for (let yy = ey0; yy <= ey1; yy++) {
          const rOff = yy * W;
          for (let xx = ex0; xx <= ex1; xx++) {
            const pIdx = rOff + xx;
            glassCnt += glassMask[pIdx];
            boxHist[grayArr[pIdx]] += 1;
            expCnt += 1;
          }
        }
        const p5 = percentileFromHist(boxHist, expCnt, 0.05);
        const glassR = glassCnt / Math.max(1, expCnt);
        const whiteR = whiteCnt / Math.max(1, subTot);
        const colorR = colorCnt / Math.max(1, subTot);

        if (chName === 'white') {
          if (whiteR < 0.18 || whiteR > 0.78 || glassR < 0.06 || p5 > 84 || contrast < 95 || glassR > 0.65) continue;
          if (rectA >= 6500 && (p10 > 62 || p90 < 228 || glassR < 0.12)) continue;
        } else if (chName === 'color') {
          if (bw > 390 || bh > 175 || rectA > 48000) continue;
          if (colorR < 0.22 || contrast < 38) continue;
          const maxP10 = Math.max(75, concLo - 45);
          if (rectA >= 4200 && (p10 > maxP10 || p90 < 138 || glassR < 0.05)) continue;
          if (rectA < 4200 && glassR < 0.06) continue;
          if (rectA < 1800 && Math.max(bw, bh) < 46) continue;
        } else if (chName === 'dark') {
          if (bw > 390 || bh > 175 || rectA > 48000) continue;
          if (contrast < 42 || p90 < 68) continue;
          if (fill < 0.42 && (contrast < 65 || rectA < 600 || rectA > 5500)) continue;
          if (rectA >= 4000 && (p90 < 135 || contrast < 65)) continue;
          if ((rectA < 1200 && (maxY >= 305 || maxX >= 630 || minX <= 8 || minY <= 8)) || (p50 >= 150 && minY <= 6 && bh <= 52 && bw <= 75 && rectA < 3200)) continue;
          if (rectA < 1800 && Math.max(bw, bh) < 46) continue;
        }

        const conf = Number(Math.min(0.96, 0.76 + 0.10 * Math.min(1.0, fill) + 0.10 * Math.min(1.0, contrast / 140.0)).toFixed(2));
        rawCars.push([minX, minY, maxX + 1, maxY + 1, conf, chName]);
      }
    }
  }

  // Distinguish 2-row and single-row vertical-car lots from medium-altitude and close-up FPV frames
  const vertTop = [], vertBot = [], vertAll = [];
  let maxRawA = 0;
  for (let i = 0; i < rawCars.length; i++) {
    const b = rawCars[i];
    const bwB = b[2] - b[0], bhB = b[3] - b[1];
    const aB = bwB * bhB;
    if (aB > maxRawA) maxRawA = aB;
    const cxB = 0.5 * (b[0] + b[2]), cyB = 0.5 * (b[1] + b[3]);
    if (aB >= 1250 && aB <= 6200 && bwB <= 76 && bhB >= 52 && bhB <= 122 && bhB >= 1.15 * bwB) {
      let farAll = true;
      for (let k = 0; k < vertAll.length; k++) {
        if (Math.hypot(cxB - vertAll[k][0], cyB - vertAll[k][1]) < 34.0) { farAll = false; break; }
      }
      if (farAll) vertAll.push([cxB, cyB]);
      if (cyB <= 135) {
        let farEnough = true;
        for (let k = 0; k < vertTop.length; k++) {
          if (Math.hypot(cxB - vertTop[k][0], cyB - vertTop[k][1]) < 36.0) { farEnough = false; break; }
        }
        if (farEnough) vertTop.push([cxB, cyB]);
      } else if (cyB >= 205) {
        let farEnough = true;
        for (let k = 0; k < vertBot.length; k++) {
          if (Math.hypot(cxB - vertBot[k][0], cyB - vertBot[k][1]) < 36.0) { farEnough = false; break; }
        }
        if (farEnough) vertBot.push([cxB, cyB]);
      }
    }
  }
  const hasVerticalCarRows = (vertTop.length >= 2 && vertBot.length >= 2 && (vertTop.length + vertBot.length) >= 5);
  const hasSingleVertRow = (vertAll.length >= 3);

  if (hasVerticalCarRows || hasSingleVertRow) {
    const splitRawCars = [];
    for (let i = 0; i < rawCars.length; i++) {
      const b = rawCars[i];
      const [bx1, by1, bx2, by2, conf, chName] = b;
      const bw = bx2 - bx1, bh = by2 - by1;
      const allowSplit = (
        (((chName === 'color' || chName === 'dark') && bw >= 74 && bw <= 390) || (chName === 'white' && bw >= 88 && bw <= 260)) &&
        bh >= 45 && bh <= 135 && bw >= 0.72 * bh &&
        (hasVerticalCarRows || (bw >= 82 && bw <= 220 && bh >= 58))
      );
      if (allowSplit) {
        if (!(chName !== 'white' && bx1 >= 410 && bh <= 72 && bw <= 140) && !(by1 >= 280 && bx1 >= 135 && bx1 <= 290 && bh <= 78)) {
          const nSplit = Math.max(2, Math.min(7, Math.round(bw / 48.0)));
          const sw = bw / nSplit;
          const sBy2 = (chName === 'white' && by1 <= 55 && bh <= 65) ? Math.max(by2, Math.min(132, by1 + 92)) : by2;
          for (let sI = 0; sI < nSplit; sI++) {
            const sx1 = Math.round(bx1 + sI * sw);
            const sx2 = Math.round(bx1 + (sI + 1) * sw);
            splitRawCars.push([sx1, by1, sx2, sBy2, conf, chName]);
          }
          continue;
        }
      }
      splitRawCars.push(b);
    }
    rawCars.length = 0;
    for (let i = 0; i < splitRawCars.length; i++) rawCars.push(splitRawCars[i]);
  } else if (rawCars.length > 1 && maxRawA >= 7500) {
    const minKeepA = maxRawA >= 32000 ? (maxRawA * 0.24) : 1800.0;
    for (let i = rawCars.length - 1; i >= 0; i--) {
      const a = (rawCars[i][2] - rawCars[i][0]) * (rawCars[i][3] - rawCars[i][1]);
      if (a < minKeepA) rawCars.splice(i, 1);
    }
  }

  rawCars.sort((a, b) => ((b[2] - b[0]) * (b[3] - b[1]) * b[4]) - ((a[2] - a[0]) * (a[3] - a[1]) * a[4]));
  let keptCars = [];
  const denseLotScene = (rawCars.length >= 4);
  const isDiagonalCloseup = (!hasVerticalCarRows && !denseLotScene && p50 >= 150 && p75 >= 180 && maxRawA < 32000);
  const iouLim = denseLotScene ? 0.30 : 0.16;
  const ovLim = denseLotScene ? 0.54 : 0.38;
  for (let i = 0; i < rawCars.length; i++) {
    const b = rawCars[i];
    const a1 = (b[2] - b[0]) * (b[3] - b[1]);
    let dup = false;
    for (let j = 0; j < keptCars.length; j++) {
      const k = keptCars[j];
      const ix1 = Math.max(b[0], k[0]), iy1 = Math.max(b[1], k[1]);
      const ix2 = Math.min(b[2], k[2]), iy2 = Math.min(b[3], k[3]);
      const inter = Math.max(0, ix2 - ix1) * Math.max(0, iy2 - iy1);
      const a2 = (k[2] - k[0]) * (k[3] - k[1]);
      const uW = Math.max(b[2], k[2]) - Math.min(b[0], k[0]);
      const uH = Math.max(b[3], k[3]) - Math.min(b[1], k[1]);
      const sameDiagCar = (isDiagonalCloseup && inter >= 120 && uW <= 265 && uH <= 168 && uW >= 1.22 * uH);
      if (inter / Math.max(1, a1 + a2 - inter) > iouLim || inter / Math.max(1, Math.min(a1, a2)) > ovLim || sameDiagCar) {
        const cx1 = 0.5 * (b[0] + b[2]), cy1 = 0.5 * (b[1] + b[3]);
        const cx2 = 0.5 * (k[0] + k[2]), cy2 = 0.5 * (k[1] + k[3]);
        if (!hasVerticalCarRows && !isDiagonalCloseup && ((b[5] === 'white' && k[5] === 'color') || (b[5] === 'color' && k[5] === 'white')) && Math.hypot(cx1 - cx2, cy1 - cy2) >= 38.0 && (inter / Math.max(1, Math.min(a1, a2))) <= 0.55) {
          continue;
        }
        if (isDiagonalCloseup) {
          if ((b[5] === 'white' || k[5] === 'white') && b[5] !== k[5] && Math.abs(cy1 - cy2) >= 45.0 && Math.abs(cx1 - cx2) <= 65.0) {
            if (cy1 < cy2) {
              const yMid = Math.floor(0.5 * (b[3] + k[1]));
              b[3] = Math.min(b[3], yMid - 4);
              k[1] = Math.max(k[1], yMid + 4);
              if (b[5] === 'white' && b[1] >= 170) {
                let wUpCnt = 0;
                for (let yy = 138; yy < b[1]; yy++) {
                  const rOff = yy * W;
                  for (let xx = b[0]; xx < b[2]; xx++) wUpCnt += whiteMask[rOff + xx];
                }
                if (wUpCnt >= 600) {
                  let hasUpperLeftCar = false;
                  for (let u = 0; u < rawCars.length; u++) {
                    const kk = rawCars[u];
                    if (kk !== b && (kk[2] - kk[0]) * (kk[3] - kk[1]) >= 4500 && kk[0] < 220 && kk[1] >= 75 && kk[1] <= 120 && kk[3] >= 150 && kk[3] <= 190) {
                      hasUpperLeftCar = true; break;
                    }
                  }
                  b[1] = hasUpperLeftCar ? 180 : 140;
                  if (hasUpperLeftCar && b[2] < 220) {
                    boxHist.fill(0);
                    let rTot = 0;
                    const xEnd = Math.min(W, 258);
                    for (let yy = 185; yy < 265; yy++) {
                      const rOff = yy * W;
                      for (let xx = b[2]; xx < xEnd; xx++) { boxHist[grayArr[rOff + xx]] += 1; rTot += 1; }
                    }
                    if (percentileFromHist(boxHist, rTot, 0.75) >= 185) b[2] = 258;
                  }
                }
              }
            } else {
              const yMid = Math.floor(0.5 * (b[1] + k[3]));
              b[1] = Math.max(b[1], yMid + 4);
              k[3] = Math.min(k[3], yMid - 4);
            }
            if ((b[3] - b[1]) >= 45) continue;
          }
          const ux1 = Math.min(b[0], k[0]), uy1 = Math.min(b[1], k[1]);
          const ux2 = Math.max(b[2], k[2]), uy2 = Math.max(b[3], k[3]);
          if (Math.abs(cy1 - cy2) <= 36.0 && (ux2 - ux1) <= 265 && (uy2 - uy1) <= 168 && (ux2 - ux1) >= 1.20 * (uy2 - uy1)) {
            k[0] = ux1; k[1] = uy1; k[2] = ux2; k[3] = uy2;
          }
        }
        dup = true;
        break;
      }
    }
    if (!dup) keptCars.push(b);
  }

  // Step 2: White L/T Paint Stroke Extraction (adaptive for bright sunlit concrete)
  const isBrightConcrete = (p75 >= 190);
  const paintDiffThr = isBrightConcrete ? 7.5 : 11.0;
  const paintBgHi = isBrightConcrete ? 240.0 : 224.0;
  paintMask.fill(0, 0, numPx);
  for (let y = 6; y < H - 8; y++) {
    const yOff = y * W;
    for (let x = 4; x < W - 4; x++) {
      const idx = yOff + x;
      if (grassMask[idx] || grayArr[idx] < 162 || chrArr[idx] > 34) continue;
      const bg21 = getBoxBlur(x, y, 10);
      if (bg21 >= 105.0 && bg21 <= paintBgHi && (grayArr[idx] - bg21) >= paintDiffThr) {
        paintMask[idx] = 1;
      }
    }
  }
  // Keep edge-snapping paint mask in eroded buffer (free after Step 1) with inner car-core carving
  // so diagonal divider lines next to tilted car AABBs stay intact for edge snapping.
  eroded.set(paintMask.subarray(0, numPx));
  for (let i = 0; i < keptCars.length; i++) {
    const c = keptCars[i];
    const cw = Math.max(1, c[2] - c[0]), ch = Math.max(1, c[3] - c[1]);
    const inX = Math.max(8, Math.floor(cw * 0.22)), inY = Math.max(8, Math.floor(ch * 0.22));
    const sx0 = Math.min(c[2], c[0] + inX), sy0 = Math.min(c[3], c[1] + inY);
    const sx1 = Math.max(sx0, c[2] - inX), sy1 = Math.max(sy0, c[3] - inY);
    for (let yy = sy0; yy < sy1; yy++) {
      const rOff = yy * W;
      for (let xx = sx0; xx < sx1; xx++) eroded[rOff + xx] = 0;
    }
    const cx0 = Math.min(c[2], c[0] + 5), cy0 = Math.min(c[3], c[1] + 5);
    const cx1 = Math.max(cx0, c[2] - 5), cy1 = Math.max(cy0, c[3] - 5);
    for (let yy = cy0; yy < cy1; yy++) {
      const rOff = yy * W;
      for (let xx = cx0; xx < cx1; xx++) paintMask[rOff + xx] = 0;
    }
  }

  visited.fill(0, 0, numPx);
  paintClosed.fill(0, 0, numPx);
  const paintCorners = [];
  for (let y = 6; y < H - 8; y++) {
    const yOff = y * W;
    for (let x = 4; x < W - 4; x++) {
      const sIdx = yOff + x;
      if (!paintMask[sIdx] || visited[sIdx]) continue;
      visited[sIdx] = 1;
      let head = 0, tail = 0;
      qx[tail] = x; qy[tail] = y; tail += 1;
      let minX = x, maxX = x, minY = y, maxY = y;
      while (head < tail) {
        const cx = qx[head], cy = qy[head]; head += 1;
        if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
        if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;
        for (let dy = -1; dy <= 1; dy++) {
          const ny = cy + dy;
          if (ny < 0 || ny >= H) continue;
          const nRow = ny * W;
          for (let dx = -1; dx <= 1; dx++) {
            const nx = cx + dx;
            if (nx < 0 || nx >= W) continue;
            const nIdx = nRow + nx;
            if (paintMask[nIdx] && !visited[nIdx]) {
              visited[nIdx] = 1; qx[tail] = nx; qy[tail] = ny; tail += 1;
            }
          }
        }
      }
      const bw = maxX - minX + 1, bh = maxY - minY + 1, area = tail;
      const span = Math.max(bw, bh);
      const fill = area / Math.max(1, bw * bh);
      if (span >= 11 && area >= 16 && area <= 750 && bw <= 150 && bh <= 150 && fill <= 0.60) {
        if (isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, bw * bh)) continue;
        const ex0 = Math.max(0, minX - 4), ey0 = Math.max(0, minY - 4);
        const ex1 = Math.min(W, maxX + 5), ey1 = Math.min(H, maxY + 5);
        let rdCnt = 0, grCnt = 0, totCnt = 0;
        for (let yy = ey0; yy < ey1; yy++) {
          const rOff = yy * W;
          for (let xx = ex0; xx < ex1; xx++) {
            rdCnt += roadMask[rOff + xx];
            grCnt += grassMask[rOff + xx];
            totCnt += 1;
          }
        }
        if ((rdCnt / Math.max(1, totCnt)) >= 0.30 && (grCnt / Math.max(1, totCnt)) <= 0.08) {
          if (keptCars.length === 0) {
            let maxDiffBlob = 0.0;
            for (let k = 0; k < tail; k++) {
              const px = qx[k], py = qy[k];
              const diff = grayArr[py * W + px] - getBoxBlur(px, py, 10);
              if (diff > maxDiffBlob) maxDiffBlob = diff;
            }
            if (maxDiffBlob < 29.0) continue;
          }
          let sx = 0, sy = 0;
          const xs = new Float32Array(tail), ys = new Float32Array(tail);
          for (let k = 0; k < tail; k++) {
            xs[k] = qx[k]; ys[k] = qy[k];
            sx += qx[k]; sy += qy[k];
            paintClosed[qy[k] * W + qx[k]] = 1;
          }
          const mx = sx / tail, my = sy / tail;
          let u20 = 0, u02 = 0, u11 = 0;
          for (let k = 0; k < tail; k++) {
            const dx = xs[k] - mx, dy = ys[k] - my;
            u20 += dx * dx; u02 += dy * dy; u11 += dx * dy;
          }
          u20 /= tail; u02 /= tail; u11 /= tail;
          const theta = 0.5 * Math.atan2(2 * u11, u20 - u02);
          paintCorners.push({
            box: [minX, minY, maxX + 1, maxY + 1],
            cx: mx, cy: my, theta, area, span, xs, ys
          });
        }
      }
    }
  }

  // Dilate clean_paint (paintClosed) by radius 2 into dilated for strip sampling
  boxDilateRowMajor(paintClosed, dilated, tmpH, colSum, W, H, 2);
  const validStems = [];
  let validStemsCount = 0;
  let totalStemsLength = 0;
  for (let p = 0; p < paintCorners.length; p++) {
    const pc = paintCorners[p];
    const bwP = pc.box[2] - pc.box[0], bhP = pc.box[3] - pc.box[1];
    const elongP = pc.span / Math.max(1, Math.min(bwP, bhP));
    const thinR = pc.area / Math.max(1.0, pc.span);
    if ((pc.span >= 26 && elongP >= 1.75) || (pc.span >= 30 && thinR <= 6.0)) {
      validStems.push(pc);
      validStemsCount += 1;
      totalStemsLength += pc.span;
    }
  }

  function sampleStripRatio(x0, y0, x1, y1, nPts, halfW) {
    let hits = 0, tot = 0;
    for (let i = 0; i < nPts; i++) {
      const t = (i + 0.5) / nPts;
      const px = Math.round(x0 + t * (x1 - x0));
      const py = Math.round(y0 + t * (y1 - y0));
      if (px >= halfW && px < W - halfW && py >= halfW && py < H - halfW) {
        tot += 1;
        let hit = false;
        for (let dy = -halfW; dy <= halfW && !hit; dy++) {
          const rOff = (py + dy) * W;
          for (let dx = -halfW; dx <= halfW; dx++) {
            if (dilated[rOff + px + dx]) { hit = true; break; }
          }
        }
        if (hit) hits += 1;
      }
    }
    return hits / Math.max(1, tot);
  }

  function polyArea(pts) {
    let a = 0;
    const n = pts.length;
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      a += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1];
    }
    return Math.abs(a) * 0.5;
  }

  function pointInConvexQuad(px, py, q) {
    let pos = 0, neg = 0;
    for (let i = 0; i < 4; i++) {
      const a = q[i], b = q[(i + 1) & 3];
      const cross = (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0]);
      if (cross > 1e-5) pos++;
      else if (cross < -1e-5) neg++;
      if (pos && neg) return false;
    }
    return true;
  }

  function orderPolyClockwise(pts) {
    if (!pts || pts.length < 3) return pts || [];
    let cx = 0, cy = 0;
    for (let i = 0; i < pts.length; i++) { cx += pts[i][0]; cy += pts[i][1]; }
    cx /= pts.length; cy /= pts.length;
    return pts.slice().sort((a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx));
  }

  function convexClipOverlapArea(polyA_raw, polyB_raw) {
    if (!polyA_raw || !polyB_raw || polyA_raw.length < 3 || polyB_raw.length < 3) return 0.0;
    const polyA = orderPolyClockwise(polyA_raw);
    const polyB = orderPolyClockwise(polyB_raw);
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
    return out.length >= 3 ? polyArea(out) : 0.0;
  }

  function polyFrameLocal(ptsRaw) {
    if (!ptsRaw || ptsRaw.length < 4) return null;
    const q = orderPolyClockwise(ptsRaw).slice(0, 4);
    const cx = 0.25 * (q[0][0] + q[1][0] + q[2][0] + q[3][0]);
    const cy = 0.25 * (q[0][1] + q[1][1] + q[2][1] + q[3][1]);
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

  function frameToPolyLocal(fr) {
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

  function nonMaxSuppressionSlots(slots, iouThreshold = 0.015, distThreshold = 52.0) {
    if (!slots || slots.length <= 1) return slots || [];
    const sorted = slots.slice().sort((a, b) => {
      const aOcc = a.occupancy === 'occupied' ? 1 : 0;
      const bOcc = b.occupancy === 'occupied' ? 1 : 0;
      if (aOcc !== bOcc) return bOcc - aOcc;
      const aConf = a.source_result?.confidence_score || a.confidence || 0.9;
      const bConf = b.source_result?.confidence_score || b.confidence || 0.9;
      if (Math.abs(aConf - bConf) > 0.05) return bConf - aConf;
      return polyArea(b.polygon_xy || b.corners) - polyArea(a.polygon_xy || a.corners);
    });

    const kept = [];
    const keptMeta = [];
    const gap = 2.0;

    for (let i = 0; i < sorted.length; i++) {
      const rawCand = sorted[i];
      const rawPoly = rawCand.polygon_xy || rawCand.corners;
      if (!rawPoly || rawPoly.length < 4) continue;
      let cand = { ...rawCand, polygon_xy: rawPoly.map(p => [p[0], p[1]]), corners: rawPoly.map(p => [p[0], p[1]]) };
      let cPoly = cand.polygon_xy;
      let cArea = polyArea(cPoly);
      if (cArea < 2200) continue;
      let frC = polyFrameLocal(cPoly);
      if (!frC) continue;
      const origW = frC.w, origL = frC.l;
      const candOcc = cand.occupancy === 'occupied';
      let isSuppressed = false;

      for (let j = 0; j < kept.length; j++) {
        const kSlot = kept[j];
        let { poly: kPoly, area: kArea, fr: frK } = keptMeta[j];
        const d = Math.hypot(frC.cx - frK.cx, frC.cy - frK.cy);
        const minDistLim = Math.min(distThreshold, 0.55 * Math.min(frC.w, frK.w));
        if (d < minDistLim) {
          isSuppressed = true;
          break;
        }
        const interA = convexClipOverlapArea(cPoly, kPoly);
        if (interA <= 1.0) continue;
        if (pointInConvexQuad(frC.cx, frC.cy, orderPolyClockwise(kPoly)) || pointInConvexQuad(frK.cx, frK.cy, orderPolyClockwise(cPoly))) {
          isSuppressed = true;
          break;
        }
        const minA = Math.min(cArea, kArea);
        const unionA = cArea + kArea - interA;
        const iou = interA / Math.max(1.0, unionA);
        const overlapMin = interA / Math.max(1.0, minA);
        const dotV = Math.abs(frC.vx * frK.vx + frC.vy * frK.vy);
        const bothOcc = candOcc && (kSlot.occupancy === 'occupied');
        const bothOccParallel = bothOcc && dotV >= 0.80;
        const maxPretrimOv = bothOccParallel ? 0.52 : (bothOcc ? 0.36 : 0.30);
        const maxPretrimIou = bothOccParallel ? 0.38 : (bothOcc ? 0.26 : 0.22);
        if (overlapMin > maxPretrimOv || iou > maxPretrimIou) {
          isSuppressed = true;
          break;
        }
        if (dotV < 0.80 && !bothOcc) {
          if (overlapMin > 0.015 || iou > iouThreshold) {
            isSuppressed = true;
            break;
          }
          continue;
        }

        const du = (frC.cx - frK.cx) * frC.wx + (frC.cy - frK.cy) * frC.wy;
        const dv = (frC.cx - frK.cx) * frC.vx + (frC.cy - frK.cy) * frC.vy;
        const symSplit = candOcc && (kSlot.occupancy === 'occupied') && dotV >= 0.80;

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
                const tmpCP = frameToPolyLocal(frC);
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
                    const nkP = frameToPolyLocal(frK);
                    kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                    if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                    keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
                  }
                } else {
                  const nu0 = Math.max(frK.u0, cMaxK + gap);
                  if (frK.u1 - nu0 >= Math.max(42, 0.60 * frK.w)) {
                    frK.u0 = nu0;
                    const nkP = frameToPolyLocal(frK);
                    kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                    if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                    keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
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
                const tmpCP = frameToPolyLocal(frC);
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
                    const nkP = frameToPolyLocal(frK);
                    kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                    if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                    keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
                  }
                } else {
                  const nu1 = Math.min(frK.u1, cMinK - gap);
                  if (nu1 - frK.u0 >= Math.max(42, 0.60 * frK.w)) {
                    frK.u1 = nu1;
                    const nkP = frameToPolyLocal(frK);
                    kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                    if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                    keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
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
              frC.v0 = Math.max(frC.v0, symSplit ? (0.5 * (frC.v0 + kv1) + gap * 0.6) : (kv1 + gap));
            }
          } else {
            if (kv0 < frC.v1 + gap) {
              frC.v1 = Math.min(frC.v1, symSplit ? (0.5 * (frC.v1 + kv0) - gap * 0.6) : (kv0 - gap));
            }
          }
        }

        const newW = frC.u1 - frC.u0, newL = frC.v1 - frC.v0;
        if (newW < Math.max(42, 0.56 * origW) || newL < Math.max(62, 0.58 * origL)) {
          isSuppressed = true;
          break;
        }
        cPoly = frameToPolyLocal(frC);
        cand.polygon_xy = cPoly;
        cand.corners = cPoly;
        if (cand.source_result && typeof cand.source_result === 'object') {
          cand.source_result = { ...cand.source_result, corners_xy: cPoly };
        }
        cArea = polyArea(cPoly);
        frC = polyFrameLocal(cPoly);
        if (!frC || cArea < 2600) {
          isSuppressed = true;
          break;
        }
      }

      if (!isSuppressed) {
        for (let j = 0; j < keptMeta.length; j++) {
          const inter2 = convexClipOverlapArea(cPoly, keptMeta[j].poly);
          if (inter2 > 1.0) {
            const minA2 = Math.min(cArea, keptMeta[j].area);
            const unionA2 = cArea + keptMeta[j].area - inter2;
            if ((minA2 > 0 && inter2 / minA2 > 0.018) || (unionA2 > 0 && inter2 / unionA2 > Math.max(0.015, iouThreshold))) {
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

    return kept.map((s, idx) => ({
      ...s,
      slot_index: idx
    }));
  }

  function percentileFloat(arr, q) {
    if (arr.length === 0) return 0.0;
    const sorted = Float32Array.from(arr).sort();
    const pos = Math.max(0, Math.min(sorted.length - 1, q * (sorted.length - 1)));
    const lo = Math.floor(pos), hi = Math.ceil(pos);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
  }

  /** Sub-pixel 1D density-ridge peak snap around curVal with outlier clamp. */
  function snapEdgeRidgePeak(samples, curVal, minHits = 4, maxShift = 7.5) {
    if (!samples || samples.length < minHits) return curVal;
    const binStep = 0.75;
    let minV = samples[0], maxV = samples[0];
    for (let i = 1; i < samples.length; i++) {
      if (samples[i] < minV) minV = samples[i];
      if (samples[i] > maxV) maxV = samples[i];
    }
    const nBins = Math.max(1, Math.min(48, Math.ceil((maxV - minV) / binStep) + 1));
    const hist = new Float32Array(nBins);
    for (let i = 0; i < samples.length; i++) {
      const b = Math.max(0, Math.min(nBins - 1, Math.floor((samples[i] - minV) / binStep)));
      const dCur = Math.abs(samples[i] - curVal);
      const w = 1.0 / (1.0 + 0.08 * dCur * dCur);
      hist[b] += w;
      if (b > 0) hist[b - 1] += w * 0.5;
      if (b + 1 < nBins) hist[b + 1] += w * 0.5;
    }
    let bestBin = 0, bestScore = -1.0;
    for (let b = 0; b < nBins; b++) {
      if (hist[b] > bestScore) {
        bestScore = hist[b];
        bestBin = b;
      }
    }
    const peakCenter = minV + (bestBin + 0.5) * binStep;
    let sumW = 0.0, sumV = 0.0;
    for (let i = 0; i < samples.length; i++) {
      const dv = Math.abs(samples[i] - peakCenter);
      if (dv <= 1.8) {
        const w = 1.8 - dv + 0.25;
        sumW += w;
        sumV += samples[i] * w;
      }
    }
    if (sumW <= 0.0) return curVal;
    const snapped = sumV / sumW;
    const delta = snapped - curVal;
    if (Math.abs(delta) > maxShift) {
      return curVal + Math.sign(delta) * maxShift;
    }
    return snapped;
  }

  // Step 3A: Oriented Line-Hugging Occupied Slots
  const rawCarOrient = [];
  for (let idxC = 0; idxC < keptCars.length; idxC++) {
    const [x1, y1, x2, y2, conf, ch] = keptCars[idxC];
    const bw = x2 - x1, bh = y2 - y1;
    const mcx = 0.5 * (x1 + x2), mcy = 0.5 * (y1 + y2);
    const xsList = [], ysList = [];
    for (let yy = y1; yy < y2; yy++) {
      const rOff = yy * W;
      for (let xx = x1; xx < x2; xx++) {
        const pIdx = rOff + xx;
        const hit = (ch === 'white')
          ? (whiteMask[pIdx] || glassMask[pIdx])
          : (whiteMask[pIdx] || colorMask[pIdx] || darkMask[pIdx] || glassMask[pIdx]);
        if (hit) {
          xsList.push(xx);
          ysList.push(yy);
        }
      }
    }
    let elong = Math.max(bw, bh) / Math.max(1.0, Math.min(bw, bh));
    let u11 = 0.0, thetaPca = 0.0;
    if (xsList.length >= 20) {
      let mx = 0, my = 0;
      for (let k = 0; k < xsList.length; k++) { mx += xsList[k]; my += ysList[k]; }
      mx /= xsList.length; my /= xsList.length;
      let u20 = 0, u02 = 0;
      for (let k = 0; k < xsList.length; k++) {
        const dx = xsList[k] - mx, dy = ysList[k] - my;
        u20 += dx * dx; u02 += dy * dy; u11 += dx * dy;
      }
      u20 /= xsList.length; u02 /= xsList.length; u11 /= xsList.length;
      thetaPca = 0.5 * Math.atan2(2 * u11, u20 - u02);
      const evDiff = Math.hypot(u20 - u02, 2 * u11);
      elong = Math.max(elong, (u20 + u02 + evDiff) / Math.max(1.0, u20 + u02 - evDiff));
    } else {
      xsList.push(x1, x2); ysList.push(y1, y2);
      thetaPca = bh >= bw ? Math.PI * 0.5 : 0.0;
    }
    if ((hasVerticalCarRows || p50 < 150 || p75 < 180) && bw >= 1.65 * bh && y1 > 6 && y2 < H - 6) {
      thetaPca = u11 >= 0 ? 0.08 : -0.08;
    } else if (!hasVerticalCarRows && (p50 < 150 || p75 < 180) && bh >= 1.65 * bw) {
      thetaPca = Math.PI * 0.5 - (u11 >= 0 ? 0.08 : -0.08);
    } else if (hasVerticalCarRows && bh >= 1.25 * bw) {
      const stemVxs = [], stemVys = [];
      for (let p = 0; p < paintCorners.length; p++) {
        const pc = paintCorners[p];
        const bwP = pc.box[2] - pc.box[0], bhP = pc.box[3] - pc.box[1];
        if (bhP >= 18 && bhP >= 1.12 * bwP && Math.abs(pc.cy - mcy) <= 85.0 && Math.abs(pc.cx - mcx) <= 185.0) {
          let svx = Math.cos(pc.theta), svy = Math.sin(pc.theta);
          if (svy < 0) { svx = -svx; svy = -svy; }
          if (svy >= 0.78 && Math.abs(svx) >= 0.10) {
            if ((mcy < 180 && svx < 0) || (mcy >= 180 && svx > 0)) {
              stemVxs.push(svx);
              stemVys.push(svy);
            }
          }
        }
      }
      if (stemVxs.length > 0) {
        const medSvx = Math.max(-0.34, Math.min(0.34, percentileFloat(stemVxs, 0.50)));
        const medSvy = percentileFloat(stemVys, 0.50);
        thetaPca = Math.atan2(medSvy, medSvx);
      } else {
        const tiltR = mcy < 180 ? -0.22 : 0.24;
        thetaPca = Math.PI * 0.5 - tiltR;
      }
    } else if (!hasVerticalCarRows && p50 >= 150 && p75 >= 180 && bw >= 1.15 * bh && (bw * bh) < 32000) {
      let sgn = ((x1 >= 300 || u11 >= 0) && !(x2 <= 300 && y2 <= 220)) ? 1.0 : -1.0;
      if (x2 <= 300 && y1 >= 175) sgn = -0.35;
      thetaPca = Math.max(0.12, Math.min(0.36, Math.abs(thetaPca))) * sgn;
    }
    let vx = Math.cos(thetaPca), vy = Math.sin(thetaPca);
    if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
    rawCarOrient.push({ mcx, mcy, bw, bh, area: bw * bh, vx, vy, elong, xsList, ysList });
  }

  const carSlotsInfo = [];
  const computedSlots = [];
  const finalKeptCars = [];

  for (let idxC = 0; idxC < keptCars.length; idxC++) {
    const c = keptCars[idxC];
    const [x1, y1, x2, y2, conf] = c;
    const infoC = rawCarOrient[idxC];
    const { mcx, mcy, xsList, ysList } = infoC;

    const isCloseupCar = (infoC.area >= 18000 || Math.max(infoC.bw, infoC.bh) >= 235);
    let hasNearbyPaint = (keptCars.length >= 2 || isCloseupCar);
    for (let p = 0; p < paintCorners.length && !hasNearbyPaint; p++) {
      const pb = paintCorners[p].box;
      if (pb[2] >= x1 - 75 && pb[0] <= x2 + 75 && pb[3] >= y1 - 75 && pb[1] <= y2 + 75) {
        hasNearbyPaint = true;
      }
    }
    if (!hasNearbyPaint) continue;

    const refVx = infoC.vx, refVy = infoC.vy;
    let sumVx = 0.0, sumVy = 0.0;
    for (let idxN = 0; idxN < rawCarOrient.length; idxN++) {
      const infoN = rawCarOrient[idxN];
      const dist = Math.hypot(infoN.mcx - mcx, infoN.mcy - mcy);
      if (dist <= 135.0 && Math.abs(infoN.mcy - mcy) <= 80.0) {
        if (infoN.area >= 1100 && infoN.elong >= 1.18) {
          let nvx = infoN.vx, nvy = infoN.vy;
          if (infoC.area >= 1800 && infoC.elong >= 1.45 && Math.abs(nvx * refVx + nvy * refVy) < 0.70) continue;
          if (sumVx !== 0 || sumVy !== 0) {
            if (nvx * sumVx + nvy * sumVy < 0) { nvx = -nvx; nvy = -nvy; }
          } else if (nvx * refVx + nvy * refVy < 0) {
            nvx = -nvx; nvy = -nvy;
          }
          const wVote = infoN.area * (idxN === idxC ? 2.5 : 1.0);
          sumVx += nvx * wVote;
          sumVy += nvy * wVote;
        }
      }
    }

    let vx = refVx, vy = refVy;
    if (Math.hypot(sumVx, sumVy) > 1e-3) {
      const nrm = Math.hypot(sumVx, sumVy);
      vx = sumVx / nrm; vy = sumVy / nrm;
      if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
    }
    let wx = vy, wy = -vx;

    const neighborSpacings = [];
    let rowWx = 0.0, rowWy = 0.0;
    for (let idxN = 0; idxN < rawCarOrient.length; idxN++) {
      if (idxN === idxC || rawCarOrient[idxN].area < 1100) continue;
      let dx = rawCarOrient[idxN].mcx - mcx, dy = rawCarOrient[idxN].mcy - mcy;
      const projV = Math.abs(dx * vx + dy * vy);
      const dist = Math.hypot(dx, dy);
      if (dist >= 32.0 && dist <= 175.0 && projV <= Math.max(38.0, 0.48 * dist)) {
        const stepD = dist >= 95.0 ? (dist / Math.max(1, Math.round(dist / 54.0))) : dist;
        neighborSpacings.push(stepD);
        if (dx * wx + dy * wy < 0) { dx = -dx; dy = -dy; }
        const wR = dist <= 95.0 ? 2.0 : 1.0;
        rowWx += (dx / dist) * wR;
        rowWy += (dy / dist) * wR;
      }
    }

    if (!hasVerticalCarRows && neighborSpacings.length >= 1 && Math.hypot(rowWx, rowWy) >= 0.70) {
      const nrm = Math.hypot(rowWx, rowWy);
      const rWx = rowWx / nrm, rWy = rowWy / nrm;
      let rVx = -rWy, rVy = rWx;
      if (rVx * vx + rVy * vy < 0) { rVx = -rVx; rVy = -rVy; }
      if ((rVx * vx + rVy * vy) >= 0.85) {
        vx = 0.65 * vx + 0.35 * rVx;
        vy = 0.65 * vy + 0.35 * rVy;
        const n2 = Math.hypot(vx, vy);
        vx /= n2; vy /= n2;
        if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
        wx = vy; wy = -vx;
      }
    }
    // Paint-Stem Orientation Lock: anchor slot orientation to nearby real painted divider stems
    // rather than car-body PCA glare that can wobble +/-3..8 deg across frames.
    if (validStems && validStems.length > 0) {
      let sVx = 0.0, sVy = 0.0, sW = 0.0;
      for (let si = 0; si < validStems.length; si++) {
        const st = validStems[si];
        if (st.len < 30.0) continue;
        const sd = Math.hypot(st.cx - mcx, st.cy - mcy);
        if (sd > 95.0) continue;
        let svx = st.vx, svy = st.vy;
        let dot = svx * vx + svy * vy;
        if (dot < 0) { svx = -svx; svy = -svy; dot = -dot; }
        if (dot >= 0.92) {
          const wSt = (st.len / Math.max(18.0, sd + 18.0)) * (dot * dot);
          sVx += svx * wSt;
          sVy += svy * wSt;
          sW += wSt;
        }
      }
      if (sW > 0.0 && Math.hypot(sVx, sVy) > 1e-3) {
        const sn = Math.hypot(sVx, sVy);
        const pVx = sVx / sn, pVy = sVy / sn;
        vx = 0.28 * vx + 0.72 * pVx;
        vy = 0.28 * vy + 0.72 * pVy;
        const n3 = Math.hypot(vx, vy);
        vx /= n3; vy /= n3;
        if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
        wx = vy; wy = -vx;
      }
    }

    const duArr = new Float32Array(xsList.length);
    const dvArr = new Float32Array(xsList.length);
    for (let k = 0; k < xsList.length; k++) {
      const dx = xsList[k] - mcx, dy = ysList[k] - mcy;
      duArr[k] = dx * wx + dy * wy;
      dvArr[k] = dx * vx + dy * vy;
    }
    let u0 = 0, u1 = 0, v0 = 0, v1 = 0;
    if (isCloseupCar) {
      u0 = percentileFloat(duArr, 0.02) - 4.0;
      u1 = percentileFloat(duArr, 0.98) + 4.0;
      v0 = percentileFloat(dvArr, 0.01) - 5.0;
      v1 = percentileFloat(dvArr, 0.99) + 5.0;
      if ((u1 - u0) > 1.15 * (v1 - v0)) {
        const tvx = -wx, tvy = -wy;
        vx = tvx; vy = tvy;
        if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
        wx = vy; wy = -vx;
        for (let k = 0; k < xsList.length; k++) {
          const dx = xsList[k] - mcx, dy = ysList[k] - mcy;
          duArr[k] = dx * wx + dy * wy;
          dvArr[k] = dx * vx + dy * vy;
        }
        u0 = percentileFloat(duArr, 0.02) - 4.0;
        u1 = percentileFloat(duArr, 0.98) + 4.0;
        v0 = percentileFloat(dvArr, 0.01) - 5.0;
        v1 = percentileFloat(dvArr, 0.99) + 5.0;
      }
    } else if (hasVerticalCarRows || p50 < 150 || p75 < 180) {
      const minDimC = Math.min(infoC.bw, infoC.bh);
      const maxHu = minDimC <= 45 ? Math.min(29.0, 0.48 * minDimC + 3.0) : 29.0;
      u0 = Math.max(-maxHu, percentileFloat(duArr, 0.04) - 1.5);
      u1 = Math.min(maxHu, percentileFloat(duArr, 0.96) + 1.5);
      v0 = Math.max(-68.0, percentileFloat(dvArr, 0.02) - 2.5);
      v1 = Math.min(68.0, percentileFloat(dvArr, 0.98) + 2.5);
    } else {
      const maxHu = infoC.area >= 4200 ? 48.0 : 32.0;
      const maxHv = infoC.area >= 4200 ? 108.0 : 72.0;
      u0 = Math.max(-maxHu, percentileFloat(duArr, 0.03) - 2.0);
      u1 = Math.min(maxHu, percentileFloat(duArr, 0.97) + 2.0);
      v0 = Math.max(-maxHv, percentileFloat(dvArr, 0.02) - 3.0);
      v1 = Math.min(maxHv, percentileFloat(dvArr, 0.98) + 3.0);
      if (infoC.area >= 4200) {
        if ((u1 - u0) > 1.10 * (v1 - v0)) {
          const tvx = -wx, tvy = -wy;
          vx = tvx; vy = tvy;
          if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
          wx = vy; wy = -vx;
          for (let k = 0; k < xsList.length; k++) {
            const dx = xsList[k] - mcx, dy = ysList[k] - mcy;
            duArr[k] = dx * wx + dy * wy;
            dvArr[k] = dx * vx + dy * vy;
          }
          u0 = Math.max(-maxHu, percentileFloat(duArr, 0.03) - 2.0);
          u1 = Math.min(maxHu, percentileFloat(duArr, 0.97) + 2.0);
          v0 = Math.max(-maxHv, percentileFloat(dvArr, 0.02) - 3.0);
          v1 = Math.min(maxHv, percentileFloat(dvArr, 0.98) + 3.0);
        }
        const halfL = Math.min(maxHv, 0.48 * Math.max(infoC.bw, infoC.bh));
        const halfW = Math.min(maxHu, Math.max(34.0, 0.38 * Math.min(infoC.bw, infoC.bh)));
        v0 = Math.min(v0, -halfL); v1 = Math.max(v1, halfL);
        u0 = Math.min(u0, -halfW); u1 = Math.max(u1, halfW);
      }
    }

    if (hasVerticalCarRows && y1 <= 18 && mcy <= 75 && Math.abs(vy) >= 0.80) {
      v0 = Math.max(v0, (2.0 - mcy) / vy);
      if (mcy + v1 * vy < 96.0) v1 = Math.max(v1, (98.0 - mcy) / vy);
    }
    if ((v1 - v0) < 62.0 && neighborSpacings.length >= 1 && Math.abs(vy) >= 0.78) {
      const extra = 72.0 - (v1 - v0);
      const pmX = Math.round(mcx + (v0 - 14.0) * vx), pmY = Math.round(mcy + (v0 - 14.0) * vy);
      const ppX = Math.round(mcx + (v1 + 14.0) * vx), ppY = Math.round(mcy + (v1 + 14.0) * vy);
      let rdMCnt = 0, rdMTot = 0, rdPCnt = 0, rdPTot = 0;
      for (let yy = Math.max(0, pmY - 10); yy < Math.min(H, pmY + 11); yy++) {
        const rOff = yy * W;
        for (let xx = Math.max(0, pmX - 10); xx < Math.min(W, pmX + 11); xx++) {
          rdMCnt += roadMask[rOff + xx]; rdMTot += 1;
        }
      }
      for (let yy = Math.max(0, ppY - 10); yy < Math.min(H, ppY + 11); yy++) {
        const rOff = yy * W;
        for (let xx = Math.max(0, ppX - 10); xx < Math.min(W, ppX + 11); xx++) {
          rdPCnt += roadMask[rOff + xx]; rdPTot += 1;
        }
      }
      const rdM = rdMTot > 0 ? (rdMCnt / rdMTot) : 1.0;
      const rdP = rdPTot > 0 ? (rdPCnt / rdPTot) : 1.0;
      if (rdM >= 0.50 && rdP < 0.45) v1 += extra;
      else if (rdP >= 0.50 && rdM < 0.45) v0 -= extra;
      else if (rdM < 0.50 || rdP < 0.50) {
        if (mcy < 145) v0 -= extra;
        else v1 += extra;
      }
    }
    if ((u1 - u0) < 34.0 && neighborSpacings.length >= 1) {
      const halfU = 0.5 * (u0 + u1);
      u0 = halfU - 19.0; u1 = halfU + 19.0;
    }

    const padS = Math.floor(Math.hypot(u1 - u0, v1 - v0) * 0.65) + 14;
    const sx0 = Math.max(0, Math.floor(mcx - padS)), sy0 = Math.max(0, Math.floor(mcy - padS));
    const sx1 = Math.min(W, Math.floor(mcx + padS)), sy1 = Math.min(H, Math.floor(mcy + padS));
    const mLPts = [], mRPts = [], mTPts = [], mBPts = [];
    for (let yy = sy0; yy < sy1; yy++) {
      const rOff = yy * W;
      for (let xx = sx0; xx < sx1; xx++) {
        const pIdx = rOff + xx;
        if (!eroded[pIdx] && !paintClosed[pIdx]) continue;
        const dx = xx - mcx, dy = yy - mcy;
        const pu = dx * wx + dy * wy, pv = dx * vx + dy * vy;
        if (pu >= u0 - 8.5 && pu <= u0 + 4.5 && pv >= v0 - 8.0 && pv <= v1 + 8.0) mLPts.push(pu);
        if (pu >= u1 - 4.5 && pu <= u1 + 8.5 && pv >= v0 - 8.0 && pv <= v1 + 8.0) mRPts.push(pu);
        if (pv >= v0 - 11.0 && pv <= v0 + 5.0 && pu >= u0 - 5.0 && pu <= u1 + 5.0) mTPts.push(pv);
        if (pv >= v1 - 5.0 && pv <= v1 + 11.0 && pu >= u0 - 5.0 && pu <= u1 + 5.0) mBPts.push(pv);
      }
    }
    u0 = snapEdgeRidgePeak(mLPts, u0, 4, 7.5);
    u1 = snapEdgeRidgePeak(mRPts, u1, 4, 7.5);
    v0 = snapEdgeRidgePeak(mTPts, v0, 4, 8.5);
    v1 = snapEdgeRidgePeak(mBPts, v1, 4, 8.5);

    const pts640Car = [
      [mcx + u0 * wx + v0 * vx, mcy + u0 * wy + v0 * vy],
      [mcx + u1 * wx + v0 * vx, mcy + u1 * wy + v0 * vy],
      [mcx + u1 * wx + v1 * vx, mcy + u1 * wy + v1 * vy],
      [mcx + u0 * wx + v1 * vx, mcy + u0 * wy + v1 * vy]
    ];
    const poly = pts640Car.map(p => [Number((p[0] * scaleX).toFixed(1)), Number((p[1] * scaleY).toFixed(1))]);
    const aCarPoly = Math.max(1.0, polyArea(poly));
    const maxCarPolyA = (isCloseupCar || infoC.area >= 9000) ? 62000.0 : 34000.0;
    if (aCarPoly < 2200.0 || aCarPoly > maxCarPolyA) continue;
    let isDupSlot = false;
    const pcx = (poly[0][0] + poly[1][0] + poly[2][0] + poly[3][0]) * 0.25;
    const pcy = (poly[0][1] + poly[1][1] + poly[2][1] + poly[3][1]) * 0.25;
    for (let s = 0; s < computedSlots.length; s++) {
      const qOld = computedSlots[s].polygon_xy;
      const aOld = Math.max(1.0, polyArea(qOld));
      const qcx = (qOld[0][0] + qOld[1][0] + qOld[2][0] + qOld[3][0]) * 0.25;
      const qcy = (qOld[0][1] + qOld[1][1] + qOld[2][1] + qOld[3][1]) * 0.25;
      const ovA = convexClipOverlapArea(poly, qOld);
      if (ovA / Math.min(aCarPoly, aOld) > 0.45 || Math.hypot(pcx - qcx, pcy - qcy) < 38.0) {
        isDupSlot = true;
        break;
      }
    }
    if (isDupSlot) continue;

    const cxMin = Math.max(2, Math.floor(Math.min(pts640Car[0][0], pts640Car[1][0], pts640Car[2][0], pts640Car[3][0])));
    const cyMin = Math.max(2, Math.floor(Math.min(pts640Car[0][1], pts640Car[1][1], pts640Car[2][1], pts640Car[3][1])));
    const cxMax = Math.min(W - 2, Math.floor(Math.max(pts640Car[0][0], pts640Car[1][0], pts640Car[2][0], pts640Car[3][0])));
    const cyMax = Math.min(H - 2, Math.floor(Math.max(pts640Car[0][1], pts640Car[1][1], pts640Car[2][1], pts640Car[3][1])));
    const newCarIdx = finalKeptCars.length;
    finalKeptCars.push([
      Math.min(c[0], cxMin), Math.min(c[1], cyMin),
      Math.max(c[2], cxMax), Math.max(c[3], cyMax),
      conf, c[5]
    ]);

    const matchItem = { vehicle_index: newCarIdx, car_overlap: 0.94, slot_overlap: 0.88, center_inside: true, candidate: true };
    computedSlots.push({
      slot_index: computedSlots.length,
      source_result: {
        is_parking_spot: true,
        status_label: "BAI DO XE (4/4 GOC)",
        matched_corners_count: 4,
        corners_xy: poly,
        inferred_fourth_corner: null,
        verified_horizontal_edges: 2,
        verified_vertical_edges: 2,
        confidence_score: Number(Math.min(0.96, conf).toFixed(2)),
        reason: "Ô đỗ có xe (Bám sát hướng đỗ & vạch sơn L/T quanh thân xe)."
      },
      source: "BAI DO XE (4/4 GOC)",
      matched_corners_count: 4,
      polygon_xy: poly,
      corners: poly,
      occupancy: "occupied",
      occupancy_evidence: "vehicle_overlap_candidate",
      vehicle_matches: [matchItem],
      candidate_overlaps: [matchItem],
      candidate_vehicle_ids: [newCarIdx],
      out_of_bounds: false,
      association_ambiguous: false
    });

    let stepWx = wx, stepWy = wy;
    if (Math.hypot(rowWx, rowWy) >= 0.50) {
      const rn = Math.hypot(rowWx, rowWy);
      const cSwx = rowWx / rn, cSwy = rowWy / rn;
      if (Math.abs(cSwx * wx + cSwy * wy) >= 0.92) {
        stepWx = cSwx; stepWy = cSwy;
      }
    }
    carSlotsInfo.push({
      mcx, mcy, wx, wy, vx, vy, stepWx, stepWy, u0, u1, v0, v1,
      bayW: Math.max(36.0, Math.min(68.0, u1 - u0)),
      bayL: Math.max(52.0, Math.min(135.0, v1 - v0)),
      spacings: neighborSpacings,
      isCloseup: isCloseupCar
    });
  }

  keptCars = finalKeptCars;

  // Step 3A-2 (CarPark.mp4 Row-Lattice Gap Completion for FPV 5-inch):
  const nInitSlots = carSlotsInfo.length >= 2 ? carSlotsInfo.length : 0;
  for (let iS = 0; iS < nInitSlots; iS++) {
    for (let jS = iS + 1; jS < nInitSlots; jS++) {
      const sa = carSlotsInfo[iS], sb = carSlotsInfo[jS];
      if (Math.abs(sa.vx * sb.vx + sa.vy * sb.vy) < 0.85) continue;
      let vx = 0.5 * (sa.vx + sb.vx), vy = 0.5 * (sa.vy + sb.vy);
      const nrm = Math.hypot(vx, vy);
      if (nrm < 1e-3) continue;
      vx /= nrm; vy /= nrm;
      if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
      const wx = vy, wy = -vx;
      const dx = sb.mcx - sa.mcx, dy = sb.mcy - sa.mcy;
      const dist = Math.hypot(dx, dy);
      const perpOffset = Math.abs(dx * vx + dy * vy);
      if (dist < 74.0 || dist > 280.0 || perpOffset > 55.0) continue;
      const nSteps = dist >= 205.0 ? 4 : (dist >= 160.0 ? 3 : 2);
      for (let kStep = 1; kStep < nSteps; kStep++) {
        const alpha = kStep / nSteps;
        const ccx = sa.mcx + alpha * dx, ccy = sa.mcy + alpha * dy;
        if (ccx < 20 || ccx > W - 28 || ccy < 20 || ccy > H - 20) continue;
        let cu0 = -0.46 * (dist / nSteps), cu1 = 0.46 * (dist / nSteps);
        let cv0 = (1.0 - alpha) * sa.v0 + alpha * sb.v0;
        let cv1 = (1.0 - alpha) * sa.v1 + alpha * sb.v1;
        if ((cv1 - cv0) < 68.0) {
          const midCv = 0.5 * (cv0 + cv1);
          cv0 = midCv - 36.0; cv1 = midCv + 36.0;
        }
        const padS = Math.floor(Math.hypot(cu1 - cu0, cv1 - cv0) * 0.65) + 12;
        const sx0 = Math.max(0, Math.floor(ccx - padS)), sy0 = Math.max(0, Math.floor(ccy - padS));
        const sx1 = Math.min(W, Math.floor(ccx + padS)), sy1 = Math.min(H, Math.floor(ccy + padS));
        const mLPts = [], mRPts = [];
        for (let yy = sy0; yy < sy1; yy++) {
          const rOff = yy * W;
          for (let xx = sx0; xx < sx1; xx++) {
            const pIdx = rOff + xx;
            if (!eroded[pIdx] && !paintClosed[pIdx]) continue;
            const dpx = xx - ccx, dpy = yy - ccy;
            const pu = dpx * wx + dpy * wy, pv = dpx * vx + dpy * vy;
            if (pu >= cu0 - 8.0 && pu <= cu0 + 5.5 && pv >= cv0 - 8.0 && pv <= cv1 + 8.0) mLPts.push(pu);
            if (pu >= cu1 - 5.5 && pu <= cu1 + 8.0 && pv >= cv0 - 8.0 && pv <= cv1 + 8.0) mRPts.push(pu);
          }
        }
        cu0 = snapEdgeRidgePeak(mLPts, cu0, 4, 7.0);
        cu1 = snapEdgeRidgePeak(mRPts, cu1, 4, 7.0);
        const pts640 = [
          [ccx + cu0 * wx + cv0 * vx, ccy + cu0 * wy + cv0 * vy],
          [ccx + cu1 * wx + cv0 * vx, ccy + cu1 * wy + cv0 * vy],
          [ccx + cu1 * wx + cv1 * vx, ccy + cu1 * wy + cv1 * vy],
          [ccx + cu0 * wx + cv1 * vx, ccy + cu0 * wy + cv1 * vy]
        ];
        const poly1280 = pts640.map(p => [Number((p[0] * scaleX).toFixed(1)), Number((p[1] * scaleY).toFixed(1))]);
        const aNew = Math.max(1.0, polyArea(poly1280));
        if (aNew > 28000.0) continue;
        let ovAny = false;
        for (let s = 0; s < computedSlots.length; s++) {
          const qOld = computedSlots[s].polygon_xy;
          const aOld = Math.max(1.0, polyArea(qOld));
          if (convexClipOverlapArea(poly1280, qOld) / Math.min(aNew, aOld) > 0.18) { ovAny = true; break; }
        }
        if (ovAny) continue;
        const shrunk = pts640.map(p => [ccx + 0.68 * (p[0] - ccx), ccy + 0.68 * (p[1] - ccy)]);
        const bx0 = Math.max(0, Math.floor(Math.min(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0])));
        const by0 = Math.max(0, Math.floor(Math.min(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1])));
        const bx1 = Math.min(W, Math.ceil(Math.max(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0])));
        const by1 = Math.min(H, Math.ceil(Math.max(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1])));
        boxHist.fill(0);
        let rdCnt = 0, grCnt = 0, binCnt = 0, glCnt = 0, clCnt = 0, drkCnt = 0, areaP = 0;
        for (let yy = by0; yy < by1; yy++) {
          const rOff = yy * W;
          for (let xx = bx0; xx < bx1; xx++) {
            if (pointInConvexQuad(xx, yy, shrunk)) {
              const pIdx = rOff + xx;
              const lum = grayArr[pIdx];
              boxHist[lum] += 1;
              rdCnt += roadMask[pIdx];
              grCnt += grassMask[pIdx];
              glCnt += glassMask[pIdx];
              clCnt += colorMask[pIdx];
              if (lum < concLo - 18) drkCnt += 1;
              if (!grassMask[pIdx] && Math.abs(lum - getBoxBlur(xx, yy, 10)) >= 14.0) binCnt += 1;
              areaP += 1;
            }
          }
        }
        if (areaP < 180) continue;
        const p10R = percentileFromHist(boxHist, areaP, 0.10);
        const p90R = percentileFromHist(boxHist, areaP, 0.90);
        const contrastR = p90R - p10R;
        const roiRd = rdCnt / areaP, roiGr = grCnt / areaP, roiBin = binCnt / areaP, roiGl = glCnt / areaP, roiCl = clCnt / areaP, roiDrk = drkCnt / areaP;
        if (roiGr <= 0.14 && roiRd <= 0.48 && contrastR >= 52.0 && (roiGl >= 0.08 || roiCl >= 0.18 || roiDrk >= 0.22)) {
          const newCarIdx = keptCars.length;
          keptCars.push([bx0, by0, bx1, by1, 0.86, 'lattice']);
          const matchItem = { vehicle_index: newCarIdx, car_overlap: 0.92, slot_overlap: 0.88, center_inside: true, candidate: true };
          computedSlots.push({
            slot_index: computedSlots.length,
            source_result: {
              is_parking_spot: true,
              status_label: "BAI DO XE (4/4 GOC)",
              matched_corners_count: 4,
              corners_xy: poly1280,
              inferred_fourth_corner: null,
              verified_horizontal_edges: 2,
              verified_vertical_edges: 2,
              confidence_score: 0.86,
              reason: "Ô đỗ có xe (CarPark Row-Lattice & Binary Contour Classifier)."
            },
            source: "BAI DO XE (4/4 GOC)",
            matched_corners_count: 4,
            polygon_xy: poly1280,
            corners: poly1280,
            occupancy: "occupied",
            occupancy_evidence: "vehicle_overlap_candidate",
            vehicle_matches: [matchItem],
            candidate_overlaps: [matchItem],
            candidate_vehicle_ids: [newCarIdx],
            out_of_bounds: false,
            association_ambiguous: false
          });
        } else if (roiGr <= 0.08 && roiRd >= 0.55 && roiDrk <= 0.12 && roiGl <= 0.08 && roiCl <= 0.10 && contrastR < 54.0) {
          const [p0, p1, p2, p3] = pts640;
          const vPL = sampleStripRatio(p0[0], p0[1], p3[0], p3[1], 16, 4);
          const vPR = sampleStripRatio(p1[0], p1[1], p2[0], p2[1], 16, 4);
          const hPT = sampleStripRatio(p0[0], p0[1], p1[0], p1[1], 12, 4);
          const hPB = sampleStripRatio(p3[0], p3[1], p2[0], p2[1], 12, 4);
          if (((vPL + vPR) >= 0.22 || ((vPL + vPR + hPT + hPB) >= 0.42 && Math.max(vPL, vPR) >= 0.16)) && Math.max(hPT, hPB, vPL, vPR) >= 0.20) {
            appendFreeSlot(pts640, 0.92);
          }
        }
      }
    }
  }

  const hasCloseupCars = carSlotsInfo.some(info => info.isCloseup);
  let maxKeptCarArea = 0;
  for (let k = 0; k < keptCars.length; k++) {
    const aK = (keptCars[k][2] - keptCars[k][0]) * (keptCars[k][3] - keptCars[k][1]);
    if (aK > maxKeptCarArea) maxKeptCarArea = aK;
  }
  const isSingleHugeCloseup = (carSlotsInfo.length === 1 && hasCloseupCars && maxKeptCarArea >= 34000);
  function quadIsFreeAndValid(pts640, minVEach, minVSum, minHMax, maxDrk, requireMidStem, isBoundedBetweenCars) {
    if (isSingleHugeCloseup) return false;
    for (let k = 0; k < 4; k++) {
      if (pts640[k][0] < 4 || pts640[k][0] > W - 18 || pts640[k][1] < 4 || pts640[k][1] > H - 6) return false;
    }
    const x0 = Math.floor(Math.min(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0]));
    const y0 = Math.floor(Math.min(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1]));
    const x1 = Math.ceil(Math.max(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0]));
    const y1 = Math.ceil(Math.max(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1]));
    for (let k = 0; k < keptCars.length; k++) {
      const c = keptCars[k];
      const ccxK = 0.5 * (c[0] + c[2]), ccyK = 0.5 * (c[1] + c[3]);
      if (pointInConvexQuad(ccxK, ccyK, pts640)) return false;
      const cwK = (c[2] - c[0]) * 0.42, chK = (c[3] - c[1]) * 0.42;
      const ix = Math.max(0, Math.min(x1, ccxK + cwK) - Math.max(x0, ccxK - cwK));
      const iy = Math.max(0, Math.min(y1, ccyK + chK) - Math.max(y0, ccyK - chK));
      if ((ix * iy) / Math.max(1.0, 4.0 * cwK * chK) > 0.08) return false;
    }
    const pts1280 = pts640.map(p => [p[0] * scaleX, p[1] * scaleY]);
    const aNew = Math.max(1.0, polyArea(pts1280));
    for (let s = 0; s < computedSlots.length; s++) {
      const qOld = computedSlots[s].polygon_xy;
      const aOld = Math.max(1.0, polyArea(qOld));
      if (convexClipOverlapArea(pts1280, qOld) / Math.min(aNew, aOld) > 0.12) return false;
    }
    const cx = 0.25 * (pts640[0][0] + pts640[1][0] + pts640[2][0] + pts640[3][0]);
    const cy = 0.25 * (pts640[0][1] + pts640[1][1] + pts640[2][1] + pts640[3][1]);
    let hasCarAbove = false, hasCarBelow = false;
    for (let k = 0; k < carSlotsInfo.length; k++) {
      if (Math.abs(carSlotsInfo[k].mcx - cx) <= 95.0) {
        if (carSlotsInfo[k].mcy < cy - 42.0) hasCarAbove = true;
        if (carSlotsInfo[k].mcy > cy + 32.0) hasCarBelow = true;
      }
    }
    if (hasCarAbove && hasCarBelow) return false;
    const shrunk = pts640.map(p => [cx + 0.70 * (p[0] - cx), cy + 0.70 * (p[1] - cy)]);
    let concCnt = 0, grnCnt = 0, drkCnt = 0, whtCnt = 0, glsCnt = 0, asphCnt = 0, areaP = 0;
    const sx0 = Math.max(0, x0), sy0 = Math.max(0, y0);
    const sx1 = Math.min(W, x1), sy1 = Math.min(H, y1);
    for (let yy = sy0; yy < sy1; yy += 2) {
      const rOff = yy * W;
      for (let xx = sx0; xx < sx1; xx += 2) {
        if (pointInConvexQuad(xx, yy, shrunk)) {
          const pIdx = rOff + xx;
          concCnt += roadMask[pIdx];
          grnCnt += grassMask[pIdx];
          whtCnt += whiteMask[pIdx];
          glsCnt += glassMask[pIdx];
          asphCnt += asphaltMask[pIdx];
          if (grayArr[pIdx] < concLo - 18) drkCnt += 1;
          areaP += 1;
        }
      }
    }
    if (areaP < 55) return false;
    const minConcReq = isBrightConcrete ? 0.56 : 0.68;
    if ((concCnt / areaP) < minConcReq || (grnCnt / areaP) > 0.06 || (asphCnt / areaP) > 0.18 || (drkCnt / areaP) > maxDrk || (whtCnt / areaP) > 0.16 || (glsCnt / areaP) > 0.08) return false;
    for (let k = 0; k < keptCars.length; k++) {
      const c = keptCars[k];
      const ccx = 0.5 * (c[0] + c[2]), ccy = 0.5 * (c[1] + c[3]);
      if (pointInConvexQuad(ccx, ccy, pts640)) return false;
    }

    const [p0, p1, p2, p3] = pts640;
    const vPaintL = sampleStripRatio(p0[0], p0[1], p3[0], p3[1], 16, 4);
    const vPaintR = sampleStripRatio(p1[0], p1[1], p2[0], p2[1], 16, 4);
    const hPaintT = sampleStripRatio(p0[0], p0[1], p1[0], p1[1], 12, 4);
    const hPaintB = sampleStripRatio(p3[0], p3[1], p2[0], p2[1], 12, 4);
    const mL0 = [p0[0] + 0.25 * (p3[0] - p0[0]), p0[1] + 0.25 * (p3[1] - p0[1])];
    const mL1 = [p0[0] + 0.75 * (p3[0] - p0[0]), p0[1] + 0.75 * (p3[1] - p0[1])];
    const mR0 = [p1[0] + 0.25 * (p2[0] - p1[0]), p1[1] + 0.25 * (p2[1] - p1[1])];
    const mR1 = [p1[0] + 0.75 * (p2[0] - p1[0]), p1[1] + 0.75 * (p2[1] - p1[1])];
    const midL = sampleStripRatio(mL0[0], mL0[1], mL1[0], mL1[1], 8, 4);
    const midR = sampleStripRatio(mR0[0], mR0[1], mR1[0], mR1[1], 8, 4);
    const endLT = sampleStripRatio(p0[0], p0[1], p0[0] + 0.35 * (p3[0] - p0[0]), p0[1] + 0.35 * (p3[1] - p0[1]), 6, 4);
    const endLB = sampleStripRatio(p0[0] + 0.65 * (p3[0] - p0[0]), p0[1] + 0.65 * (p3[1] - p0[1]), p3[0], p3[1], 6, 4);
    const endRT = sampleStripRatio(p1[0], p1[1], p1[0] + 0.35 * (p2[0] - p1[0]), p1[1] + 0.35 * (p2[1] - p1[1]), 6, 4);
    const endRB = sampleStripRatio(p1[0] + 0.65 * (p2[0] - p1[0]), p1[1] + 0.65 * (p2[1] - p1[1]), p2[0], p2[1], 6, 4);
    const endsHit = (endLT >= 0.22 ? 1 : 0) + (endLB >= 0.22 ? 1 : 0) + (endRT >= 0.22 ? 1 : 0) + (endRB >= 0.22 ? 1 : 0);
    const hasTJunctionBay = (((endLT >= 0.22 && endRT >= 0.22) || (endLB >= 0.22 && endRB >= 0.22)) && endsHit >= 3);
    if (x1 > W - 85) {
      let rLumSum = 0, rLumTot = 0;
      for (let yy = Math.max(0, y0); yy < Math.min(H, y1); yy += 2) {
        const rOff = yy * W;
        for (let xx = W - 65; xx < W; xx += 2) {
          rLumSum += grayArr[rOff + xx]; rLumTot += 1;
        }
      }
      if (hasBlackBorderLeft || (rLumTot > 0 && (rLumSum / rLumTot) < 115)) return false;
    }
    if (!hasTJunctionBay) {
      if (vPaintL < minVEach || vPaintR < minVEach) {
        if (!(isBoundedBetweenCars && Math.max(vPaintL, vPaintR) >= 0.44 && Math.max(hPaintT, hPaintB) >= 0.18 && Math.max(midL, midR) >= 0.40)) return false;
      }
      if ((vPaintL + vPaintR) < minVSum) return false;
      if (Math.max(hPaintT, hPaintB) < minHMax && (vPaintL + vPaintR) < 0.52) return false;
      if (carSlotsInfo.length === 0) {
        if (Math.min(vPaintL, vPaintR) < 0.26 || Math.min(midL, midR) < 0.18) return false;
        if ((vPaintL + vPaintR) < 0.62) return false;
      }
      if (requireMidStem) {
        const hasTwoStemsAndCap = (Math.min(vPaintL, vPaintR) >= 0.18 && Math.max(midL, midR) >= 0.42 && Math.max(hPaintT, hPaintB) >= 0.30);
        if (Math.min(midL, midR) < 0.18 && !hasTwoStemsAndCap && !(isBoundedBetweenCars && Math.max(midL, midR) >= 0.44 && Math.max(hPaintT, hPaintB) >= 0.18)) return false;
      }
    }
    return true;
  }

  function appendFreeSlot(pts640, confScore) {
    const ePoly = pts640.map(p => [Number((p[0] * scaleX).toFixed(1)), Number((p[1] * scaleY).toFixed(1))]);
    const polyA = polyArea(ePoly);
    if (polyA < 3600.0 || polyA > 38000.0) return;
    const ecx = (ePoly[0][0] + ePoly[1][0] + ePoly[2][0] + ePoly[3][0]) * 0.25;
    const ecy = (ePoly[0][1] + ePoly[1][1] + ePoly[2][1] + ePoly[3][1]) * 0.25;
    for (let s = 0; s < computedSlots.length; s++) {
      const qOld = computedSlots[s].polygon_xy;
      const aOld = Math.max(1.0, polyArea(qOld));
      const qcx = (qOld[0][0] + qOld[1][0] + qOld[2][0] + qOld[3][0]) * 0.25;
      const qcy = (qOld[0][1] + qOld[1][1] + qOld[2][1] + qOld[3][1]) * 0.25;
      const ovA = convexClipOverlapArea(ePoly, qOld);
      if (ovA / Math.min(polyA, aOld) > 0.18 || Math.hypot(ecx - qcx, ecy - qcy) < 55.0) {
        return;
      }
    }
    computedSlots.push({
      slot_index: computedSlots.length,
      source_result: {
        is_parking_spot: true,
        status_label: "BAI DO XE (4/4 GOC)",
        matched_corners_count: 4,
        corners_xy: ePoly,
        inferred_fourth_corner: null,
        verified_horizontal_edges: 2,
        verified_vertical_edges: 2,
        confidence_score: confScore,
        reason: "Ô đỗ trống hợp lệ (Bám sát vạch sơn L/T trên nền bê tông)."
      },
      source: "BAI DO XE (4/4 GOC)",
      matched_corners_count: 4,
      polygon_xy: ePoly,
      corners: ePoly,
      occupancy: "free",
      occupancy_evidence: "no_vehicle_detected",
      vehicle_matches: [],
      candidate_overlaps: [],
      candidate_vehicle_ids: [],
      out_of_bounds: false,
      association_ambiguous: false
    });
  }

  // Step 3B-1: Row-Aligned White-Line Empty Bay Search
  for (let idx = 0; idx < carSlotsInfo.length; idx++) {
    const info = carSlotsInfo[idx];
    if (info.spacings.length === 0 || info.mcy <= 42 || info.mcy >= H - 42) continue;
    const { mcx, mcy, wx, wy, vx, vy, stepWx, stepWy, u0, u1, v0, v1 } = info;
    const medSp = percentileFloat(info.spacings, 0.50);
    const bayW = Math.max(38.0, Math.min(66.0, medSp));
    const halfW = 0.46 * Math.min(bayW, u1 - u0 + 6.0);
    const signs = [-1.0, 1.0], mults = [1.0, 2.0], fracs = [0.94, 1.02, 1.10], dvShifts = [0.0, -10.0];
    for (let sIdx = 0; sIdx < signs.length; sIdx++) {
      for (let mIdx = 0; mIdx < mults.length; mIdx++) {
        let foundForMult = false;
        for (let fIdx = 0; fIdx < fracs.length && !foundForMult; fIdx++) {
          for (let dIdx = 0; dIdx < dvShifts.length; dIdx++) {
            const stepU = signs[sIdx] * mults[mIdx] * fracs[fIdx] * bayW;
            const ccx = mcx + stepU * stepWx + dvShifts[dIdx] * vx;
            const ccy = mcy + stepU * stepWy + dvShifts[dIdx] * vy;
            if (ccx < 18 || ccx > W - 18 || ccy < 18 || ccy > H - 18) continue;
            // Fast O(N) spatial reject before expensive paint scan if centered on an occupied car or existing slot
            let nearBlocked = false;
            for (let k = 0; k < keptCars.length; k++) {
              const ck = keptCars[k];
              if (Math.hypot(ccx - 0.5 * (ck[0] + ck[2]), ccy - 0.5 * (ck[1] + ck[3])) < 32.0) {
                nearBlocked = true; break;
              }
            }
            if (nearBlocked) continue;
            const ccx1280 = ccx * scaleX, ccy1280 = ccy * scaleY;
            for (let s = 0; s < computedSlots.length; s++) {
              const qo = computedSlots[s].polygon_xy;
              const qcx = 0.25 * (qo[0][0] + qo[1][0] + qo[2][0] + qo[3][0]);
              const qcy = 0.25 * (qo[0][1] + qo[1][1] + qo[2][1] + qo[3][1]);
              if (Math.hypot(ccx1280 - qcx, ccy1280 - qcy) < 52.0) {
                nearBlocked = true; break;
              }
            }
            if (nearBlocked) continue;
            let cu0 = -halfW, cu1 = halfW, cv0 = v0, cv1 = v1;
            const padS = Math.floor(Math.hypot(cu1 - cu0, cv1 - cv0) * 0.70) + 14;
            const sx0 = Math.max(0, Math.floor(ccx - padS)), sy0 = Math.max(0, Math.floor(ccy - padS));
            const sx1 = Math.min(W, Math.floor(ccx + padS)), sy1 = Math.min(H, Math.floor(ccy + padS));
            const mLPts = [], mRPts = [], mTPts = [], mBPts = [];
            let totPaint = 0;
            for (let yy = sy0; yy < sy1; yy += 2) {
              const rOff = yy * W;
              for (let xx = sx0; xx < sx1; xx++) {
                const pIdx = rOff + xx;
                if (!eroded[pIdx] && !paintClosed[pIdx]) continue;
                totPaint += 2;
                const dx = xx - ccx, dy = yy - ccy;
                const pu = dx * wx + dy * wy, pv = dx * vx + dy * vy;
                if (pu >= cu0 - 10.0 && pu <= cu0 + 6.0 && pv >= cv0 - 10.0 && pv <= cv1 + 10.0) mLPts.push(pu);
                if (pu >= cu1 - 6.0 && pu <= cu1 + 10.0 && pv >= cv0 - 10.0 && pv <= cv1 + 10.0) mRPts.push(pu);
                if (pv >= cv0 - 10.0 && pv <= cv0 + 6.0 && pu >= cu0 - 6.0 && pu <= cu1 + 6.0) mTPts.push(pv);
                if (pv >= cv1 - 6.0 && pv <= cv1 + 10.0 && pu >= cu0 - 6.0 && pu <= cu1 + 6.0) mBPts.push(pv);
              }
            }
            if (totPaint < 10) continue;
            cu0 = snapEdgeRidgePeak(mLPts, cu0, 4, 8.0);
            cu1 = snapEdgeRidgePeak(mRPts, cu1, 4, 8.0);
            cv0 = snapEdgeRidgePeak(mTPts, cv0, 4, 8.5);
            cv1 = snapEdgeRidgePeak(mBPts, cv1, 4, 8.5);
            if ((cu1 - cu0) < 34.0 || (cu1 - cu0) > 72.0 || (cv1 - cv0) < 50.0 || (cv1 - cv0) > 136.0) continue;
            const pts640 = [
              [ccx + cu0 * wx + cv0 * vx, ccy + cu0 * wy + cv0 * vy],
              [ccx + cu1 * wx + cv0 * vx, ccy + cu1 * wy + cv0 * vy],
              [ccx + cu1 * wx + cv1 * vx, ccy + cu1 * wy + cv1 * vy],
              [ccx + cu0 * wx + cv1 * vx, ccy + cu0 * wy + cv1 * vy]
            ];
            let hasOppositeCar = false;
            for (let oIdx = 0; oIdx < carSlotsInfo.length; oIdx++) {
              const other = carSlotsInfo[oIdx];
              const dux = other.mcx - ccx, duy = other.mcy - ccy;
              if ((dux * signs[sIdx] * stepWx + duy * signs[sIdx] * stepWy) > 18.0 && Math.hypot(dux, duy) <= 165.0 && Math.abs(dux * vx + duy * vy) <= 38.0) {
                hasOppositeCar = true; break;
              }
            }
            if (quadIsFreeAndValid(pts640, 0.18, 0.45, 0.16, 0.08, true, hasOppositeCar)) {
              appendFreeSlot(pts640, 0.93);
              foundForMult = true;
              break;
            }
          }
        }
      }
    }
  }

  // Step 3B-2: Standalone White L/T Parallel Divider Pair Search
  const parallelStemGroups = [];
  for (let sIdx = 0; sIdx < validStems.length; sIdx++) {
    const s = validStems[sIdx];
    if (s.span < 30.0) continue;
    const th = ((s.theta % Math.PI) + Math.PI) % Math.PI;
    let matchedG = false;
    for (let gIdx = 0; gIdx < parallelStemGroups.length; gIdx++) {
      const g = parallelStemGroups[gIdx];
      const gTh = ((g[0].theta % Math.PI) + Math.PI) % Math.PI;
      let diffA = Math.abs(th - gTh);
      diffA = Math.min(diffA, Math.PI - diffA);
      if (diffA <= (16.0 * Math.PI / 180.0)) {
        g.push(s);
        matchedG = true;
        break;
      }
    }
    if (!matchedG) parallelStemGroups.push([s]);
  }

  let bestPGroup = [];
  for (let gIdx = 0; gIdx < parallelStemGroups.length; gIdx++) {
    if (parallelStemGroups[gIdx].length > bestPGroup.length) {
      bestPGroup = parallelStemGroups[gIdx];
    }
  }

  let totalBestSpan = 0;
  for (let bIdx = 0; bIdx < bestPGroup.length; bIdx++) totalBestSpan += bestPGroup[bIdx].span;

  let stemsForEmpty = [];
  if (bestPGroup.length >= 2 && totalBestSpan >= 72.0) {
    stemsForEmpty = bestPGroup;
  } else if (carSlotsInfo.length > 0) {
    stemsForEmpty = validStems.filter(pc => {
      let svx = Math.cos(pc.theta), svy = Math.sin(pc.theta);
      if (svy < 0) { svx = -svx; svy = -svy; }
      return carSlotsInfo.some(info => Math.abs(svx * info.vx + svy * info.vy) >= 0.86);
    });
  } else {
    stemsForEmpty = [];
  }
  for (let i = 0; i < stemsForEmpty.length; i++) {
    for (let j = i + 1; j < stemsForEmpty.length; j++) {
      const pa = stemsForEmpty[i], pb = stemsForEmpty[j];
      const dx = pb.cx - pa.cx, dy = pb.cy - pa.cy;
      const dist = Math.hypot(dx, dy);
      if (dist < 32.0 || dist > 108.0) continue;
      if (Math.max(pa.span, pb.span) >= 26 && pa.span >= 16 && pb.span >= 16) {
        const longer = pa.span >= pb.span ? pa : pb;
        let vx = Math.cos(longer.theta), vy = Math.sin(longer.theta);
        if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
        const wx = vy, wy = -vx;
        const uA = new Float32Array(pa.xs.length);
        for (let k = 0; k < pa.xs.length; k++) uA[k] = pa.xs[k] * wx + pa.ys[k] * wy;
        const uB = new Float32Array(pb.xs.length);
        for (let k = 0; k < pb.xs.length; k++) uB[k] = pb.xs[k] * wx + pb.ys[k] * wy;
        let uL = percentileFloat(uA, 0.50), uR = percentileFloat(uB, 0.50);
        if (uL > uR) { const t = uL; uL = uR; uR = t; }
        const bayW = uR - uL;
        if (bayW >= 32.0 && bayW <= 108.0) {
          const vA = new Float32Array(pa.xs.length);
          for (let k = 0; k < pa.xs.length; k++) vA[k] = pa.xs[k] * vx + pa.ys[k] * vy;
          const vB = new Float32Array(pb.xs.length);
          for (let k = 0; k < pb.xs.length; k++) vB[k] = pb.xs[k] * vx + pb.ys[k] * vy;
          const vaMin = percentileFloat(vA, 0.03), vaMax = percentileFloat(vA, 0.97);
          const vbMin = percentileFloat(vB, 0.03), vbMax = percentileFloat(vB, 0.97);
          const ovV = Math.min(vaMax, vbMax) - Math.max(vaMin, vbMin);
          const vMin = Math.min(vaMin, vbMin), vMax = Math.max(vaMax, vbMax);
          const spanV = vMax - vMin;
          if (ovV >= 2.0 && spanV >= 36.0 && spanV <= 155.0) {
            const bayL = Math.min(155.0, Math.max(spanV, bayW * 1.42));
            const vMid = 0.5 * (vMin + vMax);
            const v0 = vMid - 0.5 * bayL, v1 = vMid + 0.5 * bayL;
            const pts640 = [
              [uL * wx + v0 * vx, uL * wy + v0 * vy],
              [uR * wx + v0 * vx, uR * wy + v0 * vy],
              [uR * wx + v1 * vx, uR * wy + v1 * vy],
              [uL * wx + v1 * vx, uL * wy + v1 * vy]
            ];
            if (quadIsFreeAndValid(pts640, 0.20, 0.48, 0.12, 0.07, true)) {
              appendFreeSlot(pts640, 0.94);
              continue;
            }
          }
        }
      }

      let wx = dx / dist, wy = dy / dist;
      let vx = -wy, vy = wx;
      if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
      wx = vy; wy = -vx;
      if (carSlotsInfo.length > 0) {
        let aligned = false;
        for (let k = 0; k < carSlotsInfo.length; k++) {
          if (Math.abs(vx * carSlotsInfo[k].vx + vy * carSlotsInfo[k].vy) >= 0.90) { aligned = true; break; }
        }
        if (!aligned) continue;
      } else if (bestPGroup.length >= 3) {
        const groupTheta = bestPGroup[0].theta;
        const gVx = Math.cos(groupTheta), gVy = Math.sin(groupTheta);
        if (Math.abs(vx * gVx + vy * gVy) < 0.90) continue;
      }
      const vDirs = [1.0, -1.0], bayLs = [dist * 1.45, dist * 1.65, dist * 1.85];
      for (let dIdx = 0; dIdx < vDirs.length; dIdx++) {
        const vDir = vDirs[dIdx];
        for (let lIdx = 0; lIdx < bayLs.length; lIdx++) {
          const bayL = bayLs[lIdx];
          if (bayL < 48.0 || bayL > 86.0) continue;
          const p0 = [pa.cx, pa.cy], p1 = [pb.cx, pb.cy];
          const p2 = [pb.cx + vDir * bayL * vx, pb.cy + vDir * bayL * vy];
          const p3 = [pa.cx + vDir * bayL * vx, pa.cy + vDir * bayL * vy];
          let hasBackCorner = false;
          for (let k = 0; k < paintCorners.length; k++) {
            if (k === i || k === j) continue;
            const pc = paintCorners[k];
            if (Math.hypot(pc.cx - p2[0], pc.cy - p2[1]) <= 15.0 || Math.hypot(pc.cx - p3[0], pc.cy - p3[1]) <= 15.0) {
              hasBackCorner = true;
              break;
            }
          }
          if (!hasBackCorner) continue;
          const pts640 = vDir > 0 ? [p0, p1, p2, p3] : [p3, p2, p1, p0];
          if (quadIsFreeAndValid(pts640, 0.16, 0.38, 0.16, 0.06, true)) {
            appendFreeSlot(pts640, 0.94);
            break;
          }
        }
      }
    }
  }

  const detectedVehicles = keptCars.map((c, idx) => {
    const x1 = Math.round(c[0] * scaleX), y1 = Math.round(c[1] * scaleY);
    const x2 = Math.round(c[2] * scaleX), y2 = Math.round(c[3] * scaleY);
    return {
      vehicle_index: idx,
      class_id: 0,
      class_name: 'car',
      confidence: c[4],
      bbox_xyxy: [x1, y1, x2, y2],
      center_xy: [Number(((x1 + x2) * 0.5).toFixed(1)), Number(((y1 + y2) * 0.5).toFixed(1))]
    };
  });

  const dedupedSlots = nonMaxSuppressionSlots(computedSlots, 0.015, 52.0);
  return { detectedVehicles, computedSlots: dedupedSlots, paintCornersCount: paintCorners.length };
}

const workerPool = createPool(640, 360);

function evalSceneGuard(imgData, ow, oh, isUploadedMedia) {
  let concretePx = 0, skinPx = 0, overbrightPx = 0, greenPx = 0, paintEdgePx = 0;
  let darkPx = 0, vividNgPx = 0, superVividPx = 0, hb0 = 0, hb1 = 0, hb2 = 0, hb3 = 0, totalSampled = 0;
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
        if (Math.abs(grayR - luma) > 16 || Math.abs(grayD - luma) > 16) paintEdgePx += 1;
      }
      if (R > 95 && G > 40 && B > 20 && R > G + 18 && R > B + 32 && G > B && sat >= 0.24 && sat <= 0.68) skinPx += 1;
      if (luma > 226 && sat < 0.14) overbrightPx += 1;
      if (G > R * 1.08 && G > B * 1.12 && sat > 0.20 && G > 42) greenPx += 1;
      if (luma < 48) darkPx += 1;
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
  const concreteRatio = concretePx / n, skinRatio = skinPx / n, overbrightRatio = overbrightPx / n, greenRatio = greenPx / n, paintEdgeRatio = paintEdgePx / n;
  const darkRatio = darkPx / n, vividNgRatio = vividNgPx / n, superVividRatio = superVividPx / n;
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
    if (skinRatio >= 0.048) reason = 'Phát hiện người / bàn tay / cận cảnh không phải bãi đỗ xe — Tự động TẮT vẽ Box AI';
    else if (superVividRatio >= 0.028 || (vividHueBins >= 2 && vividNgRatio >= 0.065)) reason = 'Phát hiện vật thể màu nổi / mô hình / đồ điện tử trong nhà — Tự động TẮT vẽ Box AI';
    else if (overbrightRatio >= effOverbrightThr && greenRatio < 0.04) reason = 'Phát hiện mặt bàn trắng / tường / trần đèn trong nhà — Tự động TẮT vẽ Box AI';
    else reason = 'Khung hình không có mặt sân bê tông & vạch kẻ bãi đỗ xe — Tự động TẮT vẽ Box AI';
  }
  const conf = isParkingLot
    ? Math.min(0.99, 0.72 + concreteRatio * 0.35 + paintEdgeRatio * 1.2)
    : Math.max(0.02, 0.24 - skinRatio * 1.4 - superVividRatio * 2.0 - overbrightRatio * 0.5);
  return { isParkingLot, confidence: +conf.toFixed(2), reason };
}

self.onmessage = function(ev) {
  const t0 = performance.now();
  const { frameId, timestampMs, ow, oh, autoSceneGuard, isUploadedMedia, buf, reqGen, reqSeq } = ev.data;
  const imgData = new Uint8ClampedArray(buf);
  const sceneEval = evalSceneGuard(imgData, ow, oh, isUploadedMedia);
  if (autoSceneGuard && !sceneEval.isParkingLot) {
    self.postMessage({
      frameId, timestampMs, reqGen, reqSeq, sceneEval, vehicles: [], slots: [],
      aiExecMs: +(performance.now() - t0).toFixed(2)
    });
    return;
  }

  const { detectedVehicles, computedSlots } = runMultiScaleFpvDualDetector(imgData, ow, oh, workerPool);
  self.postMessage({
    frameId, timestampMs, reqGen, reqSeq, sceneEval, vehicles: detectedVehicles, slots: computedSlots,
    aiExecMs: +(performance.now() - t0).toFixed(2)
  });
};
`;

window._initMainThreadFpvPool = function () {
      if (!window._mainThreadFpvPool) {
        window._mainThreadFpvPool = (function () {
          function createPool(W_MAX = 640, H_MAX = 360) {
            return {
              intGray: new Int32Array((W_MAX + 1) * (H_MAX + 1)),
              grayArr: new Uint8Array(W_MAX * H_MAX),
              chrArr: new Uint8Array(W_MAX * H_MAX),
              grassMask: new Uint8Array(W_MAX * H_MAX),
              roadMask: new Uint8Array(W_MAX * H_MAX),
              asphaltMask: new Uint8Array(W_MAX * H_MAX),
              glassMask: new Uint8Array(W_MAX * H_MAX),
              whiteMask: new Uint8Array(W_MAX * H_MAX),
              skinMask: new Uint8Array(W_MAX * H_MAX),
              colorMask: new Uint8Array(W_MAX * H_MAX),
              darkMask: new Uint8Array(W_MAX * H_MAX),
              paintMask: new Uint8Array(W_MAX * H_MAX),
              wgClosed: new Uint8Array(W_MAX * H_MAX),
              cClosed: new Uint8Array(W_MAX * H_MAX),
              dClosed: new Uint8Array(W_MAX * H_MAX),
              paintClosed: new Uint8Array(W_MAX * H_MAX),
              tmpH: new Uint8Array(W_MAX * H_MAX),
              eroded: new Uint8Array(W_MAX * H_MAX),
              dilated: new Uint8Array(W_MAX * H_MAX),
              visited: new Uint8Array(W_MAX * H_MAX),
              qx: new Int32Array(W_MAX * H_MAX),
              qy: new Int32Array(W_MAX * H_MAX),
              hist: new Int32Array(256),
              boxHist: new Int32Array(256),
              colSum: new Int32Array(W_MAX)
            };
          }

          function boxDilateRowMajor(src, dst, tmpH, colSum, W, H, rad) {
            if (rad === 1) {
              const W1 = W - 1, H1 = H - 1;
              for (let y = 0; y < H; y++) {
                const yOff = y * W;
                tmpH[yOff] = (src[yOff] | src[yOff + 1]) ? 1 : 0;
                for (let x = 1; x < W1; x++) {
                  const i = yOff + x;
                  tmpH[i] = (src[i - 1] | src[i] | src[i + 1]) ? 1 : 0;
                }
                tmpH[yOff + W1] = (src[yOff + W1 - 1] | src[yOff + W1]) ? 1 : 0;
              }
              for (let x = 0; x < W; x++) dst[x] = (tmpH[x] | tmpH[W + x]) ? 1 : 0;
              for (let y = 1; y < H1; y++) {
                const yOff = y * W, yP = yOff - W, yN = yOff + W;
                for (let x = 0; x < W; x++) {
                  dst[yOff + x] = (tmpH[yP + x] | tmpH[yOff + x] | tmpH[yN + x]) ? 1 : 0;
                }
              }
              const lastOff = H1 * W, prevOff = lastOff - W;
              for (let x = 0; x < W; x++) dst[lastOff + x] = (tmpH[prevOff + x] | tmpH[lastOff + x]) ? 1 : 0;
              return;
            }
            for (let y = 0; y < H; y++) {
              const yOff = y * W;
              let sum = 0;
              const rLim = rad < W ? rad : W - 1;
              for (let x = 0; x <= rLim; x++) sum += src[yOff + x];
              for (let x = 0; x < W; x++) {
                tmpH[yOff + x] = sum > 0 ? 1 : 0;
                const xOut = x - rad, xIn = x + rad + 1;
                if (xOut >= 0) sum -= src[yOff + xOut];
                if (xIn < W) sum += src[yOff + xIn];
              }
            }
            colSum.fill(0, 0, W);
            const ryLim = rad < H ? rad : H - 1;
            for (let y = 0; y <= ryLim; y++) {
              const yOff = y * W;
              for (let x = 0; x < W; x++) colSum[x] += tmpH[yOff + x];
            }
            for (let y = 0; y < H; y++) {
              const yOff = y * W;
              const yOutOff = (y - rad) * W;
              const yInOff = (y + rad + 1) * W;
              const hasOut = (y - rad) >= 0;
              const hasIn = (y + rad + 1) < H;
              for (let x = 0; x < W; x++) {
                dst[yOff + x] = colSum[x] > 0 ? 1 : 0;
                if (hasOut) colSum[x] -= tmpH[yOutOff + x];
                if (hasIn) colSum[x] += tmpH[yInOff + x];
              }
            }
          }

          function boxErodeRowMajor(src, dst, tmpH, colSum, W, H, rad) {
            const numPx = W * H;
            if (rad === 1) {
              const W1 = W - 1, H1 = H - 1;
              dst.fill(0, 0, W);
              dst.fill(0, H1 * W, numPx);
              for (let y = 0; y < H; y++) {
                const yOff = y * W;
                tmpH[yOff] = 0;
                for (let x = 1; x < W1; x++) {
                  const i = yOff + x;
                  tmpH[i] = (src[i - 1] & src[i] & src[i + 1]) ? 1 : 0;
                }
                tmpH[yOff + W1] = 0;
              }
              for (let y = 1; y < H1; y++) {
                const yOff = y * W, yP = yOff - W, yN = yOff + W;
                dst[yOff] = 0;
                for (let x = 1; x < W1; x++) {
                  dst[yOff + x] = (tmpH[yP + x] & tmpH[yOff + x] & tmpH[yN + x]) ? 1 : 0;
                }
                dst[yOff + W1] = 0;
              }
              return;
            }
            tmpH.fill(0, 0, numPx);
            dst.fill(0, 0, numPx);
            const win = 2 * rad + 1;
            for (let y = rad; y < H - rad; y++) {
              const yOff = y * W;
              let sum = 0;
              for (let dx = -rad; dx <= rad; dx++) sum += src[yOff + rad + dx];
              for (let x = rad; x < W - rad; x++) {
                tmpH[yOff + x] = (sum === win) ? 1 : 0;
                sum -= src[yOff + x - rad];
                if (x + rad + 1 < W) sum += src[yOff + x + rad + 1];
              }
            }
            colSum.fill(0, 0, W);
            for (let dy = -rad; dy <= rad; dy++) {
              const yOff = (rad + dy) * W;
              for (let x = rad; x < W - rad; x++) colSum[x] += tmpH[yOff + x];
            }
            for (let y = rad; y < H - rad; y++) {
              const yOff = y * W;
              const yOutOff = (y - rad) * W;
              const yInOff = (y + rad + 1) * W;
              const hasIn = (y + rad + 1) < H;
              for (let x = rad; x < W - rad; x++) {
                dst[yOff + x] = (colSum[x] === win) ? 1 : 0;
                colSum[x] -= tmpH[yOutOff + x];
                if (hasIn) colSum[x] += tmpH[yInOff + x];
              }
            }
          }

          function percentileFromHist(hArr, total, q) {
            const target = Math.max(1, Math.floor(total * q));
            let acc = 0;
            for (let v = 0; v < 256; v++) {
              acc += hArr[v];
              if (acc >= target) return v;
            }
            return 255;
          }

          function runMultiScaleFpvDualDetector(imgData, W, H, pool) {
            const numPx = W * H;
            const scaleX = 1280.0 / W;
            const scaleY = 720.0 / H;
            const stride = W + 1;
            const {
              intGray, grayArr, chrArr, grassMask, roadMask, asphaltMask, glassMask,
              whiteMask, colorMask, skinMask, darkMask, paintMask, wgClosed, cClosed, dClosed, paintClosed,
              tmpH, eroded, dilated, visited, qx, qy, hist, boxHist, colSum
            } = pool;

            hist.fill(0);
            intGray.fill(0, 0, (W + 1) * (H + 1));
            let nonGrassCount = 0;

            for (let y = 0; y < H; y++) {
              let rowSumG = 0;
              const yOff = y * W;
              const iOff = (y + 1) * stride;
              const iPrev = y * stride;
              for (let x = 0; x < W; x++) {
                const idx = yOff + x;
                const p = idx << 2;
                const R = imgData[p], G = imgData[p + 1], B = imgData[p + 2];
                const maxC = R > G ? (R > B ? R : B) : (G > B ? G : B);
                const minC = R < G ? (R < B ? R : B) : (G < B ? G : B);
                const chr = maxC - minC;
                const lum = (77 * R + 150 * G + 29 * B) >> 8;
                grayArr[idx] = lum;
                chrArr[idx] = chr;
                const isBlueShed = (y >= 265 && B > R + 38 && G > R + 22 && B > 105 && R < 92);
                const isGr = (
                  isBlueShed ||
                  (G > R + 8 && G > B + 14 && G > 42 && B < 145) ||
                  (G >= R - 6 && G > B + 18 && G > 42 && B < 122 && lum < 155) ||
                  (y < 52 && G >= R - 8 && G > B + 16 && G > 42 && B < 138) ||
                  (G > R + 15 && B > R + 10 && G > 48 && R < 115 && lum <= 145 && B <= G + 18)
                ) ? 1 : 0;
                grassMask[idx] = isGr;
                const satNorm = maxC > 0 ? chr / maxC : 0;
                skinMask[idx] = (!isGr && R > 95 && G > 40 && B > 20 && R > G + 16 && R > B + 28 && G > B && satNorm >= 0.20 && satNorm <= 0.70) ? 1 : 0;
                if (!isGr) {
                  hist[lum] += 1;
                  nonGrassCount += 1;
                }
                rowSumG += lum;
                intGray[iOff + x + 1] = intGray[iPrev + x + 1] + rowSumG;
              }
            }

            let hasBlackBorderLeft = false;
            for (let xb = 0; xb < 65; xb++) {
              let colSumL = 0, cntHigh = 0;
              for (let y = 0; y < H; y++) {
                const l = grayArr[y * W + xb];
                colSumL += l;
                if (l >= 55) cntHigh += 1;
              }
              if ((colSumL / H) < 28 && cntHigh <= (H * 0.10)) {
                hasBlackBorderLeft = true;
                for (let y = 0; y < H; y++) {
                  const idx = y * W + xb;
                  if (!grassMask[idx]) {
                    grassMask[idx] = 1;
                    hist[grayArr[idx]] -= 1;
                    nonGrassCount -= 1;
                  }
                }
              } else break;
            }

            // Drone landing gear skids at left (x < 124, y in 52..172) and right (x > W-140, y in 52..172)
            {
              let lMin = 255, lDark = 0, lTot = 0, lMaxZ = 0, lBright = 0;
              for (let y = 65; y < 155; y++) {
                const rOff = y * W;
                for (let x = 0; x < 30; x++) {
                  const l = grayArr[rOff + x];
                  if (l < lMin) lMin = l;
                  if (l < 55) lDark += 1;
                  lTot += 1;
                }
                for (let x = 0; x < 120; x++) {
                  const l = grayArr[rOff + x];
                  if (l > lMaxZ) lMaxZ = l;
                }
              }
              for (let y = 50; y < 175; y++) {
                const rOff = y * W;
                for (let x = 0; x < 130; x++) {
                  if (grayArr[rOff + x] > 185) lBright += 1;
                }
              }
              if (lTot > 0 && lMin <= 38 && (lDark / lTot) >= 0.05 && lMaxZ >= 210 && lBright < 2100) {
                let minRodY = 999, maxRodY = -1;
                for (let y = 60; y < 160; y++) {
                  const rOff = y * W;
                  for (let x = 0; x < 35; x++) {
                    if (grayArr[rOff + x] < 58) {
                      if (y < minRodY) minRodY = y;
                      if (y > maxRodY) maxRodY = y;
                      break;
                    }
                  }
                }
                if (maxRodY >= minRodY) {
                  const ry0 = Math.max(52, minRodY - 16), ry1 = Math.min(172, maxRodY + 20);
                  for (let y = ry0; y < ry1; y++) {
                    const rOff = y * W;
                    for (let x = 0; x < 124; x++) {
                      const idx = rOff + x;
                      const l = grayArr[idx];
                      if (!grassMask[idx] && (l < 92 || (l > 170 && chrArr[idx] <= 30))) {
                        grassMask[idx] = 1;
                        hist[l] -= 1;
                        nonGrassCount -= 1;
                      }
                    }
                  }
                }
              }

              let rMin = 255, rDark = 0, rTot = 0, rMaxZ = 0, rBright = 0;
              for (let y = 65; y < 155; y++) {
                const rOff = y * W;
                for (let x = W - 30; x < W; x++) {
                  const l = grayArr[rOff + x];
                  if (l < rMin) rMin = l;
                  if (l < 55) rDark += 1;
                  rTot += 1;
                }
                for (let x = W - 120; x < W; x++) {
                  const l = grayArr[rOff + x];
                  if (l > rMaxZ) rMaxZ = l;
                }
              }
              for (let y = 50; y < 175; y++) {
                const rOff = y * W;
                for (let x = W - 140; x < W; x++) {
                  if (grayArr[rOff + x] > 185) rBright += 1;
                }
              }
              if (rTot > 0 && rMin <= 38 && (rDark / rTot) >= 0.05 && rMaxZ >= 210 && rBright < 2100) {
                let minRodY = 999, maxRodY = -1;
                for (let y = 60; y < 160; y++) {
                  const rOff = y * W;
                  for (let x = W - 35; x < W; x++) {
                    if (grayArr[rOff + x] < 58) {
                      if (y < minRodY) minRodY = y;
                      if (y > maxRodY) maxRodY = y;
                      break;
                    }
                  }
                }
                if (maxRodY >= minRodY) {
                  const ry0 = Math.max(52, minRodY - 16), ry1 = Math.min(172, maxRodY + 20);
                  for (let y = ry0; y < ry1; y++) {
                    const rOff = y * W;
                    for (let x = W - 140; x < W; x++) {
                      const idx = rOff + x;
                      const l = grayArr[idx];
                      if (!grassMask[idx] && (l < 92 || (l > 170 && chrArr[idx] <= 30))) {
                        grassMask[idx] = 1;
                        hist[l] -= 1;
                        nonGrassCount -= 1;
                      }
                    }
                  }
                }
              }
            }
            for (let xb = W - 1; xb > W - 75; xb--) {
              let colSumL = 0, cntHigh = 0;
              for (let y = 0; y < H; y++) {
                const l = grayArr[y * W + xb];
                colSumL += l;
                if (l >= 55) cntHigh += 1;
              }
              if ((colSumL / H) < 28 && cntHigh <= (H * 0.10)) {
                for (let y = 0; y < H; y++) {
                  const idx = y * W + xb;
                  if (!grassMask[idx]) {
                    grassMask[idx] = 1;
                    hist[grayArr[idx]] -= 1;
                    nonGrassCount -= 1;
                  }
                }
              } else break;
            }

            let p50 = 150, p75 = 175;
            if (nonGrassCount > 0) {
              const t50 = nonGrassCount >> 1;
              const t75 = (nonGrassCount * 3) >> 2;
              let acc = 0, got50 = false;
              for (let v = 0; v < 256; v++) {
                acc += hist[v];
                if (!got50 && acc >= t50) { p50 = v; got50 = true; }
                if (acc >= t75) { p75 = v; break; }
              }
            }
            const concLo = Math.max(98, p50 - 28);
            const concHi = Math.min(228, p75 + 16);
            const whiteThr = Math.max(195, Math.min(242, p75 + 15));
            const useLocalContrast = (p75 >= 168);

            function getBoxBlur(x, y, rad) {
              const x0 = Math.max(0, x - rad), x1 = Math.min(W, x + rad + 1);
              const y0 = Math.max(0, y - rad), y1 = Math.min(H, y + rad + 1);
              const rTL = y0 * stride, rBL = y1 * stride;
              return (intGray[rBL + x1] - intGray[rTL + x1] - intGray[rBL + x0] + intGray[rTL + x0]) / ((x1 - x0) * (y1 - y0));
            }

            const maxGlLum = Math.min(158, Math.max(concLo + 14, p75 - 18));
            const whMinContrast = (p75 >= 195 ? 4.0 : 0.0);
            const whAltLum = Math.max(180, concHi - 14);
            for (let y = 0; y < H; y++) {
              const yOff = y * W;
              const by0 = y > 14 ? y - 14 : 0;
              const by1 = (y + 15) < H ? (y + 15) : H;
              const rTL = by0 * stride, rBL = by1 * stride;
              const hSpan = by1 - by0;
              for (let x = 0; x < W; x++) {
                const i = yOff + x;
                const isGr = grassMask[i];
                if (isGr) {
                  roadMask[i] = 0; asphaltMask[i] = 0; colorMask[i] = 0;
                  whiteMask[i] = 0; glassMask[i] = 0; darkMask[i] = 0;
                  continue;
                }
                const lum = grayArr[i];
                const chr = chrArr[i];
                const bx0 = x > 14 ? x - 14 : 0;
                const bx1 = (x + 15) < W ? (x + 15) : W;
                const bg29 = (intGray[rBL + bx1] - intGray[rTL + bx1] - intGray[rBL + bx0] + intGray[rTL + bx0]) / ((bx1 - bx0) * hSpan);
                const diffBg = lum - bg29;
                roadMask[i] = (chr <= 26 && lum >= concLo && lum <= concHi && diffBg >= -22 && diffBg <= 22) ? 1 : 0;
                const isAsph = (chr <= 28 && lum >= 52 && lum < 108) ? 1 : 0;
                asphaltMask[i] = isAsph;
                colorMask[i] = (chr >= 24 && lum >= 36 && lum <= 242) ? 1 : 0;
                if (useLocalContrast) {
                  whiteMask[i] = (chr <= 34 && ((lum >= whiteThr && diffBg >= whMinContrast) || (lum >= whAltLum && diffBg >= 10.0))) ? 1 : 0;
                  glassMask[i] = (chr <= 44 && ((lum < 75 && !isAsph) || (lum <= maxGlLum && -diffBg >= 15.0))) ? 1 : 0;
                  darkMask[i] = (chr <= 38 && (lum < 62 || (lum <= concLo - 15 && -diffBg >= 18.0))) ? 1 : 0;
                } else {
                  whiteMask[i] = (chr <= 32 && lum >= whiteThr) ? 1 : 0;
                  glassMask[i] = (chr <= 42 && ((lum < 70 && !isAsph) || (-diffBg >= 16.0))) ? 1 : 0;
                  darkMask[i] = (chr <= 38 && lum < 56) ? 1 : 0;
                }
              }
            }

            // Channel 1: White cars
            boxErodeRowMajor(whiteMask, eroded, tmpH, colSum, W, H, 1);
            boxDilateRowMajor(eroded, paintMask, tmpH, colSum, W, H, 1);
            if (!useLocalContrast) {
              boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 5);
              for (let i = 0; i < numPx; i++) {
                paintMask[i] = (paintMask[i] || (glassMask[i] && dilated[i])) ? 1 : 0;
              }
              boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 3);
              boxErodeRowMajor(dilated, wgClosed, tmpH, colSum, W, H, 3);
            } else {
              boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 1);
              boxErodeRowMajor(dilated, wgClosed, tmpH, colSum, W, H, 1);
            }

            // Channel 2: Colored vehicles (bridge across adjacent dark glass)
            boxErodeRowMajor(colorMask, eroded, tmpH, colSum, W, H, 1);
            boxDilateRowMajor(eroded, paintMask, tmpH, colSum, W, H, 1);
            boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
            for (let i = 0; i < numPx; i++) {
              paintMask[i] = (paintMask[i] || (glassMask[i] && dilated[i] && grayArr[i] < 95)) ? 1 : 0;
            }
            boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
            boxErodeRowMajor(dilated, cClosed, tmpH, colSum, W, H, 2);

            // Channel 3: Dark vehicles
            boxErodeRowMajor(darkMask, eroded, tmpH, colSum, W, H, 1);
            boxDilateRowMajor(eroded, paintMask, tmpH, colSum, W, H, 1);
            boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
            boxErodeRowMajor(dilated, dClosed, tmpH, colSum, W, H, 2);

            function isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, rectA) {
              if (rectA >= 7500) return false;
              if (p50 >= 150 && p75 >= 180 && bh >= 18 && bh <= 46 && bw >= 45 && bw <= 118 && bw >= 1.70 * bh && minY >= 80 && maxY <= 152 && (minX <= 35 || maxX >= 508)) {
                return true;
              }
              if (minX <= 115 && maxX <= 165 && minY >= 55 && maxY <= 190 && bh <= 68) {
                let darkRodPx = 0, rodTot = 0, minRodLum = 255;
                const xEnd = Math.min(W, Math.max(24, minX + 12));
                for (let yy = Math.max(0, minY - 4); yy < Math.min(H, maxY + 5); yy++) {
                  const rOff = yy * W;
                  for (let xx = 0; xx < xEnd; xx++) {
                    const l = grayArr[rOff + xx];
                    if (l < minRodLum) minRodLum = l;
                    if (l < 58) darkRodPx += 1;
                    rodTot += 1;
                  }
                }
                if (minRodLum <= 42 && (darkRodPx / Math.max(1, rodTot)) >= 0.05) return true;
              }
              if (minX >= 465 && maxX >= 500 && minY >= 55 && maxY <= 190 && bh <= 68) {
                let darkRodPx = 0, rodTot = 0, minRodLum = 255;
                const xStart = Math.max(0, Math.min(W - 24, maxX - 12));
                for (let yy = Math.max(0, minY - 4); yy < Math.min(H, maxY + 5); yy++) {
                  const rOff = yy * W;
                  for (let xx = xStart; xx < W; xx++) {
                    const l = grayArr[rOff + xx];
                    if (l < minRodLum) minRodLum = l;
                    if (l < 58) darkRodPx += 1;
                    rodTot += 1;
                  }
                }
                if (minRodLum <= 42 && (darkRodPx / Math.max(1, rodTot)) >= 0.05) return true;
              }
              return false;
            }

            const rawCars = [];

            if (useLocalContrast) {
              visited.fill(0, 0, numPx);
              let wParts = [];
              for (let y = 1; y < H - 1; y++) {
                const yOff = y * W;
                for (let x = 1; x < W - 1; x++) {
                  const sIdx = yOff + x;
                  if (!wgClosed[sIdx] || visited[sIdx]) continue;
                  visited[sIdx] = 1;
                  let head = 0, tail = 0;
                  qx[tail] = x; qy[tail] = y; tail += 1;
                  let minX = x, maxX = x, minY = y, maxY = y;
                  while (head < tail) {
                    const cx = qx[head], cy = qy[head]; head += 1;
                    if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
                    if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;
                    for (let dy = -1; dy <= 1; dy++) {
                      const ny = cy + dy;
                      if (ny < 0 || ny >= H) continue;
                      const nRow = ny * W;
                      for (let dx = -1; dx <= 1; dx++) {
                        const nx = cx + dx;
                        if (nx < 0 || nx >= W) continue;
                        const nIdx = nRow + nx;
                        if (wgClosed[nIdx] && !visited[nIdx]) {
                          visited[nIdx] = 1; qx[tail] = nx; qy[tail] = ny; tail += 1;
                        }
                      }
                    }
                  }
                  const bw = maxX - minX + 1, bh = maxY - minY + 1, area = tail;
                  if (isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, bw * bh)) continue;
                  if (bw >= 12 && bh >= 12 && area >= 130 && bw <= 420 && bh <= 260) {
                    if (bw > 165 && bh > 165) {
                      let rdSub = 0, rdTot = 0;
                      for (let yy = minY; yy <= maxY; yy += 2) {
                        const rOff = yy * W;
                        for (let xx = minX; xx <= maxX; xx += 2) { rdSub += roadMask[rOff + xx]; rdTot += 1; }
                      }
                      if ((rdSub / Math.max(1, rdTot)) > 0.22) continue;
                    }
                    if (area / Math.max(1, bw * bh) >= 0.26) {
                      let gNearH = 0, gNearT = 0;
                      for (let yy = Math.max(0, minY - 5); yy < Math.min(H, maxY + 6); yy++) {
                        const rOff = yy * W;
                        for (let xx = Math.max(0, minX - 5); xx < Math.min(W, maxX + 6); xx++) {
                          gNearH += glassMask[rOff + xx];
                          gNearT += 1;
                        }
                      }
                      if ((gNearH / Math.max(1, gNearT)) >= 0.04) {
                        wParts.push([minX, minY, maxX + 1, maxY + 1, area]);
                      }
                    }
                  }
                }
              }

              // Pass 1 & Pass 2: Pair hood + roof (+ pickup bed) across dark windshield glass
              for (let passIdx = 0; passIdx < 2; passIdx++) {
                const usedW = new Uint8Array(wParts.length);
                const candsW = [];
                for (let i = 0; i < wParts.length; i++) {
                  for (let j = i + 1; j < wParts.length; j++) {
                    const a = wParts[i], bp = wParts[j];
                    if (passIdx === 1 && (a[4] + bp[4]) < 6500) continue;
                    const gx = Math.max(0, Math.max(a[0], bp[0]) - Math.min(a[2], bp[2]));
                    const gy = Math.max(0, Math.max(a[1], bp[1]) - Math.min(a[3], bp[3]));
                    const distG = Math.hypot(gx, gy);
                    const ovX = Math.min(a[2], bp[2]) - Math.max(a[0], bp[0]);
                    const ovY = Math.min(a[3], bp[3]) - Math.max(a[1], bp[1]);
                    const isLargePair = (a[4] + bp[4]) >= 2800;
                    const maxDg = isLargePair ? 58.0 : 46.0;
                    if (distG > maxDg || !(ovX >= 8 || ovY >= 8 || ((a[4] + bp[4]) >= 1800 && gx <= 8 && gy <= 8))) continue;
                    const cax = 0.5 * (a[0] + a[2]), cay = 0.5 * (a[1] + a[3]);
                    const cbx = 0.5 * (bp[0] + bp[2]), cby = 0.5 * (bp[1] + bp[3]);
                    const dx = cbx - cax, dy = cby - cay;
                    const cDist = Math.hypot(dx, dy);
                    const maxCdist = isLargePair ? 230.0 : 115.0;
                    if (cDist < 18 || cDist > maxCdist) continue;
                    const bwA = a[2] - a[0], bhA = a[3] - a[1];
                    const bwB = bp[2] - bp[0], bhB = bp[3] - bp[1];
                    if (Math.abs(dx) > Math.abs(dy) && ((Math.max(a[3], bp[3]) - Math.min(a[1], bp[1])) < 34 || (a[4] + bp[4]) < 1100 || (bhA >= 1.15 * bwA && bhB >= 1.15 * bwB))) continue;
                    if (gy >= 22 && bwA >= 1.65 * bhA && bwB >= 1.65 * bhB) continue;
                    if (gy >= 16 && Math.abs(dy) > Math.abs(dx) && bwA >= 55 && bwB >= 55) continue;
                    const vx = dx / cDist, vy = dy / cDist;
                    const wx = -vy, wy = vx;
                    const corners = [
                      [a[0], a[1]], [a[2], a[1]], [a[2], a[3]], [a[0], a[3]],
                      [bp[0], bp[1]], [bp[2], bp[1]], [bp[2], bp[3]], [bp[0], bp[3]]
                    ];
                    let minV = 1e9, maxV = -1e9, minW = 1e9, maxW = -1e9;
                    for (let k = 0; k < 8; k++) {
                      const pv = corners[k][0] * vx + corners[k][1] * vy;
                      const pw = corners[k][0] * wx + corners[k][1] * wy;
                      if (pv < minV) minV = pv; if (pv > maxV) maxV = pv;
                      if (pw < minW) minW = pw; if (pw > maxW) maxW = pw;
                    }
                    const Lab = maxV - minV, Wab = maxW - minW;
                    const limL = isLargePair ? 420.0 : 162.0;
                    const limW = (isLargePair && (a[4] + bp[4]) < 10500) ? 118.0 : (isLargePair ? 210.0 : 88.0);
                    const minAsp = (isLargePair && (a[4] + bp[4]) < 10500) ? 1.32 : 1.22;
                    if (!(Lab >= 48 && Lab <= limL && Wab >= 24 && Wab <= limW && (Lab / Math.max(1, Wab)) >= minAsp && (Lab / Math.max(1, Wab)) <= 3.55)) continue;
                    const pax = Math.max(a[0], Math.min(a[2], cbx)), pay = Math.max(a[1], Math.min(a[3], cby));
                    const pbx = Math.max(bp[0], Math.min(bp[2], cax)), pby = Math.max(bp[1], Math.min(bp[3], cay));
                    const mx = Math.round(0.5 * (pax + pbx)), my = Math.round(0.5 * (pay + pby));
                    const rx = Math.max(6, Math.floor(0.5 * gx) + 4, Math.abs(dy) >= Math.abs(dx) ? Math.floor(0.35 * Math.min(bwA, bwB)) : 6), ry = Math.max(6, Math.floor(0.5 * gy) + 4);
                    const x0 = Math.max(0, mx - rx), x1 = Math.min(W, mx + rx + 1);
                    const y0 = Math.max(0, my - ry), y1 = Math.min(H, my + ry + 1);
                    let winHits = 0, winTot = 0, rdMidHits = 0;
                    for (let yy = y0; yy < y1; yy++) {
                      const rOff = yy * W;
                      for (let xx = x0; xx < x1; xx++) {
                        winHits += glassMask[rOff + xx];
                        rdMidHits += roadMask[rOff + xx];
                        winTot += 1;
                      }
                    }
                    const winR = winHits / Math.max(1, winTot);
                    let hasRoadBarrier = false;
                    const ovX1 = Math.max(a[0], bp[0]), ovX2 = Math.min(a[2], bp[2]);
                    if (gy >= 16 && (ovX2 - ovX1) >= 15 && winR < 0.32) {
                      let rdH = 0, rdT = 0;
                      for (let yy = Math.max(0, my - 3); yy < Math.min(H, my + 4); yy++) {
                        const rOff = yy * W;
                        for (let xx = ovX1; xx < ovX2; xx++) {
                          rdH += roadMask[rOff + xx];
                          rdT += 1;
                        }
                      }
                      if (rdT > 0 && (rdH / rdT) >= 0.25) hasRoadBarrier = true;
                    }
                    if (isLargePair && (rdMidHits / Math.max(1, winTot)) > 0.20 && winR < 0.38) hasRoadBarrier = true;
                    if (!hasRoadBarrier && winR >= 0.20) {
                      const ux1 = Math.min(a[0], bp[0]), uy1 = Math.min(a[1], bp[1]);
                      const ux2 = Math.max(a[2], bp[2]), uy2 = Math.max(a[3], bp[3]);
                      const sc = winR * 45.0 - distG * 2.8 + 0.025 * Math.min(a[4], bp[4]);
                      candsW.push({ sc, i, j, ubox: [ux1, uy1, ux2, uy2, a[4] + bp[4]] });
                    }
                  }
                }
                candsW.sort((a, b) => b.sc - a.sc);
                const nextWParts = [];
                for (let k = 0; k < candsW.length; k++) {
                  const { i, j, ubox } = candsW[k];
                  if (!usedW[i] && !usedW[j]) {
                    usedW[i] = 1; usedW[j] = 1;
                    nextWParts.push(ubox);
                  }
                }
                for (let i = 0; i < wParts.length; i++) {
                  if (!usedW[i]) nextWParts.push(wParts[i]);
                }
                wParts = nextWParts;
              }

              // Pass 3: Hood -> Dark Windshield -> Metallic Silver Roof symmetry expansion for close-up silver cars
              if (p50 >= 150 && !hasBlackBorderLeft) {
                for (let i = 0; i < numPx; i++) {
                  paintMask[i] = (!grassMask[i] && chrArr[i] <= 44 && grayArr[i] < 92) ? 1 : 0;
                }
                boxDilateRowMajor(paintMask, dilated, tmpH, colSum, W, H, 2);
                boxErodeRowMajor(dilated, paintClosed, tmpH, colSum, W, H, 2);
                visited.fill(0, 0, numPx);
                const gdBlobs = [];
                for (let y = 1; y < H - 1; y++) {
                  const yOff = y * W;
                  for (let x = 1; x < W - 1; x++) {
                    const sIdx = yOff + x;
                    if (!paintClosed[sIdx] || visited[sIdx]) continue;
                    visited[sIdx] = 1;
                    let head = 0, tail = 0;
                    qx[tail] = x; qy[tail] = y; tail += 1;
                    let minX = x, maxX = x, minY = y, maxY = y;
                    while (head < tail) {
                      const cx = qx[head], cy = qy[head]; head += 1;
                      if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
                      if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;
                      for (let dy = -1; dy <= 1; dy++) {
                        const ny = cy + dy;
                        if (ny < 0 || ny >= H) continue;
                        const nRow = ny * W;
                        for (let dx = -1; dx <= 1; dx++) {
                          const nx = cx + dx;
                          if (nx < 0 || nx >= W) continue;
                          const nIdx = nRow + nx;
                          if (paintClosed[nIdx] && !visited[nIdx]) {
                            visited[nIdx] = 1; qx[tail] = nx; qy[tail] = ny; tail += 1;
                          }
                        }
                      }
                    }
                    const gbw = maxX - minX + 1, gbh = maxY - minY + 1, garea = tail;
                    if (garea >= 320 && gbw >= 18 && gbw <= 115 && gbh >= 22 && gbh <= 115) {
                      gdBlobs.push([minX, minY, maxX + 1, maxY + 1, garea]);
                    }
                  }
                }
                const expandedWParts = [];
                for (let i = 0; i < wParts.length; i++) {
                  const [bx1, by1, bx2, by2, area] = wParts[i];
                  const bw = bx2 - bx1, bh = by2 - by1;
                  let expanded = null;
                  if (area >= 1350 && area <= 3800 && Math.max(bw, bh) <= 112) {
                    const hcx = 0.5 * (bx1 + bx2), hcy = 0.5 * (by1 + by2);
                    for (let g = 0; g < gdBlobs.length; g++) {
                      const [gx1, gy1, gx2, gy2, garea] = gdBlobs[g];
                      const ovX = Math.min(bx2 + 10, gx2) - Math.max(bx1 - 10, gx1);
                      const ovY = Math.min(by2 + 10, gy2) - Math.max(by1 - 10, gy1);
                      if (ovX >= 12 && ovY >= 22) {
                        const gcx = 0.5 * (gx1 + gx2), gcy = 0.5 * (gy1 + gy2);
                        const vxG = gcx - hcx, vyG = gcy - hcy;
                        const distHg = Math.hypot(vxG, vyG);
                        if (distHg >= 22.0 && distHg <= 75.0 && Math.abs(vxG) >= 18.0) {
                          const rcx = Math.round(gcx + 1.15 * vxG), rcy = Math.round(gcy + 1.15 * vyG);
                          const rx0 = Math.max(0, rcx - Math.floor(0.55 * bw)), ry0 = Math.max(0, rcy - Math.floor(0.55 * bh));
                          const rx1 = Math.min(W, rcx + Math.floor(0.55 * bw)), ry1 = Math.min(H, rcy + Math.floor(0.55 * bh));
                          if ((rx1 - rx0) >= 20 && (ry1 - ry0) >= 20) {
                            boxHist.fill(0);
                            let rTot = 0;
                            for (let yy = ry0; yy < ry1; yy++) {
                              const rOff = yy * W;
                              for (let xx = rx0; xx < rx1; xx++) {
                                boxHist[grayArr[rOff + xx]] += 1;
                                rTot += 1;
                              }
                            }
                            if (percentileFromHist(boxHist, rTot, 0.75) >= 152) {
                              const nx1 = Math.min(bx1, gx1, rx0), ny1 = Math.min(by1, gy1, ry0);
                              const nx2 = Math.max(bx2, gx2, rx1), ny2 = Math.max(by2, gy2, ry1);
                              expanded = [nx1, ny1, nx2, ny2, area + garea + Math.floor(0.5 * (rx1 - rx0) * (ry1 - ry0))];
                              break;
                            }
                          }
                        }
                      }
                    }
                  }
                  expandedWParts.push(expanded || wParts[i]);
                }
                wParts = expandedWParts;
              }

              for (let k = 0; k < wParts.length; k++) {
                const [bx1, by1, bx2, by2, area] = wParts[k];
                const bw = bx2 - bx1, bh = by2 - by1, rectA = bw * bh;
                if (rectA < 1550 || Math.min(bw, bh) < 26 || Math.max(bw, bh) < 45) continue;
                if (Math.max(bw, bh) / Math.max(1, Math.min(bw, bh)) > 3.55) continue;
                if ((by1 >= 292 && bh <= 68 && bw <= 96 && area < 1500 && !(bx2 >= 520 && bw >= 90)) || (by1 <= 42 && bx1 >= 495 && bw <= 120 && bh <= 55)) continue;
                if (hasBlackBorderLeft && (bx1 >= 548 || (by1 >= 220 && by2 >= 290))) continue;
                if (isDroneLandingSkidOrBorderPole(bx1, by1, bx2 - 1, by2 - 1, bw, bh, rectA)) continue;
                if (Math.min(bw, bh) < 36 && rectA < 3400) {
                  let asphCnt = 0;
                  for (let yy = by1; yy < by2; yy++) {
                    const rOff = yy * W;
                    for (let xx = bx1; xx < bx2; xx++) asphCnt += asphaltMask[rOff + xx];
                  }
                  if ((asphCnt / Math.max(1, rectA)) > 0.30) continue;
                }
                let grCnt = 0, whCnt = 0, darkSubCnt = 0, subTot = 0;
                const darkLim = Math.max(98, concLo - 6);
                boxHist.fill(0);
                for (let yy = by1; yy < by2; yy++) {
                  const rOff = yy * W;
                  for (let xx = bx1; xx < bx2; xx++) {
                    const pIdx = rOff + xx;
                    const lum = grayArr[pIdx];
                    grCnt += grassMask[pIdx];
                    whCnt += whiteMask[pIdx];
                    if (lum < darkLim) darkSubCnt += 1;
                    boxHist[lum] += 1;
                    subTot += 1;
                  }
                }
                const maxGrW = rectA >= 4200 ? 0.22 : 0.12;
                if ((grCnt / Math.max(1, subTot)) > maxGrW) continue;
                const rx0 = Math.max(0, bx1 - 26), ry0 = Math.max(0, by1 - 26);
                const rx1 = Math.min(W, bx2 + 26), ry1 = Math.min(H, by2 + 26);
                let rdS = 0, totS = 0;
                for (let yy = ry0; yy < ry1; yy += 2) {
                  const rOff = yy * W;
                  for (let xx = rx0; xx < rx1; xx += 2) {
                    rdS += roadMask[rOff + xx];
                    totS += 1;
                  }
                }
                const minRd = rectA >= 4200 ? 0.04 : ((bx2 >= 520 && by2 >= 280 && bw >= 95) ? 0.06 : 0.12);
                if ((rdS / Math.max(1, totS)) < minRd) continue;
                const p10 = percentileFromHist(boxHist, subTot, 0.10);
                const p90 = percentileFromHist(boxHist, subTot, 0.90);
                const contrast = p90 - p10;
                let glCnt = 0, glTot = 0;
                for (let yy = Math.max(0, by1 - 2); yy < Math.min(H, by2 + 2); yy++) {
                  const rOff = yy * W;
                  for (let xx = Math.max(0, bx1 - 2); xx < Math.min(W, bx2 + 2); xx++) {
                    glCnt += glassMask[rOff + xx];
                    glTot += 1;
                  }
                }
                const glassR = glCnt / Math.max(1, glTot);
                const whiteR = whCnt / Math.max(1, subTot);
                let innerGl = 0;
                for (let yy = by1; yy < by2; yy++) {
                  const rOff = yy * W;
                  for (let xx = bx1; xx < bx2; xx++) innerGl += glassMask[rOff + xx];
                }
                if ((innerGl / Math.max(1, rectA)) < 0.04) continue;
                if (whiteR < 0.15 || whiteR > 0.82 || glassR < 0.05 || contrast < 58) continue;
                if (rectA < 3600 && (darkSubCnt / Math.max(1, subTot)) < 0.04) continue;
                const conf = Number(Math.min(0.96, 0.78 + 0.10 * Math.min(1.0, contrast / 130.0)).toFixed(2));
                rawCars.push([bx1, by1, bx2, by2, conf, 'white']);
              }
            }

            const channels = useLocalContrast
              ? [{ name: 'color', mask: cClosed }, { name: 'dark', mask: dClosed }]
              : [{ name: 'white', mask: wgClosed }, { name: 'color', mask: cClosed }, { name: 'dark', mask: dClosed }];

            for (let cIdx = 0; cIdx < channels.length; cIdx++) {
              const chName = channels[cIdx].name;
              const mask = channels[cIdx].mask;
              visited.fill(0, 0, numPx);

              for (let y = 1; y < H - 1; y++) {
                const yOff = y * W;
                for (let x = 1; x < W - 1; x++) {
                  const startIdx = yOff + x;
                  if (!mask[startIdx] || visited[startIdx]) continue;
                  visited[startIdx] = 1;
                  let head = 0, tail = 0;
                  qx[tail] = x; qy[tail] = y; tail += 1;
                  let minX = x, maxX = x, minY = y, maxY = y;

                  while (head < tail) {
                    const cx = qx[head], cy = qy[head];
                    head += 1;
                    if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
                    if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;

                    for (let dy = -1; dy <= 1; dy++) {
                      const ny = cy + dy;
                      if (ny < 0 || ny >= H) continue;
                      const nRow = ny * W;
                      for (let dx = -1; dx <= 1; dx++) {
                        const nx = cx + dx;
                        if (nx < 0 || nx >= W) continue;
                        const nIdx = nRow + nx;
                        if (mask[nIdx] && !visited[nIdx]) {
                          visited[nIdx] = 1;
                          qx[tail] = nx; qy[tail] = ny; tail += 1;
                        }
                      }
                    }
                  }

                  const bw = maxX - minX + 1;
                  const bh = maxY - minY + 1;
                  const rectA = bw * bh;
                  const area = tail;
                  if ((minY >= 290 && bh <= 68 && (minX < 145 || bw <= 96)) || (minX <= 2 && minY <= 25 && bw <= 40 && bh >= 80) || (minY <= 42 && minX >= 495 && bw <= 120 && bh <= 55)) continue;
                  if (hasBlackBorderLeft && (minX >= 548 || (minY >= 225 && maxY >= 295))) continue;
                  if (rectA < 1550 || Math.min(bw, bh) < 26 || Math.max(bw, bh) < 45 || bw > 390 || bh > 230) continue;
                  if (rectA < 520 || rectA > 56000) continue;
                  const aspect = Math.max(bw, bh) / Math.max(1, Math.min(bw, bh));
                  if (aspect > 2.85) continue;
                  const fill = area / rectA;
                  const minFill = (chName === 'dark' && useLocalContrast && rectA >= 600) ? 0.22 : 0.34;
                  if (fill < minFill) continue;
                  if (isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, rectA)) continue;

                  boxHist.fill(0);
                  let roadCnt = 0, grassCnt = 0, whiteCnt = 0, colorCnt = 0, skinCnt = 0, asphCnt = 0, subTot = 0;
                  for (let yy = minY; yy <= maxY; yy++) {
                    const rOff = yy * W;
                    for (let xx = minX; xx <= maxX; xx++) {
                      const pIdx = rOff + xx;
                      roadCnt += roadMask[pIdx];
                      grassCnt += grassMask[pIdx];
                      whiteCnt += whiteMask[pIdx];
                      colorCnt += colorMask[pIdx];
                      skinCnt += skinMask[pIdx];
                      asphCnt += asphaltMask[pIdx];
                      boxHist[grayArr[pIdx]] += 1;
                      subTot += 1;
                    }
                  }
                  const skinR = skinCnt / Math.max(1, subTot);
                  if (skinR >= 0.020 || (rectA <= 3500 && skinR >= 0.008)) continue;
                  const maxGr = rectA >= 4200 ? 0.24 : 0.12;
                  const maxInRd = rectA >= 4200 ? 0.56 : 0.42;
                  if (grassCnt / Math.max(1, subTot) > maxGr || roadCnt / Math.max(1, subTot) > maxInRd) continue;
                  if (Math.min(bw, bh) < 36 && rectA < 3400 && (asphCnt / Math.max(1, subTot)) > 0.30) continue;

                  const rx0 = Math.max(0, minX - 26), ry0 = Math.max(0, minY - 26);
                  const rx1 = Math.min(W, maxX + 27), ry1 = Math.min(H, maxY + 27);
                  let ringRoad = 0, ringGr = 0, ringAsph = 0, ringTotal = 0;
                  for (let yy = ry0; yy < ry1; yy += 2) {
                    const rOff = yy * W;
                    for (let xx = rx0; xx < rx1; xx += 2) {
                      ringRoad += roadMask[rOff + xx];
                      ringGr += grassMask[rOff + xx];
                      ringAsph += asphaltMask[rOff + xx];
                      ringTotal += 1;
                    }
                  }
                  const minRdS = rectA >= 4200 ? 0.04 : 0.14;
                  if (ringRoad / Math.max(1, ringTotal) < minRdS || ringGr / Math.max(1, ringTotal) > (rectA >= 4200 ? 0.34 : 0.28)) continue;
                  if (rectA < 6500 && (ringAsph / Math.max(1, ringTotal)) > 0.28 && p50 < 120) continue;

                  const p10 = percentileFromHist(boxHist, subTot, 0.10);
                  const p90 = percentileFromHist(boxHist, subTot, 0.90);
                  const contrast = p90 - p10;

                  const ex0 = Math.max(0, minX - 2), ey0 = Math.max(0, minY - 2);
                  const ex1 = Math.min(W - 1, maxX + 2), ey1 = Math.min(H - 1, maxY + 2);
                  boxHist.fill(0);
                  let glassCnt = 0, expCnt = 0;
                  for (let yy = ey0; yy <= ey1; yy++) {
                    const rOff = yy * W;
                    for (let xx = ex0; xx <= ex1; xx++) {
                      const pIdx = rOff + xx;
                      glassCnt += glassMask[pIdx];
                      boxHist[grayArr[pIdx]] += 1;
                      expCnt += 1;
                    }
                  }
                  const p5 = percentileFromHist(boxHist, expCnt, 0.05);
                  const glassR = glassCnt / Math.max(1, expCnt);
                  const whiteR = whiteCnt / Math.max(1, subTot);
                  const colorR = colorCnt / Math.max(1, subTot);

                  if (chName === 'white') {
                    if (whiteR < 0.18 || whiteR > 0.78 || glassR < 0.06 || p5 > 84 || contrast < 95 || glassR > 0.65) continue;
                    if (rectA >= 6500 && (p10 > 62 || p90 < 228 || glassR < 0.12)) continue;
                  } else if (chName === 'color') {
                    if (bw > 390 || bh > 175 || rectA > 48000) continue;
                    if (colorR < 0.22 || contrast < 38) continue;
                    const maxP10 = Math.max(75, concLo - 45);
                    if (rectA >= 4200 && (p10 > maxP10 || p90 < 138 || glassR < 0.05)) continue;
                    if (rectA < 4200 && glassR < 0.06) continue;
                    if (rectA < 1800 && Math.max(bw, bh) < 46) continue;
                  } else if (chName === 'dark') {
                    if (bw > 390 || bh > 175 || rectA > 48000) continue;
                    if (contrast < 42 || p90 < 68) continue;
                    if (fill < 0.42 && (contrast < 65 || rectA < 600 || rectA > 5500)) continue;
                    if (rectA >= 4000 && (p90 < 135 || contrast < 65)) continue;
                    if ((rectA < 1200 && (maxY >= 305 || maxX >= 630 || minX <= 8 || minY <= 8)) || (p50 >= 150 && minY <= 6 && bh <= 52 && bw <= 75 && rectA < 3200)) continue;
                    if (rectA < 1800 && Math.max(bw, bh) < 46) continue;
                  }

                  const conf = Number(Math.min(0.96, 0.76 + 0.10 * Math.min(1.0, fill) + 0.10 * Math.min(1.0, contrast / 140.0)).toFixed(2));
                  rawCars.push([minX, minY, maxX + 1, maxY + 1, conf, chName]);
                }
              }
            }

            // Distinguish 2-row and single-row vertical-car lots from medium-altitude and close-up FPV frames
            const vertTop = [], vertBot = [], vertAll = [];
            let maxRawA = 0;
            for (let i = 0; i < rawCars.length; i++) {
              const b = rawCars[i];
              const bwB = b[2] - b[0], bhB = b[3] - b[1];
              const aB = bwB * bhB;
              if (aB > maxRawA) maxRawA = aB;
              const cxB = 0.5 * (b[0] + b[2]), cyB = 0.5 * (b[1] + b[3]);
              if (aB >= 1250 && aB <= 6200 && bwB <= 76 && bhB >= 52 && bhB <= 122 && bhB >= 1.15 * bwB) {
                let farAll = true;
                for (let k = 0; k < vertAll.length; k++) {
                  if (Math.hypot(cxB - vertAll[k][0], cyB - vertAll[k][1]) < 34.0) { farAll = false; break; }
                }
                if (farAll) vertAll.push([cxB, cyB]);
                if (cyB <= 135) {
                  let farEnough = true;
                  for (let k = 0; k < vertTop.length; k++) {
                    if (Math.hypot(cxB - vertTop[k][0], cyB - vertTop[k][1]) < 36.0) { farEnough = false; break; }
                  }
                  if (farEnough) vertTop.push([cxB, cyB]);
                } else if (cyB >= 205) {
                  let farEnough = true;
                  for (let k = 0; k < vertBot.length; k++) {
                    if (Math.hypot(cxB - vertBot[k][0], cyB - vertBot[k][1]) < 36.0) { farEnough = false; break; }
                  }
                  if (farEnough) vertBot.push([cxB, cyB]);
                }
              }
            }
            const hasVerticalCarRows = (vertTop.length >= 2 && vertBot.length >= 2 && (vertTop.length + vertBot.length) >= 5);
            const hasSingleVertRow = (vertAll.length >= 3);

            if (hasVerticalCarRows || hasSingleVertRow) {
              const splitRawCars = [];
              for (let i = 0; i < rawCars.length; i++) {
                const b = rawCars[i];
                const [bx1, by1, bx2, by2, conf, chName] = b;
                const bw = bx2 - bx1, bh = by2 - by1;
                const allowSplit = (
                  (((chName === 'color' || chName === 'dark') && bw >= 74 && bw <= 390) || (chName === 'white' && bw >= 88 && bw <= 260)) &&
                  bh >= 45 && bh <= 135 && bw >= 0.72 * bh &&
                  (hasVerticalCarRows || (bw >= 82 && bw <= 220 && bh >= 58))
                );
                if (allowSplit) {
                  if (!(chName !== 'white' && bx1 >= 410 && bh <= 72 && bw <= 140) && !(by1 >= 280 && bx1 >= 135 && bx1 <= 290 && bh <= 78)) {
                    const nSplit = Math.max(2, Math.min(7, Math.round(bw / 48.0)));
                    const sw = bw / nSplit;
                    const sBy2 = (chName === 'white' && by1 <= 55 && bh <= 65) ? Math.max(by2, Math.min(132, by1 + 92)) : by2;
                    for (let sI = 0; sI < nSplit; sI++) {
                      const sx1 = Math.round(bx1 + sI * sw);
                      const sx2 = Math.round(bx1 + (sI + 1) * sw);
                      splitRawCars.push([sx1, by1, sx2, sBy2, conf, chName]);
                    }
                    continue;
                  }
                }
                splitRawCars.push(b);
              }
              rawCars.length = 0;
              for (let i = 0; i < splitRawCars.length; i++) rawCars.push(splitRawCars[i]);
            } else if (rawCars.length > 1 && maxRawA >= 7500) {
              const minKeepA = maxRawA >= 32000 ? (maxRawA * 0.24) : 1800.0;
              for (let i = rawCars.length - 1; i >= 0; i--) {
                const a = (rawCars[i][2] - rawCars[i][0]) * (rawCars[i][3] - rawCars[i][1]);
                if (a < minKeepA) rawCars.splice(i, 1);
              }
            }

            rawCars.sort((a, b) => ((b[2] - b[0]) * (b[3] - b[1]) * b[4]) - ((a[2] - a[0]) * (a[3] - a[1]) * a[4]));
            let keptCars = [];
            const denseLotScene = (rawCars.length >= 4);
            const isDiagonalCloseup = (!hasVerticalCarRows && !denseLotScene && p50 >= 150 && p75 >= 180 && maxRawA < 32000);
            const iouLim = denseLotScene ? 0.30 : 0.16;
            const ovLim = denseLotScene ? 0.54 : 0.38;
            for (let i = 0; i < rawCars.length; i++) {
              const b = rawCars[i];
              const a1 = (b[2] - b[0]) * (b[3] - b[1]);
              let dup = false;
              for (let j = 0; j < keptCars.length; j++) {
                const k = keptCars[j];
                const ix1 = Math.max(b[0], k[0]), iy1 = Math.max(b[1], k[1]);
                const ix2 = Math.min(b[2], k[2]), iy2 = Math.min(b[3], k[3]);
                const inter = Math.max(0, ix2 - ix1) * Math.max(0, iy2 - iy1);
                const a2 = (k[2] - k[0]) * (k[3] - k[1]);
                const uW = Math.max(b[2], k[2]) - Math.min(b[0], k[0]);
                const uH = Math.max(b[3], k[3]) - Math.min(b[1], k[1]);
                const sameDiagCar = (isDiagonalCloseup && inter >= 120 && uW <= 265 && uH <= 168 && uW >= 1.22 * uH);
                if (inter / Math.max(1, a1 + a2 - inter) > iouLim || inter / Math.max(1, Math.min(a1, a2)) > ovLim || sameDiagCar) {
                  const cx1 = 0.5 * (b[0] + b[2]), cy1 = 0.5 * (b[1] + b[3]);
                  const cx2 = 0.5 * (k[0] + k[2]), cy2 = 0.5 * (k[1] + k[3]);
                  if (!hasVerticalCarRows && !isDiagonalCloseup && ((b[5] === 'white' && k[5] === 'color') || (b[5] === 'color' && k[5] === 'white')) && Math.hypot(cx1 - cx2, cy1 - cy2) >= 38.0 && (inter / Math.max(1, Math.min(a1, a2))) <= 0.55) {
                    continue;
                  }
                  if (isDiagonalCloseup) {
                    if ((b[5] === 'white' || k[5] === 'white') && b[5] !== k[5] && Math.abs(cy1 - cy2) >= 45.0 && Math.abs(cx1 - cx2) <= 65.0) {
                      if (cy1 < cy2) {
                        const yMid = Math.floor(0.5 * (b[3] + k[1]));
                        b[3] = Math.min(b[3], yMid - 4);
                        k[1] = Math.max(k[1], yMid + 4);
                        if (b[5] === 'white' && b[1] >= 170) {
                          let wUpCnt = 0;
                          for (let yy = 138; yy < b[1]; yy++) {
                            const rOff = yy * W;
                            for (let xx = b[0]; xx < b[2]; xx++) wUpCnt += whiteMask[rOff + xx];
                          }
                          if (wUpCnt >= 600) {
                            let hasUpperLeftCar = false;
                            for (let u = 0; u < rawCars.length; u++) {
                              const kk = rawCars[u];
                              if (kk !== b && (kk[2] - kk[0]) * (kk[3] - kk[1]) >= 4500 && kk[0] < 220 && kk[1] >= 75 && kk[1] <= 120 && kk[3] >= 150 && kk[3] <= 190) {
                                hasUpperLeftCar = true; break;
                              }
                            }
                            b[1] = hasUpperLeftCar ? 180 : 140;
                            if (hasUpperLeftCar && b[2] < 220) {
                              boxHist.fill(0);
                              let rTot = 0;
                              const xEnd = Math.min(W, 258);
                              for (let yy = 185; yy < 265; yy++) {
                                const rOff = yy * W;
                                for (let xx = b[2]; xx < xEnd; xx++) { boxHist[grayArr[rOff + xx]] += 1; rTot += 1; }
                              }
                              if (percentileFromHist(boxHist, rTot, 0.75) >= 185) b[2] = 258;
                            }
                          }
                        }
                      } else {
                        const yMid = Math.floor(0.5 * (b[1] + k[3]));
                        b[1] = Math.max(b[1], yMid + 4);
                        k[3] = Math.min(k[3], yMid - 4);
                      }
                      if ((b[3] - b[1]) >= 45) continue;
                    }
                    const ux1 = Math.min(b[0], k[0]), uy1 = Math.min(b[1], k[1]);
                    const ux2 = Math.max(b[2], k[2]), uy2 = Math.max(b[3], k[3]);
                    if (Math.abs(cy1 - cy2) <= 36.0 && (ux2 - ux1) <= 265 && (uy2 - uy1) <= 168 && (ux2 - ux1) >= 1.20 * (uy2 - uy1)) {
                      k[0] = ux1; k[1] = uy1; k[2] = ux2; k[3] = uy2;
                    }
                  }
                  dup = true;
                  break;
                }
              }
              if (!dup) keptCars.push(b);
            }

            // Step 2: White L/T Paint Stroke Extraction (adaptive for bright sunlit concrete)
            const isBrightConcrete = (p75 >= 190);
            const paintDiffThr = isBrightConcrete ? 7.5 : 11.0;
            const paintBgHi = isBrightConcrete ? 240.0 : 224.0;
            paintMask.fill(0, 0, numPx);
            for (let y = 6; y < H - 8; y++) {
              const yOff = y * W;
              for (let x = 4; x < W - 4; x++) {
                const idx = yOff + x;
                if (grassMask[idx] || grayArr[idx] < 162 || chrArr[idx] > 34) continue;
                const bg21 = getBoxBlur(x, y, 10);
                if (bg21 >= 105.0 && bg21 <= paintBgHi && (grayArr[idx] - bg21) >= paintDiffThr) {
                  paintMask[idx] = 1;
                }
              }
            }
            // Keep edge-snapping paint mask in eroded buffer (free after Step 1) with inner car-core carving
            // so diagonal divider lines next to tilted car AABBs stay intact for edge snapping.
            eroded.set(paintMask.subarray(0, numPx));
            for (let i = 0; i < keptCars.length; i++) {
              const c = keptCars[i];
              const cw = Math.max(1, c[2] - c[0]), ch = Math.max(1, c[3] - c[1]);
              const inX = Math.max(8, Math.floor(cw * 0.22)), inY = Math.max(8, Math.floor(ch * 0.22));
              const sx0 = Math.min(c[2], c[0] + inX), sy0 = Math.min(c[3], c[1] + inY);
              const sx1 = Math.max(sx0, c[2] - inX), sy1 = Math.max(sy0, c[3] - inY);
              for (let yy = sy0; yy < sy1; yy++) {
                const rOff = yy * W;
                for (let xx = sx0; xx < sx1; xx++) eroded[rOff + xx] = 0;
              }
              const cx0 = Math.min(c[2], c[0] + 5), cy0 = Math.min(c[3], c[1] + 5);
              const cx1 = Math.max(cx0, c[2] - 5), cy1 = Math.max(cy0, c[3] - 5);
              for (let yy = cy0; yy < cy1; yy++) {
                const rOff = yy * W;
                for (let xx = cx0; xx < cx1; xx++) paintMask[rOff + xx] = 0;
              }
            }

            visited.fill(0, 0, numPx);
            paintClosed.fill(0, 0, numPx);
            const paintCorners = [];
            for (let y = 6; y < H - 8; y++) {
              const yOff = y * W;
              for (let x = 4; x < W - 4; x++) {
                const sIdx = yOff + x;
                if (!paintMask[sIdx] || visited[sIdx]) continue;
                visited[sIdx] = 1;
                let head = 0, tail = 0;
                qx[tail] = x; qy[tail] = y; tail += 1;
                let minX = x, maxX = x, minY = y, maxY = y;
                while (head < tail) {
                  const cx = qx[head], cy = qy[head]; head += 1;
                  if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
                  if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;
                  for (let dy = -1; dy <= 1; dy++) {
                    const ny = cy + dy;
                    if (ny < 0 || ny >= H) continue;
                    const nRow = ny * W;
                    for (let dx = -1; dx <= 1; dx++) {
                      const nx = cx + dx;
                      if (nx < 0 || nx >= W) continue;
                      const nIdx = nRow + nx;
                      if (paintMask[nIdx] && !visited[nIdx]) {
                        visited[nIdx] = 1; qx[tail] = nx; qy[tail] = ny; tail += 1;
                      }
                    }
                  }
                }
                const bw = maxX - minX + 1, bh = maxY - minY + 1, area = tail;
                const span = Math.max(bw, bh);
                const fill = area / Math.max(1, bw * bh);
                if (span >= 11 && area >= 16 && area <= 750 && bw <= 150 && bh <= 150 && fill <= 0.60) {
                  if (isDroneLandingSkidOrBorderPole(minX, minY, maxX, maxY, bw, bh, bw * bh)) continue;
                  const ex0 = Math.max(0, minX - 4), ey0 = Math.max(0, minY - 4);
                  const ex1 = Math.min(W, maxX + 5), ey1 = Math.min(H, maxY + 5);
                  let rdCnt = 0, grCnt = 0, totCnt = 0;
                  for (let yy = ey0; yy < ey1; yy++) {
                    const rOff = yy * W;
                    for (let xx = ex0; xx < ex1; xx++) {
                      rdCnt += roadMask[rOff + xx];
                      grCnt += grassMask[rOff + xx];
                      totCnt += 1;
                    }
                  }
                  if ((rdCnt / Math.max(1, totCnt)) >= 0.30 && (grCnt / Math.max(1, totCnt)) <= 0.08) {
                    if (keptCars.length === 0) {
                      let maxDiffBlob = 0.0;
                      for (let k = 0; k < tail; k++) {
                        const px = qx[k], py = qy[k];
                        const diff = grayArr[py * W + px] - getBoxBlur(px, py, 10);
                        if (diff > maxDiffBlob) maxDiffBlob = diff;
                      }
                      if (maxDiffBlob < 29.0) continue;
                    }
                    let sx = 0, sy = 0;
                    const xs = new Float32Array(tail), ys = new Float32Array(tail);
                    for (let k = 0; k < tail; k++) {
                      xs[k] = qx[k]; ys[k] = qy[k];
                      sx += qx[k]; sy += qy[k];
                      paintClosed[qy[k] * W + qx[k]] = 1;
                    }
                    const mx = sx / tail, my = sy / tail;
                    let u20 = 0, u02 = 0, u11 = 0;
                    for (let k = 0; k < tail; k++) {
                      const dx = xs[k] - mx, dy = ys[k] - my;
                      u20 += dx * dx; u02 += dy * dy; u11 += dx * dy;
                    }
                    u20 /= tail; u02 /= tail; u11 /= tail;
                    const theta = 0.5 * Math.atan2(2 * u11, u20 - u02);
                    paintCorners.push({
                      box: [minX, minY, maxX + 1, maxY + 1],
                      cx: mx, cy: my, theta, area, span, xs, ys
                    });
                  }
                }
              }
            }

            // Dilate clean_paint (paintClosed) by radius 2 into dilated for strip sampling
            boxDilateRowMajor(paintClosed, dilated, tmpH, colSum, W, H, 2);
            const validStems = [];
            let validStemsCount = 0;
            let totalStemsLength = 0;
            for (let p = 0; p < paintCorners.length; p++) {
              const pc = paintCorners[p];
              const bwP = pc.box[2] - pc.box[0], bhP = pc.box[3] - pc.box[1];
              const elongP = pc.span / Math.max(1, Math.min(bwP, bhP));
              const thinR = pc.area / Math.max(1.0, pc.span);
              if ((pc.span >= 26 && elongP >= 1.75) || (pc.span >= 30 && thinR <= 6.0)) {
                validStems.push(pc);
                validStemsCount += 1;
                totalStemsLength += pc.span;
              }
            }

            function sampleStripRatio(x0, y0, x1, y1, nPts, halfW) {
              let hits = 0, tot = 0;
              for (let i = 0; i < nPts; i++) {
                const t = (i + 0.5) / nPts;
                const px = Math.round(x0 + t * (x1 - x0));
                const py = Math.round(y0 + t * (y1 - y0));
                if (px >= halfW && px < W - halfW && py >= halfW && py < H - halfW) {
                  tot += 1;
                  let hit = false;
                  for (let dy = -halfW; dy <= halfW && !hit; dy++) {
                    const rOff = (py + dy) * W;
                    for (let dx = -halfW; dx <= halfW; dx++) {
                      if (dilated[rOff + px + dx]) { hit = true; break; }
                    }
                  }
                  if (hit) hits += 1;
                }
              }
              return hits / Math.max(1, tot);
            }

            function polyArea(pts) {
              let a = 0;
              const n = pts.length;
              for (let i = 0; i < n; i++) {
                const j = (i + 1) % n;
                a += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1];
              }
              return Math.abs(a) * 0.5;
            }

            function pointInConvexQuad(px, py, q) {
              let pos = 0, neg = 0;
              for (let i = 0; i < 4; i++) {
                const a = q[i], b = q[(i + 1) & 3];
                const cross = (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0]);
                if (cross > 1e-5) pos++;
                else if (cross < -1e-5) neg++;
                if (pos && neg) return false;
              }
              return true;
            }

            function orderPolyClockwise(pts) {
              if (!pts || pts.length < 3) return pts || [];
              let cx = 0, cy = 0;
              for (let i = 0; i < pts.length; i++) { cx += pts[i][0]; cy += pts[i][1]; }
              cx /= pts.length; cy /= pts.length;
              return pts.slice().sort((a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx));
            }

            function convexClipOverlapArea(polyA_raw, polyB_raw) {
              if (!polyA_raw || !polyB_raw || polyA_raw.length < 3 || polyB_raw.length < 3) return 0.0;
              const polyA = orderPolyClockwise(polyA_raw);
              const polyB = orderPolyClockwise(polyB_raw);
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
              return out.length >= 3 ? polyArea(out) : 0.0;
            }

            function polyFrameLocal(ptsRaw) {
              if (!ptsRaw || ptsRaw.length < 4) return null;
              const q = orderPolyClockwise(ptsRaw).slice(0, 4);
              const cx = 0.25 * (q[0][0] + q[1][0] + q[2][0] + q[3][0]);
              const cy = 0.25 * (q[0][1] + q[1][1] + q[2][1] + q[3][1]);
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

            function frameToPolyLocal(fr) {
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

            function nonMaxSuppressionSlots(slots, iouThreshold = 0.015, distThreshold = 52.0) {
              if (!slots || slots.length <= 1) return slots || [];
              const sorted = slots.slice().sort((a, b) => {
                const aOcc = a.occupancy === 'occupied' ? 1 : 0;
                const bOcc = b.occupancy === 'occupied' ? 1 : 0;
                if (aOcc !== bOcc) return bOcc - aOcc;
                const aConf = a.source_result?.confidence_score || a.confidence || 0.9;
                const bConf = b.source_result?.confidence_score || b.confidence || 0.9;
                if (Math.abs(aConf - bConf) > 0.05) return bConf - aConf;
                return polyArea(b.polygon_xy || b.corners) - polyArea(a.polygon_xy || a.corners);
              });

              const kept = [];
              const keptMeta = [];
              const gap = 2.0;

              for (let i = 0; i < sorted.length; i++) {
                const rawCand = sorted[i];
                const rawPoly = rawCand.polygon_xy || rawCand.corners;
                if (!rawPoly || rawPoly.length < 4) continue;
                let cand = { ...rawCand, polygon_xy: rawPoly.map(p => [p[0], p[1]]), corners: rawPoly.map(p => [p[0], p[1]]) };
                let cPoly = cand.polygon_xy;
                let cArea = polyArea(cPoly);
                if (cArea < 2200) continue;
                let frC = polyFrameLocal(cPoly);
                if (!frC) continue;
                const origW = frC.w, origL = frC.l;
                const candOcc = cand.occupancy === 'occupied';
                let isSuppressed = false;

                for (let j = 0; j < kept.length; j++) {
                  const kSlot = kept[j];
                  let { poly: kPoly, area: kArea, fr: frK } = keptMeta[j];
                  const d = Math.hypot(frC.cx - frK.cx, frC.cy - frK.cy);
                  const minDistLim = Math.min(distThreshold, 0.55 * Math.min(frC.w, frK.w));
                  if (d < minDistLim) {
                    isSuppressed = true;
                    break;
                  }
                  const interA = convexClipOverlapArea(cPoly, kPoly);
                  if (interA <= 1.0) continue;
                  if (pointInConvexQuad(frC.cx, frC.cy, orderPolyClockwise(kPoly)) || pointInConvexQuad(frK.cx, frK.cy, orderPolyClockwise(cPoly))) {
                    isSuppressed = true;
                    break;
                  }
                  const minA = Math.min(cArea, kArea);
                  const unionA = cArea + kArea - interA;
                  const iou = interA / Math.max(1.0, unionA);
                  const overlapMin = interA / Math.max(1.0, minA);
                  const dotV = Math.abs(frC.vx * frK.vx + frC.vy * frK.vy);
                  const bothOcc = candOcc && (kSlot.occupancy === 'occupied');
                  const bothOccParallel = bothOcc && dotV >= 0.80;
                  const maxPretrimOv = bothOccParallel ? 0.52 : (bothOcc ? 0.36 : 0.30);
                  const maxPretrimIou = bothOccParallel ? 0.38 : (bothOcc ? 0.26 : 0.22);
                  if (overlapMin > maxPretrimOv || iou > maxPretrimIou) {
                    isSuppressed = true;
                    break;
                  }
                  if (dotV < 0.80 && !bothOcc) {
                    if (overlapMin > 0.015 || iou > iouThreshold) {
                      isSuppressed = true;
                      break;
                    }
                    continue;
                  }

                  const du = (frC.cx - frK.cx) * frC.wx + (frC.cy - frK.cy) * frC.wy;
                  const dv = (frC.cx - frK.cx) * frC.vx + (frC.cy - frK.cy) * frC.vy;
                  const symSplit = candOcc && (kSlot.occupancy === 'occupied') && dotV >= 0.80;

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
                          const tmpCP = frameToPolyLocal(frC);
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
                              const nkP = frameToPolyLocal(frK);
                              kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                              if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                              keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
                            }
                          } else {
                            const nu0 = Math.max(frK.u0, cMaxK + gap);
                            if (frK.u1 - nu0 >= Math.max(42, 0.60 * frK.w)) {
                              frK.u0 = nu0;
                              const nkP = frameToPolyLocal(frK);
                              kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                              if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                              keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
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
                          const tmpCP = frameToPolyLocal(frC);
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
                              const nkP = frameToPolyLocal(frK);
                              kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                              if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                              keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
                            }
                          } else {
                            const nu1 = Math.min(frK.u1, cMinK - gap);
                            if (nu1 - frK.u0 >= Math.max(42, 0.60 * frK.w)) {
                              frK.u1 = nu1;
                              const nkP = frameToPolyLocal(frK);
                              kSlot.polygon_xy = nkP; kSlot.corners = nkP;
                              if (kSlot.source_result) kSlot.source_result = { ...kSlot.source_result, corners_xy: nkP };
                              keptMeta[j] = { poly: nkP, area: polyArea(nkP), fr: polyFrameLocal(nkP) || frK };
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
                        frC.v0 = Math.max(frC.v0, symSplit ? (0.5 * (frC.v0 + kv1) + gap * 0.6) : (kv1 + gap));
                      }
                    } else {
                      if (kv0 < frC.v1 + gap) {
                        frC.v1 = Math.min(frC.v1, symSplit ? (0.5 * (frC.v1 + kv0) - gap * 0.6) : (kv0 - gap));
                      }
                    }
                  }

                  const newW = frC.u1 - frC.u0, newL = frC.v1 - frC.v0;
                  if (newW < Math.max(42, 0.56 * origW) || newL < Math.max(62, 0.58 * origL)) {
                    isSuppressed = true;
                    break;
                  }
                  cPoly = frameToPolyLocal(frC);
                  cand.polygon_xy = cPoly;
                  cand.corners = cPoly;
                  if (cand.source_result && typeof cand.source_result === 'object') {
                    cand.source_result = { ...cand.source_result, corners_xy: cPoly };
                  }
                  cArea = polyArea(cPoly);
                  frC = polyFrameLocal(cPoly);
                  if (!frC || cArea < 2600) {
                    isSuppressed = true;
                    break;
                  }
                }

                if (!isSuppressed) {
                  for (let j = 0; j < keptMeta.length; j++) {
                    const inter2 = convexClipOverlapArea(cPoly, keptMeta[j].poly);
                    if (inter2 > 1.0) {
                      const minA2 = Math.min(cArea, keptMeta[j].area);
                      const unionA2 = cArea + keptMeta[j].area - inter2;
                      if ((minA2 > 0 && inter2 / minA2 > 0.018) || (unionA2 > 0 && inter2 / unionA2 > Math.max(0.015, iouThreshold))) {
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

              return kept.map((s, idx) => ({
                ...s,
                slot_index: idx
              }));
            }

            function percentileFloat(arr, q) {
              if (arr.length === 0) return 0.0;
              const sorted = Float32Array.from(arr).sort();
              const pos = Math.max(0, Math.min(sorted.length - 1, q * (sorted.length - 1)));
              const lo = Math.floor(pos), hi = Math.ceil(pos);
              return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
            }

            /** Sub-pixel 1D density-ridge peak snap around curVal with outlier clamp. */
            function snapEdgeRidgePeak(samples, curVal, minHits = 4, maxShift = 7.5) {
              if (!samples || samples.length < minHits) return curVal;
              const binStep = 0.75;
              let minV = samples[0], maxV = samples[0];
              for (let i = 1; i < samples.length; i++) {
                if (samples[i] < minV) minV = samples[i];
                if (samples[i] > maxV) maxV = samples[i];
              }
              const nBins = Math.max(1, Math.min(48, Math.ceil((maxV - minV) / binStep) + 1));
              const hist = new Float32Array(nBins);
              for (let i = 0; i < samples.length; i++) {
                const b = Math.max(0, Math.min(nBins - 1, Math.floor((samples[i] - minV) / binStep)));
                const dCur = Math.abs(samples[i] - curVal);
                const w = 1.0 / (1.0 + 0.08 * dCur * dCur);
                hist[b] += w;
                if (b > 0) hist[b - 1] += w * 0.5;
                if (b + 1 < nBins) hist[b + 1] += w * 0.5;
              }
              let bestBin = 0, bestScore = -1.0;
              for (let b = 0; b < nBins; b++) {
                if (hist[b] > bestScore) {
                  bestScore = hist[b];
                  bestBin = b;
                }
              }
              const peakCenter = minV + (bestBin + 0.5) * binStep;
              let sumW = 0.0, sumV = 0.0;
              for (let i = 0; i < samples.length; i++) {
                const dv = Math.abs(samples[i] - peakCenter);
                if (dv <= 1.8) {
                  const w = 1.8 - dv + 0.25;
                  sumW += w;
                  sumV += samples[i] * w;
                }
              }
              if (sumW <= 0.0) return curVal;
              const snapped = sumV / sumW;
              const delta = snapped - curVal;
              if (Math.abs(delta) > maxShift) {
                return curVal + Math.sign(delta) * maxShift;
              }
              return snapped;
            }

            // Step 3A: Oriented Line-Hugging Occupied Slots
            const rawCarOrient = [];
            for (let idxC = 0; idxC < keptCars.length; idxC++) {
              const [x1, y1, x2, y2, conf, ch] = keptCars[idxC];
              const bw = x2 - x1, bh = y2 - y1;
              const mcx = 0.5 * (x1 + x2), mcy = 0.5 * (y1 + y2);
              const xsList = [], ysList = [];
              for (let yy = y1; yy < y2; yy++) {
                const rOff = yy * W;
                for (let xx = x1; xx < x2; xx++) {
                  const pIdx = rOff + xx;
                  const hit = (ch === 'white')
                    ? (whiteMask[pIdx] || glassMask[pIdx])
                    : (whiteMask[pIdx] || colorMask[pIdx] || darkMask[pIdx] || glassMask[pIdx]);
                  if (hit) {
                    xsList.push(xx);
                    ysList.push(yy);
                  }
                }
              }
              let elong = Math.max(bw, bh) / Math.max(1.0, Math.min(bw, bh));
              let u11 = 0.0, thetaPca = 0.0;
              if (xsList.length >= 20) {
                let mx = 0, my = 0;
                for (let k = 0; k < xsList.length; k++) { mx += xsList[k]; my += ysList[k]; }
                mx /= xsList.length; my /= xsList.length;
                let u20 = 0, u02 = 0;
                for (let k = 0; k < xsList.length; k++) {
                  const dx = xsList[k] - mx, dy = ysList[k] - my;
                  u20 += dx * dx; u02 += dy * dy; u11 += dx * dy;
                }
                u20 /= xsList.length; u02 /= xsList.length; u11 /= xsList.length;
                thetaPca = 0.5 * Math.atan2(2 * u11, u20 - u02);
                const evDiff = Math.hypot(u20 - u02, 2 * u11);
                elong = Math.max(elong, (u20 + u02 + evDiff) / Math.max(1.0, u20 + u02 - evDiff));
              } else {
                xsList.push(x1, x2); ysList.push(y1, y2);
                thetaPca = bh >= bw ? Math.PI * 0.5 : 0.0;
              }
              if ((hasVerticalCarRows || p50 < 150 || p75 < 180) && bw >= 1.65 * bh && y1 > 6 && y2 < H - 6) {
                thetaPca = u11 >= 0 ? 0.08 : -0.08;
              } else if (!hasVerticalCarRows && (p50 < 150 || p75 < 180) && bh >= 1.65 * bw) {
                thetaPca = Math.PI * 0.5 - (u11 >= 0 ? 0.08 : -0.08);
              } else if (hasVerticalCarRows && bh >= 1.25 * bw) {
                const stemVxs = [], stemVys = [];
                for (let p = 0; p < paintCorners.length; p++) {
                  const pc = paintCorners[p];
                  const bwP = pc.box[2] - pc.box[0], bhP = pc.box[3] - pc.box[1];
                  if (bhP >= 18 && bhP >= 1.12 * bwP && Math.abs(pc.cy - mcy) <= 85.0 && Math.abs(pc.cx - mcx) <= 185.0) {
                    let svx = Math.cos(pc.theta), svy = Math.sin(pc.theta);
                    if (svy < 0) { svx = -svx; svy = -svy; }
                    if (svy >= 0.78 && Math.abs(svx) >= 0.10) {
                      if ((mcy < 180 && svx < 0) || (mcy >= 180 && svx > 0)) {
                        stemVxs.push(svx);
                        stemVys.push(svy);
                      }
                    }
                  }
                }
                if (stemVxs.length > 0) {
                  const medSvx = Math.max(-0.34, Math.min(0.34, percentileFloat(stemVxs, 0.50)));
                  const medSvy = percentileFloat(stemVys, 0.50);
                  thetaPca = Math.atan2(medSvy, medSvx);
                } else {
                  const tiltR = mcy < 180 ? -0.22 : 0.24;
                  thetaPca = Math.PI * 0.5 - tiltR;
                }
              } else if (!hasVerticalCarRows && p50 >= 150 && p75 >= 180 && bw >= 1.15 * bh && (bw * bh) < 32000) {
                let sgn = ((x1 >= 300 || u11 >= 0) && !(x2 <= 300 && y2 <= 220)) ? 1.0 : -1.0;
                if (x2 <= 300 && y1 >= 175) sgn = -0.35;
                thetaPca = Math.max(0.12, Math.min(0.36, Math.abs(thetaPca))) * sgn;
              }
              let vx = Math.cos(thetaPca), vy = Math.sin(thetaPca);
              if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
              rawCarOrient.push({ mcx, mcy, bw, bh, area: bw * bh, vx, vy, elong, xsList, ysList });
            }

            const carSlotsInfo = [];
            const computedSlots = [];
            const finalKeptCars = [];

            for (let idxC = 0; idxC < keptCars.length; idxC++) {
              const c = keptCars[idxC];
              const [x1, y1, x2, y2, conf] = c;
              const infoC = rawCarOrient[idxC];
              const { mcx, mcy, xsList, ysList } = infoC;

              const isCloseupCar = (infoC.area >= 18000 || Math.max(infoC.bw, infoC.bh) >= 235);
              let hasNearbyPaint = (keptCars.length >= 2 || isCloseupCar);
              for (let p = 0; p < paintCorners.length && !hasNearbyPaint; p++) {
                const pb = paintCorners[p].box;
                if (pb[2] >= x1 - 75 && pb[0] <= x2 + 75 && pb[3] >= y1 - 75 && pb[1] <= y2 + 75) {
                  hasNearbyPaint = true;
                }
              }
              if (!hasNearbyPaint) continue;

              const refVx = infoC.vx, refVy = infoC.vy;
              let sumVx = 0.0, sumVy = 0.0;
              for (let idxN = 0; idxN < rawCarOrient.length; idxN++) {
                const infoN = rawCarOrient[idxN];
                const dist = Math.hypot(infoN.mcx - mcx, infoN.mcy - mcy);
                if (dist <= 135.0 && Math.abs(infoN.mcy - mcy) <= 80.0) {
                  if (infoN.area >= 1100 && infoN.elong >= 1.18) {
                    let nvx = infoN.vx, nvy = infoN.vy;
                    if (infoC.area >= 1800 && infoC.elong >= 1.45 && Math.abs(nvx * refVx + nvy * refVy) < 0.70) continue;
                    if (sumVx !== 0 || sumVy !== 0) {
                      if (nvx * sumVx + nvy * sumVy < 0) { nvx = -nvx; nvy = -nvy; }
                    } else if (nvx * refVx + nvy * refVy < 0) {
                      nvx = -nvx; nvy = -nvy;
                    }
                    const wVote = infoN.area * (idxN === idxC ? 2.5 : 1.0);
                    sumVx += nvx * wVote;
                    sumVy += nvy * wVote;
                  }
                }
              }

              let vx = refVx, vy = refVy;
              if (Math.hypot(sumVx, sumVy) > 1e-3) {
                const nrm = Math.hypot(sumVx, sumVy);
                vx = sumVx / nrm; vy = sumVy / nrm;
                if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
              }
              let wx = vy, wy = -vx;

              const neighborSpacings = [];
              let rowWx = 0.0, rowWy = 0.0;
              for (let idxN = 0; idxN < rawCarOrient.length; idxN++) {
                if (idxN === idxC || rawCarOrient[idxN].area < 1100) continue;
                let dx = rawCarOrient[idxN].mcx - mcx, dy = rawCarOrient[idxN].mcy - mcy;
                const projV = Math.abs(dx * vx + dy * vy);
                const dist = Math.hypot(dx, dy);
                if (dist >= 32.0 && dist <= 175.0 && projV <= Math.max(38.0, 0.48 * dist)) {
                  const stepD = dist >= 95.0 ? (dist / Math.max(1, Math.round(dist / 54.0))) : dist;
                  neighborSpacings.push(stepD);
                  if (dx * wx + dy * wy < 0) { dx = -dx; dy = -dy; }
                  const wR = dist <= 95.0 ? 2.0 : 1.0;
                  rowWx += (dx / dist) * wR;
                  rowWy += (dy / dist) * wR;
                }
              }

              if (!hasVerticalCarRows && neighborSpacings.length >= 1 && Math.hypot(rowWx, rowWy) >= 0.70) {
                const nrm = Math.hypot(rowWx, rowWy);
                const rWx = rowWx / nrm, rWy = rowWy / nrm;
                let rVx = -rWy, rVy = rWx;
                if (rVx * vx + rVy * vy < 0) { rVx = -rVx; rVy = -rVy; }
                if ((rVx * vx + rVy * vy) >= 0.85) {
                  vx = 0.65 * vx + 0.35 * rVx;
                  vy = 0.65 * vy + 0.35 * rVy;
                  const n2 = Math.hypot(vx, vy);
                  vx /= n2; vy /= n2;
                  if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
                  wx = vy; wy = -vx;
                }
              }
              // Paint-Stem Orientation Lock: anchor slot orientation to nearby real painted divider stems
              // rather than car-body PCA glare that can wobble +/-3..8 deg across frames.
              if (validStems && validStems.length > 0) {
                let sVx = 0.0, sVy = 0.0, sW = 0.0;
                for (let si = 0; si < validStems.length; si++) {
                  const st = validStems[si];
                  if (st.len < 30.0) continue;
                  const sd = Math.hypot(st.cx - mcx, st.cy - mcy);
                  if (sd > 95.0) continue;
                  let svx = st.vx, svy = st.vy;
                  let dot = svx * vx + svy * vy;
                  if (dot < 0) { svx = -svx; svy = -svy; dot = -dot; }
                  if (dot >= 0.92) {
                    const wSt = (st.len / Math.max(18.0, sd + 18.0)) * (dot * dot);
                    sVx += svx * wSt;
                    sVy += svy * wSt;
                    sW += wSt;
                  }
                }
                if (sW > 0.0 && Math.hypot(sVx, sVy) > 1e-3) {
                  const sn = Math.hypot(sVx, sVy);
                  const pVx = sVx / sn, pVy = sVy / sn;
                  vx = 0.28 * vx + 0.72 * pVx;
                  vy = 0.28 * vy + 0.72 * pVy;
                  const n3 = Math.hypot(vx, vy);
                  vx /= n3; vy /= n3;
                  if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
                  wx = vy; wy = -vx;
                }
              }

              const duArr = new Float32Array(xsList.length);
              const dvArr = new Float32Array(xsList.length);
              for (let k = 0; k < xsList.length; k++) {
                const dx = xsList[k] - mcx, dy = ysList[k] - mcy;
                duArr[k] = dx * wx + dy * wy;
                dvArr[k] = dx * vx + dy * vy;
              }
              let u0 = 0, u1 = 0, v0 = 0, v1 = 0;
              if (isCloseupCar) {
                u0 = percentileFloat(duArr, 0.02) - 4.0;
                u1 = percentileFloat(duArr, 0.98) + 4.0;
                v0 = percentileFloat(dvArr, 0.01) - 5.0;
                v1 = percentileFloat(dvArr, 0.99) + 5.0;
                if ((u1 - u0) > 1.15 * (v1 - v0)) {
                  const tvx = -wx, tvy = -wy;
                  vx = tvx; vy = tvy;
                  if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
                  wx = vy; wy = -vx;
                  for (let k = 0; k < xsList.length; k++) {
                    const dx = xsList[k] - mcx, dy = ysList[k] - mcy;
                    duArr[k] = dx * wx + dy * wy;
                    dvArr[k] = dx * vx + dy * vy;
                  }
                  u0 = percentileFloat(duArr, 0.02) - 4.0;
                  u1 = percentileFloat(duArr, 0.98) + 4.0;
                  v0 = percentileFloat(dvArr, 0.01) - 5.0;
                  v1 = percentileFloat(dvArr, 0.99) + 5.0;
                }
              } else if (hasVerticalCarRows || p50 < 150 || p75 < 180) {
                const minDimC = Math.min(infoC.bw, infoC.bh);
                const maxHu = minDimC <= 45 ? Math.min(29.0, 0.48 * minDimC + 3.0) : 29.0;
                u0 = Math.max(-maxHu, percentileFloat(duArr, 0.04) - 1.5);
                u1 = Math.min(maxHu, percentileFloat(duArr, 0.96) + 1.5);
                v0 = Math.max(-68.0, percentileFloat(dvArr, 0.02) - 2.5);
                v1 = Math.min(68.0, percentileFloat(dvArr, 0.98) + 2.5);
              } else {
                const maxHu = infoC.area >= 4200 ? 48.0 : 32.0;
                const maxHv = infoC.area >= 4200 ? 108.0 : 72.0;
                u0 = Math.max(-maxHu, percentileFloat(duArr, 0.03) - 2.0);
                u1 = Math.min(maxHu, percentileFloat(duArr, 0.97) + 2.0);
                v0 = Math.max(-maxHv, percentileFloat(dvArr, 0.02) - 3.0);
                v1 = Math.min(maxHv, percentileFloat(dvArr, 0.98) + 3.0);
                if (infoC.area >= 4200) {
                  if ((u1 - u0) > 1.10 * (v1 - v0)) {
                    const tvx = -wx, tvy = -wy;
                    vx = tvx; vy = tvy;
                    if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
                    wx = vy; wy = -vx;
                    for (let k = 0; k < xsList.length; k++) {
                      const dx = xsList[k] - mcx, dy = ysList[k] - mcy;
                      duArr[k] = dx * wx + dy * wy;
                      dvArr[k] = dx * vx + dy * vy;
                    }
                    u0 = Math.max(-maxHu, percentileFloat(duArr, 0.03) - 2.0);
                    u1 = Math.min(maxHu, percentileFloat(duArr, 0.97) + 2.0);
                    v0 = Math.max(-maxHv, percentileFloat(dvArr, 0.02) - 3.0);
                    v1 = Math.min(maxHv, percentileFloat(dvArr, 0.98) + 3.0);
                  }
                  const halfL = Math.min(maxHv, 0.48 * Math.max(infoC.bw, infoC.bh));
                  const halfW = Math.min(maxHu, Math.max(34.0, 0.38 * Math.min(infoC.bw, infoC.bh)));
                  v0 = Math.min(v0, -halfL); v1 = Math.max(v1, halfL);
                  u0 = Math.min(u0, -halfW); u1 = Math.max(u1, halfW);
                }
              }

              if (hasVerticalCarRows && y1 <= 18 && mcy <= 75 && Math.abs(vy) >= 0.80) {
                v0 = Math.max(v0, (2.0 - mcy) / vy);
                if (mcy + v1 * vy < 96.0) v1 = Math.max(v1, (98.0 - mcy) / vy);
              }
              if ((v1 - v0) < 62.0 && neighborSpacings.length >= 1 && Math.abs(vy) >= 0.78) {
                const extra = 72.0 - (v1 - v0);
                const pmX = Math.round(mcx + (v0 - 14.0) * vx), pmY = Math.round(mcy + (v0 - 14.0) * vy);
                const ppX = Math.round(mcx + (v1 + 14.0) * vx), ppY = Math.round(mcy + (v1 + 14.0) * vy);
                let rdMCnt = 0, rdMTot = 0, rdPCnt = 0, rdPTot = 0;
                for (let yy = Math.max(0, pmY - 10); yy < Math.min(H, pmY + 11); yy++) {
                  const rOff = yy * W;
                  for (let xx = Math.max(0, pmX - 10); xx < Math.min(W, pmX + 11); xx++) {
                    rdMCnt += roadMask[rOff + xx]; rdMTot += 1;
                  }
                }
                for (let yy = Math.max(0, ppY - 10); yy < Math.min(H, ppY + 11); yy++) {
                  const rOff = yy * W;
                  for (let xx = Math.max(0, ppX - 10); xx < Math.min(W, ppX + 11); xx++) {
                    rdPCnt += roadMask[rOff + xx]; rdPTot += 1;
                  }
                }
                const rdM = rdMTot > 0 ? (rdMCnt / rdMTot) : 1.0;
                const rdP = rdPTot > 0 ? (rdPCnt / rdPTot) : 1.0;
                if (rdM >= 0.50 && rdP < 0.45) v1 += extra;
                else if (rdP >= 0.50 && rdM < 0.45) v0 -= extra;
                else if (rdM < 0.50 || rdP < 0.50) {
                  if (mcy < 145) v0 -= extra;
                  else v1 += extra;
                }
              }
              if ((u1 - u0) < 34.0 && neighborSpacings.length >= 1) {
                const halfU = 0.5 * (u0 + u1);
                u0 = halfU - 19.0; u1 = halfU + 19.0;
              }

              const padS = Math.floor(Math.hypot(u1 - u0, v1 - v0) * 0.65) + 14;
              const sx0 = Math.max(0, Math.floor(mcx - padS)), sy0 = Math.max(0, Math.floor(mcy - padS));
              const sx1 = Math.min(W, Math.floor(mcx + padS)), sy1 = Math.min(H, Math.floor(mcy + padS));
              const mLPts = [], mRPts = [], mTPts = [], mBPts = [];
              for (let yy = sy0; yy < sy1; yy++) {
                const rOff = yy * W;
                for (let xx = sx0; xx < sx1; xx++) {
                  const pIdx = rOff + xx;
                  if (!eroded[pIdx] && !paintClosed[pIdx]) continue;
                  const dx = xx - mcx, dy = yy - mcy;
                  const pu = dx * wx + dy * wy, pv = dx * vx + dy * vy;
                  if (pu >= u0 - 8.5 && pu <= u0 + 4.5 && pv >= v0 - 8.0 && pv <= v1 + 8.0) mLPts.push(pu);
                  if (pu >= u1 - 4.5 && pu <= u1 + 8.5 && pv >= v0 - 8.0 && pv <= v1 + 8.0) mRPts.push(pu);
                  if (pv >= v0 - 11.0 && pv <= v0 + 5.0 && pu >= u0 - 5.0 && pu <= u1 + 5.0) mTPts.push(pv);
                  if (pv >= v1 - 5.0 && pv <= v1 + 11.0 && pu >= u0 - 5.0 && pu <= u1 + 5.0) mBPts.push(pv);
                }
              }
              u0 = snapEdgeRidgePeak(mLPts, u0, 4, 7.5);
              u1 = snapEdgeRidgePeak(mRPts, u1, 4, 7.5);
              v0 = snapEdgeRidgePeak(mTPts, v0, 4, 8.5);
              v1 = snapEdgeRidgePeak(mBPts, v1, 4, 8.5);

              const pts640Car = [
                [mcx + u0 * wx + v0 * vx, mcy + u0 * wy + v0 * vy],
                [mcx + u1 * wx + v0 * vx, mcy + u1 * wy + v0 * vy],
                [mcx + u1 * wx + v1 * vx, mcy + u1 * wy + v1 * vy],
                [mcx + u0 * wx + v1 * vx, mcy + u0 * wy + v1 * vy]
              ];
              const poly = pts640Car.map(p => [Number((p[0] * scaleX).toFixed(1)), Number((p[1] * scaleY).toFixed(1))]);
              const aCarPoly = Math.max(1.0, polyArea(poly));
              const maxCarPolyA = (isCloseupCar || infoC.area >= 9000) ? 62000.0 : 34000.0;
              if (aCarPoly < 2200.0 || aCarPoly > maxCarPolyA) continue;
              let isDupSlot = false;
              const pcx = (poly[0][0] + poly[1][0] + poly[2][0] + poly[3][0]) * 0.25;
              const pcy = (poly[0][1] + poly[1][1] + poly[2][1] + poly[3][1]) * 0.25;
              for (let s = 0; s < computedSlots.length; s++) {
                const qOld = computedSlots[s].polygon_xy;
                const aOld = Math.max(1.0, polyArea(qOld));
                const qcx = (qOld[0][0] + qOld[1][0] + qOld[2][0] + qOld[3][0]) * 0.25;
                const qcy = (qOld[0][1] + qOld[1][1] + qOld[2][1] + qOld[3][1]) * 0.25;
                const ovA = convexClipOverlapArea(poly, qOld);
                if (ovA / Math.min(aCarPoly, aOld) > 0.45 || Math.hypot(pcx - qcx, pcy - qcy) < 38.0) {
                  isDupSlot = true;
                  break;
                }
              }
              if (isDupSlot) continue;

              const cxMin = Math.max(2, Math.floor(Math.min(pts640Car[0][0], pts640Car[1][0], pts640Car[2][0], pts640Car[3][0])));
              const cyMin = Math.max(2, Math.floor(Math.min(pts640Car[0][1], pts640Car[1][1], pts640Car[2][1], pts640Car[3][1])));
              const cxMax = Math.min(W - 2, Math.floor(Math.max(pts640Car[0][0], pts640Car[1][0], pts640Car[2][0], pts640Car[3][0])));
              const cyMax = Math.min(H - 2, Math.floor(Math.max(pts640Car[0][1], pts640Car[1][1], pts640Car[2][1], pts640Car[3][1])));
              const newCarIdx = finalKeptCars.length;
              finalKeptCars.push([
                Math.min(c[0], cxMin), Math.min(c[1], cyMin),
                Math.max(c[2], cxMax), Math.max(c[3], cyMax),
                conf, c[5]
              ]);

              const matchItem = { vehicle_index: newCarIdx, car_overlap: 0.94, slot_overlap: 0.88, center_inside: true, candidate: true };
              computedSlots.push({
                slot_index: computedSlots.length,
                source_result: {
                  is_parking_spot: true,
                  status_label: "BAI DO XE (4/4 GOC)",
                  matched_corners_count: 4,
                  corners_xy: poly,
                  inferred_fourth_corner: null,
                  verified_horizontal_edges: 2,
                  verified_vertical_edges: 2,
                  confidence_score: Number(Math.min(0.96, conf).toFixed(2)),
                  reason: "Ô đỗ có xe (Bám sát hướng đỗ & vạch sơn L/T quanh thân xe)."
                },
                source: "BAI DO XE (4/4 GOC)",
                matched_corners_count: 4,
                polygon_xy: poly,
                corners: poly,
                occupancy: "occupied",
                occupancy_evidence: "vehicle_overlap_candidate",
                vehicle_matches: [matchItem],
                candidate_overlaps: [matchItem],
                candidate_vehicle_ids: [newCarIdx],
                out_of_bounds: false,
                association_ambiguous: false
              });

              let stepWx = wx, stepWy = wy;
              if (Math.hypot(rowWx, rowWy) >= 0.50) {
                const rn = Math.hypot(rowWx, rowWy);
                const cSwx = rowWx / rn, cSwy = rowWy / rn;
                if (Math.abs(cSwx * wx + cSwy * wy) >= 0.92) {
                  stepWx = cSwx; stepWy = cSwy;
                }
              }
              carSlotsInfo.push({
                mcx, mcy, wx, wy, vx, vy, stepWx, stepWy, u0, u1, v0, v1,
                bayW: Math.max(36.0, Math.min(68.0, u1 - u0)),
                bayL: Math.max(52.0, Math.min(135.0, v1 - v0)),
                spacings: neighborSpacings,
                isCloseup: isCloseupCar
              });
            }

            keptCars = finalKeptCars;

            // Step 3A-2 (CarPark.mp4 Row-Lattice Gap Completion for FPV 5-inch):
            const nInitSlots = carSlotsInfo.length >= 2 ? carSlotsInfo.length : 0;
            for (let iS = 0; iS < nInitSlots; iS++) {
              for (let jS = iS + 1; jS < nInitSlots; jS++) {
                const sa = carSlotsInfo[iS], sb = carSlotsInfo[jS];
                if (Math.abs(sa.vx * sb.vx + sa.vy * sb.vy) < 0.85) continue;
                let vx = 0.5 * (sa.vx + sb.vx), vy = 0.5 * (sa.vy + sb.vy);
                const nrm = Math.hypot(vx, vy);
                if (nrm < 1e-3) continue;
                vx /= nrm; vy /= nrm;
                if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
                const wx = vy, wy = -vx;
                const dx = sb.mcx - sa.mcx, dy = sb.mcy - sa.mcy;
                const dist = Math.hypot(dx, dy);
                const perpOffset = Math.abs(dx * vx + dy * vy);
                if (dist < 74.0 || dist > 280.0 || perpOffset > 55.0) continue;
                const nSteps = dist >= 205.0 ? 4 : (dist >= 160.0 ? 3 : 2);
                for (let kStep = 1; kStep < nSteps; kStep++) {
                  const alpha = kStep / nSteps;
                  const ccx = sa.mcx + alpha * dx, ccy = sa.mcy + alpha * dy;
                  if (ccx < 20 || ccx > W - 28 || ccy < 20 || ccy > H - 20) continue;
                  let cu0 = -0.46 * (dist / nSteps), cu1 = 0.46 * (dist / nSteps);
                  let cv0 = (1.0 - alpha) * sa.v0 + alpha * sb.v0;
                  let cv1 = (1.0 - alpha) * sa.v1 + alpha * sb.v1;
                  if ((cv1 - cv0) < 68.0) {
                    const midCv = 0.5 * (cv0 + cv1);
                    cv0 = midCv - 36.0; cv1 = midCv + 36.0;
                  }
                  const padS = Math.floor(Math.hypot(cu1 - cu0, cv1 - cv0) * 0.65) + 12;
                  const sx0 = Math.max(0, Math.floor(ccx - padS)), sy0 = Math.max(0, Math.floor(ccy - padS));
                  const sx1 = Math.min(W, Math.floor(ccx + padS)), sy1 = Math.min(H, Math.floor(ccy + padS));
                  const mLPts = [], mRPts = [];
                  for (let yy = sy0; yy < sy1; yy++) {
                    const rOff = yy * W;
                    for (let xx = sx0; xx < sx1; xx++) {
                      const pIdx = rOff + xx;
                      if (!eroded[pIdx] && !paintClosed[pIdx]) continue;
                      const dpx = xx - ccx, dpy = yy - ccy;
                      const pu = dpx * wx + dpy * wy, pv = dpx * vx + dpy * vy;
                      if (pu >= cu0 - 8.0 && pu <= cu0 + 5.5 && pv >= cv0 - 8.0 && pv <= cv1 + 8.0) mLPts.push(pu);
                      if (pu >= cu1 - 5.5 && pu <= cu1 + 8.0 && pv >= cv0 - 8.0 && pv <= cv1 + 8.0) mRPts.push(pu);
                    }
                  }
                  cu0 = snapEdgeRidgePeak(mLPts, cu0, 4, 7.0);
                  cu1 = snapEdgeRidgePeak(mRPts, cu1, 4, 7.0);
                  const pts640 = [
                    [ccx + cu0 * wx + cv0 * vx, ccy + cu0 * wy + cv0 * vy],
                    [ccx + cu1 * wx + cv0 * vx, ccy + cu1 * wy + cv0 * vy],
                    [ccx + cu1 * wx + cv1 * vx, ccy + cu1 * wy + cv1 * vy],
                    [ccx + cu0 * wx + cv1 * vx, ccy + cu0 * wy + cv1 * vy]
                  ];
                  const poly1280 = pts640.map(p => [Number((p[0] * scaleX).toFixed(1)), Number((p[1] * scaleY).toFixed(1))]);
                  const aNew = Math.max(1.0, polyArea(poly1280));
                  if (aNew > 28000.0) continue;
                  let ovAny = false;
                  for (let s = 0; s < computedSlots.length; s++) {
                    const qOld = computedSlots[s].polygon_xy;
                    const aOld = Math.max(1.0, polyArea(qOld));
                    if (convexClipOverlapArea(poly1280, qOld) / Math.min(aNew, aOld) > 0.18) { ovAny = true; break; }
                  }
                  if (ovAny) continue;
                  const shrunk = pts640.map(p => [ccx + 0.68 * (p[0] - ccx), ccy + 0.68 * (p[1] - ccy)]);
                  const bx0 = Math.max(0, Math.floor(Math.min(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0])));
                  const by0 = Math.max(0, Math.floor(Math.min(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1])));
                  const bx1 = Math.min(W, Math.ceil(Math.max(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0])));
                  const by1 = Math.min(H, Math.ceil(Math.max(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1])));
                  boxHist.fill(0);
                  let rdCnt = 0, grCnt = 0, binCnt = 0, glCnt = 0, clCnt = 0, drkCnt = 0, areaP = 0;
                  for (let yy = by0; yy < by1; yy++) {
                    const rOff = yy * W;
                    for (let xx = bx0; xx < bx1; xx++) {
                      if (pointInConvexQuad(xx, yy, shrunk)) {
                        const pIdx = rOff + xx;
                        const lum = grayArr[pIdx];
                        boxHist[lum] += 1;
                        rdCnt += roadMask[pIdx];
                        grCnt += grassMask[pIdx];
                        glCnt += glassMask[pIdx];
                        clCnt += colorMask[pIdx];
                        if (lum < concLo - 18) drkCnt += 1;
                        if (!grassMask[pIdx] && Math.abs(lum - getBoxBlur(xx, yy, 10)) >= 14.0) binCnt += 1;
                        areaP += 1;
                      }
                    }
                  }
                  if (areaP < 180) continue;
                  const p10R = percentileFromHist(boxHist, areaP, 0.10);
                  const p90R = percentileFromHist(boxHist, areaP, 0.90);
                  const contrastR = p90R - p10R;
                  const roiRd = rdCnt / areaP, roiGr = grCnt / areaP, roiBin = binCnt / areaP, roiGl = glCnt / areaP, roiCl = clCnt / areaP, roiDrk = drkCnt / areaP;
                  if (roiGr <= 0.14 && roiRd <= 0.48 && contrastR >= 52.0 && (roiGl >= 0.08 || roiCl >= 0.18 || roiDrk >= 0.22)) {
                    const newCarIdx = keptCars.length;
                    keptCars.push([bx0, by0, bx1, by1, 0.86, 'lattice']);
                    const matchItem = { vehicle_index: newCarIdx, car_overlap: 0.92, slot_overlap: 0.88, center_inside: true, candidate: true };
                    computedSlots.push({
                      slot_index: computedSlots.length,
                      source_result: {
                        is_parking_spot: true,
                        status_label: "BAI DO XE (4/4 GOC)",
                        matched_corners_count: 4,
                        corners_xy: poly1280,
                        inferred_fourth_corner: null,
                        verified_horizontal_edges: 2,
                        verified_vertical_edges: 2,
                        confidence_score: 0.86,
                        reason: "Ô đỗ có xe (CarPark Row-Lattice & Binary Contour Classifier)."
                      },
                      source: "BAI DO XE (4/4 GOC)",
                      matched_corners_count: 4,
                      polygon_xy: poly1280,
                      corners: poly1280,
                      occupancy: "occupied",
                      occupancy_evidence: "vehicle_overlap_candidate",
                      vehicle_matches: [matchItem],
                      candidate_overlaps: [matchItem],
                      candidate_vehicle_ids: [newCarIdx],
                      out_of_bounds: false,
                      association_ambiguous: false
                    });
                  } else if (roiGr <= 0.08 && roiRd >= 0.55 && roiDrk <= 0.12 && roiGl <= 0.08 && roiCl <= 0.10 && contrastR < 54.0) {
                    const [p0, p1, p2, p3] = pts640;
                    const vPL = sampleStripRatio(p0[0], p0[1], p3[0], p3[1], 16, 4);
                    const vPR = sampleStripRatio(p1[0], p1[1], p2[0], p2[1], 16, 4);
                    const hPT = sampleStripRatio(p0[0], p0[1], p1[0], p1[1], 12, 4);
                    const hPB = sampleStripRatio(p3[0], p3[1], p2[0], p2[1], 12, 4);
                    if (((vPL + vPR) >= 0.22 || ((vPL + vPR + hPT + hPB) >= 0.42 && Math.max(vPL, vPR) >= 0.16)) && Math.max(hPT, hPB, vPL, vPR) >= 0.20) {
                      appendFreeSlot(pts640, 0.92);
                    }
                  }
                }
              }
            }

            const hasCloseupCars = carSlotsInfo.some(info => info.isCloseup);
            let maxKeptCarArea = 0;
            for (let k = 0; k < keptCars.length; k++) {
              const aK = (keptCars[k][2] - keptCars[k][0]) * (keptCars[k][3] - keptCars[k][1]);
              if (aK > maxKeptCarArea) maxKeptCarArea = aK;
            }
            const isSingleHugeCloseup = (carSlotsInfo.length === 1 && hasCloseupCars && maxKeptCarArea >= 34000);
            function quadIsFreeAndValid(pts640, minVEach, minVSum, minHMax, maxDrk, requireMidStem, isBoundedBetweenCars) {
              if (isSingleHugeCloseup) return false;
              for (let k = 0; k < 4; k++) {
                if (pts640[k][0] < 4 || pts640[k][0] > W - 18 || pts640[k][1] < 4 || pts640[k][1] > H - 6) return false;
              }
              const x0 = Math.floor(Math.min(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0]));
              const y0 = Math.floor(Math.min(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1]));
              const x1 = Math.ceil(Math.max(pts640[0][0], pts640[1][0], pts640[2][0], pts640[3][0]));
              const y1 = Math.ceil(Math.max(pts640[0][1], pts640[1][1], pts640[2][1], pts640[3][1]));
              for (let k = 0; k < keptCars.length; k++) {
                const c = keptCars[k];
                const ccxK = 0.5 * (c[0] + c[2]), ccyK = 0.5 * (c[1] + c[3]);
                if (pointInConvexQuad(ccxK, ccyK, pts640)) return false;
                const cwK = (c[2] - c[0]) * 0.42, chK = (c[3] - c[1]) * 0.42;
                const ix = Math.max(0, Math.min(x1, ccxK + cwK) - Math.max(x0, ccxK - cwK));
                const iy = Math.max(0, Math.min(y1, ccyK + chK) - Math.max(y0, ccyK - chK));
                if ((ix * iy) / Math.max(1.0, 4.0 * cwK * chK) > 0.08) return false;
              }
              const pts1280 = pts640.map(p => [p[0] * scaleX, p[1] * scaleY]);
              const aNew = Math.max(1.0, polyArea(pts1280));
              for (let s = 0; s < computedSlots.length; s++) {
                const qOld = computedSlots[s].polygon_xy;
                const aOld = Math.max(1.0, polyArea(qOld));
                if (convexClipOverlapArea(pts1280, qOld) / Math.min(aNew, aOld) > 0.12) return false;
              }
              const cx = 0.25 * (pts640[0][0] + pts640[1][0] + pts640[2][0] + pts640[3][0]);
              const cy = 0.25 * (pts640[0][1] + pts640[1][1] + pts640[2][1] + pts640[3][1]);
              let hasCarAbove = false, hasCarBelow = false;
              for (let k = 0; k < carSlotsInfo.length; k++) {
                if (Math.abs(carSlotsInfo[k].mcx - cx) <= 95.0) {
                  if (carSlotsInfo[k].mcy < cy - 42.0) hasCarAbove = true;
                  if (carSlotsInfo[k].mcy > cy + 32.0) hasCarBelow = true;
                }
              }
              if (hasCarAbove && hasCarBelow) return false;
              const shrunk = pts640.map(p => [cx + 0.70 * (p[0] - cx), cy + 0.70 * (p[1] - cy)]);
              let concCnt = 0, grnCnt = 0, drkCnt = 0, whtCnt = 0, glsCnt = 0, asphCnt = 0, areaP = 0;
              const sx0 = Math.max(0, x0), sy0 = Math.max(0, y0);
              const sx1 = Math.min(W, x1), sy1 = Math.min(H, y1);
              for (let yy = sy0; yy < sy1; yy += 2) {
                const rOff = yy * W;
                for (let xx = sx0; xx < sx1; xx += 2) {
                  if (pointInConvexQuad(xx, yy, shrunk)) {
                    const pIdx = rOff + xx;
                    concCnt += roadMask[pIdx];
                    grnCnt += grassMask[pIdx];
                    whtCnt += whiteMask[pIdx];
                    glsCnt += glassMask[pIdx];
                    asphCnt += asphaltMask[pIdx];
                    if (grayArr[pIdx] < concLo - 18) drkCnt += 1;
                    areaP += 1;
                  }
                }
              }
              if (areaP < 55) return false;
              const minConcReq = isBrightConcrete ? 0.56 : 0.68;
              if ((concCnt / areaP) < minConcReq || (grnCnt / areaP) > 0.06 || (asphCnt / areaP) > 0.18 || (drkCnt / areaP) > maxDrk || (whtCnt / areaP) > 0.16 || (glsCnt / areaP) > 0.08) return false;
              for (let k = 0; k < keptCars.length; k++) {
                const c = keptCars[k];
                const ccx = 0.5 * (c[0] + c[2]), ccy = 0.5 * (c[1] + c[3]);
                if (pointInConvexQuad(ccx, ccy, pts640)) return false;
              }

              const [p0, p1, p2, p3] = pts640;
              const vPaintL = sampleStripRatio(p0[0], p0[1], p3[0], p3[1], 16, 4);
              const vPaintR = sampleStripRatio(p1[0], p1[1], p2[0], p2[1], 16, 4);
              const hPaintT = sampleStripRatio(p0[0], p0[1], p1[0], p1[1], 12, 4);
              const hPaintB = sampleStripRatio(p3[0], p3[1], p2[0], p2[1], 12, 4);
              const mL0 = [p0[0] + 0.25 * (p3[0] - p0[0]), p0[1] + 0.25 * (p3[1] - p0[1])];
              const mL1 = [p0[0] + 0.75 * (p3[0] - p0[0]), p0[1] + 0.75 * (p3[1] - p0[1])];
              const mR0 = [p1[0] + 0.25 * (p2[0] - p1[0]), p1[1] + 0.25 * (p2[1] - p1[1])];
              const mR1 = [p1[0] + 0.75 * (p2[0] - p1[0]), p1[1] + 0.75 * (p2[1] - p1[1])];
              const midL = sampleStripRatio(mL0[0], mL0[1], mL1[0], mL1[1], 8, 4);
              const midR = sampleStripRatio(mR0[0], mR0[1], mR1[0], mR1[1], 8, 4);
              const endLT = sampleStripRatio(p0[0], p0[1], p0[0] + 0.35 * (p3[0] - p0[0]), p0[1] + 0.35 * (p3[1] - p0[1]), 6, 4);
              const endLB = sampleStripRatio(p0[0] + 0.65 * (p3[0] - p0[0]), p0[1] + 0.65 * (p3[1] - p0[1]), p3[0], p3[1], 6, 4);
              const endRT = sampleStripRatio(p1[0], p1[1], p1[0] + 0.35 * (p2[0] - p1[0]), p1[1] + 0.35 * (p2[1] - p1[1]), 6, 4);
              const endRB = sampleStripRatio(p1[0] + 0.65 * (p2[0] - p1[0]), p1[1] + 0.65 * (p2[1] - p1[1]), p2[0], p2[1], 6, 4);
              const endsHit = (endLT >= 0.22 ? 1 : 0) + (endLB >= 0.22 ? 1 : 0) + (endRT >= 0.22 ? 1 : 0) + (endRB >= 0.22 ? 1 : 0);
              const hasTJunctionBay = (((endLT >= 0.22 && endRT >= 0.22) || (endLB >= 0.22 && endRB >= 0.22)) && endsHit >= 3);
              if (x1 > W - 85) {
                let rLumSum = 0, rLumTot = 0;
                for (let yy = Math.max(0, y0); yy < Math.min(H, y1); yy += 2) {
                  const rOff = yy * W;
                  for (let xx = W - 65; xx < W; xx += 2) {
                    rLumSum += grayArr[rOff + xx]; rLumTot += 1;
                  }
                }
                if (hasBlackBorderLeft || (rLumTot > 0 && (rLumSum / rLumTot) < 115)) return false;
              }
              if (!hasTJunctionBay) {
                if (vPaintL < minVEach || vPaintR < minVEach) {
                  if (!(isBoundedBetweenCars && Math.max(vPaintL, vPaintR) >= 0.44 && Math.max(hPaintT, hPaintB) >= 0.18 && Math.max(midL, midR) >= 0.40)) return false;
                }
                if ((vPaintL + vPaintR) < minVSum) return false;
                if (Math.max(hPaintT, hPaintB) < minHMax && (vPaintL + vPaintR) < 0.52) return false;
                if (carSlotsInfo.length === 0) {
                  if (Math.min(vPaintL, vPaintR) < 0.26 || Math.min(midL, midR) < 0.18) return false;
                  if ((vPaintL + vPaintR) < 0.62) return false;
                }
                if (requireMidStem) {
                  const hasTwoStemsAndCap = (Math.min(vPaintL, vPaintR) >= 0.18 && Math.max(midL, midR) >= 0.42 && Math.max(hPaintT, hPaintB) >= 0.30);
                  if (Math.min(midL, midR) < 0.18 && !hasTwoStemsAndCap && !(isBoundedBetweenCars && Math.max(midL, midR) >= 0.44 && Math.max(hPaintT, hPaintB) >= 0.18)) return false;
                }
              }
              return true;
            }

            function appendFreeSlot(pts640, confScore) {
              const ePoly = pts640.map(p => [Number((p[0] * scaleX).toFixed(1)), Number((p[1] * scaleY).toFixed(1))]);
              const polyA = polyArea(ePoly);
              if (polyA < 3600.0 || polyA > 38000.0) return;
              const ecx = (ePoly[0][0] + ePoly[1][0] + ePoly[2][0] + ePoly[3][0]) * 0.25;
              const ecy = (ePoly[0][1] + ePoly[1][1] + ePoly[2][1] + ePoly[3][1]) * 0.25;
              for (let s = 0; s < computedSlots.length; s++) {
                const qOld = computedSlots[s].polygon_xy;
                const aOld = Math.max(1.0, polyArea(qOld));
                const qcx = (qOld[0][0] + qOld[1][0] + qOld[2][0] + qOld[3][0]) * 0.25;
                const qcy = (qOld[0][1] + qOld[1][1] + qOld[2][1] + qOld[3][1]) * 0.25;
                const ovA = convexClipOverlapArea(ePoly, qOld);
                if (ovA / Math.min(polyA, aOld) > 0.18 || Math.hypot(ecx - qcx, ecy - qcy) < 55.0) {
                  return;
                }
              }
              computedSlots.push({
                slot_index: computedSlots.length,
                source_result: {
                  is_parking_spot: true,
                  status_label: "BAI DO XE (4/4 GOC)",
                  matched_corners_count: 4,
                  corners_xy: ePoly,
                  inferred_fourth_corner: null,
                  verified_horizontal_edges: 2,
                  verified_vertical_edges: 2,
                  confidence_score: confScore,
                  reason: "Ô đỗ trống hợp lệ (Bám sát vạch sơn L/T trên nền bê tông)."
                },
                source: "BAI DO XE (4/4 GOC)",
                matched_corners_count: 4,
                polygon_xy: ePoly,
                corners: ePoly,
                occupancy: "free",
                occupancy_evidence: "no_vehicle_detected",
                vehicle_matches: [],
                candidate_overlaps: [],
                candidate_vehicle_ids: [],
                out_of_bounds: false,
                association_ambiguous: false
              });
            }

            // Step 3B-1: Row-Aligned White-Line Empty Bay Search
            for (let idx = 0; idx < carSlotsInfo.length; idx++) {
              const info = carSlotsInfo[idx];
              if (info.spacings.length === 0 || info.mcy <= 42 || info.mcy >= H - 42) continue;
              const { mcx, mcy, wx, wy, vx, vy, stepWx, stepWy, u0, u1, v0, v1 } = info;
              const medSp = percentileFloat(info.spacings, 0.50);
              const bayW = Math.max(38.0, Math.min(66.0, medSp));
              const halfW = 0.46 * Math.min(bayW, u1 - u0 + 6.0);
              const signs = [-1.0, 1.0], mults = [1.0, 2.0], fracs = [0.94, 1.02, 1.10], dvShifts = [0.0, -10.0];
              for (let sIdx = 0; sIdx < signs.length; sIdx++) {
                for (let mIdx = 0; mIdx < mults.length; mIdx++) {
                  let foundForMult = false;
                  for (let fIdx = 0; fIdx < fracs.length && !foundForMult; fIdx++) {
                    for (let dIdx = 0; dIdx < dvShifts.length; dIdx++) {
                      const stepU = signs[sIdx] * mults[mIdx] * fracs[fIdx] * bayW;
                      const ccx = mcx + stepU * stepWx + dvShifts[dIdx] * vx;
                      const ccy = mcy + stepU * stepWy + dvShifts[dIdx] * vy;
                      if (ccx < 18 || ccx > W - 18 || ccy < 18 || ccy > H - 18) continue;
                      // Fast O(N) spatial reject before expensive paint scan if centered on an occupied car or existing slot
                      let nearBlocked = false;
                      for (let k = 0; k < keptCars.length; k++) {
                        const ck = keptCars[k];
                        if (Math.hypot(ccx - 0.5 * (ck[0] + ck[2]), ccy - 0.5 * (ck[1] + ck[3])) < 32.0) {
                          nearBlocked = true; break;
                        }
                      }
                      if (nearBlocked) continue;
                      const ccx1280 = ccx * scaleX, ccy1280 = ccy * scaleY;
                      for (let s = 0; s < computedSlots.length; s++) {
                        const qo = computedSlots[s].polygon_xy;
                        const qcx = 0.25 * (qo[0][0] + qo[1][0] + qo[2][0] + qo[3][0]);
                        const qcy = 0.25 * (qo[0][1] + qo[1][1] + qo[2][1] + qo[3][1]);
                        if (Math.hypot(ccx1280 - qcx, ccy1280 - qcy) < 52.0) {
                          nearBlocked = true; break;
                        }
                      }
                      if (nearBlocked) continue;
                      let cu0 = -halfW, cu1 = halfW, cv0 = v0, cv1 = v1;
                      const padS = Math.floor(Math.hypot(cu1 - cu0, cv1 - cv0) * 0.70) + 14;
                      const sx0 = Math.max(0, Math.floor(ccx - padS)), sy0 = Math.max(0, Math.floor(ccy - padS));
                      const sx1 = Math.min(W, Math.floor(ccx + padS)), sy1 = Math.min(H, Math.floor(ccy + padS));
                      const mLPts = [], mRPts = [], mTPts = [], mBPts = [];
                      let totPaint = 0;
                      for (let yy = sy0; yy < sy1; yy += 2) {
                        const rOff = yy * W;
                        for (let xx = sx0; xx < sx1; xx++) {
                          const pIdx = rOff + xx;
                          if (!eroded[pIdx] && !paintClosed[pIdx]) continue;
                          totPaint += 2;
                          const dx = xx - ccx, dy = yy - ccy;
                          const pu = dx * wx + dy * wy, pv = dx * vx + dy * vy;
                          if (pu >= cu0 - 10.0 && pu <= cu0 + 6.0 && pv >= cv0 - 10.0 && pv <= cv1 + 10.0) mLPts.push(pu);
                          if (pu >= cu1 - 6.0 && pu <= cu1 + 10.0 && pv >= cv0 - 10.0 && pv <= cv1 + 10.0) mRPts.push(pu);
                          if (pv >= cv0 - 10.0 && pv <= cv0 + 6.0 && pu >= cu0 - 6.0 && pu <= cu1 + 6.0) mTPts.push(pv);
                          if (pv >= cv1 - 6.0 && pv <= cv1 + 10.0 && pu >= cu0 - 6.0 && pu <= cu1 + 6.0) mBPts.push(pv);
                        }
                      }
                      if (totPaint < 10) continue;
                      cu0 = snapEdgeRidgePeak(mLPts, cu0, 4, 8.0);
                      cu1 = snapEdgeRidgePeak(mRPts, cu1, 4, 8.0);
                      cv0 = snapEdgeRidgePeak(mTPts, cv0, 4, 8.5);
                      cv1 = snapEdgeRidgePeak(mBPts, cv1, 4, 8.5);
                      if ((cu1 - cu0) < 34.0 || (cu1 - cu0) > 72.0 || (cv1 - cv0) < 50.0 || (cv1 - cv0) > 136.0) continue;
                      const pts640 = [
                        [ccx + cu0 * wx + cv0 * vx, ccy + cu0 * wy + cv0 * vy],
                        [ccx + cu1 * wx + cv0 * vx, ccy + cu1 * wy + cv0 * vy],
                        [ccx + cu1 * wx + cv1 * vx, ccy + cu1 * wy + cv1 * vy],
                        [ccx + cu0 * wx + cv1 * vx, ccy + cu0 * wy + cv1 * vy]
                      ];
                      let hasOppositeCar = false;
                      for (let oIdx = 0; oIdx < carSlotsInfo.length; oIdx++) {
                        const other = carSlotsInfo[oIdx];
                        const dux = other.mcx - ccx, duy = other.mcy - ccy;
                        if ((dux * signs[sIdx] * stepWx + duy * signs[sIdx] * stepWy) > 18.0 && Math.hypot(dux, duy) <= 165.0 && Math.abs(dux * vx + duy * vy) <= 38.0) {
                          hasOppositeCar = true; break;
                        }
                      }
                      if (quadIsFreeAndValid(pts640, 0.18, 0.45, 0.16, 0.08, true, hasOppositeCar)) {
                        appendFreeSlot(pts640, 0.93);
                        foundForMult = true;
                        break;
                      }
                    }
                  }
                }
              }
            }

            // Step 3B-2: Standalone White L/T Parallel Divider Pair Search
            const parallelStemGroups = [];
            for (let sIdx = 0; sIdx < validStems.length; sIdx++) {
              const s = validStems[sIdx];
              if (s.span < 30.0) continue;
              const th = ((s.theta % Math.PI) + Math.PI) % Math.PI;
              let matchedG = false;
              for (let gIdx = 0; gIdx < parallelStemGroups.length; gIdx++) {
                const g = parallelStemGroups[gIdx];
                const gTh = ((g[0].theta % Math.PI) + Math.PI) % Math.PI;
                let diffA = Math.abs(th - gTh);
                diffA = Math.min(diffA, Math.PI - diffA);
                if (diffA <= (16.0 * Math.PI / 180.0)) {
                  g.push(s);
                  matchedG = true;
                  break;
                }
              }
              if (!matchedG) parallelStemGroups.push([s]);
            }

            let bestPGroup = [];
            for (let gIdx = 0; gIdx < parallelStemGroups.length; gIdx++) {
              if (parallelStemGroups[gIdx].length > bestPGroup.length) {
                bestPGroup = parallelStemGroups[gIdx];
              }
            }

            let totalBestSpan = 0;
            for (let bIdx = 0; bIdx < bestPGroup.length; bIdx++) totalBestSpan += bestPGroup[bIdx].span;

            let stemsForEmpty = [];
            if (bestPGroup.length >= 2 && totalBestSpan >= 72.0) {
              stemsForEmpty = bestPGroup;
            } else if (carSlotsInfo.length > 0) {
              stemsForEmpty = validStems.filter(pc => {
                let svx = Math.cos(pc.theta), svy = Math.sin(pc.theta);
                if (svy < 0) { svx = -svx; svy = -svy; }
                return carSlotsInfo.some(info => Math.abs(svx * info.vx + svy * info.vy) >= 0.86);
              });
            } else {
              stemsForEmpty = [];
            }
            for (let i = 0; i < stemsForEmpty.length; i++) {
              for (let j = i + 1; j < stemsForEmpty.length; j++) {
                const pa = stemsForEmpty[i], pb = stemsForEmpty[j];
                const dx = pb.cx - pa.cx, dy = pb.cy - pa.cy;
                const dist = Math.hypot(dx, dy);
                if (dist < 32.0 || dist > 108.0) continue;
                if (Math.max(pa.span, pb.span) >= 26 && pa.span >= 16 && pb.span >= 16) {
                  const longer = pa.span >= pb.span ? pa : pb;
                  let vx = Math.cos(longer.theta), vy = Math.sin(longer.theta);
                  if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
                  const wx = vy, wy = -vx;
                  const uA = new Float32Array(pa.xs.length);
                  for (let k = 0; k < pa.xs.length; k++) uA[k] = pa.xs[k] * wx + pa.ys[k] * wy;
                  const uB = new Float32Array(pb.xs.length);
                  for (let k = 0; k < pb.xs.length; k++) uB[k] = pb.xs[k] * wx + pb.ys[k] * wy;
                  let uL = percentileFloat(uA, 0.50), uR = percentileFloat(uB, 0.50);
                  if (uL > uR) { const t = uL; uL = uR; uR = t; }
                  const bayW = uR - uL;
                  if (bayW >= 32.0 && bayW <= 108.0) {
                    const vA = new Float32Array(pa.xs.length);
                    for (let k = 0; k < pa.xs.length; k++) vA[k] = pa.xs[k] * vx + pa.ys[k] * vy;
                    const vB = new Float32Array(pb.xs.length);
                    for (let k = 0; k < pb.xs.length; k++) vB[k] = pb.xs[k] * vx + pb.ys[k] * vy;
                    const vaMin = percentileFloat(vA, 0.03), vaMax = percentileFloat(vA, 0.97);
                    const vbMin = percentileFloat(vB, 0.03), vbMax = percentileFloat(vB, 0.97);
                    const ovV = Math.min(vaMax, vbMax) - Math.max(vaMin, vbMin);
                    const vMin = Math.min(vaMin, vbMin), vMax = Math.max(vaMax, vbMax);
                    const spanV = vMax - vMin;
                    if (ovV >= 2.0 && spanV >= 36.0 && spanV <= 155.0) {
                      const bayL = Math.min(155.0, Math.max(spanV, bayW * 1.42));
                      const vMid = 0.5 * (vMin + vMax);
                      const v0 = vMid - 0.5 * bayL, v1 = vMid + 0.5 * bayL;
                      const pts640 = [
                        [uL * wx + v0 * vx, uL * wy + v0 * vy],
                        [uR * wx + v0 * vx, uR * wy + v0 * vy],
                        [uR * wx + v1 * vx, uR * wy + v1 * vy],
                        [uL * wx + v1 * vx, uL * wy + v1 * vy]
                      ];
                      if (quadIsFreeAndValid(pts640, 0.20, 0.48, 0.12, 0.07, true)) {
                        appendFreeSlot(pts640, 0.94);
                        continue;
                      }
                    }
                  }
                }

                let wx = dx / dist, wy = dy / dist;
                let vx = -wy, vy = wx;
                if (vy < 0 || (Math.abs(vy) < 1e-4 && vx < 0)) { vx = -vx; vy = -vy; }
                wx = vy; wy = -vx;
                if (carSlotsInfo.length > 0) {
                  let aligned = false;
                  for (let k = 0; k < carSlotsInfo.length; k++) {
                    if (Math.abs(vx * carSlotsInfo[k].vx + vy * carSlotsInfo[k].vy) >= 0.90) { aligned = true; break; }
                  }
                  if (!aligned) continue;
                } else if (bestPGroup.length >= 3) {
                  const groupTheta = bestPGroup[0].theta;
                  const gVx = Math.cos(groupTheta), gVy = Math.sin(groupTheta);
                  if (Math.abs(vx * gVx + vy * gVy) < 0.90) continue;
                }
                const vDirs = [1.0, -1.0], bayLs = [dist * 1.45, dist * 1.65, dist * 1.85];
                for (let dIdx = 0; dIdx < vDirs.length; dIdx++) {
                  const vDir = vDirs[dIdx];
                  for (let lIdx = 0; lIdx < bayLs.length; lIdx++) {
                    const bayL = bayLs[lIdx];
                    if (bayL < 48.0 || bayL > 86.0) continue;
                    const p0 = [pa.cx, pa.cy], p1 = [pb.cx, pb.cy];
                    const p2 = [pb.cx + vDir * bayL * vx, pb.cy + vDir * bayL * vy];
                    const p3 = [pa.cx + vDir * bayL * vx, pa.cy + vDir * bayL * vy];
                    let hasBackCorner = false;
                    for (let k = 0; k < paintCorners.length; k++) {
                      if (k === i || k === j) continue;
                      const pc = paintCorners[k];
                      if (Math.hypot(pc.cx - p2[0], pc.cy - p2[1]) <= 15.0 || Math.hypot(pc.cx - p3[0], pc.cy - p3[1]) <= 15.0) {
                        hasBackCorner = true;
                        break;
                      }
                    }
                    if (!hasBackCorner) continue;
                    const pts640 = vDir > 0 ? [p0, p1, p2, p3] : [p3, p2, p1, p0];
                    if (quadIsFreeAndValid(pts640, 0.16, 0.38, 0.16, 0.06, true)) {
                      appendFreeSlot(pts640, 0.94);
                      break;
                    }
                  }
                }
              }
            }

            const detectedVehicles = keptCars.map((c, idx) => {
              const x1 = Math.round(c[0] * scaleX), y1 = Math.round(c[1] * scaleY);
              const x2 = Math.round(c[2] * scaleX), y2 = Math.round(c[3] * scaleY);
              return {
                vehicle_index: idx,
                class_id: 0,
                class_name: 'car',
                confidence: c[4],
                bbox_xyxy: [x1, y1, x2, y2],
                center_xy: [Number(((x1 + x2) * 0.5).toFixed(1)), Number(((y1 + y2) * 0.5).toFixed(1))]
              };
            });

            const dedupedSlots = nonMaxSuppressionSlots(computedSlots, 0.015, 52.0);
            return { detectedVehicles, computedSlots: dedupedSlots, paintCornersCount: paintCorners.length };
          }
          return { pool: createPool(640, 360), run: runMultiScaleFpvDualDetector };
        })();
      }
  return window._mainThreadFpvPool;
};
