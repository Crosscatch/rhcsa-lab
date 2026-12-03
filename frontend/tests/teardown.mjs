import {rmSync} from 'node:fs'
import {dirname,basename} from 'node:path'
import {tmpdir} from 'node:os'
export default function teardown(){
 const path=process.env.RHCSA_BROWSER_FIXTURE
 if(dirname(path)===tmpdir()&&basename(path).startsWith('rhcsa-browser-'))rmSync(path,{recursive:true,force:true})
}
