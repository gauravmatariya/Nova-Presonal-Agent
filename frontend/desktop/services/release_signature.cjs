const crypto = require('node:crypto');

function payload(info) {
  const { version, files, tag } = info;
  const f = files?.[0];
  if (typeof version !== 'string' || !/^\d+\.\d+\.\d+$/.test(version) ||
      (tag !== undefined && tag !== 'v'+version) ||
      !Array.isArray(files) || files.length !== 1 || !f ||
      f.url !== 'Nova-Setup-'+version+'.exe' || !Number.isSafeInteger(f.size) || f.size <= 0 ||
      f.size > 2**31 || typeof f.sha512 !== 'string' || !/^[A-Za-z0-9+/]{86}==$/.test(f.sha512) ||
      Object.keys(f).some(k => !['url','size','sha512'].includes(k)) ||
      info.path !== f.url || info.sha512 !== f.sha512 || info.packages != null)
    throw Error('Invalid Nova release');
  return Buffer.from(JSON.stringify(['com.nova.ai','win-x64',version,f.url,f.size,f.sha512]));
}
function trusted(info, key) {
  try {
    return crypto.verify(null, payload(info), key, Buffer.from(info.novaSignature,'base64'));
  } catch { return false; }
}
module.exports = {payload,trusted};
