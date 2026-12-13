import {test} from 'node:test'
import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {mkdtempSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {apply} from './index.js'
import {invoke} from './tools.mjs'

test('local vocal repairs are identical via the registered DSH and stdio MCP tools',async t=>{
 const folder=mkdtempSync(join(tmpdir(),'sing-'))
 t.after(()=>rmSync(folder,{recursive:true,force:true}))
 const configPath=join(folder,'studio.json'),python=process.env.TEST_PYTHON||'python'
 const fixture=spawnSync(python,['-c',[
  'from pathlib import Path','import numpy as np, soundfile as sf,sys','p=Path(sys.argv[1])',
  'for name,f in [("original",200),("take",350)]:',
  ' x=np.zeros(48000);x[17000:29000]=.12*np.sin(np.arange(12000)*f*2*np.pi/16000); sf.write(p/(name+".wav"),x,16000)'
 ].join('\n'),folder])
 assert.equal(fixture.status,0,fixture.stderr.toString())
 const config={python,storage:folder,repairTakes:{demo:{originalDry:join(folder,'original.wav'),candidateDry:join(folder,'take.wav'),offsetSeconds:0}},
  repairSheets:{recap:{patches:[{take:'demo',start:1,end:2}]}}}
 writeFileSync(configPath,JSON.stringify(config))
 const list=[]
 apply({tools:{register:t=>list.push(t)}},{enabled:true,configPath})
 const args={sheet:'recap'},name='singing_repair_sheet'
 const dsh=await list.find(t=>t.name===name).execute(args)
 assert.equal(dsh.state,'rendered')
 assert.ok(dsh.outputs.dry)
 const out=spawnSync(process.execPath,[fileURLToPath(new URL('mcp.mjs',import.meta.url)),configPath],
  {input:[{id:1,method:'tools/list'},{id:2,method:'tools/call',params:{name,arguments:args}}].map(x=>JSON.stringify(x)).join('\n')+'\n',encoding:'utf8'})
 const [catalog,mcp]=out.stdout.trim().split('\n').map(x=>JSON.parse(x).result)
 assert.deepEqual(catalog.tools.map(t=>t.name),list.map(t=>t.name))
 assert.deepEqual(JSON.parse(mcp.content[0].text),dsh)
 assert.throws(()=>invoke(configPath,'publish',{}))
 await assert.rejects(invoke(configPath,'repair_sheet',{sheet:'../bad'}))
})

test('Terra session start and resume see exactly the implemented tools', async()=>{
 const {specs}=await import('./tools.mjs')
 const python=process.env.TEST_PYTHON||'python'
 const py=spawnSync(python,['-c',[
   'from terra import with_singing','import json',
   'class Base:',
   ' def rpc(self,m,p): return p',
   'terra=with_singing(Base,"studio.example.json")()',
   'print(json.dumps([terra.rpc(m,{"config":{"mcp_servers":{"unrelated":{}}}})["config"]["mcp_servers"] for m in ("thread/start","thread/resume","turn/start")]))'
 ].join('\n')],{encoding:'utf8'})
 assert.equal(py.status,0,py.stderr)
 const [start,resume,turn]=JSON.parse(py.stdout)
 assert.deepEqual(turn,{unrelated:{}})
 assert.deepEqual(resume,start)
 assert.deepEqual(start.unrelated,{})
 assert.deepEqual(start.dafeiyu_singing.enabled_tools.sort(),specs.map(([k])=>'singing_'+k).sort())
 assert.deepEqual(Object.keys(start.dafeiyu_singing.tools).sort(),start.dafeiyu_singing.enabled_tools)
})
