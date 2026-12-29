/* Local Three.js r174. Geometry dimensions are in model units, Y up, +Z front. */
window.createDispenser = function(root) {
  const T = window.TwinGL, canvas = root.querySelector("canvas");
  if (!T || !canvas.getContext("webgl2",{alpha:true,antialias:true})) return;
  const renderer = new T.WebGLRenderer({canvas, alpha:true, antialias:true});
  const scene = new T.Scene(), camera = new T.PerspectiveCamera(29,1,.1,60);
  const reduced = ()=>document.documentElement.dataset.motion!=="full";
  const $ = id => document.getElementById(id);
  const group = (parent=scene) => {const g=new T.Group();parent.add(g);return g;};
  const fascia = group(), internals = group();
  const material = (color,metalness=.08,roughness=.37) =>
    new T.MeshStandardMaterial({color,roughness,metalness});
  const flat = color => new T.MeshBasicMaterial({color});
  const shell=material(0xe2eaf4,.14,.29), rubber=material(0x16293e), liner=material(0x354e66),
    trim=material(0x1461b1,.38), teal=material(0x00aca5,.25), silver=material(0xb0c4d5,.72,.24);
  const glass = Object.assign(material(0xb8def5,.32,.1),{transparent:true,opacity:.17,depthWrite:false,side:T.DoubleSide});
  const mesh=(geometry,m,x,y,z,parent=scene)=>{
    const obj=new T.Mesh(geometry,m);obj.position.set(x,y,z);parent.add(obj);return obj;
  };
  const shapes = new Map();
  function box(w,h,d,r,m,x,y,z,parent){
    const key=[w,h,d,r].join();
    if(!shapes.has(key)) shapes.set(key,new T.RoundedBoxGeometry(w,h,d,r>.08?4:2,r));
    return mesh(shapes.get(key),m,x,y,z,parent);
  }
  function disc(r,h,m,x,y,z,parent){
    const o=mesh(new T.CylinderGeometry(r,r,h,40),m,x,y,z,parent);
    o.rotation.x=Math.PI/2;return o;
  }
  function texture(w,h,paint){
    const c=document.createElement("canvas");c.width=w;c.height=h;
    paint(c.getContext("2d"),w,h);
    const t=new T.CanvasTexture(c);t.colorSpace=T.SRGBColorSpace;t.anisotropy=4;return t;
  }
  function decal(w,h,x,y,z,parent,paint){
    const map=texture(512,Math.round(512*h/w),paint);
    return mesh(new T.PlaneGeometry(w,h),new T.MeshBasicMaterial({map,transparent:true,depthWrite:false}),x,y,z,parent);
  }
  function lettering(text,color="#fff"){
    return (ctx,w,h)=>{
      ctx.fillStyle=color;ctx.textAlign="center";ctx.textBaseline="middle";
      ctx.font="bold "+Math.round(.83*h)+"px Arial";ctx.fillText(text,w/2,h*.55,w);
    };
  }
  // Silk reflections from studio panels. No remote environment maps.
  scene.environment=texture(512,256,(c,w,h)=>{
    c.fillStyle="#566882";c.fillRect(0,0,w,h);
    c.fillStyle="#b5c7da";c.fillRect(0,0,w,110);
    c.fillStyle="#fff";for(const x of [20,100,280,395]) c.fillRect(x,35,40,104);
  });
  scene.environment.mapping=T.EquirectangularReflectionMapping;
  scene.environmentIntensity=.68;
  scene.add(new T.HemisphereLight(0xf3faff,0x96a9c0,1.15));
  function light(x,y,z,power){const l=new T.DirectionalLight(0xffffff,power);l.position.set(x,y,z);scene.add(l);}
  light(-4,7,4,1.55);light(3,4,-5,1.2);light(4,1,3,.39);
  function shadow(w,d,y,z,opacity){
    const o=decal(w,d,0,y,z,scene,(c,w,h)=>{
      c.scale(w,h);const g=c.createRadialGradient(.5,.5,0,.5,.5,.5);
      g.addColorStop(0,"#081d38");g.addColorStop(.46,"#1e3556ab");g.addColorStop(1,"#36547300");
      c.fillStyle=g;c.fillRect(0,0,1,1);
    });o.rotation.x=-Math.PI/2;o.material.opacity=opacity;return o;
  }
  shadow(6.5,4.9,-1.93,.05,.94);
  const satin = material(0x7592ae,.65,.26);
  const graphite = material(0x13263b,.32,.24);
  box(3.86,.15,2.68,.072,graphite,0,-1.79,.1);
  shadow(5.2,3.9,-1.925,.1,.8);
  // Feet, molded chassis, recessed tray and optical sensor ports.
  for(const x of [-1.53,1.53])for(const z of [-.85,.94])
    box(.49,.17,.48,.07,rubber,x,-1.83,z);
  box(4.02,.35,2.87,.16,shell,0,-1.61,.13);
  box(3.94,.08,2.79,.04,trim,0,-1.746,.13);
  box(3.93,1.67,1.37,.18,shell,0,-.72,-.62);
  box(3.37,1.55,.18,.09,liner,0,-.71,.09);
  for(const side of [-1,1]){
    box(.53,1.77,2.56,.16,shell,1.73*side,-.69,-.03);
    box(.07,1.49,1.21,.03,liner,1.49*side,-.72,.58);
    box(.11,.14,.18,.05,rubber,1.45*side,-.78,.9);
    box(.044,.061,.09,.02,flat(0xff4956),1.38*side,-.78,.9);
    for(let j=0;j<8;j++)box(.024,.39,.046,.012,liner,1.996*side,-.91,-.88+j*.107);
  }
  box(3.05,.18,1.39,.08,teal,0,-1.38,.88);
  box(2.87,.09,1.15,.04,shell,0,-1.294,.86);
  box(3,.122,.14,.06,teal,0,-1.28,1.51);
  box(1.12,.079,.06,.03,graphite,0,-1.405,1.581);
  box(.86,.025,.028,.011,satin,0,-1.397,1.614);
  for(const side of [-1,1]) {
    box(.056,.088,1.17,.027,teal,side*1.432,-1.234,.867);
    box(.023,.031,2.05,.01,satin,side*1.997,-.248,-.03);
    for(const z of [-.86,.78]) {
      const screw=disc(.047,.017,satin,side*2,-.47,z);
      screw.rotation.y=Math.PI/2;
    }
  }
  // Occlusion along the walls and under the bezel.
  const shade=(c,w,h)=>{
    for(const [x,y] of [[0,1],[0,-1],[1,0],[-1,0]]){
      const g=c.createLinearGradient((1-x)*w/2,(1-y)*h/2,w/2,h/2);
      g.addColorStop(0,"#071b32aa");g.addColorStop(1,"#10253c00");
      c.fillStyle=g;c.fillRect(0,0,w,h);
    }
  };
  decal(2.94,1.39,0,-.56,.183,scene,shade);
  decal(2.86,1.14,0,-1.246,.86,scene,(c,w,h)=>{
    const g=c.createLinearGradient(0,0,0,h);
    g.addColorStop(0,"#123559bb");g.addColorStop(1,"#23456500");c.fillStyle=g;c.fillRect(0,0,w,h);
  }).rotation.x=-Math.PI/2;
  const beam=box(2.8,.019,.019,.008,flat(0xff4258),0,-.78,.9);
  const beamHalo=box(2.8,.066,.05,.021,flat(0xff5162),0,-.78,.9);
  Object.assign(beamHalo.material,{transparent:true,opacity:.21,depthWrite:false});
  // Service panel, power socket, identification plate and fasteners.
  box(3.25,1.21,.08,.04,silver,0,-.78,-1.31);
  box(3.2,1.16,.08,.04,shell,0,-.78,-1.32);
  for(const x of [-1.45,1.45])for(const y of [-1.22,-.32]){
    disc(.048,.02,silver,x,y,-1.37);box(.06,.01,.01,.003,liner,x,y,-1.382);
  }
  box(.38,.16,.05,.025,rubber,.95,-1,-1.38);
  box(.21,.047,.05,.02,silver,.95,-1,-1.398);
  decal(1.7,.28,-.32,-.68,-1.37,scene,lettering("MediSense AI","#1e4568")).rotation.y=Math.PI;
  for(let j=0;j<12;j++)box(.067,.22,.03,.015,liner,-1.07+j*.133,-1.06,-1.36);
  decal(.83,.12,.92,-.745,-1.37,scene,lettering("DC IN   5 V","#203d57")).rotation.y=Math.PI;
  box(2.72,.45,.054,.026,graphite,0,.265,-1.416,fascia);
  decal(2.3,.21,0,.265,-1.449,fascia,lettering("MEDISENSE   /   SIM  04","#cdf8ff")).rotation.y=Math.PI;
  // Control module and screen
  box(4.12,.93,2.84,.22,shell,0,.35,.03,fascia);
  box(4.13,.084,2.85,.04,trim,0,.653,.03,fascia);
  box(3.92,.17,2.59,.084,rubber,0,.79,0);
  box(1.52,1.03,.11,.055,satin,-.88,.31,1.453,fascia);
  box(1.46,.99,.14,.065,rubber,-.88,.31,1.484,fascia);
  const panel=new T.CanvasTexture($("tft"));
  panel.colorSpace=T.SRGBColorSpace;
  const display=mesh(new T.PlaneGeometry(1.32,.88),new T.MeshBasicMaterial({map:panel}),-.88,.31,1.562,fascia);
  display.userData.action="openTft";
  document.addEventListener("tftpaint",()=>{panel.needsUpdate=true;schedule()});
  const lights=[0x00ed9e,0xff4439,0x459aff].map((v,i)=>{
    const m=flat(v);disc(.05,.03,rubber,.31+i*.158,.415,1.46,fascia);
    disc(.038,.034,m,.31+i*.158,.415,1.466,fascia);
    const glow=decal(.26,.26,.31+i*.158,.415,1.488,fascia,(ctx,w,h)=>{
      const gradient=ctx.createRadialGradient(w/2,h/2,0,w/2,h/2,w/2);
      gradient.addColorStop(0,"#"+v.toString(16).padStart(6,"0")+"be");
      gradient.addColorStop(1,"transparent");ctx.fillStyle=gradient;ctx.fillRect(0,0,w,h);
    });
    return {m,glow};
  });
  for(let i=0;i<3;i++)for(let j=0;j<5;j++)disc(.02,.014,liner,.31+j*.078,.131+i*.067,1.452,fascia);
  for(const [x,color,name,id] of [[1,0xe63240,"SOS","sos3dBtn"],[1.54,0x039d86,"ACK","ack3dBtn"]]){
    const button=group(fascia);button.userData.action=id;
    disc(.228,.07,rubber,x,.28,1.47,button);disc(.206,.07,silver,x,.28,1.503,button);
    disc(.183,.076,material(color,.2,.2),x,.28,1.548,button);
    disc(.168,.026,material(color,.12,.28),x,.28,1.58,button);
    decal(.295,.13,x,.28,1.596,button,lettering(name));
  }
  // Instanced, two-piece capsules. Reproducible packing across clients.
  const half=new T.SphereGeometry(.071,14,10,0,2*Math.PI,0,Math.PI/2);
  half.translate(0,.077,0);
  const barrel=new T.CylinderGeometry(.071,.071,.077,14,1,true);
  barrel.translate(0,.0385,0);
  const pieces=[half,barrel];
  const bins=[0x188bce,0xf4a029,0x00ad90,0xef6962].map((color,i)=>{
    const x=(i-1.5)*.938, bin=group(), ink=material(color);
    bin.position.x=x;bin.userData.action="h3d-"+(i+1);
    box(.9,1.15,1.98,.123,glass,0,1.423,0,bin);
    const rim=material(0xc6ecff,.5,.13);
    Object.assign(rim,{transparent:true,opacity:.41,depthWrite:false});
    for(const side of [-1,1])box(.024,.89,.038,.011,rim,.38*side,1.455,.96,bin);
    box(.88,.046,1.94,.02,satin,0,1.954,0,bin);
    box(.9,.087,1.97,.04,silver,0,.928,0,bin);
    box(.92,.15,2.02,.072,rubber,0,2.012,0,bin);
    box(.87,.073,1.97,.035,liner,0,2.081,0,bin);
    const strip=flat(color);
    box(.86,.045,1.966,.022,strip,0,1.919,0,bin);
    for(let j=0;j<4;j++) box(.44,.013,.028,.006,silver,0,2.121,-.55+j*.09,bin);
    box(.72,.252,.061,.03,rubber,0,1.83,1,bin);
    const label=decal(.63,.215,0,1.83,1.035,bin,()=>{});
    for(let j=0;j<5;j++)box(j%2?.06:.105,.012,.018,.005,liner,-.313,1.15+j*.14,.995,bin);
    const tablet=group(), pose=new T.Object3D();
    const piles=[],count=36;
    for(const side of [0,1])for(const part of pieces){
      const mat=side?shell:ink;
      mesh(part,mat,0,0,0,tablet).rotation.z=side*Math.PI;
      const pile=new T.InstancedMesh(part,mat,count);pile.raycast=()=>{}; // Transparent hopper already handles picking.
      bin.add(pile);piles.push(pile);pile.count=0;
      for(let n=0;n<count;n++){
        const k=n+i*173;
        pose.position.set((n%3-1)*.261+.019*Math.sin(k),1.094+Math.floor(n/12)*.224+.026*Math.sin(k*3),.735-Math.floor(n%12/3)*.47);
        pose.scale.setScalar(1.2);
        pose.rotation.set(Math.cos(4*k)*.44,Math.sin(7*k)*.55,1.35+Math.cos(k*5)*.58+Math.PI*(side+n%2));
        pose.updateMatrix();pile.setMatrixAt(n,pose.matrix);
      }
    }
    tablet.visible=false;
    const gate=group();gate.position.set(x-.238,.005,.87);
    box(.467,.072,.518,.03,silver,.234,0,0,gate);
    box(.47,.05,.083,.021,strip,.234,0,.269,gate);
    const collar=box(.902,.09,1.99,.041,strip,0,.982,0,bin);
    collar.visible=false;
    box(.54,.16,.57,.06,satin,x,.738,.87,internals);
    box(.43,.14,.49,.05,rubber,x,.66,.87,internals);
    for(const k of [-1,1])box(.024,.51,.53,.012,satin,x+k*.273,.347,.87,internals);
    box(.047,.265,.038,.018,silver,x-.238,.15,1.18,internals);
    disc(.052,.026,rubber,x-.238,.005,1.203,internals);
    box(.73,.68,.65,.08,glass,x,.381,.87,internals);
    box(.31,.43,.68,.044,trim,x-.234,.321,.413,internals);
    disc(.107,.24,silver,x-.238,.005,1.076,internals);
    box(.77,.51,.63,.056,liner,x,.375,-.24,internals);
    const contact=shadow(.54,.29,-1.238,1,.5);contact.visible=false;
    return {x,color,strip,collar,gate,tablets:[{tablet,contact}],piles,label,angle:0,start:0,episode:null};
  });

  const ray=new T.Raycaster(), pointers=new Map();
  const clamp=(v,min,max)=>Math.max(min,Math.min(max,v));
  let yaw=.49,pitch=.295,zoom=1, panX=0, panY=0, frame=0,last=0,active=false,dragged=false,origin,ready=false;
  const schedule=()=>{if(!frame && active)frame=requestAnimationFrame(draw);};
  let flight;
  function draw(now){
    frame=0;
    if(!active)return;
    const dt=Math.min(.06,(now-last)/1000);last=now;
    let moving=false;
    if(flight){
      const u=reduced()?1:clamp((now-flight.at)/390,0,1), ease=u*u*(3-2*u);
      yaw=flight.from+flight.arc*ease;
      pitch=flight.pitch+(flight.target-flight.pitch)*ease;
      if(u<1)moving=true;else flight=null;
    }
    const distance=11.48*Math.max(1,1.085/camera.aspect)/zoom;
    camera.position.set(Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch)).multiplyScalar(distance);
    camera.position.y-=.09; camera.lookAt(0,-.09,0);
    camera.translateX(panX);camera.translateY(panY);
    for(const b of bins){
      const diff=b.angle-b.gate.rotation.z;
      if(!reduced()&&Math.abs(diff)>.002){
        b.gate.rotation.z+=diff*(1-Math.exp(-dt*13));moving=true;
      }else b.gate.rotation.z=b.angle;
      // Each bin owns a lane in the tray. Stagger release and stack large doses.
      for(const [i,{tablet,contact}] of b.tablets.entries()){
        if(!b.inTray||i>=b.quantity)continue;
        const delay=i*Math.min(145,1600/Math.max(1,b.quantity-1));
        const elapsed=reduced()||!b.start?920:now-b.start-delay;
        tablet.visible=contact.visible=elapsed>=0;
        if(elapsed<0){moving=true;continue;}
        const u=clamp(elapsed/920,0,1);
        const t=Math.min(1,u/.56);
        const row=Math.floor(i/2)%6, layer=Math.floor(i/12);
        const lane=b.x*.71+(b.quantity===1?0:(i%2-.5)*.324);
        const depth=b.quantity<=4?1.18-row*.24:1.22-row*.16;
        const bounce=(a,d,h)=>{const v=clamp((u-a)/d,0,1);return 4*h*v*(1-v);};
        tablet.position.set(b.x*.96*(1-t)+lane*t,
          -.104-(1.067-layer*.15)*t*t+bounce(.56,.25,.17)+bounce(.81,.14,.042),
          .89*(1-t)+depth*t);
        contact.position.x=tablet.position.x;contact.position.z=tablet.position.z;
        contact.material.opacity=.54/(1+8*Math.abs(tablet.position.y+1.17));
        tablet.rotation.set(u*2*Math.PI,.12*Math.cos(i*3),b.x*(1-t)*2+Math.PI/2);
        if(u<1)moving=true;
      }
    }
    renderer.render(scene,camera);
    if(moving)schedule();
  }
  function resize(){
    const w=root.clientWidth,h=root.clientHeight;active=!!(w&&h);
    if(!active)return;
    renderer.setPixelRatio(Math.min(1.75,Math.max(1.25,devicePixelRatio),Math.sqrt(1150000/(w*h))));renderer.setSize(w,h,false);
    camera.aspect=w/h;camera.updateProjectionMatrix();schedule();
  }
  function preset(mode){
    fascia.visible=mode!=="side";internals.visible=!fascia.visible;
    const angle={side:-.35,front:0,rear:Math.PI,perspective:.49}[mode] ?? .49;
    const target=mode==="front" ? .045 : mode==="perspective" ? .295 : .16;
    const arc=Math.atan2(Math.sin(angle-yaw),Math.cos(angle-yaw));
    flight={at:performance.now(),from:yaw,pitch,target,arc};
    if(reduced()){flight=null;yaw=angle;pitch=target;}
    zoom=1;panX=panY=0;schedule();
  }
  function magnify(ratio){zoom=clamp(zoom*ratio,.68,2.45);
    if(zoom<=1)panX=panY=0;
    schedule();}
  const [plus,minus]=root.querySelectorAll("button");
  plus.onclick=()=>magnify(1.18);minus.onclick=()=>magnify(1/1.18);
  canvas.onwheel=e=>{e.preventDefault();magnify(Math.exp(-clamp(e.deltaY,-150,150)*.0016));};
  function orbit(dx,dy){
    flight=null;yaw-=dx;pitch=clamp(pitch+dy,-1.47,1.47);schedule();
  }
  canvas.onkeydown=e=>{
    const key=e.key;
    if(["+","=","-"].includes(key))magnify(key==="-"?.85:1.18);
    else if(key.startsWith("Arrow"))orbit(key==="ArrowRight"?.18:key==="ArrowLeft"?-.18:0,key==="ArrowUp"?.12:key==="ArrowDown"?-.12:0);
    else return;
    e.preventDefault();
  };
  function hit(e){
    camera.updateMatrixWorld();
    const r=canvas.getBoundingClientRect();
    ray.setFromCamera({x:2*(e.clientX-r.left)/r.width-1,y:1-2*(e.clientY-r.top)/r.height},camera);
    for(const {object} of ray.intersectObjects(scene.children,true)){
      let id,hidden=false;
      for(let o=object;o;o=o.parent){
        if(!o.visible)hidden=true;
        id ||= o.userData.action;
      }
      if(!hidden)return id?$(id):null;
    }
  }
  function span(){
    const [a,b]=pointers.values();return Math.max(1,Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY));
  }
  canvas.onpointerdown=e=>{
    if(e.button!==0||flight)return;
    canvas.setPointerCapture(e.pointerId);origin=e;pointers.set(e.pointerId,e);dragged=pointers.size>1;
  };
  canvas.onpointermove=e=>{
    const old=pointers.get(e.pointerId);
    if(!old){
      const btn=hit(e);
      canvas.style.cursor=btn&&!btn.disabled?"pointer":"grab";canvas.title=btn?.title||"";return;
    }
    const dist=pointers.size>1?span():0;
    pointers.set(e.pointerId,e);
    if(dist)magnify(span()/dist);
    if(dist||e.shiftKey){
      const scale=(dist ? .5 : 1)*6/(root.clientHeight*zoom);
      const limit=2.4*(1-1/Math.max(zoom,1));
      panX=clamp(panX-(e.clientX-old.clientX)*scale,-limit,limit);
      panY=clamp(panY+(e.clientY-old.clientY)*scale,-limit,limit);
      dragged=true;schedule();return;
    }
    if(Math.hypot(e.clientX-origin.clientX,e.clientY-origin.clientY)>5)dragged=true;
    if(dragged)orbit((e.clientX-old.clientX)*.012,(e.clientY-old.clientY)*.009);
  };
  canvas.onpointerup=e=>{
    if(pointers.delete(e.pointerId)&&!dragged&&ready&&Math.hypot(e.clientX-origin.clientX,e.clientY-origin.clientY)<6){
      const btn=hit(e);if(btn&&hit(origin)===btn)btn.click();
    }
  };
  canvas.onpointercancel=canvas.onlostpointercapture=e=>{pointers.delete(e.pointerId);};
  canvas.addEventListener("webglcontextlost",()=>{root.hidden=true;active=false;});
  canvas.addEventListener("webglcontextrestored",()=>{root.hidden=false;resize();});
  root.hidden=false;
  try {
    resize();
    camera.position.set(0,0,11);renderer.render(scene,camera);
  } catch(error) {
    root.hidden=true;active=false;renderer.dispose();throw error;
  }
  new ResizeObserver(resize).observe(root);
  return {preset,update(data){
    const hw=data.hardware,led=hw.leds;
    panel.needsUpdate=true;
    [led.green,led.red||led.red_blink,led.blue_blink].forEach((on,i)=>{
      lights[i].m.color.set(on?[0x00ed9e,0xff4439,0x459aff][i]:0x425368);
      lights[i].glow.visible=!!on;
    });
    beam.visible=data.slots.some(s=>s.state==="DISPENSED"||s.state==="PASSAGE_DETECTED");
    beamHalo.visible=data.slots.some(s=>s.state==="DISPENSED");
    beam.material.color.set(beamHalo.visible?0xff4651:0x2fe0be);
    for(const s of data.slots){
      const b=bins[s.slot-1];
      const {remaining,low}=s.inventory;
      if(b.remaining!==remaining || b.low!==low){
        b.low=low;
        b.remaining=remaining;
        for(const pile of b.piles){
          pile.count=remaining;
          pile.boundingSphere=null;
        }
        const map=b.label.material.map,{width,height}=map.image;
        const ctx=map.image.getContext("2d");
        ctx.clearRect(0,0,width,height);
        lettering("S"+s.slot+" · "+remaining,!remaining?"#ff948d":low?"#ffd075":"#ffffff")(ctx,width,height);
        map.needsUpdate=true;
      }
      b.angle=-(hw.servos[s.slot]||0)*Math.PI/180;
      b.collar.visible=!!b.angle || s.state==="PASSAGE_DETECTED";
      b.strip.color.set(s.state==="DISPENSE_FAULT"?0xff2233:!remaining?0xff2233:b.angle||low?0xffb000:b.color);
      b.inTray=s.state==="PASSAGE_DETECTED";
      b.quantity=s.tablets_per_dose;
      if(b.inTray && b.episode!==s.episode_id){
        while(b.tablets.length<b.quantity){
          const tablet=b.tablets[0].tablet.clone();
          const contact=b.tablets[0].contact.clone();
          contact.material=contact.material.clone();
          scene.add(tablet,contact);
          b.tablets.push({tablet,contact});
        }
        b.start=ready&&b.waiting?performance.now():0;
        b.episode=s.episode_id;
      }
      for(const [i,{tablet,contact}] of b.tablets.entries()){
        if(!b.inTray||i>=b.quantity) tablet.visible=contact.visible=false;
      }
      b.waiting=s.state==="DISPENSED";
    }
    ready=true;schedule();
  }};
};
