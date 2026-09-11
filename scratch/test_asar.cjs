try {
  const asar = require('asar');
  console.log('asar found!');
} catch (e) {
  try {
    const asar = require('@electron/asar');
    console.log('@electron/asar found!');
  } catch (e2) {
    console.log('Neither asar nor @electron/asar found in direct require');
  }
}
