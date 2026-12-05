import z from '@deepseek-ai/schemastery'
import {defineTool} from '@deepseek-ai/dsh-tools'
import {specs,invoke} from './tools.mjs'
export const name='dsh-singing-studio', inject=['tools']
export const Config=z.object({enabled:z.boolean().default(false),configPath:z.string().default('')})
export function apply(ctx,cfg){
 if(!cfg.enabled)return
 for(const [op,description,parameters] of specs)ctx.tools.register(defineTool({name:'singing_'+op,description,parameters,output:{schema:{type:'json'},render:(_,value)=>[{type:'text',text:JSON.stringify(value)}]},isConcurrencySafe:()=>op==='status'||op==='catalog',execute:args=>invoke(cfg.configPath,op,args)}))
}
