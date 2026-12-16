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
function signedGateway(fetch, env = { GROQ_API_KEY: 'fake' }, deps = require) {
  const api = {}
  new Function('exports', 'require', 'process', 'fetch', outputText)(api, deps, { env }, fetch)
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
  const pair = crypto.generateKeyPairSync('ed25519')
  const sendAudio = raw => gw.postRaw(raw, makeSignedHeaders(raw, pair).headers)
  const unsigned = Buffer.from(JSON.stringify({task_type:'transcription',mime:'audio/wav',audio:wavBytes.toString('base64')}))
  assert.equal((await gw.postRaw(unsigned, {'x-nova-client-id':'b'.repeat(24)})).status,401)
  const resWav = await sendAudio(Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/wav', audio: wavBytes.toString('base64'), language: 'hi' })))
  assert.equal(resWav.status, 200)
  assert.equal((await resWav.json()).text, 'Nova battery status batao')

  const webmBytes = Buffer.alloc(64)
  webmBytes.writeUInt32BE(0x1a45dfa3, 0)
  const resWebm = await sendAudio(Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/webm', audio: webmBytes.toString('base64'), language: 'en' })))
  assert.equal(resWebm.status, 200)

  const bogus = Buffer.alloc(64, 0x20)
  assert.equal((await sendAudio(Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/wav', audio: bogus.toString('base64') })))).status, 400)
  assert.equal(calls.length, 2)
})

test('shared replay protection across cold starts, storage errors never reach providers', async () => {
  const seen = new Set()
  const counts = new Map()
  let calls = 0, offline = false
  const table = {
    createIndex: async (keys, opts) => assert.equal(opts.expireAfterSeconds, 0),
    async insertOne(doc) {
      if (offline) throw Error('database unavailable')
      if (seen.has(doc._id)) throw Object.assign(Error('duplicate'), {code:11000})
      seen.add(doc._id)
    },
    async findOneAndUpdate(filter, update, options) {
      assert.ok(options.upsert)
      assert.ok(update.$setOnInsert.expires instanceof Date)
      counts.set(filter._id,(counts.get(filter._id)||0)+1)
      return {count:counts.get(filter._id)}
    },
  }
  const deps = name => name === 'mongodb' ? {MongoClient:class {
    db(){ return {collection:()=>table} }
  }} : require(name)
  const env = {GROQ_API_KEY:'fake',MONGODB_URI:'test',VERCEL_ENV:'production'}
  const make = () => signedGateway(async () => {
    calls++
    return Response.json({choices:[{message:{content:'ok'}}]})
  },env,deps)
  const pair = crypto.generateKeyPairSync('ed25519')
  const body = Buffer.from(JSON.stringify({prompt:'Test'}))
  const h = makeSignedHeaders(body,pair).headers
  const results = await Promise.all([make().postRaw(body,h),make().postRaw(body,h)])
  assert.deepEqual(results.map(r=>r.status).sort(),[200,401])
  assert.equal(counts.size,4)
  offline = true
  assert.equal((await make().postRaw(body,makeSignedHeaders(body,pair).headers)).status,503)
  delete env.MONGODB_URI
  assert.equal((await make().postRaw(body,makeSignedHeaders(body,pair).headers)).status,503)
  assert.equal(calls,1)
})

test('upstream quota has a safe retry response and coding fallbacks stop when cancelled', async () => {
  const quota = gateway(async () => new Response('private provider info',{status:429}))
  const response = await quota({prompt:'hi'})
  assert.equal(response.status,429)
  assert.equal(response.headers.get('retry-after'),'60')
  assert.doesNotMatch(await response.text(), /private provider info/)
  const controller = new AbortController()
  let calls = 0
  const api = {}
  const env = {GROQ_API_KEY:'fake', OPENAI_API_KEY:'fake'}
  new Function('exports','require','process','fetch',outputText)(api, require, {env}, async (url,init) => {
    calls++
    controller.abort()
    assert.equal(init.signal.aborted, true)
    throw Error('cancelled')
  })
  const aborted = await api.POST(new Request('http://localhost/api/ai/chat',{
    method:'POST',headers:{'content-type':'application/json','x-nova-client-id':'a'.repeat(24)},
    body:JSON.stringify({prompt:'hello',task_type:'coding'}),signal:controller.signal
  }))
  assert.equal(aborted.status,499)
  assert.equal(calls,1)
})

test('Windows desktop signs exact Hinglish bytes accepted by the route after restart', {
  skip: process.platform !== 'win32' || !fs.existsSync(__dirname+'/../backend/venv/Scripts/python.exe')
}, async t => {
  const path = require('node:path')
  const base = fs.mkdtempSync(path.join(require('node:os').tmpdir(),'nova-request-'))
  t.after(()=>fs.rmSync(base,{recursive:true,force:true}))
  const backend = path.resolve(__dirname,'../backend')
  const body = Buffer.from(JSON.stringify({prompt:'नमस्ते Nova, kaise ho?'}))
  function sign() {
    const script = 'from modules.intelligence.device_identity import device_id,signed_headers; import json,sys; print(json.dumps([device_id(),signed_headers(sys.stdin.buffer.read())]))'
    return JSON.parse(require('node:child_process').execFileSync(
      path.join(backend,'venv/Scripts/python.exe'),['-c',script],
      {windowsHide:true,input:body,cwd:backend,env:{SystemRoot:process.env.SystemRoot,PATH:process.env.PATH,
        NOVA_MANAGED_AI:'1',NOVA_USER_DATA:base}}))
  }
  const [id,headers] = sign()
  assert.match(id,/^[a-f0-9]{32}$/)
  const gw = signedGateway(async()=>Response.json({choices:[{message:{content:'ok'}}]}),
    {GROQ_API_KEY:'fake',NOVA_ALLOWED_DEVICES:id})
  assert.equal((await gw.postRaw(body,headers)).status,200)
  const [again,h2] = sign()
  assert.equal(again,id)
  assert.equal((await gw.postRaw(body,h2)).status,200)
  fs.unlinkSync(path.join(base,'gateway-identity.dpapi'))
  const [next,h3] = sign()
  assert.notEqual(next,id)
  assert.equal((await gw.postRaw(body,h3)).status,401)
})

function createMockPrivateBlobStore() {
  const realBlob = require('@vercel/blob')
  let stored = null
  let seq = 0
  let getCalls = 0
  let putCalls = 0
  let outage = null
  let forceConflictCount = 0
  let barrier = null
  const seenOptions = []

  const mod = {
    BlobError: realBlob.BlobError,
    BlobPreconditionFailedError: realBlob.BlobPreconditionFailedError,
    async get(pathname, opts) {
      getCalls++
      seenOptions.push({ op: 'get', pathname, opts })
      assert.equal(opts.access, 'private')
      assert.equal(opts.useCache, false)
      assert.ok(opts.storeId)
      assert.ok(opts.oidcToken || opts.token)
      if (outage === 'get') throw new realBlob.BlobServiceNotAvailable()
      if (barrier) await barrier()
      if (!stored || stored.pathname !== pathname) return null
      return {
        statusCode: 200,
        stream: new ReadableStream({
          start(c) {
            c.enqueue(Buffer.from(stored.body, 'utf8'))
            c.close()
          },
        }),
        blob: { etag: stored.body.length >= 1024 ? `W/${stored.etag}` : stored.etag, pathname },
      }
    },
    async put(pathname, body, opts) {
      putCalls++
      seenOptions.push({ op: 'put', pathname, opts })
      assert.equal(opts.access, 'private')
      assert.equal(opts.addRandomSuffix, false)
      assert.equal(opts.contentType, 'application/json')
      assert.ok(opts.storeId)
      assert.ok(opts.oidcToken || opts.token)
      if (outage === 'put') throw new realBlob.BlobServiceNotAvailable()
      if (forceConflictCount > 0) {
        forceConflictCount--
        throw new realBlob.BlobPreconditionFailedError()
      }
      if (!stored) {
        if (opts.allowOverwrite !== false) throw new realBlob.BlobError('Expected allowOverwrite: false on first write')
      } else {
        if (opts.allowOverwrite === false) throw new realBlob.BlobError('Blob already exists; overwrite disallowed')
        if (!opts.allowOverwrite || opts.ifMatch !== stored.etag || String(opts.ifMatch).startsWith('W/')) {
          throw new realBlob.BlobPreconditionFailedError()
        }
      }
      const etag = `"etag-${++seq}"`
      stored = { pathname, body: String(body), etag }
      return { pathname, etag, url: `https://private.example/${pathname}` }
    },
  }
  return {
    mod,
    state: () => ({ stored: stored ? JSON.parse(stored.body) : null, etag: stored?.etag || null, getCalls, putCalls, seenOptions }),
    seed(obj, etag = `"etag-${++seq}"`) { stored = { pathname: 'gateway/limits-v1.json', body: JSON.stringify(obj), etag } },
    setOutage(mode) { outage = mode },
    setForceConflicts(n) { forceConflictCount = n },
    setBarrier(fn) { barrier = fn },
  }
}

test('private Blob ledger handles first write, minimal/private isolation, back-to-back chat and speech, and rejects public store fallback', async () => {
  const store = createMockPrivateBlobStore()
  const deps = name => (name === '@vercel/blob' ? store.mod : require(name))
  const env = {
    GROQ_API_KEY: 'fake',
    NOVA_LIMITS_STORE_ID: 'store_priv1234567890',
    BLOB_READ_WRITE_TOKEN: 'vercel_blob_rw_publicstoreid_secret',
    VERCEL_OIDC_TOKEN: 'oidc-token-prod',
    VERCEL_ENV: 'production',
  }
  let providerCalls = 0
  const gw = signedGateway(async (url) => {
    providerCalls++
    if (String(url).includes('/audio/transcriptions')) return Response.json({ text: 'battery check' })
    return Response.json({ choices: [{ message: { content: 'NOVA_OK' } }] })
  }, env, deps)

  // First write from empty store
  const pair = crypto.generateKeyPairSync('ed25519')
  const chatBody = Buffer.from(JSON.stringify({ prompt: 'secret-user-prompt' }))
  const chatRes = await gw.postRaw(chatBody, makeSignedHeaders(chatBody, pair).headers)
  assert.equal(chatRes.status, 200)
  assert.equal(store.state().putCalls, 1)
  assert.equal(store.state().seenOptions[1].opts.allowOverwrite, false)
  assert.equal(store.state().seenOptions[1].opts.oidcToken, 'oidc-token-prod')
  assert.equal(store.state().seenOptions[1].opts.storeId, 'store_priv1234567890')

  // Back-to-back speech request right after chat
  const wavBytes = Buffer.alloc(64)
  wavBytes.write('RIFF', 0, 'ascii')
  wavBytes.write('WAVE', 8, 'ascii')
  const speechBody = Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/wav', audio: wavBytes.toString('base64') }))
  const speechRes = await gw.postRaw(speechBody, makeSignedHeaders(speechBody, pair).headers)
  assert.equal(speechRes.status, 200)
  assert.equal((await speechRes.json()).text, 'battery check')
  assert.equal(providerCalls, 2)

  // Verify ledger contains only hashed keys/proofs, zero prompts/audio/public keys
  const rawStored = JSON.stringify(store.state().stored)
  assert.doesNotMatch(rawStored, /secret-user-prompt|RIFF|WAVE|unknown/i)
  const counterKeys = Object.keys(store.state().stored.counters)
  assert.ok(counterKeys.some(k => k.startsWith('chat:ip:')))
  assert.ok(counterKeys.some(k => k.startsWith('chat:device:')))
  assert.ok(counterKeys.some(k => k.startsWith('speech:ip:')))
  assert.ok(counterKeys.some(k => k.startsWith('speech:device:')))

  // Missing OIDC token must NEVER fall back to mismatched BLOB_READ_WRITE_TOKEN (nova-releases)
  const noOidcStore = createMockPrivateBlobStore()
  const noOidcGw = signedGateway(async () => Response.json({ choices: [{ message: { content: 'bad' } }] }), {
    GROQ_API_KEY: 'fake',
    NOVA_LIMITS_STORE_ID: 'store_priv1234567890',
    BLOB_READ_WRITE_TOKEN: 'vercel_blob_rw_publicstoreid_secret',
    VERCEL_ENV: 'production',
  }, name => (name === '@vercel/blob' ? noOidcStore.mod : require(name)))
  const failRes = await noOidcGw.postRaw(chatBody, makeSignedHeaders(chatBody, pair).headers)
  assert.equal(failRes.status, 503)
  assert.equal(noOidcStore.state().getCalls, 0)
  assert.equal(noOidcStore.state().putCalls, 0)
})

test('private Blob ledger serializes concurrent writes, first-write races, ETag conflicts, and duplicate proofs across workers', async () => {
  const store = createMockPrivateBlobStore()
  const deps = name => (name === '@vercel/blob' ? store.mod : require(name))
  const env = {
    GROQ_API_KEY: 'fake',
    NOVA_LIMITS_STORE_ID: 'store_priv1234567890',
    VERCEL_OIDC_TOKEN: 'oidc-token-prod',
    VERCEL_ENV: 'production',
  }
  let providerCalls = 0
  const makeWorker = () => signedGateway(async (url) => {
    providerCalls++
    if (String(url).includes('/audio/transcriptions')) return Response.json({ text: 'speech ok' })
    return Response.json({ choices: [{ message: { content: 'ok' } }] })
  }, env, deps)

  // Synchronize 5 workers on first-ever get() so all race on allowOverwrite: false and ETag ifMatch
  let arrived = 0
  let releaseAll
  const gate = new Promise(resolve => { releaseAll = resolve })
  store.setBarrier(async () => {
    arrived++
    if (arrived === 5) {
      store.setBarrier(null)
      releaseAll()
    } else if (arrived < 5) {
      await gate
    }
  })

  const pair = crypto.generateKeyPairSync('ed25519')
  const wavBytes = Buffer.alloc(64)
  wavBytes.write('RIFF', 0, 'ascii')
  wavBytes.write('WAVE', 8, 'ascii')
  const chatBody = Buffer.from(JSON.stringify({ prompt: 'concurrent-chat' }))
  const speechBody = Buffer.from(JSON.stringify({ task_type: 'transcription', mime: 'audio/wav', audio: wavBytes.toString('base64') }))

  const concurrent = await Promise.all([
    makeWorker().postRaw(chatBody, makeSignedHeaders(chatBody, pair).headers),
    makeWorker().postRaw(speechBody, makeSignedHeaders(speechBody, pair).headers),
    makeWorker().postRaw(chatBody, makeSignedHeaders(chatBody, pair).headers),
    makeWorker().postRaw(chatBody, makeSignedHeaders(chatBody, pair).headers),
    makeWorker().postRaw(speechBody, makeSignedHeaders(speechBody, pair).headers),
  ])
  assert.deepEqual(concurrent.map(r => r.status), [200, 200, 200, 200, 200])
  assert.equal(providerCalls, 5)

  // Verify exact merged counts (3 chat + 2 speech)
  const devId = makeSignedHeaders(chatBody, pair).devId
  const devHash = crypto.createHash('sha256').update(devId).digest('hex')
  assert.equal(store.state().stored.counters[`chat:device:${devHash}:60000`].used, 3)
  assert.equal(store.state().stored.counters[`speech:device:${devHash}:60000`].used, 2)

  // Duplicate signed proof across two separate workers racing simultaneously
  const dupHeaders = makeSignedHeaders(chatBody, pair).headers
  let dupArrived = 0
  let releaseDup
  const dupGate = new Promise(resolve => { releaseDup = resolve })
  store.setBarrier(async () => {
    dupArrived++
    if (dupArrived === 2) {
      store.setBarrier(null)
      releaseDup()
    } else if (dupArrived < 2) {
      await dupGate
    }
  })
  const dupRace = await Promise.all([
    makeWorker().postRaw(chatBody, dupHeaders),
    makeWorker().postRaw(chatBody, dupHeaders),
  ])
  assert.deepEqual(dupRace.map(r => r.status).sort(), [200, 401])
  assert.equal(providerCalls, 6)

  // Sequential replay on another worker must also return 401
  assert.equal((await makeWorker().postRaw(chatBody, dupHeaders)).status, 401)
  assert.equal(providerCalls, 6)

  // Explicit ETag conflicts recover within retry budget, while persistent conflicts fail 503
  store.setForceConflicts(3)
  assert.equal((await makeWorker().postRaw(chatBody, makeSignedHeaders(chatBody, pair).headers)).status, 200)
  assert.equal(providerCalls, 7)

  store.setForceConflicts(20)
  assert.equal((await makeWorker().postRaw(chatBody, makeSignedHeaders(chatBody, pair).headers)).status, 503)
  assert.equal(providerCalls, 7)
})

test('private Blob ledger expires stale records, enforces quota limits, and fails closed on storage outages', async () => {
  const store = createMockPrivateBlobStore()
  const deps = name => (name === '@vercel/blob' ? store.mod : require(name))
  const env = {
    GROQ_API_KEY: 'fake',
    NOVA_LIMITS_STORE_ID: 'store_priv1234567890',
    VERCEL_ENV: 'production',
  }
  const reqCtxSymbol = Symbol.for('@vercel/request-context')
  const prevCtx = globalThis[reqCtxSymbol]
  globalThis[reqCtxSymbol] = { get: () => ({ headers: { 'x-vercel-oidc-token': 'ctx-oidc-token' } }) }
  try {
    let providerCalls = 0
    const gw = signedGateway(async () => {
      providerCalls++
      return Response.json({ choices: [{ message: { content: 'ok' } }] })
    }, env, deps)

    const pair = crypto.generateKeyPairSync('ed25519')
    const body = Buffer.from(JSON.stringify({ prompt: 'quota-test' }))
    const { devId } = makeSignedHeaders(body, pair)
    const devHash = crypto.createHash('sha256').update(devId).digest('hex')
    const ipHash = crypto.createHash('sha256').update('unknown').digest('hex')
    const past = Date.now() - 5000
    const future = Date.now() + 50000

    // Seed expired counter + expired proof + near-limit minute counter (29/30) + padding >1KB to test weak W/"..." ETag normalization
    store.seed({
      counters: {
        [`chat:ip:${ipHash}:60000`]: { used: 30, until: past },
        [`chat:device:${devHash}:60000`]: { used: 29, until: future },
        ...Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`chat:ip:${String(i).padStart(64, '0')}:60000`, { used: 1, until: future }])),
      },
      proofs: {
        expiredProofHash: past,
      },
    })

    // 30th request succeeds and purges expired entries
    const okRes = await gw.postRaw(body, makeSignedHeaders(body, pair).headers)
    assert.equal(okRes.status, 200)
    assert.equal(providerCalls, 1)
    assert.equal(store.state().stored.proofs.expiredProofHash, undefined)
    assert.equal(store.state().stored.counters[`chat:device:${devHash}:60000`].used, 30)
    assert.equal(store.state().stored.counters[`chat:ip:${ipHash}:60000`].used, 1)

    // 31st request hits minute quota -> 429 with Retry-After, zero provider calls and zero extra put()
    const putsBefore429 = store.state().putCalls
    const limRes = await gw.postRaw(body, makeSignedHeaders(body, pair).headers)
    assert.equal(limRes.status, 429)
    assert.ok(Number(limRes.headers.get('retry-after')) >= 1)
    assert.equal(providerCalls, 1)
    assert.equal(store.state().putCalls, putsBefore429)

    // Day quota enforcement (400/day)
    store.seed({
      counters: {
        [`chat:device:${devHash}:86400000`]: { used: 400, until: Date.now() + 86400000 },
      },
      proofs: {},
    })
    const dayLimRes = await gw.postRaw(body, makeSignedHeaders(body, pair).headers)
    assert.equal(dayLimRes.status, 429)
    assert.equal(providerCalls, 1)

    // Storage outage on get() and put() returns 503 safely without leaking details or calling providers
    store.seed({ counters: {}, proofs: {} })
    store.setOutage('get')
    const getOutRes = await gw.postRaw(body, makeSignedHeaders(body, pair).headers)
    assert.equal(getOutRes.status, 503)
    assert.doesNotMatch(await getOutRes.text(), /store_priv|oidc|BlobService/i)

    store.setOutage('put')
    const putOutRes = await gw.postRaw(body, makeSignedHeaders(body, pair).headers)
    assert.equal(putOutRes.status, 503)
    assert.equal(providerCalls, 1)
  } finally {
    if (prevCtx === undefined) delete globalThis[reqCtxSymbol]
    else globalThis[reqCtxSymbol] = prevCtx
  }
})
