import { readFileSync } from 'node:fs';
import { join } from 'node:path';

// Keep the wake surface and icon. Reference media stays out of the release.
export function rendererAssets() {
  let publicDir;
  return {
    name: 'nova-renderer-assets',
    apply: 'build',
    configResolved(config) {
      if (!config.build.lib) publicDir = config.publicDir;
    },
    generateBundle() {
      if (!publicDir) return;
      for (const fileName of ['wake_overlay.html', 'wake_background.html', 'wake-orb.js',
        'wake-surface.css', 'favicon.svg']) {
        const file = join(publicDir, fileName);
        this.addWatchFile(file);
        const source = readFileSync(file);
        this.emitFile({type:'asset', fileName, source});
      }
    },
  };
}
