import {createRequire} from 'node:module'
import {resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {specs, invoke} from './tools.mjs'

// DSH owns the tool service. A clean profile can live outside its node_modules tree.
const host = createRequire(resolve(process.argv[1] || 'index.js'))
const {default: z} = await import(pathToFileURL(host.resolve('@deepseek-ai/schemastery')).href)
const {defineTool} = await import(pathToFileURL(host.resolve('@deepseek-ai/dsh-tools')).href)

export const name = 'dsh-singing-studio'
export const inject = ['tools']
export const Config = z.object({enabled: z.boolean().default(false), configPath: z.string().default('')})

export function apply(ctx, cfg) {
  if (!cfg.enabled) return
  for (const [op, description, parameters] of specs) {
    ctx.tools.register(defineTool({
      name: 'singing_' + op, description, parameters,
      output: {
        schema: {type: 'json'},
        render: (_, value) => [{type: 'text', text: JSON.stringify(value)}]
      },
      isConcurrencySafe: () => op === 'status' || op === 'catalog',
      execute: args => invoke(cfg.configPath, op, args)
    }))
  }
}
