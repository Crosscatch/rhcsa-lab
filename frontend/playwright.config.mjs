import {defineConfig} from '@playwright/test'
import {mkdtempSync,mkdirSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {randomBytes} from 'node:crypto'
if(!process.env.RHCSA_BROWSER_FIXTURE){
 const dir=mkdtempSync(join(tmpdir(),'rhcsa-browser-'))
 const token=randomBytes(32).toString('hex')
 mkdirSync(join(dir,'private'),{mode:0o700})
 writeFileSync(join(dir,'private','session-token'),token,{mode:0o600})
 process.env.RHCSA_BROWSER_FIXTURE=dir
 process.env.RHCSA_BROWSER_TOKEN=token
}
export default defineConfig({
 testDir:'tests',workers:1,use:{baseURL:'http://127.0.0.1:8000'},
 webServer:{command:'../.venv/bin/python ../tests/browser_server.py',
   url:'http://127.0.0.1:8000',reuseExistingServer:false,
   env:{RHCSA_STATE_DIR:process.env.RHCSA_BROWSER_FIXTURE}},
 globalTeardown:'./tests/teardown.mjs'
})
