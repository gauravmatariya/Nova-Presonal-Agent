// Depth-layered eclipse with an accretion disk. Only the visible arc goes over the sphere.
window.NovaOrb = function mountNovaOrb(canvas, read, bars = []) {
  const ctx = canvas.getContext('2d', {alpha:true});
  const scale = Math.min(window.devicePixelRatio || 1, 1.75);
  canvas.width = Math.round(228 * scale);
  canvas.height = Math.round(146 * scale);
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const tau = 2 * Math.PI;
  let frame = 0, time = 0, previous = 0, energy = 0;
  const pulses = [];
  let lastPulse = -1000;
  function arc(radius, height, start, end, color, thickness) {
    ctx.beginPath();
    ctx.ellipse(0,0,radius,height,0,start,end);
    ctx.strokeStyle = color;
    ctx.lineWidth = thickness;
    ctx.stroke();
  }
  function draw(timestamp) {
    frame = 0;
    const {state,volume,visible} = read();
    if (document.hidden || !visible) return;
    frame = requestAnimationFrame(draw);
    if (previous && timestamp - previous < (reduced ? 125 : 16) ) return;
    const dt = Math.min((timestamp-previous)/1000,.05);
    previous = timestamp;
    const thinking = /THINK|PROCESS|PLAN|EXECUT|VERIFY|HANDOFF/.test(state);
    const talking = /SPEAKING|RESPONDING/.test(state) && state !== 'USER_SPEAKING';
    const hue = thinking ? 260 : talking ? 325 : state === 'ERROR' ? 4 : 24;
    if (!reduced && volume > .09 && volume > energy + .035 && timestamp - lastPulse > 125) {
      lastPulse = timestamp;
      if (pulses.length === 5) pulses.shift();
      pulses.push({start: timestamp, power: volume, outward: talking});
    }
    energy += (Math.min(1,Math.max(0,volume || 0))-energy)*(1-Math.exp(-dt*(volume > energy ? 24 : 8)));
    time += reduced ? 0 : dt*(thinking ? 2.1 : 1.45 + energy*.8);
    ctx.setTransform(scale,0,0,scale,0,0);
    ctx.clearRect(0,0,228,146);
    ctx.translate(114,73);
    const radius = 38 + 2.5*Math.sin(time*2) + energy*(talking ? 12 : 8);
    for (let i=pulses.length-1;i>=0;i--) {
      const pulse=pulses[i], t=(timestamp-pulse.start)/600;
      if (t>=1 || pulse.outward!==talking) { pulses.splice(i,1); continue; }
      const travel=pulse.outward?t:1-t;
      const r=radius+travel*31;
      arc(r*(1+.39*travel),r*.96,0,tau,
        'hsla('+hue+',100%,76%,'+(Math.sin(Math.PI*t)*(.25+pulse.power*.65))+')',1.1+pulse.power*1.6);
    }
    ctx.rotate(-.30 + .19*Math.sin(time*.8));
    const glow = ctx.createRadialGradient(0,0,radius*.65,0,0,70);
    glow.addColorStop(0,'hsla('+hue+',99%,64%,.6)');
    glow.addColorStop(.45,'hsla('+hue+',96%,62%,.25)');
    glow.addColorStop(1,'hsla('+hue+',96%,62%,0)');
    ctx.fillStyle=glow; ctx.fillRect(-75,-75,150,150);
    function disk(start,end) {
      for (let i=0;i<16;i++) {
        const r=52+i*2.8;
        const h=(10+i*.77)*(1+.1*Math.sin(time*.7));
        arc(r,h,start,end,'hsla('+(hue+i*1.4)+',100%,'+(77-i*1.5)+'%,'+(.75-i*.035)+')',i%4===0?1.45:.65);
        const theta=(time*(1.5-i*.05)+i*2.399)%tau;
        if(theta>=start && theta+.19<=end) arc(r,h,theta,theta+.19,'#fff0cd',1.6);
      }
    }
    disk(Math.PI,tau);
    const core=ctx.createRadialGradient(-13,-20,3,0,1,radius);
    core.addColorStop(0,'#523456');core.addColorStop(.55,'#21162c');
    core.addColorStop(.84,'#100e20');core.addColorStop(.93,'hsl('+hue+',78%,47%)');core.addColorStop(1,'#fff0cc');
    ctx.fillStyle=core;ctx.beginPath();ctx.arc(0,0,radius,0,tau);ctx.fill();
    ctx.save();ctx.clip();
    // Project twisting meridians onto the visible hemisphere, so the surface itself turns.
    const tilt=.46+.18*Math.sin(time*.68), ct=Math.cos(tilt), st=Math.sin(tilt);
    for(let k=0;k<22;k++){
      ctx.beginPath();
      let front=false;
      for(let j=0;j<=34;j++){
        const lat=-1.55+j*3.10/34;
        const angle=time*.95+k*tau/22+1.15*Math.sin(2.1*lat+time*1.15)+energy*.72*Math.cos(lat*4-time*3);
        const plane=Math.cos(lat), z=plane*Math.sin(angle);
        const y=Math.sin(lat), depth=y*st+z*ct;
        if(depth<0){front=false;continue;}
        const x=radius*plane*Math.cos(angle), py=radius*(y*ct-z*st);
        if(front)ctx.lineTo(x,py);else ctx.moveTo(x,py);
        front=true;
      }
      ctx.strokeStyle='hsla('+((hue+275+k*2)%360)+',100%,'+(63+energy*23)+'%,'+(k%4===0?.95:.50)+')';
      ctx.lineWidth=k%4===0?2.4+energy*2:.85;
      ctx.stroke();
    }
    const cx=radius*.35*Math.sin(time), cy=-radius*.28*Math.cos(time*.8);
    const light=ctx.createRadialGradient(cx,cy,0,cx,cy,radius*(.7+.25*energy));
    light.addColorStop(0,'hsla('+hue+',100%,88%,'+(.48+energy*.48)+')');
    light.addColorStop(1,'hsla('+hue+',100%,70%,0)');
    ctx.fillStyle=light;ctx.fillRect(-radius,-radius,radius*2,radius*2);
    ctx.restore();
    disk(0,Math.PI);
    for(let i=0;i<22;i++){
      const a=i*2.399+time*(i%2?.08:-.1), r=62+(i*11%42);
      const x=r*Math.cos(a),y=r*.49*Math.sin(a);
      ctx.fillStyle=i%4===0?'#ffcf97':'#c4a2df';ctx.globalAlpha=.45+.4*Math.sin(a+i)**2;
      ctx.fillRect(x,y,i%4===0?2:1,1);
    }
    ctx.globalAlpha=1;
    bars.forEach((bar,i)=>{bar.style.transform='scaleY('+(.25+(energy*.6+.17)*Math.sin(time*5+i*.9)**2)+')';});
  }
  function resume(){if(!frame && !document.hidden)frame=requestAnimationFrame(draw);}
  function stop(){cancelAnimationFrame(frame);frame=0;previous=0;}
  function visibility(){if(document.hidden)stop();else resume();}
  document.addEventListener?.('visibilitychange',visibility);
  resume();
  return {resume,stop,destroy(){stop();document.removeEventListener?.('visibilitychange',visibility);}};
};
