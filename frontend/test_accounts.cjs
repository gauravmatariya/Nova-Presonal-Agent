'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {mkdtempSync,rmSync,readFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {spawnSync} = require('node:child_process');
const {createAccounts} = require('./desktop/services/accounts.cjs');
const person = {name:'Example',login:'Test@example.org',password:'Example password 1'};
const storage = {
  isEncryptionAvailable:()=>true,
  encryptString:text=>Buffer.from(text).reverse(),
  decryptString:buf=>buf.reverse().toString()
};
function fixture(t){
  const dir = mkdtempSync(join(tmpdir(),'nova-account-'));
  let service;
  function open(safeStorage = storage) {
    service?.close();
    service = createAccounts({dir,safeStorage});
    return service.request;
  }
  t.after(()=>{service?.close();rmSync(dir,{recursive:true,force:true});});
  return {dir,open};
}

test('permissions, identity and signout are isolated, including queued requests',async t=>{
  const {open,dir}=fixture(t);
  const request=open();
  assert.equal(await request('session'),null);
  await assert.rejects(request('admin'),/Sign in/);
  const [alice,session] = await Promise.all([request('signup',{...person,role:'owner'}),request('session')]);
  assert.equal(session.id,alice.id);
  assert.equal(session.role,'user');
  assert.equal(session.permissions,null);
  assert.equal(session.recoveryCode,undefined);
  await assert.rejects(request('login',person),/Sign out/);
  await assert.rejects(request('admin'),/Owner/);
  await assert.rejects(request('suspend',{id:alice.id,suspended:true}),/Owner/);
  const prefs=await request('permissions',{permissions:{microphone:true,files:'true',unknown:true}});
  assert.equal(prefs.permissions.files,false);
  assert.equal(prefs.permissions.microphone,true);
  assert.equal(prefs.permissions.unknown,undefined);
  assert.equal(await request('logout'),null);
  await assert.rejects(request('signup',{...person,login:person.login.toLowerCase()}),/unavailable/);
  const bob = await request('signup',{...person,login:'+1234567890'});
  assert.notEqual(bob.id,alice.id);
  assert.equal(bob.permissions,null);
  const next=open();
  assert.equal(await next('session'),null);
  assert.deepEqual(await next('login',person),prefs);
  const bytes=readFileSync(join(dir,'accounts.sqlite'));
  for(const secret of [person.login,person.password,alice.recoveryCode]) assert.equal(bytes.includes(secret),false);
});

test('encrypted remember, recovery rotation, throttling and tamper rejection',async t=>{
  const {open}=fixture(t);
  await assert.rejects(open({isEncryptionAvailable:()=>false})('signup',{...person,remember:true}),/unavailable/);
  const alice=await open()('signup',{...person,remember:true});
  assert.equal((await open()('session')).id,alice.id);
  assert.equal(await open({...storage,decryptString:()=>'{ }'})('session'),null);
  const request=open();
  const payload={...person,password:'Updated password',recoveryCode:alice.recoveryCode};
  const reset=await request('reset',payload);
  assert.notEqual(reset.recoveryCode,alice.recoveryCode);
  await assert.rejects(request('reset',payload),/invalid/);
  await assert.rejects(request('login',person),/invalid/);
  assert.equal((await request('login',{...payload,remember:true})).id,alice.id);
  await request('logout');
  const fresh = open();
  assert.equal(await fresh('session'),null);
  for (let i=0;i<5;i++) await assert.rejects(fresh('login',person),/invalid/);
  await assert.rejects(fresh('login',payload),/attempts/);
});

test('single owner, private dashboard, suspension and reactivation',async t=>{
  const {open,dir}=fixture(t);
  const owner={dir,name:'Owner',login:'1234567890',password:'Test#888'};
  function provision(payload){
    return spawnSync(process.execPath,[join(__dirname,'provision-owner.cjs')],{input:JSON.stringify(payload),encoding:'utf8'});
  }
  const first=provision(owner);
  assert.equal(first.status,0,first.stderr);
  assert.equal(provision({...owner,login:'5432123456'}).status,1);
  const request=open();
  const alice=await request('signup',person);
  await request('logout');
  const admin=await request('login',owner);
  assert.equal(admin.id,JSON.parse(first.stdout).id);
  const stats=await request('admin');
  assert.equal(stats.total,2);
  assert.equal(stats.daily,2);
  assert.equal(stats.newToday,2);
  assert.ok(stats.storageBytes>0);
  for(const row of stats.accounts) assert.deepEqual(Object.keys(row).sort(),['createdAt','id','lastActive','role','suspended']);
  await assert.rejects(request('suspend',{id:admin.id,suspended:true}),/Invalid/);
  await request('suspend',{id:alice.id,suspended:true});
  await request('logout');
  await assert.rejects(request('login',person),/suspended/);
  await request('login',owner);
  await request('suspend',{id:alice.id,suspended:false});
  await request('logout');
  assert.equal((await request('login',person)).id,alice.id);
});

for (const role of ['owner','user']) test(role+' can change own password and rotate single-use recovery',async t=>{
  const {open,dir}=fixture(t);
  const request=open();
  const owner=role==='owner';
  const input={...person,password:owner?'Test#888':person.password,remember:owner};
  if (owner) {
    const result=spawnSync(process.execPath,[join(__dirname,'provision-owner.cjs')],{input:JSON.stringify({...input,dir})});
    assert.equal(result.status,0);
  }
  const change={currentPassword:input.password,newPassword:'A fresh local password'};
  await assert.rejects(request('changePassword',change),/Sign in/);
  const user=await request(owner?'login':'signup',input);
  await assert.rejects(request('changePassword',{...change,currentPassword:'wrong'}),/Incorrect/);
  await assert.rejects(request('changePassword',{...change,newPassword:'short'}),/10 to 128/);
  await assert.rejects(request('changePassword',{...change,newPassword:input.password}),/different/);
  const {recoveryCode}=await request('changePassword',change);
  assert.match(recoveryCode,/^[a-f0-9]{40}$/);
  assert.notEqual(recoveryCode,user.recoveryCode);
  assert.equal((await request('session')).id,user.id);
  const fresh=open();
  assert.equal((await fresh('session'))?.role,owner?'owner':undefined);
  await fresh('logout');
  await assert.rejects(fresh('login',input),/invalid/);
  if (!owner) await assert.rejects(fresh('reset',{...person,recoveryCode:user.recoveryCode}),/invalid/);
  assert.equal((await fresh('login',{...input,password:change.newPassword})).id,user.id);
  await fresh('logout');
  await fresh('reset',{...person,recoveryCode});
  await assert.rejects(fresh('reset',{...person,recoveryCode}),/invalid/);
  assert.equal((await fresh('login',person)).role,role);
  if (role === 'owner') {
    await assert.rejects(fresh('deleteAccount',{currentPassword:input.password}),/Owner account/);
  } else {
    await assert.rejects(fresh('deleteAccount',{currentPassword:'wrong-pass'}),/Incorrect/);
    const del=await fresh('deleteAccount',{currentPassword:input.password});
    assert.equal(del.deleted,true);
    assert.equal(await fresh('session'),null);
  }
});
