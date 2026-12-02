const fs = require('fs');
const path = require('path');
const root = process.cwd();
const apply = process.argv.includes('--apply');
const cyr = /[А-Яа-яЁёІіЇїЄєҐґ]/;
const letters = 'абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ';
const latin = ['a','b','v','g','d','e','yo','zh','z','i','y','k','l','m','n','o','p','r','s','t','u','f','kh','ts','ch','sh','shch','','y','','e','yu','ya','i','yi','ye','g'];
function transliterate(s) {
  return s.replace(/[А-Яа-яЁёІіЇїЄєҐґ]+/g, word => {
    const caps = word === word.toUpperCase();
    return [...word].map(ch => {
      let out = latin[letters.indexOf(ch.toLowerCase())];
      if (out === undefined) throw Error(ch);
      return caps ? out.toUpperCase() : ch === ch.toUpperCase() ? out.charAt(0).toUpperCase() + out.slice(1) : out;
    }).join('');
  }).replace(/[\u2013\u2014]/g, '-');
}
function editsFor(s) {
  const edits = new Map();
  const add = (start, end, value) => {
    if (cyr.test(value)) edits.set(start, {start, end, old:value, value:transliterate(value)});
  };
  const tokens = [...s.matchAll(/#[^\r\n]*|"(?:\\.|[^"\\])*"|[{}=]|[^\s{}="#]+/g)].filter(m => !m[0].startsWith('#'));
  const stack = [];
  for (let i=0; i<tokens.length; i++) {
    const t=tokens[i];
    if(t[0]==='{') stack.push(tokens[i-1]?.[0]==='=' ? tokens[i-2]?.[0] : '');
    else if(t[0]==='}') stack.pop();
    else if(t[0]==='name' && stack.at(-1)==='create_equipment_variant' && tokens[i+1]?.[0]==='=') {
      const v=tokens[i+2];
      if(v?.[0].startsWith('"')) add(v.index+1,v.index+v[0].length-1,v[0].slice(1,-1));
    }
  }
  // Also match references inside escaped create_unit strings and historical comments.
  const refs=/\b(?:variant_name|version_name)\s*=\s*(\\*)"([\s\S]*?)(?<!\\)\1"/g;
  for(const m of s.matchAll(refs)) {
    const start=m.index+m[0].indexOf('"')+1;
    add(start,start+m[2].length,m[2]);
  }
  return [...edits.values()].sort((a,b)=>b.start-a.start);
}
const files=['common','history','events'].flatMap(d=>fs.readdirSync(path.join(root,d),{recursive:true}).filter(p=>p.endsWith('.txt')).map(p=>path.join(root,d,p)));
let total=0, changed=0, names=new Set();
for(const p of files) {
  const s=fs.readFileSync(p,'utf8'); const edits=editsFor(s);
  if(!edits.length) continue;
  changed++; total+=edits.length;
  let out=s;
  for(const e of edits) {names.add(e.old); out=out.slice(0,e.start)+e.value+out.slice(e.end);}
  if(editsFor(out).length) throw Error('Remaining Cyrillic: '+p);
  if(apply) fs.writeFileSync(p,out,'utf8');
}
console.log(JSON.stringify({apply,files:changed,replacements:total,uniqueNames:names.size}));
if(!apply && total) process.exitCode=1;
