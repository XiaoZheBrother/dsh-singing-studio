import {spawn} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
const str={type:'string',required:true},num={type:'number',required:true}
export const specs=[
 ['catalog','查看本机已注册的歌曲、音色、混音预设和最近任务。',{}],
 ['preview','选择歌曲、音色、混音预设与原曲起止秒数，生成可听的试唱版本。',{song:str,voice:str,preset:str,start:num,end:num}],
 ['repair','对已登记的同时间轴干声执行局部替换。自动避开持续发声的接缝，找不到可靠边界就返回待试听。',{take:str,start:num,end:num}],
 ['repair_sheet','按本机登记的修音单顺序修订多句，选定混音时保留原伴奏和其他段落。任一接缝不可靠则整单保留原曲。',{sheet:str}],
 ['full','使用已选定的已完成试听任务制作整首。自动沿用音色、导唱、伴奏和混音。',{preview:str}],
 ['status','读取任务进度、失败原因或本机成品路径。',{job:str}],
 ['resume','从最后一个完整分段继续中断或失败的任务。',{job:str}]
]
export function invoke(config,op,args){
 if(!specs.some(([id])=>id===op))throw Error('未知的本地工具')
 const {python}=JSON.parse(readFileSync(config,'utf8').replace(/^\uFEFF/,''))
 return new Promise((resolve,reject)=>{
 const p=spawn(python,[fileURLToPath(new URL('./control.py',import.meta.url)),config,op],{windowsHide:true,env:{...process.env,PYTHONUTF8:'1',HF_HUB_OFFLINE:'1'},stdio:['pipe','pipe','pipe']})
 let out='',err='';p.stdout.setEncoding('utf8').on('data',v=>out+=v);p.stderr.setEncoding('utf8').on('data',v=>err+=v);p.on('error',reject);p.on('close',code=>{try{if(code)throw Error(err.trim());resolve(JSON.parse(out))}catch(e){reject(e)}});p.stdin.on('error',reject);p.stdin.end(JSON.stringify(args))
 })
}
