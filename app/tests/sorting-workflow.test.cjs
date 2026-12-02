const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../renderer/app.js'),'utf8');
const code=source.slice(source.indexOf('// Sorting uses a stable, explicitly refreshed snapshot.'));
const elements=new Map(),eventHandlers={};
function $(id){if(!elements.has(id)){const classes=new Set(id==='dialog'||id==='imageViewer'||id==='sortingPrefs'?['hidden']:[]);elements.set(id,{value:'',checked:false,options:[],dataset:{},textContent:'',disabled:false,classList:{contains:x=>classes.has(x),add:x=>classes.add(x),remove:x=>classes.delete(x),toggle:(x,on)=>on?classes.add(x):classes.delete(x)},setAttribute(){},click(){this.onclick?.();}});}return elements.get(id);}
$('sortingView').value='pending';$('sortingLimit').value='all';$('imgModelSel').value='openclip';$('sortingFraming').value='prominent';$('sortingClothing').value='ignore';$('sortingFace').value='bonus';$('sortingLearning').checked=true;
const items=Array.from({length:5},(_,i)=>({id:i+1,sha256:String(i+1).repeat(64),sorting_score:i/10,sorting_group:i===0?'Low':i===4?'High':'Mid'}));
const calls=[],decisions=new Map(),removed=new Set();let pendingConfirm=true;
const stats=()=>({keep:[...decisions.values()].filter(x=>x==='keep').length,reject:[...decisions.values()].filter(x=>x==='reject').length});
const S={imageMode:true,imageFolderIds:[7],imageSearchSeq:0,imageSelected:new Set(),imageResultsAll:[],imageOffset:0,state:{default_model:'openclip',models:{openclip:{enabled:true}}}};
const context=vm.createContext({$,S,Set,Map,JSON,Number,Array,Object,Math,localStorage:{getItem:()=>null,setItem(){}},window:{imgtidy:{}},document:{body:{classList:{toggle(){}}},querySelector:()=>({focus(){}}),addEventListener:(k,fn)=>eventHandlers[k]=fn},gridRenderedSorting:false,imageDeletionBusy:false,duplicateBusy:false,show:(id,on=true)=>$(id).classList.toggle('hidden',!on),sleep:async()=>{},fmtNum:x=>x,toast:()=>{},fail:e=>{throw e},renderImageResults:()=>{},updateImageSelection:()=>{},updateDuplicateActions:()=>{},imagePageSize:()=>50,changeImagePage:x=>S.imageOffset=x,viewFullImage:()=>{},refreshImageFolders:async()=>{},refreshImageState:async()=>{},confirmBox:async()=>pendingConfirm,loadBrowsePage:async()=>{},leaveDuplicateMode:async()=>{},imageApi:async(path,body)=>{
 calls.push({path,body});const present=items.filter(x=>!removed.has(x.id));
 if(path.endsWith('/person-batch')){if(!body.cursor)return {done:false,cursor:2,processed:2,failed:0,device:'cpu',total:3};return {done:true,processed:0,failed:0,cursor:2,remaining:0};}
 if(path.endsWith('/rank'))return {items:present.filter(x=>!decisions.has(x.sha256)),stats:stats(),unranked:1};
 if(path.endsWith('/review'))return {items:present.filter(x=>decisions.get(x.sha256)===body.decision),stats:stats()};
 if(path.endsWith('/decide')){const previous={};for(const e of body.entries){previous[e.sha256]=decisions.get(e.sha256)||'pending';if(body.decision==='pending')decisions.delete(e.sha256);else decisions.set(e.sha256,body.decision);}return {previous,stats:stats()};}
 if(path.endsWith('/delete')){assert.equal(body.sorting_rejected,true);for(const id of body.ids){const it=items.find(x=>x.id===id);assert.equal(body.expected_hashes[id],it.sha256);assert.equal(decisions.get(it.sha256),'reject');removed.add(id);}return {moved_to_recycle_bin:body.ids};}
 throw Error(path);
}});
vm.runInContext(code,context);
const run=expression=>vm.runInContext(expression,context), ids=()=>Array.from(S.imageResultsAll,x=>x.id),rankCount=()=>calls.filter(x=>x.path.endsWith('/rank')).length;
(async()=>{
 await run("switchLibraryMode('sorting')");assert.deepEqual(ids(),[1,2,3,4,5]);assert.equal(rankCount(),1);
 const counts=()=>['Low','Mid','High'].map(k=>Number($('sortingCount'+k).textContent));
 assert.deepEqual(counts(),[1,3,1]);
 $('sortingGroupLow').click();assert.deepEqual(ids(),[1]);
 $('sortingGroupMid').click();assert.deepEqual(ids(),[2,3,4]);
 $('sortingGroupHigh').click();assert.deepEqual(ids(),[5]);
 $('sortingGroupHigh').click();assert.deepEqual(ids(),[1,2,3,4,5]);assert.equal(rankCount(),1);
 await run("sortingDecide([1],'reject')");assert.deepEqual(ids(),[2,3,4,5]);assert.equal(rankCount(),1);assert.deepEqual([...S.imageSelected],[2]);assert.deepEqual(counts(),[0,3,1]);
 await run("sortingDecide([2],'keep')");assert.deepEqual(ids(),[3,4,5]);await run('undoSorting()');assert.deepEqual(ids(),[2,3,4,5]);assert.equal(rankCount(),1);assert.deepEqual(counts(),[0,3,1]);
 $('sortingView').value='reject';await run('loadSorting(true)');assert.deepEqual(ids(),[1]);
 S.imageSelected=new Set([1]);pendingConfirm=false;await run('recycleSorting()');assert.deepEqual(ids(),[1]);assert.equal(removed.size,0);
 S.imageSelected=new Set([1]);pendingConfirm=true;await run('recycleSorting()');assert.deepEqual(ids(),[]);assert.equal(removed.size,1);
 $('sortingView').value='pending';await run('loadSorting(true)');assert.deepEqual(ids(),[2,3,4,5]);assert.equal(rankCount(),1);
 await run("sortingDecide([2,4],'reject')");assert.deepEqual(ids(),[3,5]);await run('undoSorting()');assert.deepEqual(ids(),[2,3,4,5]);
 await run("sortingDecide([2],'reject')");$('sortingView').value='reject';await run('loadSorting(true)');assert.deepEqual(ids(),[2]);await run("sortingDecide([2],'pending')");$('sortingView').value='pending';await run('loadSorting(true)');assert.deepEqual(ids(),[2,3,4,5]);assert.equal(rankCount(),1);
 S.imageSelected=new Set([2]);eventHandlers.keydown({key:'j',target:{tagName:'ARTICLE',closest:()=>null},preventDefault(){},stopImmediatePropagation(){}});await new Promise(r=>setImmediate(r));assert.deepEqual(ids(),[3,4,5]);assert.equal(rankCount(),1);
 S.imageSelected=new Set([3]);eventHandlers.keydown({key:'k',target:{tagName:'ARTICLE',closest:()=>null},preventDefault(){},stopImmediatePropagation(){}});await new Promise(r=>setImmediate(r));assert.deepEqual(ids(),[4,5]);assert.equal(rankCount(),1);
 await run('loadSorting()');assert.equal(rankCount(),2);assert.deepEqual(ids(),[4,5]);
 $('sortingResolution').value='1080';await run('loadSorting()');assert.equal(calls.filter(x=>x.path.endsWith('/rank')).at(-1).body.profile.resolution,'1080');assert.ok(!source.includes('runSortingPersonAnalysis')); 
 assert.ok(source.includes('gridRenderedSorting')&&source.includes('grid.insertBefore(node,cursor)'),'review uses a retained-tile reconciliation path');
 const start=performance.now();
 const bands=run('assignSortingGroups(Array.from({length:150000},(_,i)=>({id:i,sorting_score:i/150000,sorting_group:i<1500?"Low":i<30000?"Mid":"High"})))');
 const tallies={Low:0,Mid:0,High:0};for(const item of bands)tallies[item.sorting_group]++;
 assert.deepEqual(tallies,{Low:1500,Mid:28500,High:120000});
 console.log('150,000 synthetic ranked records: band assignment and count check passed in '+(performance.now()-start).toFixed(1)+' ms (not AI ranking or rendering).');
 console.log('Sorting workflow: least-first snapshot, per-item and bulk feedback, undo, J/K, cancelled/confirmed guarded recycle, cached queue switching, and explicit refresh passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
