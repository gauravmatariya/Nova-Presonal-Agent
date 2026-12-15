// Run with node --test gateway.test.cjs. No network or real credentials.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')
const source = fs.readFileSync(__dirname + '/src/app/api/ai/chat/route.ts','utf8')
const { outputText } = ts.transpileModule(source, { compilerOptions: {
  target:ts.ScriptTarget.ES2022, module:ts.ModuleKind.CommonJS
}})
function gateway(fetch,env={GROQ_API_KEY:'fake'}) {
  const api = {}
  new Function('exports','require','process','fetch',outputText)(api,require,{env},fetch)
  return (body, id='a'.repeat(24)) => api.POST(new Request('http://localhost/api/ai/chat',{
    method:'POST',headers:{'content-type':'application/json','x-nova-client-id':id},
    body:JSON.stringify(body)
  }))
}
test('coding retains the whole brief and drops clipped replies, chat remains capped', async () => {
  const calls=[]
  const post = gateway(async (url, init) => {
    calls.push(JSON.parse(init.body))
    return Response.json({choices:[{finish_reason:calls.length===1?'length':'stop', message:{content:calls.length===1?'partial':'complete'}}]})
  },{GROQ_API_KEY:'test',OPENROUTER_API_KEY:'test'})
  const prompt = 'a'.repeat(22000)+'last requirement'
  const system_prompt = 'b'.repeat(7001)
  const result = await post({task_type:'fix',prompt,system_prompt,max_tokens:99999})
  assert.equal((await result.json()).reply,'complete')
  assert.equal(calls[1].messages.at(-1).content,prompt)
  assert.equal(calls[1].messages[0].content,system_prompt)
  assert.equal(calls[1].max_tokens,8192)
  await post({prompt:'chat',max_tokens:99999})
  assert.equal(calls[2].max_tokens,2048)
  assert.equal((await post({task_type:'coding',prompt:'z'.repeat(48001)})).status,400)
  assert.equal(calls.length,3)
})
test('invalid requests do not start a provider call', async () => {
  let count = 0
  const post = gateway(() => {count++})
  assert.equal((await post({prompt:'ok'},'')).status,401)
  assert.equal((await post(null)).status,400)
  assert.equal((await post({messages:[]})).status,400)
  assert.equal(count,0)
})
test('Groq change plans use JSON, ordinary chat skips lengthy reasoning',async () => {
  const calls=[]
  const post=gateway(async(url,opt)=>{
    calls.push(JSON.parse(opt.body))
    return Response.json({choices:[{message:{content:'{"changes":[]}'}}]})
  })
  await post({prompt:'hello'})
  assert.equal(calls[0].reasoning_effort,'none')
  assert.equal(calls[0].response_format,undefined)
  const result=await post({task_type:'coding',prompt:'build',system_prompt:'Return ONLY valid JSON. Schema {"changes":[]}'})
  assert.equal(result.status,200)
  assert.equal(calls[1].response_format.type,'json_object')
  assert.equal(calls[1].reasoning_effort,'low')
})
test('quota applies across desktop IDs on the same IP',async () => {
  const post=gateway(()=>{})
  for (let i=0;i<30;i++) assert.equal((await post({},i.toString(16).padStart(24,'0'))).status,400)
  assert.equal((await post({})).status,429)
})
test('provider errors stay server side',async () => {
  const post=gateway(async()=> Response.json({error:{message:'private-upstream-detail'}},{status:401}))
  const res=await post({prompt:'test'})
  assert.equal(res.status,502)
  assert.doesNotMatch(await res.text(),/private-upstream-detail|attempts|groq/i)
})
test('provider fallback retains the latest message and bounds long context',async () => {
  const calls=[]
  const post=gateway(async(url,opt)=>{
    calls.push(JSON.parse(opt.body))
    if(calls.length===1)return new Response(null,{status:429})
    return Response.json({choices:[{message:{content:'ok'}}]})
  },{GROQ_API_KEY:'fake',OPENAI_API_KEY:'fake'})
  const messages=Array.from({length:6},()=>({role:'user',content:'z'.repeat(7000)}))
  messages.push({role:'user',content:'latest'})
  const res=await post({messages})
  assert.equal((await res.json()).reply,'ok')
  assert.equal(calls.length,2)
  assert.equal(calls[1].messages.at(-1).content,'latest')
  assert.ok(calls[1].messages.length<messages.length)
})

const crypto = require('node:crypto')
function signedGateway(fetch, env = { GROQ_API_KEY: 'fake' }) {
  const api = {}
  new Function('exports', 'require', 'process', 'fetch', outputText)(api, require, { env }, fetch)
  return {
    get: () => api.GET(),
    postRaw: (rawBody, headers = {}) => api.POST(new Request('http://localhost/api/ai/chat', {
      method: 'POST',
      headers: { 'content-type': 'application/json', ...headers },
      body: rawBody,
    })),
  }
}

function makeSignedHeaders(bodyBytes, pair, opts = {}) {
  const pubRaw = pair.publicKey.export({ type: 'spki', format: 'der' }).subarray(-32)
  const devId = crypto.createHash('sha256').update(pubRaw).digest('hex').slice(0, 32)
  const ts = String(opts.ts ?? Math.floor(Date.now() / 1000))
  const nonce = opts.nonce ?? crypto.randomBytes(16).toString('hex')
  const digest = crypto.createHash('sha256').update(bodyBytes).digest('hex')
  const msg = Buffer.from(`nova-ai-v1\n${ts}\n${nonce}\n${digest}`, 'ascii')
  const sig = crypto.sign(null, msg, pair.privateKey)
  return {
    devId,
    headers: {
      'x-nova-client-id': devId.slice(0, 24),
      'x-nova-device': opts.pubOverride ?? pubRaw.toString('base64url'),
      'x-nova-time': ts,
      'x-nova-nonce': nonce,
      'x-nova-proof': opts.proofOverride ?? sig.toString('base64url'),
    },
  }
}

test('Ed25519 device auth verifies valid requests, rejects tampering/replay/revocation, and spares rate limits', async () => {
  const pair = crypto.generateKeyPairSync('ed25519')
  const pair2 = crypto.generateKeyPairSync('ed25519')
  const rawPub = pair.publicKey.export({ type: 'spki', format: 'der' }).subarray(-32)
  const allowId = crypto.createHash('sha256').update(rawPub).digest('hex').slice(0, 32)
  let providerCalls = 0
  const env = { GROQ_API_KEY: 'fake', NOVA_ALLOWED_DEVICES: allowId, NOVA_REVOKED_DEVICES: '' }
  const gw = signedGateway(async () => {
    providerCalls++
    return Response.json({ choices: [{ message: { content: 'verified' } }] })
  }, env)

  const getRes = await gw.get()
  assert.equal(getRes.status, 200)
  const statusJson = await getRes.json()
  assert.equal(statusJson.requiresDeviceApproval, true)
  assert.equal(statusJson.configured, true)

  const body = Buffer.from(JSON.stringify({ prompt: 'hi nova' }))
  const good = makeSignedHeaders(body, pair)
  assert.equal((await gw.postRaw(body, good.headers)).status, 200)
  assert.equal(providerCalls, 1)

  // Replay of same nonce must fail 401 without calling providers
  assert.equal((await gw.postRaw(body, good.headers)).status, 401)
  assert.equal(providerCalls, 1)

  // Tampered body digest fails 401
  const tampered = makeSignedHeaders(body, pair)
  assert.equal((await gw.postRaw(Buffer.from(JSON.stringify({ prompt: 'tampered' })), tampered.headers)).status, 401)

  // Stale timestamp (>90s) fails 401
  const stale = makeSignedHeaders(body, pair, { ts: Math.floor(Date.now() / 1000) - 200 })
  assert.equal((await gw.postRaw(body, stale.headers)).status, 401)

  // Unlisted device fails 401
  const unlisted = makeSignedHeaders(body, pair2)
  assert.equal((await gw.postRaw(body, unlisted.headers)).status, 401)

  // Repeated 401 attacks must NOT exhaust legitimate rate quota
  for (let i = 0; i < 35; i++) {
    assert.equal((await gw.postRaw(body, makeSignedHeaders(body, pair2).headers)).status, 401)
  }
  assert.equal((await gw.postRaw(body, makeSignedHeaders(body, pair).headers)).status, 200)

  // Revocation blocks even an allowlisted key immediately
  env.NOVA_REVOKED_DEVICES = allowId
  assert.equal((await gw.postRaw(body, makeSignedHeaders(body, pair).headers)).status, 401)
  assert.equal(providerCalls, 2)
})

test('compatibility migration allows signed 1.0.6+ and tokened 1.0.5 when NOVA_ALLOWED_DEVICES is empty', async () => {
  const pair = crypto.generateKeyPairSync('ed25519')
  const env = { GROQ_API_KEY: 'fake', NOVA_GATEWAY_TOKEN: 'legacy-token' }
  const gw = signedGateway(async () => Response.json({ choices: [{ message: { content: 'ok' } }] }), env)
  const body = Buffer.from(JSON.stringify({ prompt: 'hello' }))
  assert.equal((await gw.postRaw(body, { 'x-nova-client-token': 'legacy-token' })).status, 200)
  assert.equal((await gw.postRaw(body, makeSignedHeaders(body, pair).headers)).status, 200)
  assert.equal((await gw.postRaw(body, { 'x-nova-client-id': 'a'.repeat(24) })).status, 401)
  assert.equal((await gw.postRaw(body, makeSignedHeaders(body, pair, { proofOverride: 'A'.repeat(86) }).headers)).status, 401)
})

test('whisper transcription validates WAV/WebM headers and size caps', async () => {
  const calls = []
  const gw = signedGateway(async (url, init) => {
    calls.push(url)
    return Response.json({ text: 'Nova battery status batao' })
  })
  const wavBytes = Buffer.alloc(64)
  wavBytes.write('RIFF', 0, 'ascii')
  wavBytes.write('WAVE', 8, 'ascii')
  const hdr = { 'x-nova-client-id': 'b'.repeat(24) }
  const resWav = await gw.postRaw(Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/wav', audio: wavBytes.toString('base64'), language: 'hi' })), hdr)
  assert.equal(resWav.status, 200)
  assert.equal((await resWav.json()).text, 'Nova battery status batao')

  const webmBytes = Buffer.alloc(64)
  webmBytes.writeUInt32BE(0x1a45dfa3, 0)
  const resWebm = await gw.postRaw(Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/webm', audio: webmBytes.toString('base64'), language: 'en' })), hdr)
  assert.equal(resWebm.status, 200)

  const bogus = Buffer.alloc(64, 0x20)
  assert.equal((await gw.postRaw(Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/wav', audio: bogus.toString('base64') })), hdr)).status, 400)
  assert.equal(calls.length, 2)
})
