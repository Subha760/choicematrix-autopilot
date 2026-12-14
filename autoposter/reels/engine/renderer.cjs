/* Frame-by-frame cutout animation. Artwork stays fixed; joints and scene elements move. */
const fs=require('fs'),path=require('path'),{spawn}=require('child_process'),{once}=require('events');
const {createCanvas,loadImage,GlobalFonts}=require('@napi-rs/canvas');
const W=1080,H=1920;
const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
const ease=x=>{x=clamp(x);return x*x*(3-2*x);};

async function atlas(filename){
 const img=await loadImage(filename),canvas=createCanvas(img.width,img.height),c=canvas.getContext('2d');c.drawImage(img,0,0);
 const pixels=c.getImageData(0,0,img.width,img.height).data,parts=[];
 for(let n=0;n<9;n++){
  const x0=Math.round((n%3)*img.width/3),x1=Math.round((n%3+1)*img.width/3),y0=Math.round(Math.floor(n/3)*img.height/3),y1=Math.round((Math.floor(n/3)+1)*img.height/3);
  let left=x1,right=x0,top=y1,bottom=y0;
  for(let y=y0;y<y1;y++)for(let x=x0;x<x1;x++)if(pixels[(y*img.width+x)*4+3]>=40){left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);}
  if(right<=left||bottom<=top)throw Error(`Empty rig part ${n} in ${path.basename(filename)}`);
  parts.push({x:left,y:top,w:right-left+1,h:bottom-top+1});
 }
 return {img,parts};
}
function part(c,a,n,x,y,w,h){const p=a.parts[n];c.drawImage(a.img,p.x,p.y,p.w,p.h,x,y,w,h);}

function pose(name,t,p){
 const v={lu:.09,lf:-.08,ru:-.09,rf:.08,head:Math.sin(t*1.7)*.012};
 const pulse=Math.sin(p*Math.PI)*.08;
 if(name==='heart'||name==='grief'){v.ru=-.25;v.rf=2.2+pulse;v.head=name==='grief'?.055:-.025;}
 if(name==='explain'||name==='joy'){v.ru=-.35-pulse;v.rf=-1.1+Math.sin(t*1.8)*.035;v.head=-.025;}
 if(name==='counsel'){v.lu=.4+pulse;v.lf=.95;v.head=.018;}
 if(name==='staff_raise'){v.ru=-2.35-ease(p)*.15;v.rf=-.12;v.head=.05;}
 if(name==='staff_lower'){const u=ease(p);v.ru=-2.35*(1-u)-.08*u;v.rf=-.12;v.head=.035;}
 if(name==='surprise'){v.lu=.5;v.lf=1.1;v.ru=-.5;v.rf=-1.1;v.head=-.035;}
 if(name==='namaste'){v.lu=.1;v.lf=-2.1;v.ru=-.1;v.rf=2.1;v.head=.04;}
 if(name==='rest'||name==='revive'){v.lu=.02;v.lf=.04;v.ru=-.02;v.rf=-.04;v.head=0;}
 if(name==='bow_draw'){v.lu=1.3;v.lf=-2.8;v.ru=-1.56;v.rf=-.04;v.head=-.04;}
 if(name!=='staff_lower'){
  const blend=ease(p/.28);
  v.lu=.09+(v.lu-.09)*blend;v.lf=-.08+(v.lf+.08)*blend;
  v.ru=-.09+(v.ru+.09)*blend;v.rf=.08+(v.rf-.08)*blend;
 }
 v.lu+=Math.sin(t*1.25)*.012;v.ru+=Math.sin(t*1.25+.4)*.012;
 return v;
}
function arm(c,a,side,p,front,shoulderY=-245,grip=null){
 const left=side==='left',u=left?p.lu:p.ru,f=left?p.lf:p.rf;
 c.save();c.translate(left?-108:106,shoulderY);c.rotate(u);
 if(!front)part(c,a,left?3:5,-43,-16,86,195);
 if(front){c.translate(0,167);c.rotate(f);if(grip){if(!left)c.scale(-1,1);c.drawImage(grip,-37,-12,74,218);}else part(c,a,left?4:6,-37,-12,74,218);}
 c.restore();
}
function handPoint(p,side='right',shoulderY=-245){
 const u=side==='right'?p.ru:p.lu,f=side==='right'?p.rf:p.lf;
 return {x:(side==='right'?106:-108)-Math.sin(u)*167-Math.sin(u+f)*180,
         y:shoulderY+Math.cos(u)*167+Math.cos(u+f)*180,angle:u+f};
}
function held(c,textures,id,point){
 const spec=textures[id];if(!spec){if(id&&id!=='empty')throw Error('Missing generated prop');return;}
 const img=spec.img,height={small:155,tall:480,wide:390}[spec.shape],s=Math.min(height/img.height,(spec.shape==='wide'?410:260)/img.width);
 const w=img.width*s,h=img.height*s,grip=spec.grip==='bottom'?.82:.5;
 c.save();c.translate(point.x,point.y);c.rotate(clamp(point.angle*.15,-.35,.35));c.drawImage(img,-w*.5,-h*grip,w,h);c.restore();
}
function character(c,a,options,t,phase,textures,tails,grips){
 let {x,y,scale=1,action='neutral',flip=false,garland=false}=options;
 if(options.moveX)x+=ease(phase)*options.moveX;
 const p=pose(action,t,phase);
 const back={lu:1.9,lf:.3,ru:-1.9,rf:-.3},extra=options.archetype==='deity-4';
 const gripFor=slot=>options.held?.[slot]&&options.held[slot]!=='empty'?grips[options.rig]:null;
 const rising=action==='revive'?ease(phase):0,lying=action==='rest'?1:action==='revive'?1-rising:0;
 c.save();c.translate(x,y+lying*230+(lying?0:Math.sin(t*1.75)*2.5));c.rotate(lying*Math.PI/2);c.scale(flip?-scale:scale,scale);
 c.fillStyle='rgba(8,12,28,.24)';c.beginPath();c.ellipse(0,505,145,20,0,0,Math.PI*2);c.fill();
 if(options.archetype==='vanara-2'){
  const tail=tails[options.rig];if(!tail)throw Error('Vanara tail missing');const img=tail.img;
  const s=Math.min(450/img.width,650/img.height);c.save();c.translate(90,30);c.rotate(Math.sin(t*.8)*.02);c.drawImage(img,0,-img.height*s,img.width*s,img.height*s);
  if(options.effect==='tail-fire')for(let i=0;i<tail.points.length;i++){const pt=tail.points[i],x=pt[0]*s,y=(pt[1]-img.height)*s,heat=20+12*Math.sin(t*8+i);c.fillStyle=i%2?'rgba(255,203,68,.8)':'rgba(244,98,33,.72)';c.beginPath();c.moveTo(x-8,y);c.quadraticCurveTo(x-14,y-heat*.6,x+Math.sin(t*5+i)*9,y-heat);c.quadraticCurveTo(x+13,y-heat*.5,x+8,y);c.fill();}
  c.restore();
 }
 if(extra){
  for(const side of ['left','right'])arm(c,a,side,back,false,-225);
  for(const [slot,id] of Object.entries(options.held||{}))if(slot.startsWith('back-'))held(c,textures,id,handPoint(back,slot.endsWith('left')?'right':'left',-225));
  for(const side of ['left','right'])arm(c,a,side,back,true,-225,gripFor(side==='left'?'back-right':'back-left'));
 }
 if(options.halo||options.effect==='gold-glow'){
  const g=c.createRadialGradient(0,-390,30,0,-390,205);g.addColorStop(0,'rgba(255,218,119,.32)');g.addColorStop(1,'rgba(255,218,119,0)');c.fillStyle=g;c.fillRect(-210,-600,420,420);
  c.strokeStyle='rgba(255,223,143,.78)';c.lineWidth=3;c.beginPath();c.arc(0,-395,110,0,Math.PI*2);c.stroke();
 }
 part(c,a,2,-143,-25,286,535);
 arm(c,a,'left',p,false);arm(c,a,'right',p,false);
 c.save();c.scale(1,1+Math.sin(t*1.75)*.002);part(c,a,1,-140,-284,280,310);c.restore();
 let head=action==='grief'||action==='staff_raise'?7:0;
 if((t+(x%13)*.1)%4.8<.13)head=8;
 if(action==='rest'||(action==='revive'&&phase<.3))head=8;
 c.save();c.translate(1,-270);c.rotate(p.head);part(c,a,head,-105,-250,210,270);c.restore();
 for(const [slot,id] of Object.entries(options.held||{}))if(!slot.startsWith('back-'))held(c,textures,id,handPoint(p,slot==='left'?'right':'left'));
 arm(c,a,'left',p,true,-245,gripFor('right'));arm(c,a,'right',p,true,-245,gripFor('left'));
 if(garland){for(let i=0;i<15;i++){const xx=-90+i*180/14,yy=-220+95*Math.sin(i/14*Math.PI);c.fillStyle=i%3?'#f6e8c3':'#d98c71';c.beginPath();c.arc(xx,yy,8,0,Math.PI*2);c.fill();}}
 if((action==='staff_raise'||action==='staff_lower')&&!Object.values(options.held||{}).some(id=>id&&id!=='empty')){
  const h=handPoint(p);c.save();c.translate(h.x,h.y);c.rotate(action==='staff_raise'?-1.05*ease(phase/.28):-1.05*(1-ease(phase)));
  c.strokeStyle='#60452d';c.lineWidth=12;c.lineCap='round';c.beginPath();c.moveTo(0,-165);c.lineTo(0,405);c.stroke();
  c.strokeStyle='#c69d64';c.lineWidth=6;c.beginPath();c.moveTo(-2,-165);c.lineTo(-2,405);c.stroke();c.restore();
 }
 c.restore();
}

function cover(c,img,w=W,h=H){const s=Math.max(w/img.width,h/img.height);c.drawImage(img,(w-img.width*s)/2,(h-img.height*s)/2,img.width*s,img.height*s);}
function snake(c,x,y,t,scale=1){
 c.save();c.translate(x,y);c.scale(scale,scale);
 c.fillStyle='rgba(10,10,20,.24)';c.beginPath();c.ellipse(0,35,120,18,0,0,Math.PI*2);c.fill();
 c.beginPath();c.moveTo(-120,20);c.bezierCurveTo(-30,-35,100,90,105,25);c.bezierCurveTo(100,-35,-50,0,-30,20);c.bezierCurveTo(-10,40,12,-30,25,-48+Math.sin(t*1.3)*5);
 c.strokeStyle='#543a2e';c.lineWidth=27;c.lineCap='round';c.stroke();c.strokeStyle='#aa8057';c.lineWidth=19;c.stroke();
 c.fillStyle='#b99264';c.beginPath();c.ellipse(30,-48+Math.sin(t*1.3)*5,17,11,-.3,0,Math.PI*2);c.fill();c.fillStyle='#282527';c.beginPath();c.arc(36,-52+Math.sin(t*1.3)*5,2.6,0,Math.PI*2);c.fill();c.restore();
}
function motes(c,t,warm=true){
 c.save();for(let i=0;i<58;i++){const x=(i*233.17+Math.sin(t*.25+i)*14)%W,y=((i*151.7-t*(5+i%5))%H+H)%H,r=.7+i%3*.5;
  c.globalAlpha=(.18+.25*Math.sin(t*.8+i)**2)*(i%3?.6:1);c.fillStyle=warm?'#f6d890':'#e9d9ff';c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fill();}
 c.restore();
}
function foreground(c,t){
 c.save();for(const side of [0,1]){c.save();c.translate(side?W:0,H-210);c.scale(side?-1:1,1);c.rotate(Math.sin(t*.45+side)*.018);c.fillStyle='rgba(14,37,40,.42)';
  for(let i=0;i<6;i++){c.save();c.translate(i*32,150-i*24);c.rotate(-.5-i*.08);c.beginPath();c.ellipse(0,0,78,22,0,0,Math.PI*2);c.fill();c.restore();}c.restore();}c.restore();
}
function title(c,phrases,phase){
 const half=phase<.5?0:1,local=(phase% .5)*2;
 if(local>.88)return;
 const text=phrases[half].toUpperCase(),words=text.split(' '),last=words.pop(),first=words.join(' ');
 c.save();c.globalAlpha=ease(local/.1)*ease((.88-local)/.1);c.textAlign='center';c.textBaseline='middle';
 const font='Poppins';let size=55;c.font=`700 ${size}px ${font}`;
 while(Math.max(c.measureText(first).width,c.measureText(last).width)>880&&size>32){size--;c.font=`700 ${size}px ${font}`;}
 c.lineJoin='round';c.lineWidth=7;c.strokeStyle='rgba(14,12,26,.88)';
 const y=220;c.textAlign='center';c.strokeText(first,W/2,y);c.fillStyle='#fffaf0';c.fillText(first,W/2,y);
 c.font=`700 ${Math.round(size*1.18)}px ${font}`;c.strokeText(last,W/2,y+size*1.25);c.fillStyle='#f3c857';c.fillText(last,W/2,y+size*1.25);
 const lastWidth=c.measureText(last).width;
 c.strokeStyle='#f3c857';c.lineWidth=3;c.beginPath();c.moveTo((W-lastWidth)/2,y+size*2);c.lineTo((W+lastWidth)/2,y+size*2);c.stroke();c.restore();
}

async function run(){
 const configPath=path.resolve(process.argv[2]),config=JSON.parse(fs.readFileSync(configPath,'utf8')),root=path.dirname(configPath);
 const resolve=name=>{const target=path.resolve(root,name);if(!target.startsWith(root+path.sep))throw Error('Asset escaped the review directory');return target;};
 if(config.font)GlobalFonts.registerFromPath(resolve(config.font),'Poppins');
 const previewIndex=process.argv.indexOf('--preview');
 const previewTime=previewIndex>=0?Number(process.argv[previewIndex+1]):null;
 const required=previewIndex>=0?new Set((config.beats.find(b=>previewTime>=b.start&&previewTime<b.end)?.actors||[]).map(a=>a.rig)):null;
 const rigs={};for(const [key,file] of Object.entries(config.atlases))if(!required||required.has(key))rigs[key]=await atlas(resolve(file));
 const plates={};for(const [key,file] of Object.entries(config.plates))plates[key]=await loadImage(resolve(file));
 const textures={};for(const [key,spec] of Object.entries(config.props||{}))textures[key]={...spec,img:await loadImage(resolve(spec.file))};
 const grips={};for(const [key,file] of Object.entries(config.grips||{}))grips[key]=await loadImage(resolve(file));
 const tails={};for(const [key,file] of Object.entries(config.tails||{})){
  const img=await loadImage(resolve(file)),mask=createCanvas(img.width,img.height),mc=mask.getContext('2d');mc.drawImage(img,0,0);const pixels=mc.getImageData(0,0,img.width,img.height).data,points=[];
  for(let y=20;y<img.height*.82;y+=Math.max(15,Math.floor(img.height/13))){let candidates=[];for(let x=0;x<img.width;x+=4)if(pixels[(y*img.width+x)*4+3]>180)candidates.push(x);if(candidates.length)points.push([candidates[Math.floor(candidates.length*.7)],y]);}
  tails[key]={img,points};
 }
 const canvas=createCanvas(config.width||720,config.height||1280),c=canvas.getContext('2d');
 const sx=canvas.width/W,sy=canvas.height/H;
 function draw(time){
  c.resetTransform();c.clearRect(0,0,canvas.width,canvas.height);c.scale(sx,sy);
  const beatIndex=config.beats.findIndex(b=>time>=b.start&&time<b.end),index=beatIndex<0?config.beats.length-1:beatIndex,b=config.beats[index];
  const phase=clamp((time-b.start)/(b.end-b.start)),cut=Math.min(2,Math.floor(phase*3));
  const local=(phase*3)%1,cam=b.cameras?.[cut]||[{z:1,x:540,y:1010},{z:1.27,x:510,y:960},{z:1.58,x:390,y:900}][cut];
  c.save();const zoom=cam.z*(1+.008*ease(local));
  const focusX=clamp(cam.x,W/(2*zoom),W-W/(2*zoom)),focusY=clamp(cam.y,H*.52/zoom,H-H*.48/zoom);
  c.translate(W/2,H*.52);c.scale(zoom,zoom);c.translate(-focusX,-focusY);
  const plate=plates[b.plate];
  if(plate)cover(c,plate);else{c.fillStyle='#202138';c.fillRect(0,0,W,H);}
  if(!b.baked){
   if(b.snake)snake(c,b.snake.x,b.snake.y,time,b.snake.scale||1);
   for(const actor of b.actors||[]){if(!rigs[actor.rig])throw Error('Character rig missing');character(c,rigs[actor.rig],actor,time,phase,textures,tails,grips);}
  }
  if(b.lamp){const g=c.createRadialGradient(800,1320,0,800,1320,240);g.addColorStop(0,`rgba(255,178,64,${.08+Math.sin(time*7)*.015})`);g.addColorStop(1,'rgba(255,178,64,0)');c.fillStyle=g;c.fillRect(560,1080,480,480);}
  c.restore();
  motes(c,time,index!==3);if(!b.baked)foreground(c,time);
  const vignette=c.createRadialGradient(W/2,H*.5,W*.3,W/2,H*.5,H*.78);vignette.addColorStop(0,'rgba(12,8,28,0)');vignette.addColorStop(1,'rgba(12,8,28,.38)');c.fillStyle=vignette;c.fillRect(0,0,W,H);
  title(c,b.emphasis||['A Forgotten Story','A Deeper Meaning'],phase);
 }
 if(previewIndex>=0){draw(Number(process.argv[previewIndex+1]));fs.writeFileSync(process.argv[previewIndex+2],canvas.toBuffer('image/png'));console.error('Rendered animation frame');return;}
 const output=process.argv[3],fps=config.fps||24,frames=Math.round(config.duration*fps);
 const encoder=spawn('ffmpeg',['-v','error','-y','-f','rawvideo','-pixel_format','rgba','-video_size',`${canvas.width}x${canvas.height}`,'-framerate',String(fps),'-i','pipe:0','-an','-vf','scale=1080:1920:flags=lanczos','-c:v','libx264','-threads','4','-preset','fast','-b:v','2200k','-maxrate','2600k','-bufsize','5200k','-pix_fmt','yuv420p','-movflags','+faststart',output],{stdio:['pipe','ignore','inherit']});
 for(let i=0;i<frames;i++){
  draw(i/fps);const data=c.getImageData(0,0,canvas.width,canvas.height).data;
  if(!encoder.stdin.write(Buffer.from(data.buffer,data.byteOffset,data.byteLength)))await once(encoder.stdin,'drain');
  if(i%120===0)console.error(JSON.stringify({rendered_seconds:i/fps,total_seconds:config.duration}));
 }
 encoder.stdin.end();const [exitCode]=await once(encoder,'close');if(exitCode!==0)throw Error('Animation encoder failed');
 console.error('Jointed animation complete');
}
run().catch(error=>{console.error(error.message);process.exit(1);});
