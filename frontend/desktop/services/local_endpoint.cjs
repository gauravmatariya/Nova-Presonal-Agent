'use strict';
const net = require('node:net');
let port = 8000;
function probe(candidate) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen({ host: '127.0.0.1', port: candidate, exclusive: true }, () => {
      const selected = server.address().port;
      server.close(() => resolve(selected));
    });
  });
}
async function selectPort(preferred = 8000) {
  try { port = await probe(preferred); }
  catch (e) {
    if (!['EADDRINUSE', 'EACCES'].includes(e.code)) throw e;
    port = await probe(0);
  }
  return port;
}
module.exports = { selectPort, port: () => port, origin: () => 'http://127.0.0.1:' + port };
