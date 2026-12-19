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
  // The demo uses a separate threshold and never writes to the live form or log.
  const trieuKhuc = [20.98059,105.80228];
  const scenarios = [
    {name:'Mưa nhẹ', rain:[1,2,3], depth:0},
    {name:'Mưa tăng', rain:[8,10,12], depth:0},
    {name:'Ngập giả lập', rain:[18,26,31], depth:25},
    {name:'Nước rút', rain:[4,2,0], depth:5}
  ];
  let demo = false, stage = 0, playback = null, previousView;
  function pauseDemo() {
    clearInterval(playback);
    playback=null;
    text('Play','▶ Chạy 4 bước');
  }
  function displayCase(index, announce=true) {
    if (!demo || !active()) return;
    stage=index;
    const step=scenarios[stage];
    [...el('Cases').children].forEach((btn,i)=>btn.setAttribute('aria-pressed',String(i===stage)));
    text('Step','Bước '+(stage+1)+'/4'+(playback?' · 5 giây mỗi bước':''));
    if (!el('TestLimit').checkValidity()) {
      pauseDemo();
      clear('MÔ PHỎNG · Nhập ngưỡng từ 0,1 đến 999 mm.');
      return;
    }
    const now=Math.floor(Date.now()/1000);
    const hours=Array.from({length:24},(_,i)=>({
      end:(Math.floor(now/3600)+i+1)*3600,mm:step.rain[i]??0,chance:null
    }));
    render({hours,fetched:now},el('TestLimit').valueAsNumber,step,announce);
  }
  scenarios.forEach((step,i)=>{
    const button=node('button');
    button.type='button';
    button.append(node('strong',step.name),node('span',step.rain.reduce((a,b)=>a+b)+' mm · '+step.depth+' cm'));
    button.onclick=()=>{pauseDemo();displayCase(i);};
    el('Cases').append(button);
  });
  el('TestLimit').oninput=()=>{pauseDemo();displayCase(stage,false);};
  el('Play').onclick=()=>{
    if(playback){pauseDemo();displayCase(stage,false);return;}
    if(!el('TestLimit').reportValidity()) return;
    playback=setInterval(()=>{
      if(!demo || !active()){pauseDemo();return;}
      if(stage===scenarios.length-2) pauseDemo();
      displayCase(stage+1);
    },5000);
    text('Play','Ⅱ Tạm dừng');
    displayCase(0);
  };
  // City data uses public reference points only. Individual GPS coordinates stay in the point form.
  let cityMap, pins, cityTimer, cityVersion=0, cityRows=[], cityUntil=0, citySource='';
  function stopCity(){
    cityVersion++;
    clearTimeout(cityTimer);
    el('CityRefresh').disabled=false;
  }
  function cityMapInit() {
    if(!window.L){text('CityMap','Không tải được bản đồ. Chọn khu vực trong bảng.');return;}
    if(cityMap){cityMap.invalidateSize();return;}
    cityMap=L.map('rainCityMap',{scrollWheelZoom:false}).setView([21.02,105.8],10);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{
      maxZoom:19,referrerPolicy:'strict-origin',
      attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'
    }).addTo(cityMap);
    pins=L.layerGroup().addTo(cityMap);
  }
  const fold=s=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/đ/g,'d');
  const cityLimit=()=>el('Limit').checkValidity()?el('Limit').valueAsNumber:null;
  function chooseArea(row){
    if(!active() || demo) return;
    if(cityLimit()===null){el('Limit').reportValidity();return;}
    select(row.lat,row.lon);
    if(map) map.setView([row.lat,row.lon],13,{animate:false});
    if(row.hours && Date.now()<cityUntil) {
      enabled=true;
      render(row,cityLimit());
      el('Stamp').append(' · '+row.name+' · '+citySource);
    } else {
      enabled=true;
      refresh();
    }
    text('MapLabel',row.name);
    drawCity();
    el('Form').scrollIntoView({block:'start',behavior:'smooth'});
  }
  function drawCity(){
    pins?.clearLayers();
    el('Areas').replaceChildren();
    if(!cityRows.length) return;
    const limit=cityLimit(), timedOut=Date.now()>=cityUntil;
    const valid=cityRows.filter(r=>r.hours && !timedOut);
    const exceeded=valid.filter(r=>limit!==null && r.totals[3]>=limit);
    text('CityStatus', timedOut?'Dữ liệu đã hết hạn · Cập nhật lại':limit===null?'Cần ngưỡng mưa hợp lệ':
      exceeded.length+' / '+valid.length+' điểm đạt ngưỡng '+mm(limit)+' trong 3 giờ'+
      (valid.length<cityRows.length?' · '+(cityRows.length-valid.length)+' điểm thiếu dữ liệu':''));
    const term=fold(el('Find').value.trim());
    const sort=Number(el('Sort').value);
    const list=cityRows.filter(r=>fold(r.name).includes(term)).sort((a,b)=>
      (sort ? (b.totals?.[sort]??-1)-(a.totals?.[sort]??-1) : 0)||a.name.localeCompare(b.name,'vi'));
    const [lat,lon]=coords();
    for(const row of list){
      const ok=!!row.hours && !timedOut;
      const selected=lat===row.lat && lon===row.lon;
      const wet=ok && limit!==null && row.totals[3]>=limit;
      const tr=node('tr'), cell=node('td'), btn=node('button',row.name);
      tr.classList.toggle('wet',wet);
      tr.classList.toggle('selected',selected);
      btn.type='button';btn.onclick=()=>chooseArea(row);
      cell.append(btn);tr.append(cell);
      for(const count of [1,3,24]) tr.append(node('td',ok?row.totals[count].toFixed(1):'—'));
      el('Areas').append(tr);
      if(pins){
        const marker=L.circleMarker([row.lat,row.lon],{radius:selected?10:7,color:selected?'#10264a':'white',weight:2,fillOpacity:1,
          fillColor:!ok||limit===null?'#778292':wet?'#bd490e':'#087e93'});
        marker.bindTooltip(node('span',row.name+' · '+(ok?mm(row.totals[3])+' / 3 giờ':'Thiếu dữ liệu')));
        marker.on('click',()=>chooseArea(row)).addTo(pins);
      }
    }
    if(!list.length){
      const tr=node('tr'),td=node('td','Không tìm thấy khu vực. Có thể chọn tọa độ bên dưới.');
      td.colSpan=4;tr.append(td);el('Areas').append(tr);
    }
  }
  async function loadCity(){
    if(demo || appState.activeTab!=='flood')return;
    if(!active()){
      text('CityStatus','Đang chờ đăng nhập để lấy dự báo Hà Nội…');
      clearTimeout(cityTimer);
      cityTimer=setTimeout(()=>{
        if(appState.activeTab!=='flood'||demo)return;
        if(appState.user?.authenticated)window.dsmartRainTab('flood');
        else text('CityStatus','Hãy đăng nhập và bấm Cập nhật Hà Nội.');
      },1200);
      return;
    }
    stopCity();
    const seq=cityVersion, direct=el('Direct').checked;
    cityMapInit();
    cityRows=[];drawCity();
    text('CityStatus','Đang cập nhật dự báo Hà Nội…');
    text('CityTime','');
    el('CityRefresh').disabled=true;
    const controller=new AbortController(), timeout=setTimeout(()=>controller.abort(),18000);
    const opts={signal:controller.signal,cache:'no-store'};
    try {
      const response=await _k230AuthedFetch('/api/flood/hanoi'+(direct?'?catalog=true':''),opts);
      const data=await response.json();
      if(seq!==cityVersion || !active() || demo)return;
      if(!response.ok){
        const problem=Error(typeof data.detail==='string'?data.detail:'Không lấy được dự báo Hà Nội.');
        problem.busy=response.status===503;
        throw problem;
      }
      let rows=data;
      if(direct){
        const query='latitude='+data.map(p=>p.lat).join(',')+'&longitude='+data.map(p=>p.lon).join(',');
        const res=await fetch('https://api.open-meteo.com/v1/forecast?'+query+
          '&hourly=precipitation,precipitation_probability&forecast_days=3&timezone=Asia%2FHo_Chi_Minh&timeformat=unixtime',
          {...opts,credentials:'omit',referrerPolicy:'no-referrer',redirect:'error'});
        if(!res.ok)throw Error('Open-Meteo · HTTP '+res.status);
        const raw=await res.json();
        if(!Array.isArray(raw)||raw.length!==data.length)throw Error('Thiếu danh sách điểm dự báo.');
        rows=data.map((p,i)=>{
          try{
            if((raw[i]?.location_id??i)!==i)throw Error();
            return {...p,...directWindow(raw[i],p.lat,p.lon)};
          }catch{return {...p,hours:null};}
        });
      }
      if(seq!==cityVersion || !active() || demo)return;
      const valid=rows.filter(r=>r.hours?.length===24);
      if(!valid.length)throw Error('Không đủ dữ liệu mưa Hà Nội.');
      const first=valid[0];
      cityUntil=Math.min(first.fetched+900,first.hours[0].end)*1000;
      if(cityUntil<=Date.now())throw Error('Dữ liệu đã hết hạn. Kiểm tra đồng hồ và cập nhật lại.');
      citySource=direct?'Open-Meteo trực tiếp':'Open-Meteo qua D-Smart';
      text('CityTime',rows.length+' điểm · '+citySource+' · '+date(first.fetched)+' · Tổng mưa tính từ '+clock(first.hours[0].end-3600)+' giờ Việt Nam');
      cityRows=rows.map(r=>({...r,totals:r.hours?Object.fromEntries([1,3,24].map(n=>[n,Math.round(r.hours.slice(0,n).reduce((v,h)=>v+h.mm,0)*100)/100])):null}));
      drawCity();
      fitCity();
      cityTimer=setTimeout(loadCity,cityUntil-Date.now()+500);
    }catch(err){
      if(seq!==cityVersion || !active() || demo)return;
      cityRows=[];drawCity();
      text('CityStatus',err.name==='Error'?err.message:'Chưa lấy được dự báo Hà Nội. Vui lòng thử lại.');
      text('CityTime','Chưa xác định lượng mưa. Vẫn có thể xem dự báo từng điểm bên dưới.');
      cityTimer=setTimeout(loadCity,err.busy?31000:900000);
    }finally{
      clearTimeout(timeout);
      if(seq===cityVersion)el('CityRefresh').disabled=false;
    }
  }
  function fitCity(){
    if(cityMap && pins.getLayers().length)
      cityMap.fitBounds(pins.getLayers().map(m=>m.getLatLng()),{padding:[18,18],maxZoom:13,animate:false});
  }
  el('Find').oninput=()=>{drawCity();fitCity();};
  el('Sort').onchange=drawCity;
  el('CityRefresh').onclick=loadCity;
  el('Direct').onchange=loadCity;
  function setDemo(on, resume=true) {
    ++version;
    clearTimeout(timer);clearTimeout(expires);pauseDemo();
    demo=on;
    stopCity();
    el('').classList.toggle('testing',on);
    el('Scenarios').hidden=!on;
    el('Toggle').setAttribute('aria-expanded',String(on));
    text('Toggle',on?'Thoát mô phỏng':'Mô phỏng mưa ngập');
    text('Tag',on?'MÔ PHỎNG · DỮ LIỆU GIẢ LẬP':'THỬ CẢNH BÁO');
    text('ChartTitle',on?'Mưa mô phỏng · 24 giờ':'Lượng mưa theo giờ · 24 giờ');
    text('Legend',on?'Ba cột đầu là lượng mưa đặt sẵn. Các giờ còn lại giả định không mưa.':'Mỗi cột đại diện cho một giờ, bắt đầu từ giờ hiện tại.');
    text('MapLabel',on?'Triều Khúc · Mô phỏng':'Điểm theo dõi');
    if(on){
      if(map) {
        previousView=[map.getCenter(),map.getZoom()];
        map.setView(trieuKhuc,15,{animate:false});
      }
      el('TestLimit').value=el('Limit').checkValidity()?el('Limit').value:'30';
      displayCase(0);
    } else {
      if(map && previousView) map.setView(...previousView,{animate:false});
      el('Submit').disabled=false;
      clear('Chưa đánh giá · Bấm Xem dự báo');
      if (resume) loadCity();
      if (resume && enabled) refresh();
    }
  }
  el('Toggle').onclick=()=>setDemo(!demo);
  function pin(color, center) {
    const pair = demo ? trieuKhuc : coords();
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
    text('Pending', message.startsWith('Chưa đánh giá')
      ? 'Chọn điểm theo dõi rồi bấm Xem dự báo để hiển thị 24 cột lượng mưa.'
      : message);
    el('Alert').removeAttribute('style');
    el('Metrics').replaceChildren();
    el('Bars').replaceChildren();
    text('Stamp','');
    pin('#687b8e',center);
  }
  function changed() {
    version++;
    enabled = false;
    text('MapLabel',cityRows.find(r=>r.lat===coords()[0] && r.lon===coords()[1])?.name || 'Điểm theo dõi');
    if(!demo)drawCity();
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
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{
      maxZoom:19, referrerPolicy:'strict-origin',
      attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'
    });
    const note = el('MapNote').textContent;
    const retry = el('Retry');
    tiles.on('tileerror',()=>{
      retry.hidden=false;
      text('MapNote','Thiếu nền bản đồ. Bạn vẫn có thể nhập tọa độ và bấm Xem dự báo.');
    });
    tiles.on('load',()=>{
      const images = [...tiles.getContainer().querySelectorAll('img')];
      if (images.length && images.every(img=>img.naturalWidth>0)) {
        retry.hidden=true;
        text('MapNote',note);
      }
    });
    retry.onclick=()=>{retry.hidden=true; text('MapNote','Đang tải lại…'); tiles.redraw();};
    tiles.addTo(map);
    map.on('click',e=>{if(!demo) select(e.latlng.lat,e.latlng.lng);});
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
  function render(data, limit, sample=null, announce=true) {
    const hours = data.hours;
    const validUntil = Math.min(data.fetched+900,hours[0].end)*1000;
    if (hours.length!==24 || validUntil<=Date.now()) throw Error('Dự báo đã hết hạn. Kiểm tra đồng hồ và tải lại.');
    const total = n=>Math.round(hours.slice(0,n).reduce((a,h)=>a+h.mm,0)*100)/100;
    const sum = total(3), high = sum>=limit;
    const peak = hours.reduce((a,h)=>a.mm>=h.mm?a:h);
    const label = high ? 'Đạt ngưỡng mưa' : 'Dưới ngưỡng mưa';
    const water = sample && sample.depth>0;
    const color = water ? '#b91c40' : high ? '#c05411' : '#087e93';
    text('Pending','');
    text('Alert',high ? 'Nguy cơ ngập do mưa · Kiểm tra thực địa' : 'Dự báo dưới ngưỡng mưa đã chọn');
    if(sample) text('Alert','MÔ PHỎNG · '+(water?'Còn nước trên mặt đường · ':'')+label.toLowerCase());
    el('Alert').style.setProperty('--ink',color);
    el('Alert').style.setProperty('--tint',water?'#ffe4ea':high?'#fff1df':'#e5f5f7');
    pin(color,true);
    const start = hours[0].end-3600;
    el('Metrics').replaceChildren();
    for (const [name,value] of [
      ['Mưa '+clock(start)+' – '+clock(hours[2].end),mm(sum)],
      sample ? ['Độ sâu nước giả lập',sample.depth+' cm'] : ['Xác suất mưa giờ hiện tại',hours[0].chance==null?'Chưa rõ':hours[0].chance+'%'],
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
    if(sample) {
      text('Stamp','Triều Khúc · '+sample.name+' · Ngưỡng thử '+mm(limit)+' trong 3 giờ. Không ghi lịch sử thật.');
      if(announce && (high || water)) showToast('MÔ PHỎNG Triều Khúc · '+mm(sum)+' / 3 giờ · Nước '+sample.depth+' cm','warning');
      return;
    }
    remember({t:data.fetched,lat:data.lat,lon:data.lon,sum,limit,label});
    if (high) showToast('Mưa dự báo '+mm(sum)+' trong 3 giờ. Cần kiểm tra nguy cơ ngập.','warning');
    clearTimeout(expires);
    expires=setTimeout(()=>{ if(active() && enabled) refresh(); },validUntil-Date.now()+1000);
  }
  function directWindow(raw,lat,lon) {
    const now=Math.floor(Date.now()/1000), start=now-now%3600;
    const h=raw?.hourly;
    const idx=Array.isArray(h?.time)?h.time.indexOf(start+3600):-1;
    if(idx<0 || raw.hourly_units?.precipitation!=='mm')
      throw Error('Thiếu dữ liệu giờ hiện tại. Kiểm tra ngày giờ trên máy.');
    const hours=Array.from({length:24},(_,offset)=>{
      const i=idx+offset, end=start+(offset+1)*3600;
      const mm=h.precipitation?.[i], chance=h.precipitation_probability?.[i];
      if(h.time[i]!==end || !Number.isFinite(mm) || mm<0)
        throw Error('Open-Meteo không trả đủ 24 giờ mưa hợp lệ.');
      return {end,mm,chance:Number.isFinite(chance)&&chance>=0&&chance<=100?chance:null};
    });
    return {hours,lat:Number(lat),lon:Number(lon),fetched:now};
  }
  async function refresh() {
    if (demo || !active() || !enabled || !el('Form').checkValidity()) return;
    clearTimeout(timer);
    const request = ++version;
    const [lat,lon] = coords(), limit=el('Limit').valueAsNumber;
    el('Submit').disabled=true;
    clear('Đang lấy dự báo…',true);
    const direct=el('Direct').checked;
    const abort=new AbortController(), timeout=setTimeout(()=>abort.abort(),16000);
    try {
      const x=lat.toFixed(2), y=lon.toFixed(2);
      const opts={signal:abort.signal,cache:'no-store'};
      // Never forward the GCS session token to the external service.
      const res=direct
        ? await fetch('https://api.open-meteo.com/v1/forecast?latitude='+x+'&longitude='+y+
          '&hourly=precipitation,precipitation_probability&forecast_days=3&timezone=Asia%2FHo_Chi_Minh&timeformat=unixtime',
          {...opts,credentials:'omit',referrerPolicy:'no-referrer',redirect:'error'})
        : await _k230AuthedFetch('/api/flood/forecast?lat='+x+'&lon='+y,opts);
      const raw=await res.json().catch(()=>null);
      if(request!==version || !active() || demo) return;
      if(res.status===429) throw Error('Giới hạn lượt truy cập. Hãy thử lại sau.');
      if(!res.ok) throw Error(!direct && typeof raw?.detail==='string'?raw.detail:'HTTP '+res.status+' khi lấy dự báo.');
      if(!raw) throw Error('Phản hồi dự báo không đúng định dạng.');
      const data=direct?directWindow(raw,x,y):raw;
      render(data,limit);
      el('Stamp').append(direct?' · Trực tiếp từ Open-Meteo':' · Qua máy chủ D-Smart');
    } catch (err) {
      if (request!==version || !active() || demo) return;
      const why=err.name==='AbortError'?'Hết thời gian chờ.':err.name==='Error'?err.message:'Không kết nối được. Kiểm tra mạng.';
      const help=!direct && !/Giới hạn|401|403/.test(why)?' Có thể chọn lấy trực tiếp rồi bấm Xem dự báo.':'';
      clear('Chưa xác định · '+why+help);
      timer=setTimeout(refresh,900000);
    } finally {
      clearTimeout(timeout);
      if(request===version) el('Submit').disabled=false;
    }
  }
  el('Form').addEventListener('input',changed);
  el('Form').addEventListener('submit',e=>{e.preventDefault();enabled=true;refresh();});
  el('Local').onclick=()=>select(...trieuKhuc);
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
    stopCity();
    if (demo) setDemo(false,false);
    if (tab!=='flood') return;
    if (owner!==appState.user.username) {
      owner=appState.user.username; key='dsmart.rain.v1.'+owner;
      enabled=false;history=[];
      el('Form').reset();
      el('Find').value='';
      try {
        const rows=JSON.parse(localStorage.getItem(key)||'[]');
        history=rows.filter(r=>r && [r.t,r.lat,r.lon,r.limit,r.sum].every(Number.isFinite) &&
          r.t>0 && r.t<1e11 && ['Đạt ngưỡng mưa','Dưới ngưỡng mưa'].includes(r.label)).slice(0,100);
      } catch {}
    }
    if (innerWidth<960 && !document.getElementById('geminiSidebar').classList.contains('hidden'))
      document.getElementById('btnCollapseSidebar').click();
    initMap();renderLog();loadCity();
    if(enabled) refresh();else changed();
  };
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden || !active() || demo)return;
    if(cityRows.length && Date.now()>=cityUntil)loadCity();
    if(enabled)refresh();
  });
})();
