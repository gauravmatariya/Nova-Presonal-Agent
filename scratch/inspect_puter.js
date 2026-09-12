const https = require('https');
https.get('https://js.puter.com/v2/', (res) => {
  let data = '';
  res.on('data', chunk => data += chunk);
  res.on('end', () => {
    let match;
    const re = /\/users\/[^\s"']+/g;
    while ((match = re.exec(data)) !== null) {
      console.log('Match /users/...: ', match[0]);
    }
    const re2 = /\/auth\/[^\s"']+/g;
    while ((match = re2.exec(data)) !== null) {
      console.log('Match /auth/...: ', match[0]);
    }
  });
});
