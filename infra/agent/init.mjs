import fs from 'node:fs';
for (const path of ['/state','/state/config','/state/workspace']) {
  fs.mkdirSync(path,{recursive:true});fs.chownSync(path,1000,1000);fs.chmodSync(path,0o700);
}
for (const [source,target] of [['/bootstrap/openclaw.json','/state/config/openclaw.json'],['/bootstrap/AGENTS.md','/state/workspace/AGENTS.md']]) {
  fs.copyFileSync(source,target);fs.chownSync(target,1000,1000);fs.chmodSync(target,0o600);
}
