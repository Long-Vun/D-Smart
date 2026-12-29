// Normalised camera plane, x right, y down. No painted parking spaces or seeded vehicles.
window.makeLotScene=function(host){
 const T=window.THREE,canvas=document.createElement('canvas');host.replaceChildren(canvas);
 let renderer,live=false,cars=[],slots=[],rate=0,raf=0,last=0,tilt=.56,angle=0,zoom=1;
 try{renderer=new T.WebGLRenderer({canvas,alpha:true,antialias:true})}catch{}
 if(!renderer){
   document.getElementById('lotTools').hidden=true;
   const c=canvas.getContext('2d');canvas.width=960;canvas.height=540;
   return {show(v,s,r){c.clearRect(0,0,960,540);c.font='bold 20px sans-serif';c.strokeStyle='#60d5df';
    s.forEach(poly=>{c.beginPath();poly.forEach(([x,y])=>c.lineTo(x*960,y*540));c.closePath();c.stroke()});
    v.forEach(({x,y,w,h},i)=>{c.fillStyle='#50d8be';c.fillRect((x-w/2)*960,(y-h/2)*540,w*960,h*540);c.fillStyle='#fff';c.fillText('#'+(i+1),x*960-8,y*540-5)});
    c.fillStyle='#e9f8ff';c.fillText('2D · WebGL không khả dụng',14,30);
   }};
 }
 const scene=new T.Scene(),cam=new T.OrthographicCamera(-18,18,12,-12,.1,150);
 scene.add(new T.HemisphereLight(0xffffff,0x728fac,1.96));
 const sun=new T.DirectionalLight(0xffffff,2.1);sun.position.set(-8,16,10);scene.add(sun);
 const plane=new T.Mesh(new T.PlaneGeometry(32,18),new T.MeshStandardMaterial({color:0x355569}));plane.rotation.x=-Math.PI/2;scene.add(plane);
 const grid=new T.GridHelper(32,16,0x6991a8,0x537387);grid.scale.z=18/32;grid.position.y=.01;scene.add(grid);
 const group=new T.Group();scene.add(group);
 const cube=new T.BoxGeometry(),wheel=new T.CylinderGeometry(.14,.14,.1,12);
 const colors=[0x22d6b4,0x1c3347,0x456483,0x112431,0xe4ffff].map(color=>new T.MeshStandardMaterial({color}));
 const pool=[];
 function car(i){
   const g=new T.Group();
   function part(k,x,y,z,w,h,d,geo=cube){
    const m=new T.Mesh(geo,colors[k]);m.scale.set(w,h,d);m.position.set(x,y,z);g.add(m);return m
   }
   part(0,0,.31,0,.92,.38,1.94);part(2,0,.57,0,.83,.24,1.22);
   part(0,0,.715,.01,.82,.09,.92);
   for(const side of [-1,1]){
     part(4,side*.31,.33,-.978,.22,.11,.028);
     for(const z of [-.61,.61])part(3,side*.44,.17,z,1,1,1,wheel).rotation.z=Math.PI/2;
   }
   const c=document.createElement('canvas');c.width=128;c.height=64;
   const ctx=c.getContext('2d');ctx.fillStyle='#082039';ctx.fillRect(0,0,128,64);ctx.fillStyle='#fff';ctx.font='bold 40px sans-serif';ctx.textAlign='center';ctx.fillText('#'+(i+1),64,47);
   const label=new T.Sprite(new T.SpriteMaterial({map:new T.CanvasTexture(c),depthTest:false}));label.scale.set(1.35,.675,1);label.renderOrder=2;group.add(label,g);
   pool.push({g,label});
 }
 const lineGeo=new T.BufferGeometry(),line=new T.LineSegments(lineGeo,new T.LineBasicMaterial({color:0xffd082}));scene.add(line);
 const segments=new T.BufferAttribute(new Float32Array(128*4*6),3);lineGeo.setAttribute('position',segments);line.frustumCulled=false;
 const rainGeo=new T.BufferGeometry(),drops=new T.BufferAttribute(new Float32Array(600*6),3);
 rainGeo.setAttribute('position',drops);
 const rain=new T.LineSegments(rainGeo,new T.LineBasicMaterial({color:0x8bcdf7,transparent:true,opacity:.58}));rain.frustumCulled=false;scene.add(rain);
 function render(t=performance.now()){
   if(!live||document.hidden||!host.clientWidth)return;
   const ratio=host.clientWidth/host.clientHeight,c=Math.abs(Math.cos(angle)),s=Math.abs(Math.sin(angle));
   const height=Math.max((32*c+18*s+2)/ratio,(18*c+32*s)*Math.cos(tilt)+4)/zoom;
   cam.left=-height*ratio/2;cam.right=-cam.left;cam.top=height/2;cam.bottom=-cam.top;
   cam.position.set(55*Math.sin(angle)*Math.sin(tilt),55*Math.cos(tilt),55*Math.cos(angle)*Math.sin(tilt));cam.lookAt(0,0,0);cam.updateProjectionMatrix();
   if(rate>0){
    for(let i=0;i<rainGeo.drawRange.count;i+=2){
      const x=(i*43.32)%32-16,z=(i*71.33)%18-9,y=8-((i*.237+t*.006)%8);
      drops.setXYZ(i,x,y,z);drops.setXYZ(i+1,x+.08,y+.38,z)
    }
    drops.needsUpdate=true;
    if(!raf&&!matchMedia('(prefers-reduced-motion: reduce)').matches)raf=requestAnimationFrame(tick)
   }
   renderer.render(scene,cam)
 }
 function tick(t){raf=0;if(!live||document.hidden||!rate)return;if(t-last>60){last=t;render(t)}else raf=requestAnimationFrame(tick)}
 function size(){if(host.clientWidth){renderer.setPixelRatio(Math.min(devicePixelRatio,1.6));renderer.setSize(host.clientWidth,host.clientHeight,false);render()}}
 new ResizeObserver(size).observe(host);
 const btn=(id,fn)=>document.getElementById('lot'+id).onclick=()=>{fn();render()};
 btn('Above',()=>{tilt=.001;angle=0;zoom=1});btn('Reset',()=>{tilt=.56;angle=0;zoom=1});
 btn('Plus',()=>zoom=Math.min(3,zoom*1.2));btn('Minus',()=>zoom=Math.max(.7,zoom/1.2));
 let drag;
 canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY]};
 canvas.onpointermove=e=>{if(!drag)return;angle-=(e.clientX-drag[0])*.009;tilt=Math.max(.001,Math.min(1.22,tilt+(e.clientY-drag[1])*.008));drag=[e.clientX,e.clientY];render()};
 canvas.onlostpointercapture=()=>drag=null;
 return {show(v,p,r){
   cars=v;slots=p;rate=r;live=cars.length>0;
   if(!live){renderer.clear();return}
   while(pool.length<cars.length)car(pool.length);
   pool.forEach(({g,label},i)=>{
     const b=cars[i];g.visible=label.visible=!!b;if(!b)return;
     const x=(b.x-.5)*32,z=(b.y-.5)*18,w=b.w*32,h=b.h*18;
     g.position.set(x,.03,z);g.rotation.y=w>h?Math.PI/2:0;
     g.scale.set(Math.min(w,h),Math.min(w,h,2),Math.max(w,h)/2);
     label.position.set(x,Math.min(w,h,2)+.52,z)
   });
   let k=0;for(const poly of slots.slice(0,128))for(let i=0;i<4;i++)for(let n of [i,(i+1)%4]){
     const [x,y]=poly[n];segments.setXYZ(k++,(x-.5)*32,.05,(y-.5)*18)
   }
   segments.needsUpdate=true;lineGeo.setDrawRange(0,k);rain.visible=rate>0;rainGeo.setDrawRange(0,rate>0?Math.min(600,40+Math.ceil(rate*16))*2:0);
   render()
 }};
};
