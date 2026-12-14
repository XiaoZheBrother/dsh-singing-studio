import {createInterface} from 'node:readline'
import {readFileSync} from 'node:fs'
const {version}=JSON.parse(readFileSync(new URL('./package.json',import.meta.url),'utf8'))
import {specs,invoke} from './tools.mjs'
const tools=specs.map(([op,description,params])=>({name:'singing_'+op,description,inputSchema:{type:'object',properties:Object.fromEntries(Object.entries(params).map(([k,v])=>[k,{type:v.type}])),required:Object.keys(params),additionalProperties:false}}))
for await(const line of createInterface({input:process.stdin})){
 let r;try{r=JSON.parse(line);if(r.id==null)continue;let result
 if(r.method==='initialize')result={protocolVersion:'2024-11-05',capabilities:{tools:{}},serverInfo:{name:'dsh-singing-studio',version}}
 else if(r.method==='tools/list')result={tools}
 else if(r.method==='ping')result={}
 else if(r.method==='tools/call'&&tools.some(t=>t.name===r.params.name)){
 try{const value=await invoke(process.argv[2],r.params.name.slice(8),r.params.arguments||{});result={content:[{type:'text',text:JSON.stringify(value)}]}}catch(e){result={isError:true,content:[{type:'text',text:e.message}]}}
 }else throw Error('Unsupported method')
 console.log(JSON.stringify({jsonrpc:'2.0',id:r.id,result}))
 }catch(e){console.log(JSON.stringify({jsonrpc:'2.0',id:r?.id??null,error:{code:-32602,message:e.message}}))}
}
