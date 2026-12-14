const fs=require('fs'),assert=require('assert')
const src=fs.readFileSync('preview.html','utf8').split('<script type="module">')[1].split('</script>')[0]
global.window={}
require(process.argv[2])
const drawn=[],angles=[],ctx=new Proxy({drawImage:i=>drawn.push(i.src),rotate:a=>angles.push(a)},{get:(o,k)=>o[k]||(()=>{})})
const els={stage:{getContext:()=>ctx},direction:{value:270},mouth:{value:'U'},action:{value:'point'},zoom:{value:100},debug:{checked:true}}
global.document={getElementById:k=>els[k]??={},createElement:()=>({append(){}})}
for(const e of [els.mouth,els.action])e.add=()=>{}
els.list={prepend(){}}
global.Image=class{decode(){}}
global.Option=class{}
global.requestAnimationFrame=f=>global.frame=f
;(async()=>{
await Function('return (async()=>{'+src+'})()')()
frame(100)
assert(drawn.includes('point.png')&&drawn.includes('U.png')&&!drawn.includes('arm_R.png')&&!drawn.includes('neutral.png'))
assert(angles.includes(Math.PI*1.5))
assert.equal(drawn.length,16)
console.log("OK")
})()
