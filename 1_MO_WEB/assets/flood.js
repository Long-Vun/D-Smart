// Regional rainfall screen. Never sends MAVLink commands or changes a mission.
(() => {
  const el = id => document.getElementById('rain' + id);
  const text = (id, s) => { el(id).textContent = s; };
  const node = (tag, content) => {
    const n = document.createElement(tag);
    if (content != null) n.textContent = content;
    return n;
  };
  const date = seconds => new Date((seconds + 25200) * 1000).toISOString().slice(0,16).replace('T',' ');
  const clock = t => date(t).slice(-5);
  const mm = total => total.toFixed(1) + ' mm';
  let map, dot, owner, key, history = [], version = 0, timer, expires, enabled = false;
  const active = () => appState.activeTab === 'flood' && appState.user?.authenticated && owner === appState.user.username;
  const coords = () => [el('Lat').valueAsNumber, el('Lon').valueAsNumber];
  function pin(color, center) {
    const pair = coords();
    if (!pair.every(Number.isFinite) || Math.abs(pair[0]) > 90 || Math.abs(pair[1]) > 180) {
      text('Point', 'Tọa độ chưa hợp lệ');
      dot?.remove(); dot = null;
      return;
    }
    text('Point', pair.map(x => x.toFixed(4)).join(', '));
    if (!map) return;
    if (!dot) dot = L.circleMarker(pair,{radius:11,weight:3,color:'white',fillOpacity:1}).addTo(map);
    dot.setLatLng(pair).setStyle({fillColor:color});
    if (center) map.setView(pair, map.getZoom(), {animate:false});
  }
  function clear(message, center=false) {
    clearTimeout(expires);
    text('Alert', message);
    el('Alert').removeAttribute('style');
    el('Metrics').replaceChildren();
    el('Bars').replaceChildren();
    text('Stamp','');
    pin('#687b8e',center);
  }
  function changed() {
    version++;
    enabled = false;
    el('Submit').disabled = false;
    clear('Chưa đánh giá · Bấm Xem dự báo',true);
  }
  function select(lat, lon) {
    el('Lat').value = lat.toFixed(5);
    el('Lon').value = lon.toFixed(5);
    changed();
  }
  function initMap() {
    if (map) { map.invalidateSize(); return; }
    if (!window.L) {
      text('Map','Không tải được bản đồ. Bạn vẫn có thể nhập tọa độ.');
      return;
    }
    text('Map','');
    map = L.map('rainMap',{scrollWheelZoom:false}).setView([21.03,105.85],12);
    const tiles = L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png',{
      maxZoom:19, attribution:'© OpenStreetMap contributors © CARTO'
    }).addTo(map);
    tiles.on('tileerror',()=>text('MapNote','Một số ô bản đồ chưa tải được. Kiểm tra tọa độ đã chọn.'));
    map.on('click',e=>select(e.latlng.lat,e.latlng.lng));
  }
  function renderLog() {
    el('Log').replaceChildren();
    for (const r of history) {
      const tr = node('tr');
      for (const s of [date(r.t), r.lat + ', ' + r.lon, mm(r.sum), mm(r.limit), r.label]) tr.append(node('td',s));
      el('Log').append(tr);
    }
    if (!history.length) {
      const tr = node('tr'), td = node('td','Chưa có bản ghi.');
      td.colSpan = 5;
      tr.append(td); el('Log').append(tr);
    }
    el('CSV').disabled = !history.length;
  }
  function remember(r) {
    if (!history.some(x=>x.t===r.t && x.lat===r.lat && x.lon===r.lon && x.limit===r.limit && x.sum===r.sum)) {
      history = [r,...history].slice(0,100);
      try { localStorage.setItem(key,JSON.stringify(history)); }
      catch { text('Storage','Không thể lưu lâu dài trên thiết bị. Hãy xuất CSV trước khi đóng.'); }
    }
    renderLog();
  }
  function render(data, limit) {
    const hours = data.hours;
    const validUntil = Math.min(data.fetched+900,hours[0].end)*1000;
    if (hours.length!==24 || validUntil<=Date.now()) throw Error('Dự báo đã hết hạn. Kiểm tra đồng hồ và tải lại.');
    const total = n=>Math.round(hours.slice(0,n).reduce((a,h)=>a+h.mm,0)*100)/100;
    const sum = total(3), high = sum>=limit;
    const peak = hours.reduce((a,h)=>a.mm>=h.mm?a:h);
    const label = high ? 'Đạt ngưỡng mưa' : 'Dưới ngưỡng mưa';
    const color = high ? '#c05411' : '#087e93';
    text('Alert',high ? 'Nguy cơ ngập do mưa · Kiểm tra thực địa' : 'Dự báo dưới ngưỡng mưa đã chọn');
    el('Alert').style.setProperty('--ink',color);
    el('Alert').style.setProperty('--tint',high?'#fff1df':'#e5f5f7');
    pin(color,true);
    const start = hours[0].end-3600;
    el('Metrics').replaceChildren();
    for (const [name,value] of [
      ['Mưa '+clock(start)+' – '+clock(hours[2].end),mm(sum)],
      ['Xác suất mưa giờ hiện tại',hours[0].chance==null?'Chưa rõ':hours[0].chance+'%'],
      ['Tổng 24 giờ',mm(total(24))],
      [peak.mm ? 'Cao nhất '+date(peak.end-3600).slice(5) : 'Cao nhất trong 1 giờ',mm(peak.mm)]]) {
      const line = node('div'); line.append(node('span',name),node('strong',value)); el('Metrics').append(line);
    }
    text('Stamp','Lấy dữ liệu lúc '+date(data.fetched)+' · Giờ Việt Nam. Tổng 3 giờ tính từ đầu giờ hiện tại.');
    el('Bars').replaceChildren();
    for (const h of hours) {
      const col = node('div'), bar = node('i');
      bar.style.height = Math.max(2,96*h.mm/Math.max(peak.mm,0.1))+'px';
      if (!h.mm) bar.style.background='#cbd5e1';
      col.title=date(h.end-3600)+' · '+mm(h.mm)+(h.chance==null?'':' · '+h.chance+'%');
      col.append(node('b',h.mm),bar,node('span',clock(h.end-3600).slice(0,2)+'h'));
      el('Bars').append(col);
    }
    remember({t:data.fetched,lat:data.lat,lon:data.lon,sum,limit,label});
    if (high) showToast('Mưa dự báo '+mm(sum)+' trong 3 giờ. Cần kiểm tra nguy cơ ngập.','warning');
    clearTimeout(expires);
    expires=setTimeout(()=>{ if(active() && enabled) refresh(); },validUntil-Date.now()+1000);
  }
  async function refresh() {
    if (!active() || !enabled || !el('Form').checkValidity()) return;
    clearTimeout(timer);
    const request = ++version;
    const [lat,lon] = coords(), limit=el('Limit').valueAsNumber;
    el('Submit').disabled=true;
    clear('Đang lấy dự báo…',true);
    const abort=new AbortController(), timeout=setTimeout(()=>abort.abort(),16000);
    try {
      const res=await _k230AuthedFetch('/api/flood/forecast?lat='+lat.toFixed(2)+'&lon='+lon.toFixed(2),{signal:abort.signal,cache:'no-store'});
      const data=await res.json();
      if (request!==version || !active()) return;
      if (!res.ok) throw Error(typeof data.detail==='string'?data.detail:'Thiếu dữ liệu dự báo.');
      render(data,limit);
    } catch (err) {
      if (request!==version || !active()) return;
      clear('Chưa xác định · '+(err.name==='Error'?err.message:'Không lấy được dự báo. Kiểm tra mạng và thử lại.'));
      timer=setTimeout(refresh,900000);
    } finally {
      clearTimeout(timeout);
      if(request===version) el('Submit').disabled=false;
    }
  }
  el('Form').addEventListener('input',changed);
  el('Form').addEventListener('submit',e=>{e.preventDefault();enabled=true;refresh();});
  el('GPS').onclick=()=>{
    if (!apState.connected || apState.is_mock || !apState.link_alive || !apState.navigation_ready ||
        Date.now()-apLastTelemetry>3000 || !_apIsValidCoord(apState.lat,apState.lon))
      return showToast('Cần GPS 3D và vị trí UAV thật vừa cập nhật. Bạn có thể chọn điểm trên bản đồ.','warning');
    select(Number(apState.lat),Number(apState.lon));
  };
  el('CSV').onclick=()=>{
    const csv=['Gio VN,Vi do,Kinh do,Mua 3h (mm),Nguong (mm),Danh gia,Nguon',
      ...history.map(r=>[date(r.t),r.lat,r.lon,r.sum,r.limit,r.label,'Open-Meteo'].join(','))].join('\r\n');
    const a=node('a'); a.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}));
    a.download='du-bao-mua.csv'; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),3000);
  };
  el('Print').onclick=()=>{el('').classList.add('rain-print');try{window.print();}finally{el('').classList.remove('rain-print');}};
  window.dsmartRainTab=tab=>{
    version++;clearTimeout(timer);clearTimeout(expires);
    if (tab!=='flood') return;
    if (owner!==appState.user.username) {
      owner=appState.user.username; key='dsmart.rain.v1.'+owner;
      enabled=false;history=[];
      el('Form').reset();
      try {
        const rows=JSON.parse(localStorage.getItem(key)||'[]');
        history=rows.filter(r=>r && [r.t,r.lat,r.lon,r.limit,r.sum].every(Number.isFinite) &&
          r.t>0 && r.t<1e11 && ['Đạt ngưỡng mưa','Dưới ngưỡng mưa'].includes(r.label)).slice(0,100);
      } catch {}
    }
    if (innerWidth<960 && !document.getElementById('geminiSidebar').classList.contains('hidden'))
      document.getElementById('btnCollapseSidebar').click();
    initMap();renderLog();
    if(enabled) refresh();else changed();
  };
  document.addEventListener('visibilitychange',()=>{if(!document.hidden && active() && enabled) refresh();});
})();
