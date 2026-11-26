import * as THREE from 'three';
import {LineSegments2} from 'three/addons/lines/LineSegments2.js';
import {LineSegmentsGeometry} from 'three/addons/lines/LineSegmentsGeometry.js';
import {LineMaterial} from 'three/addons/lines/LineMaterial.js';
import {boundarySegments} from './boundaries.js';
import {projectedPixels} from './map-lod.js';
import {ROAD_LAYERS,ROAD_FILES,ROAD_FADE,ROAD_CHUNK_DEG,validateRoads,roadLevel,roadChunks} from './roads.js';

// OpenStreetMap roads and railways, drawn like the borders: screen-width lines with a dark halo, unlit, so they read on
// the night side too. Three levels of detail, each loaded the first time the view needs it.
// Hues the trajectory, Sun lines and borders do not use: pink motorways and trunk roads (the OSM convention), sand and
// grey for primary and secondary roads, railways as a cased line (dark core, light edge).
const STYLES={rail:{color:'#11151a',width:.8,opacity:.95,halo:'#cfd6dc',haloWidth:2.6,haloOpacity:.6},secondary:{color:'#a7a29a',width:.6,opacity:.6},primary:{color:'#e9dcc9',width:.9,opacity:.78},trunk:{color:'#f8bbd0',width:1.2,opacity:.9},motorway:{color:'#f48fb1',width:1.6,opacity:.95}};
const RADIUS=1.0004;   // under the borders (1.0005), over the map tiles

// LineMaterial with the vertex colour used as an alpha factor (the edge fade) instead of a tint. Its own program cache
// key keeps the patched shader away from other line materials that use vertex colours.
function fadingLineMaterial(options){
  const material=new LineMaterial({...options,vertexColors:true});
  material.onBeforeCompile=(shader)=>{
    shader.fragmentShader=shader.fragmentShader.replace('#include <color_fragment>','').replace('gl_FragColor = vec4( diffuseColor.rgb, alpha );','gl_FragColor = vec4( diffuseColor.rgb, alpha * vColor.r );');
    if(!shader.fragmentShader.includes('alpha * vColor.r'))console.warn('road-layer: LineMaterial shader changed; edge fade not applied');
  };
  material.customProgramCacheKey=()=>'road-fade';
  return material;
}

export function createRoadLayer({scene,camera}){
  const group=new THREE.Group();scene.add(group);
  const dataCache=new Map(),failed=new Map(),direction=new THREE.Vector3();
  let current=null,wanted='coarse',pending=null,shown=false,width=1,height=1;
  const stats={level:null,wanted,loading:false,failures:0,segments:0,source:null};
  function replace(data,id){
    const next=new THREE.Group();let segments=0;
    try{
      for(const key of ROAD_LAYERS){
        const style=STYLES[key],positions=boundarySegments(data.layers[key],.35,RADIUS);segments+=positions.length/6;
        if(!positions.length)continue;
        const [boxKey,fadeWidth]=ROAD_FADE[key],box=data.source?.[boxKey]??null;
        const geometries=roadChunks(positions,box,fadeWidth,ROAD_CHUNK_DEG[id]).map((chunk)=>new LineSegmentsGeometry().setPositions(chunk.positions).setColors(chunk.colors));
        for(const halo of [true,false]){
          const material=fadingLineMaterial({color:halo?style.halo??'#05080c':style.color,linewidth:halo?style.haloWidth??style.width+1.2:style.width,opacity:halo?style.haloOpacity??.42:style.opacity,transparent:true,depthTest:true,depthWrite:false});
          material.resolution.set(width,height);
          for(const geometry of geometries){
            const mesh=new LineSegments2(geometry,material);
            geometry.computeBoundingSphere();
            const {center,radius}=geometry.boundingSphere,length=center.length();
            mesh.userData.center=center.clone().normalize();
            mesh.userData.reach=Math.acos(Math.max(-1,Math.min(1,(1+length*length-radius*radius)/(2*length))));
            next.add(mesh);
          }
        }
      }
    }catch(error){dispose(next);throw error;}
    if(current){group.remove(current);dispose(current);}
    current=next;group.add(next);stats.level=id;stats.segments=segments;stats.source=data.source;
  }
  function dispose(g){const geometries=new Set(),materials=new Set();g.traverse((o)=>{if(o.geometry)geometries.add(o.geometry);if(o.material)materials.add(o.material);});for(const x of [...geometries,...materials])x.dispose();}
  async function load(){
    if(pending||!shown||stats.level===wanted)return;
    const id=wanted;if((failed.get(id)||0)>Date.now())return;
    pending=id;stats.loading=true;
    try{
      let data=dataCache.get(id);
      if(!data){const response=await fetch(`./data/${ROAD_FILES[id]}`);if(!response.ok)throw new Error('Road data unavailable');data=validateRoads(await response.json());dataCache.set(id,data);}
      if(shown&&wanted===id)replace(data,id);
      for(const key of dataCache.keys())if(key!=='coarse'&&key!==wanted)dataCache.delete(key);   // keep at most two parsed levels
    }catch{stats.failures++;failed.set(id,Date.now()+30000);}
    finally{pending=null;stats.loading=false;if(wanted!==id)load();}
  }
  return {group,stats:()=>({...stats}),update(now,w,h,pixelRatio,visible){
    shown=visible;group.visible=visible&&!!current;
    if(w!==width||h!==height){width=w;height=h;group.traverse((o)=>o.material?.resolution?.set(w,h));}
    if(!visible)return;
    // As for the borders: the view cone runs through the Earth, so chunks past the horizon are dropped here.
    if(current){
      const distance=camera.position.length(),horizon=Math.acos(1/distance)+.01;
      direction.copy(camera.position).normalize();
      for(const mesh of current.children)mesh.visible=direction.dot(mesh.userData.center)>=Math.cos(Math.min(Math.PI,horizon+mesh.userData.reach));
    }
    wanted=roadLevel(projectedPixels(camera.position.length(),camera.fov,h,pixelRatio),wanted);
    stats.wanted=wanted;load();
  },dispose(){if(current)dispose(current);dataCache.clear();scene.remove(group);}};
}
