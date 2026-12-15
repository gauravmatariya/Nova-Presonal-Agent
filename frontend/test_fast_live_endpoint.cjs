const test=require('node:test');const assert=require('node:assert/strict');const fs=require('fs');const vm=require('vm');
const source=fs.readFileSync(__dirname+'/public/wake_background.html','utf8');
const fn=source.match(/function isFastLiveControl\(text\) \{[\s\S]*?\n  \}/)[0];
const context={};vm.runInNewContext(fn,context);
test('only standalone short controls get fast Live endpoint',()=>{
for(const s of ['scroll','scroll down','Nova scroll','aur karo','pause','resume'])assert.equal(context.isFastLiveControl(s),true,s);
for(const s of ['scroll down and delete this','website banao','pause nahi karo','search sad songs',''])assert.equal(context.isFastLiveControl(s),false,s);
});
