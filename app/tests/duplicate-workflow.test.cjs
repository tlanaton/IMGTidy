// Headless test of renderer workflow (no Electron/Windows shell required).
const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../renderer/app.js'),'utf8');
const code=source.slice(source.indexOf('// Duplicate review:'),source.indexOf('async function refreshDuplicateExclusions()'));
const elements=new Map();const $=id=>{if(!elements.has(id)){const classes=new Set();elements.set(id,{checked:false,value:'exact',textContent:'',classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x)}});}return elements.get(id);};
const groups=[[{id:1,recommended:true,duplicate_group:1},{id:2,recommended:false,duplicate_group:1},{id:3,recommended:false,duplicate_group:1}],[{id:4,recommended:true,duplicate_group:4},{id:5,recommended:false,duplicate_group:4}]];
let calls=[];let pending=[];const S={imageFolderIds:[7],imageFolders:[{id:7,name:'A'},{id:8,name:'B'}],imageSearchSpec:{query:'cat'},imageResultsAll:[{id:1},{id:2},{id:3},{id:4},{id:5}],imageSearchSeq:0,imageSelected:new Set()};
const context=vm.createContext({$,S,Set,imageDeletionBusy:false,show:()=>{},renderImageResults:()=>{},updateImageSelection:()=>{},fmtNum:x=>x,imageFolderLabel:x=>x.name||'Unknown',fetchImageSearch:async()=>({items:[{id:1},{id:2},{id:3},{id:4},{id:5}],banner:'Search'}),toast:()=>{},fail:e=>{throw e},imageApi:(path,body)=>{calls.push({path,body});if(path.endsWith('/duplicates'))return new Promise(resolve=>pending.push(resolve));return Promise.resolve({ok:true});},refreshDuplicateExclusions:async()=>{},loadImagePage:async()=>{}});
vm.runInContext(code,context);
(async()=>{
 $('imgDupMode').checked=true;$('imgDupMode').onchange();
 assert.equal(JSON.stringify(calls[0].body.folder_ids),'[7]');assert.equal(JSON.stringify(calls[0].body.ids),'[1,2,3,4,5]');assert.equal($('imgDupSelect').disabled,true);
 S.imageFolderIds=[8];const newer=$('imgDupKind').onchange();await new Promise(resolve=>setImmediate(resolve));assert.equal(JSON.stringify(calls[1].body.folder_ids),'[8]');
 pending[0]({groups:[],scanned:0});await Promise.resolve();assert.equal($('imgDupSelect').disabled,true);
 pending[1]({groups,scanned:5});await newer;
 $('imgDupSelect').onclick();assert.deepEqual([...S.imageSelected],[2,3,5]);
 const exclude=vm.runInContext('excludeDuplicateImage(2)',context);await new Promise(resolve=>setImmediate(resolve));
 assert.equal(calls[2].body.anchor_id,2);assert.equal(JSON.stringify(calls[2].body.peer_ids),'[1,3]');
 pending[2]({groups:[[groups[0][0],groups[0][2]],groups[1]],scanned:5});await exclude;
 assert.equal(S.imageSelected.size,0);assert.equal($('imgDupSelect').disabled,false);
 console.log('Duplicate workflow: automatic scope, stale response protection, all-page selection, anchored exclusion passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
